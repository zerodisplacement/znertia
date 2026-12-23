#!/usr/bin/env python3
"""Registry renderer and consumer adapters for the desktop icon subsystem.

This module is deliberately not a theme engine. It reads the existing
theme-system palette files, tints the vendored Lucide SVGs, and emits the
small raster assets that Waybar and Walker actually load. The authoritative
theme engine calls this module during apply/rollback/validate.

Source SVGs are untouched upstream Lucide assets. Generated PNGs are
derived, disposable artifacts in theme-system/generated/icons/.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from typing import Any

HOME = pathlib.Path.home()
DATA_HOME = pathlib.Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local" / "share"))
STATE_HOME = pathlib.Path(os.environ.get("XDG_STATE_HOME") or (HOME / ".local" / "state"))
CONFIG_HOME = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or (HOME / ".config"))
CORE_ROOT = DATA_HOME / "znertia"
THEME_ROOT = CORE_ROOT / "theme-system"
USER_THEME_ROOT = CONFIG_HOME / "theme-system"
# Keep the legacy single-tree live layout (~/.config/theme-system) working
# until it is migrated to ~/.local/share/znertia/theme-system.
if not (THEME_ROOT / "icons").is_dir() and (USER_THEME_ROOT / "icons").is_dir():
    THEME_ROOT = USER_THEME_ROOT
ICON_ROOT = THEME_ROOT / "icons"
REGISTRY_FILE = ICON_ROOT / "registry" / "icons.toml"
MENU_MAP_FILE = ICON_ROOT / "adapters" / "walker" / "menu-map.toml"
ASSET_ROOT = ICON_ROOT / "assets" / "lucide"
BRAND_ASSET_ROOT = ICON_ROOT / "assets" / "brand"
GENERATED_ROOT = THEME_ROOT / "generated" / "icons"
CURRENT_LINK = GENERATED_ROOT / "current"
ELEPHANT_MENUS = CONFIG_HOME / "elephant" / "menus"
BACKUP_ROOT = STATE_HOME / "znertia" / "theme" / "backups"
NETWORK_SCRIPT = CONFIG_HOME / "waybar" / "scripts" / "network-status.sh"
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
ICON_LINE_RE = re.compile(r'^(\s*icon\s*=\s*)(["\'])(.*?)\2(.*?)(\r?\n?)$')
TEXT_LINE_RE = re.compile(r'^\s*text\s*=\s*["\'](.*?)["\']')

ROLE_PATHS: dict[str, tuple[str, str]] = {
    "foreground": ("foreground", "primary"),
    "accent": ("accent", "primary"),
    "muted": ("foreground", "muted"),
    "success": ("status", "success"),
    "warning": ("status", "warning"),
    "error": ("status", "error"),
    "info": ("status", "info"),
}

RESERVED_ICON_KEYS = {"asset", "role", "states", "description", "family"}
ICON_FAMILIES = {"lucide", "brand"}


class IconError(Exception):
    """Clear, user-facing icon-system error."""


def _toml(path: pathlib.Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError as exc:
        raise IconError(f"missing file: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise IconError(f"invalid TOML in {path}: {exc}") from exc


def load_registry() -> dict[str, Any]:
    return _toml(REGISTRY_FILE)


def load_palette(theme: str) -> dict[str, dict[str, str]]:
    if theme not in {"nord", "everforest"}:
        raise IconError(f"unknown theme '{theme}' (expected nord or everforest)")
    user_path = USER_THEME_ROOT / "themes" / theme / "colors.toml"
    path = user_path if user_path.is_file() else THEME_ROOT / "themes" / theme / "colors.toml"
    doc = _toml(path)
    palette = doc.get("palette")
    if not isinstance(palette, dict):
        raise IconError(f"{theme}: missing [palette]")
    return palette


def icon_family(entry: dict[str, Any]) -> str:
    family = entry.get("family", "lucide")
    return family if isinstance(family, str) else ""


def asset_root(family: str) -> pathlib.Path:
    if family == "lucide":
        return ASSET_ROOT
    if family == "brand":
        return BRAND_ASSET_ROOT
    raise IconError(f"unknown icon family {family!r}")


def asset_path(entry: dict[str, Any], icon_id: str) -> pathlib.Path:
    family = icon_family(entry)
    if family not in ICON_FAMILIES:
        raise IconError(f"{icon_id}: unknown icon family {family!r}")
    asset = entry.get("asset")
    if not isinstance(asset, str) or not asset:
        raise IconError(f"{icon_id}: missing asset")
    root = asset_root(family)
    target = root / asset
    if not target.is_file():
        raise IconError(f"{icon_id}: missing asset file {target}")
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise IconError(f"{icon_id}: asset escapes {root}: {asset}") from exc
    return target


def validate_registry() -> dict[str, Any]:
    """Validate registry structure, assets, aliases and menu mappings."""
    registry = load_registry()
    meta = registry.get("meta")
    if not isinstance(meta, dict):
        raise IconError("registry is missing [meta]")
    for key in ("schema", "family", "upstream_version", "upstream_commit", "source", "license"):
        if key not in meta:
            raise IconError(f"registry [meta] is missing {key!r}")
    if meta["family"] != "lucide":
        raise IconError(f"unexpected icon family: {meta['family']!r}")

    icons = registry.get("icons")
    if not isinstance(icons, dict) or not icons:
        raise IconError("registry has no icons")

    for icon_id, entry in sorted(icons.items()):
        if not isinstance(entry, dict):
            raise IconError(f"{icon_id}: icon entry must be a table")
        target = asset_path(entry, icon_id)
        role = entry.get("role", "foreground")
        if role not in ROLE_PATHS:
            raise IconError(f"{icon_id}: unknown role {role!r}")
        states = entry.get("states", {})
        if not isinstance(states, dict):
            raise IconError(f"{icon_id}: states must be a table")
        for state, target_id in states.items():
            if target_id not in icons:
                raise IconError(f"{icon_id}: state {state!r} points to unknown icon {target_id!r}")
        for key in entry:
            if key not in RESERVED_ICON_KEYS:
                raise IconError(f"{icon_id}: unexpected key {key!r}")

    aliases = registry.get("aliases", {})
    if not isinstance(aliases, dict):
        raise IconError("aliases must be a table")
    for legacy, icon_id in sorted(aliases.items()):
        if icon_id not in icons:
            raise IconError(f"alias {legacy!r} points to unknown icon {icon_id!r}")

    if MENU_MAP_FILE.is_file():
        menu_map = _toml(MENU_MAP_FILE)
        for spec in menu_map.get("menus", []):
            if not isinstance(spec, dict) or "file" not in spec or "icon" not in spec:
                raise IconError("menu map entries require file and icon")
            if spec["icon"] not in icons:
                raise IconError(f"menu map {spec['file']}: unknown icon {spec['icon']!r}")
            menu_path = ELEPHANT_MENUS / spec["file"]
            if not menu_path.is_file():
                raise IconError(f"menu map references missing file: {menu_path}")
            for entry in spec.get("entries", []):
                if not isinstance(entry, dict) or "text" not in entry or "icon" not in entry:
                    raise IconError(f"menu map {spec['file']}: entries require text and icon")
                if entry["icon"] not in icons:
                    raise IconError(
                        f"menu map {spec['file']} / {entry['text']!r}: "
                        f"unknown icon {entry['icon']!r}"
                    )

    for icon_id, entry in sorted(icons.items()):
        target = asset_path(entry, icon_id)
        if icon_family(entry) == "brand":
            validate_brand_svg(target, icon_id)
        else:
            validate_svg(target, icon_id)
    return registry


def _validate_safe_svg(path: pathlib.Path, label: str) -> ET.Element:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise IconError(f"{label}: invalid SVG {path}: {exc}") from exc
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise IconError(f"{label}: {path} is not an SVG document")
    if root.get("viewBox") != "0 0 24 24":
        raise IconError(f"{label}: {path} does not use a 24x24 viewBox")
    for node in root.iter():
        if node.tag in {
            "{http://www.w3.org/2000/svg}script",
            "{http://www.w3.org/2000/svg}image",
            "{http://www.w3.org/2000/svg}style",
        }:
            raise IconError(f"{label}: {path} contains unsupported embedded content")
        for key in node.attrib:
            if key.endswith("}href") or key == "href":
                raise IconError(f"{label}: {path} contains external references")
        for key in ("fill", "stroke"):
            value = node.get(key, "")
            if "url(" in value.lower():
                raise IconError(f"{label}: {path} contains an external paint reference")
    return root


def validate_svg(path: pathlib.Path, label: str) -> None:
    """Validate an official Lucide stroke icon."""
    root = _validate_safe_svg(path, label)
    if root.get("fill") != "none":
        raise IconError(f"{label}: {path} does not use Lucide fill=none")
    if root.get("stroke") != "currentColor":
        raise IconError(f"{label}: {path} does not use currentColor")
    if root.get("stroke-width") != "2":
        raise IconError(f"{label}: {path} does not use Lucide stroke-width=2")


def validate_brand_svg(path: pathlib.Path, label: str) -> None:
    """Validate a vendored monochrome brand mark tinted through currentColor."""
    _validate_safe_svg(path, label)
    source = path.read_text(encoding="utf-8")
    if 'fill="currentColor"' not in source and 'stroke="currentColor"' not in source:
        raise IconError(f"{label}: {path} does not use currentColor")


def role_color(palette: dict[str, dict[str, str]], role: str) -> str:
    group, key = ROLE_PATHS[role]
    try:
        color = palette[group][key]
    except KeyError as exc:
        raise IconError(f"palette is missing {group}.{key}") from exc
    if not isinstance(color, str) or not HEX_RE.fullmatch(color):
        raise IconError(f"palette {group}.{key} is not #RRGGBB: {color!r}")
    return color


def tint_svg(path: pathlib.Path, color: str, icon_id: str, version: str, *, family: str = "lucide") -> str:
    source = path.read_text(encoding="utf-8")
    has_stroke = 'stroke="currentColor"' in source
    has_fill = 'fill="currentColor"' in source
    if not has_stroke and not has_fill:
        raise IconError(f"{icon_id}: cannot theme {path}: no currentColor paint")
    tinted = source.replace('stroke="currentColor"', f'stroke="{color}"')
    tinted = tinted.replace('fill="currentColor"', f'fill="{color}"')
    if family == "brand":
        provenance = (
            f"<!-- Generated from brand asset {path.relative_to(BRAND_ASSET_ROOT).as_posix()}. "
            "Hyprland logo mark (hyprwm/Hyprland); upstream logo files are ARR and "
            "subject to the Hyprland trademark usage policy. -->"
        )
    else:
        provenance = (
            f"<!-- Generated from Lucide {version}, asset "
            f"{path.relative_to(ASSET_ROOT).as_posix()}. "
            "ISC (c) Lucide Icons and Contributors. -->"
        )
    return provenance + "\n" + tinted


def rasterize(svg_path: pathlib.Path, png_path: pathlib.Path) -> None:
    thumbnailer = shutil.which("gdk-pixbuf-thumbnailer")
    if thumbnailer:
        cmd = [thumbnailer, "-s", "24", str(svg_path), str(png_path)]
    elif shutil.which("rsvg-convert"):
        cmd = ["rsvg-convert", "-w", "24", "-h", "24", str(svg_path), "-o", str(png_path)]
    else:
        raise IconError("no SVG rasterizer found (gdk-pixbuf-thumbnailer or rsvg-convert)")
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not png_path.is_file():
        detail = result.stderr.strip() or result.stdout.strip()
        raise IconError(f"SVG rasterization failed: {detail or 'unknown error'}")
    try:
        ET.parse(svg_path)
    except ET.ParseError as exc:
        raise IconError(f"generated SVG is invalid: {exc}") from exc


def atomic_write_bytes(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_text(path: pathlib.Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_symlink(path: pathlib.Path, target: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp = pathlib.Path(tmp_name)
    tmp.unlink()
    try:
        tmp.symlink_to(target)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def current_theme() -> str | None:
    if CURRENT_LINK.is_symlink():
        target = CURRENT_LINK.resolve().name
        if target in {"nord", "everforest"}:
            return target
    for state_file in (
        STATE_HOME / "znertia" / "theme" / "state" / "current-theme",
        THEME_ROOT / "state" / "current-theme",
    ):
        if state_file.is_file():
            value = state_file.read_text(encoding="utf-8").strip()
            if value in {"nord", "everforest"}:
                return value
    return None


def generated_paths() -> list[pathlib.Path]:
    registry = load_registry()
    paths = [GENERATED_ROOT / "manifest.json", CURRENT_LINK]
    for icon_id in registry.get("icons", {}):
        for theme in ("nord", "everforest"):
            paths.append(GENERATED_ROOT / theme / f"{icon_id}.png")
    return paths


def generated_match(theme: str, *, strict_current: bool = False) -> bool:
    manifest_path = GENERATED_ROOT / "manifest.json"
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    themes = manifest.get("themes")
    if not isinstance(themes, dict) or theme not in themes:
        return False
    for icon_id, digest in themes[theme].get("icons", {}).items():
        path = GENERATED_ROOT / theme / f"{icon_id}.png"
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return False
    if strict_current:
        if not CURRENT_LINK.is_symlink() or CURRENT_LINK.resolve().name != theme:
            return False
    return True


def _load_manifest() -> dict[str, Any]:
    manifest_path = GENERATED_ROOT / "manifest.json"
    if not manifest_path.is_file():
        return {"schema": 1, "themes": {}}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema": 1, "themes": {}}
    if not isinstance(manifest, dict):
        return {"schema": 1, "themes": {}}
    if not isinstance(manifest.get("themes"), dict):
        manifest["themes"] = {}
    return manifest


def theme_ready(theme: str) -> bool:
    """True when cached PNGs still match the registry and palette.

    Checking the tinted SVG digests is cheap; it lets a theme switch flip a
    symlink instead of rasterizing every icon again.
    """
    if theme not in {"nord", "everforest"} or not generated_match(theme):
        return False
    manifest = _load_manifest()
    entry = manifest["themes"].get(theme)
    if not isinstance(entry, dict):
        return False
    svg_digests = entry.get("svg_digests")
    if not isinstance(svg_digests, dict):
        return False
    try:
        registry = validate_registry()
        palette = load_palette(theme)
        icons = registry["icons"]
        version = str(registry["meta"]["upstream_version"])
    except IconError:
        return False
    if entry.get("icon_count") != len(icons):
        return False
    for icon_id, item in icons.items():
        color = role_color(palette, str(item.get("role", "foreground")))
        source = asset_path(item, icon_id)
        expected = hashlib.sha256(
            tint_svg(source, color, icon_id, version, family=icon_family(item)).encode("utf-8")
        ).hexdigest()
        if svg_digests.get(icon_id) != expected:
            return False
    return True


def select_theme(theme: str) -> list[pathlib.Path]:
    """Switch the active icon theme instantly; render only when the cache is stale."""
    if not theme_ready(theme):
        return render_theme(theme)
    manifest = _load_manifest()
    manifest["current"] = theme
    atomic_write_text(
        GENERATED_ROOT / "manifest.json", json.dumps(manifest, indent=2) + "\n"
    )
    atomic_symlink(CURRENT_LINK, theme)
    return [CURRENT_LINK]


def render_theme(theme: str) -> list[pathlib.Path]:
    registry = validate_registry()
    palette = load_palette(theme)
    icons: dict[str, Any] = registry["icons"]
    version = str(registry["meta"]["upstream_version"])
    target_dir = GENERATED_ROOT / theme
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[pathlib.Path] = []
    digests: dict[str, str] = {}
    svg_digests: dict[str, str] = {}

    with tempfile.TemporaryDirectory(prefix=f".icon-render-{theme}-", dir=GENERATED_ROOT) as temp:
        temp_dir = pathlib.Path(temp)
        jobs: list[tuple[str, pathlib.Path, pathlib.Path]] = []
        for icon_id, entry in sorted(icons.items()):
            color = role_color(palette, str(entry.get("role", "foreground")))
            source = asset_path(entry, icon_id)
            svg_text = tint_svg(source, color, icon_id, version, family=icon_family(entry))
            svg_path = temp_dir / f"{icon_id}.svg"
            png_path = temp_dir / f"{icon_id}.png"
            atomic_write_text(svg_path, svg_text)
            svg_digests[icon_id] = hashlib.sha256(svg_text.encode("utf-8")).hexdigest()
            jobs.append((icon_id, svg_path, png_path))

        workers = min(8, os.cpu_count() or 4)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(rasterize, svg, png) for _, svg, png in jobs]
            for future in futures:
                future.result()

        for icon_id, _, png_path in jobs:
            data = png_path.read_bytes()
            output = target_dir / f"{icon_id}.png"
            atomic_write_bytes(output, data)
            written.append(output)
            digests[icon_id] = hashlib.sha256(data).hexdigest()

    manifest = _load_manifest()
    previous_theme = manifest["themes"].get(theme)
    content = {
        "icon_count": len(digests),
        "icons": digests,
        "svg_digests": svg_digests,
    }
    top = {
        "current": theme,
        "upstream": "lucide",
        "upstream_version": version,
        "upstream_commit": registry["meta"]["upstream_commit"],
    }
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")

    content_unchanged = isinstance(previous_theme, dict) and all(
        previous_theme.get(key) == value for key, value in content.items()
    )
    top_unchanged = all(manifest.get(key) == value for key, value in top.items())

    if content_unchanged:
        # Keep the original generated_at so a rerun is byte-identical.
        manifest["themes"][theme] = previous_theme
    else:
        manifest["themes"][theme] = {"generated_at": now, **content}
    manifest.update(top)
    if not (content_unchanged and top_unchanged):
        manifest["updated_at"] = now
    else:
        manifest.setdefault("updated_at", now)

    atomic_write_text(
        GENERATED_ROOT / "manifest.json", json.dumps(manifest, indent=2) + "\n"
    )
    atomic_symlink(CURRENT_LINK, theme)
    return written


def resolve(icon_id: str, state: str | None = None) -> pathlib.Path:
    registry = validate_registry()
    icons = registry["icons"]
    if icon_id not in icons:
        raise IconError(f"unknown icon id: {icon_id}")
    target_id = icon_id
    if state:
        states = icons[icon_id].get("states", {})
        if state not in states:
            raise IconError(f"{icon_id}: unknown state {state!r}; available: {sorted(states)}")
        target_id = states[state]
    theme = current_theme()
    if not theme:
        raise IconError("no active icon theme (run: iconctl render <theme>)")
    path = CURRENT_LINK / f"{target_id}.png"
    if not path.is_file():
        raise IconError(f"generated icon is missing: {path}")
    return path


def _menu_replacement(icon_id: str) -> str:
    return json.dumps(str(resolve(icon_id)))


def _rewrite_menu(
    text: str, spec: dict[str, Any], aliases: dict[str, str], *, check: bool = False
) -> tuple[str, int]:
    lines = text.splitlines(keepends=True)
    in_entries = False
    entry_text: str | None = None
    entry_map = {str(e["text"]): e["icon"] for e in spec.get("entries", [])}
    replacements = 0
    output: list[str] = []

    for line in lines:
        if line.startswith("[[entries]]"):
            in_entries = True
            entry_text = None
            output.append(line)
            continue
        text_match = TEXT_LINE_RE.match(line)
        if in_entries and text_match:
            entry_text = text_match.group(1)
        icon_match = ICON_LINE_RE.match(line)
        if icon_match:
            old = icon_match.group(3)
            if not in_entries:
                new_id = spec["icon"]
            else:
                new_id = entry_map.get(entry_text or "")
                if not new_id:
                    new_id = aliases.get(old, "")
                if not new_id and spec.get("dynamic_entries"):
                    new_id = spec["icon"]
                if not new_id:
                    raise IconError(
                        f"{spec['file']}: no icon mapping for entry {entry_text!r} ({old!r})"
                    )
            line = (
                icon_match.group(1)
                + '"'
                + str(resolve(new_id))
                + '"'
                + icon_match.group(4)
                + icon_match.group(5)
            )
            replacements += 1
        output.append(line)
    return "".join(output), replacements


def apply_menus(*, check: bool = False) -> list[pathlib.Path]:
    """Validate menu icon ownership.

    Elephant menus live in the user's ~/.config and are seeded once from the
    ZNERTIA defaults; they already reference the stable generated-icons
    ``current`` path. Rendering therefore never rewrites user configuration.
    """
    registry = load_registry()
    aliases = registry.get("aliases", {})
    mapping = _toml(MENU_MAP_FILE)
    changed: list[pathlib.Path] = []
    for spec in mapping.get("menus", []):
        path = ELEPHANT_MENUS / spec["file"]
        if not path.is_file():
            raise IconError(f"menu map references missing menu: {path}")
        original = path.read_text(encoding="utf-8")
        rewritten, count = _rewrite_menu(original, spec, aliases, check=check)
        if count == 0:
            raise IconError(f"{path}: no icon fields were rewritten")
        if check and rewritten != original:
            changed.append(path)
    return changed

def _run_network_icon() -> tuple[str, str]:
    if not NETWORK_SCRIPT.is_file():
        raise IconError(f"missing network status script: {NETWORK_SCRIPT}")
    result = subprocess.run([str(NETWORK_SCRIPT)], capture_output=True, text=True, check=False)
    line = result.stdout.strip().splitlines()[0] if result.stdout.strip() else "{}"
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise IconError(f"network status returned invalid JSON: {exc}") from exc
    kind = str(payload.get("class", "disconnected"))
    icon_id = {
        "wifi": "waybar.network.wifi",
        "ethernet": "waybar.network.ethernet",
        "disconnected": "waybar.network.disconnected",
    }.get(kind, "waybar.network.disconnected")
    tooltip = str(payload.get("tooltip", f"Network: {kind}")).replace("\n", " | ")
    return str(resolve(icon_id)), tooltip


def _bluez_state_via_busctl(busctl: str) -> tuple[bool, bool] | None:
    """Read adapter power and device connections from BlueZ in one D-Bus call."""
    try:
        result = subprocess.run(
            [
                busctl,
                "--system",
                "--json=short",
                "call",
                "org.bluez",
                "/",
                "org.freedesktop.DBus.ObjectManager",
                "GetManagedObjects",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
        if result.returncode != 0:
            return None
        payload = json.loads(result.stdout)
        entries = payload.get("data")
        objects = entries[0] if isinstance(entries, list) and entries and isinstance(entries[0], dict) else None
        if not isinstance(objects, dict):
            return None
        powered = False
        connected = False
        for interfaces in objects.values():
            if not isinstance(interfaces, dict):
                continue
            adapter = interfaces.get("org.bluez.Adapter1")
            if isinstance(adapter, dict):
                prop = adapter.get("Powered")
                if isinstance(prop, dict):
                    powered = powered or bool(prop.get("data"))
            device = interfaces.get("org.bluez.Device1")
            if isinstance(device, dict):
                prop = device.get("Connected")
                if isinstance(prop, dict):
                    connected = connected or bool(prop.get("data"))
        return powered, connected
    except (json.JSONDecodeError, KeyError, TypeError, IndexError, subprocess.TimeoutExpired, OSError):
        return None


def _run_bluetooth_icon() -> tuple[str, str]:
    state: tuple[bool, bool] | None = None
    busctl = shutil.which("busctl")
    if busctl:
        state = _bluez_state_via_busctl(busctl)
    if state is None:
        # Fallback for hosts without busctl / BlueZ D-Bus.
        bluetoothctl = shutil.which("bluetoothctl")
        powered = False
        connected = False
        if bluetoothctl:
            show = subprocess.run(
                [bluetoothctl, "--timeout", "1", "show"],
                capture_output=True,
                text=True,
                check=False,
            )
            powered = bool(re.search(r"(?mi)^\s*Powered:\s*yes\s*$", show.stdout))
            if powered:
                devices = subprocess.run(
                    [bluetoothctl, "--timeout", "1", "devices", "Connected"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                connected = bool(re.search(r"(?m)^Device\s+\S+", devices.stdout))
        state = powered, connected
    powered, connected = state
    if not powered:
        icon_id = "waybar.bluetooth.disabled"
        tooltip = "Bluetooth: off"
    elif connected:
        icon_id = "waybar.bluetooth.connected"
        tooltip = "Bluetooth: connected"
    else:
        icon_id = "waybar.bluetooth"
        tooltip = "Bluetooth: on"
    return str(resolve(icon_id)), tooltip


def _run_audio_icon() -> tuple[str, str]:
    wpctl = shutil.which("wpctl")
    muted = False
    volume = ""
    if wpctl:
        result = subprocess.run(
            [wpctl, "get-volume", "@DEFAULT_AUDIO_SINK@"],
            capture_output=True,
            text=True,
            check=False,
        )
        text = result.stdout.strip()
        muted = "MUTED" in text.upper()
        match = re.search(r"(?:\s|^)([0-9.]+)", text)
        if match:
            volume = str(round(float(match.group(1)) * 100))
    icon_id = "waybar.audio.muted" if muted else "waybar.audio"
    tooltip = f"Audio: muted" if muted else f"Audio: {volume}%" if volume else "Audio"
    return str(resolve(icon_id)), tooltip


def _run_battery_icon() -> tuple[str, str]:
    base = pathlib.Path("/sys/class/power_supply/BAT1")
    status = ""
    capacity = ""
    if (base / "status").is_file():
        status = (base / "status").read_text(encoding="utf-8").strip()
    if (base / "capacity").is_file():
        capacity = (base / "capacity").read_text(encoding="utf-8").strip()
    if status.lower() == "charging":
        icon_id = "waybar.battery.charging"
    elif status.lower() in {"full", "not charging"}:
        icon_id = "waybar.battery.full"
    elif capacity.isdigit() and int(capacity) <= 20:
        icon_id = "waybar.battery.low"
    else:
        icon_id = "waybar.battery"
    tooltip = f"Battery: {capacity}%" if capacity else "Battery"
    if status:
        tooltip += f" ({status})"
    return str(resolve(icon_id)), tooltip


def waybar_output(module: str) -> str:
    if module == "network":
        path, tooltip = _run_network_icon()
    elif module == "bluetooth":
        path, tooltip = _run_bluetooth_icon()
    elif module == "audio":
        path, tooltip = _run_audio_icon()
    elif module == "battery":
        path, tooltip = _run_battery_icon()
    else:
        ids = {
            "launcher": "waybar.launcher",
            "cpu": "waybar.cpu",
            "memory": "waybar.memory",
            "brightness": "waybar.brightness",
            "storage": "waybar.storage",
            "power": "waybar.power",
            "expand": "waybar.expand",
        }
        if module not in ids:
            raise IconError(f"unknown waybar icon module: {module}")
        path, tooltip = str(resolve(ids[module])), ""
    return f"{path}\n{tooltip}\n" if tooltip else f"{path}\n"


def validate_all() -> dict[str, Any]:
    registry = validate_registry()
    for theme in ("nord", "everforest"):
        role_color(load_palette(theme), "foreground")
        role_color(load_palette(theme), "accent")
    apply_menus(check=True)
    return registry


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Desktop icon registry utilities")
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="validate registry, assets and consumers")
    validate.add_argument("--generated", action="store_true", help="require generated assets")

    render = sub.add_parser("render", help="render theme-tinted icons")
    render.add_argument("theme", choices=("nord", "everforest"))

    resolve_parser = sub.add_parser("resolve", help="print the current generated icon path")
    resolve_parser.add_argument("icon_id")
    resolve_parser.add_argument("--state", help="semantic state from the registry")

    sub.add_parser("apply-menus", help="rewrite Elephant menu icons from the central registry")
    menus_check = sub.add_parser("check-menus", help="verify menu mappings without writing")
    menus_check.set_defaults(command="apply-menus", check=True)

    waybar = sub.add_parser("waybar", help="emit path/tooltip for a Waybar image module")
    waybar.add_argument("module")

    sub.add_parser("paths", help="list generated files managed by the icon subsystem")
    sub.add_parser("current", help="print active icon theme")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            registry = validate_all()
            count = len(registry["icons"])
            if args.generated:
                for theme in ("nord", "everforest"):
                    if not generated_match(theme):
                        raise IconError(f"generated icons for '{theme}' are missing or stale")
            print(f"icon registry OK: {count} icons, {len(registry.get('aliases', {}))} aliases")
            return 0
        if args.command == "render":
            written = render_theme(args.theme)
            print(f"rendered {len(written)} icons for '{args.theme}'")
            return 0
        if args.command == "resolve":
            print(resolve(args.icon_id, getattr(args, "state", None)))
            return 0
        if args.command == "apply-menus":
            changed = apply_menus(check=bool(getattr(args, "check", False)))
            action = "would update" if getattr(args, "check", False) else "updated"
            for path in changed:
                print(f"{action}: {path}")
            return 0
        if args.command == "waybar":
            sys.stdout.write(waybar_output(args.module))
            return 0
        if args.command == "paths":
            for path in generated_paths():
                print(path)
            return 0
        if args.command == "current":
            theme = current_theme()
            if not theme:
                raise IconError("no active icon theme")
            print(theme)
            return 0
    except IconError as exc:
        print(f"iconctl: error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"iconctl: error: {exc}", file=sys.stderr)
        return 1
    parser.error(f"unsupported command: {args.command}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
