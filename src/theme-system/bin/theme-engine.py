#!/usr/bin/env python3
"""Lightweight runtime theme engine for ~/.local/share/znertia/theme-system.

Source of truth: themes/<id>/colors.toml + fonts/fonts.toml + templates/**.
Derived output: generated/**. Generated files are never edited by hand.
"""

from __future__ import annotations

import argparse
import configparser
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from typing import Any

HOME = pathlib.Path.home()
DATA_HOME = pathlib.Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local" / "share"))
STATE_HOME = pathlib.Path(os.environ.get("XDG_STATE_HOME") or (HOME / ".local" / "state"))
CONFIG_HOME = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or (HOME / ".config"))
CORE_ROOT = DATA_HOME / "znertia"
ROOT = CORE_ROOT / "theme-system"
USER_ROOT = CONFIG_HOME / "theme-system"
THEMES_ROOT = ROOT / "themes"
USER_THEMES_ROOT = USER_ROOT / "themes"
FONTS_ROOT = ROOT / "fonts"
FONT_REGISTRY = FONTS_ROOT / "fonts.toml"
USER_FONT_REGISTRY = USER_ROOT / "fonts" / "fonts.toml"
TEMPLATES_ROOT = ROOT / "templates"
GENERATED_ROOT = ROOT / "generated"
BACKUPS_ROOT = STATE_HOME / "znertia" / "theme" / "backups"
STATE_ROOT = STATE_HOME / "znertia" / "theme" / "state"
STATE_CURRENT = STATE_ROOT / "current-theme"
STATE_FONT = STATE_ROOT / "font"
STATE_LAST_APPLY = STATE_ROOT / "last-apply.json"
STATE_WALLPAPER = STATE_ROOT / "wallpaper.json"
STATE_WALLPAPERS = STATE_ROOT / "wallpapers.json"
WALLPAPER_LINK = GENERATED_ROOT / "wallpaper" / "current"
WALLPAPER_SERVICE = "theme-wallpaper.service"
WALKER_SERVICE = "walker.service"
ELEPHANT_SERVICE = "elephant.service"
SWAYOSD_SERVICE = "swayosd-server.service"
MENU_REFRESH_UNIT_PREFIX = "theme-menu-refresh"
WAYBAR_UNIT_PREFIX = "znertia-waybar"

ALLOWED_THEMES = ("nord", "everforest", "darknight")

EXPECTED_SCHEMA: dict[str, set[str]] = {
    "background": {"primary", "secondary", "tertiary"},
    "foreground": {"primary", "secondary", "muted"},
    "accent": {"primary", "secondary"},
    "status": {"success", "warning", "error", "info"},
    "border": {"active", "inactive"},
    "selection": {"background", "foreground"},
    "surface": {"primary", "secondary", "elevated"},
}
METADATA_KEYS = {"id", "name", "variant", "contrast", "source", "wallpaper", "notes"}
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
PLACEHOLDER_RE = re.compile(r"\{\{\s*(.*?)\s*\}\}")
TOKEN_RE = re.compile(
    r"palette\.([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\.(rgb|rgba\((0(?:\.\d+)?|1(?:\.0+)?)\)))?"
)

TEMPLATE_MAP: dict[str, str] = {
    "hyprland/colors.conf": "hyprland/colors.conf.template",
    "hyprlock/hyprlock.conf": "hyprlock/hyprlock.conf.template",
    # Stage E copies this theme-derived stylesheet to /etc/greetd; the
    # greeter runs as _greetd and never reads the user's home.
    "greetd/gtkgreet.css": "greetd/gtkgreet.css.template",
    "waybar/style.css": "waybar/style.css.template",
    "walker/style.css": "walker/style.css.template",
    "swayosd/style.css": "swayosd/style.css.template",
    # Walker's Font selector is generated from the font registry.
    "elephant/font-selector.toml": "elephant/font-selector.toml.template",
    "elephant/wallpaper-selector.toml": "elephant/wallpaper-selector.toml.template",
    # Retained as rollback/legacy artifacts. Walker is the active menu UI.
    "wofi/style.css": "wofi/style.css.template",
    "wofi/selector-config": "wofi/selector-config.template",
    "foot/foot.ini": "foot/foot.ini.template",
    "mako/config": "mako/config.template",
    "gtk/gtk-3.css": "gtk/gtk-3.css.template",
    "gtk/gtk-4.css": "gtk/gtk-4.css.template",
    "gtk/gtk-user-3.css": "gtk/gtk-user-3.css.template",
    "gtk/gtk-user-4.css": "gtk/gtk-user-4.css.template",
    "gtk/settings.ini": "gtk/settings.ini.template",
    "btop/theme.theme": "btop/theme.theme.template",
    "nvim/theme-system.lua": "nvim/theme-system.lua.template",
}

LIVE_SYMLINKS: dict[pathlib.Path, pathlib.Path] = {
    HOME / ".config/waybar/style.css": GENERATED_ROOT / "waybar/style.css",
    HOME / ".config/walker/themes/theme-system/style.css": GENERATED_ROOT / "walker/style.css",
    HOME / ".config/swayosd/style.css": GENERATED_ROOT / "swayosd/style.css",
    HOME / ".config/elephant/menus/font-selector.toml": GENERATED_ROOT / "elephant/font-selector.toml",
    HOME / ".config/elephant/menus/theme-system-wallpapers.toml": GENERATED_ROOT
    / "elephant/wallpaper-selector.toml",
    HOME / ".config/hypr/hyprlock.conf": GENERATED_ROOT / "hyprlock/hyprlock.conf",
    # Retained as rollback/legacy artifacts. No active menu binding uses Wofi.
    HOME / ".config/wofi/style.css": GENERATED_ROOT / "wofi/style.css",
    HOME / ".config/foot/foot.ini": GENERATED_ROOT / "foot/foot.ini",
    HOME / ".config/mako/config": GENERATED_ROOT / "mako/config",
    # Palette CSS lives in the generated named GTK themes, not in user CSS:
    # stale user CSS has higher priority and would mask live named-theme reloads.
    HOME / ".config/gtk-3.0/gtk.css": GENERATED_ROOT / "gtk/gtk-user-3.css",
    HOME / ".config/gtk-4.0/gtk.css": GENERATED_ROOT / "gtk/gtk-user-4.css",
    HOME / ".config/gtk-3.0/settings.ini": GENERATED_ROOT / "gtk/settings.ini",
    HOME / ".config/gtk-4.0/settings.ini": GENERATED_ROOT / "gtk/settings.ini",
    HOME / ".config/btop/themes/theme-system.theme": GENERATED_ROOT / "btop/theme.theme",
    HOME / ".config/nvim/colors/theme-system.lua": GENERATED_ROOT / "nvim/theme-system.lua",
}

GSETTINGS_INTERFACE_THEME = ("org.gnome.desktop.interface", "gtk-theme")
GSETTINGS_COLOR_SCHEME = ("org.gnome.desktop.interface", "color-scheme")

# Running GTK apps reload a named theme when gtk-theme-name changes through
# gsettings. Write the new palette into the inactive name first, then flip
# gsettings so GTK reloads the complete stylesheet in place.
GTK_LIVE_THEME_NAMES = ("Znertia-Dark-A", "Znertia-Dark-B")
GTK3_BASE_IMPORT = '@import url("resource:///org/gtk/libgtk/theme/Adwaita/gtk-contained-dark.css");\n'
GTK4_BASE_IMPORTS = (
    '@import url("resource:///org/gtk/libgtk/theme/Default/gtk.css");\n'
    '@import url("resource:///org/gnome/Adwaita/styles/base.css");\n'
    '@import url("resource:///org/gnome/Adwaita/styles/defaults-dark.css");\n'
)
GSETTINGS_FONT = ("org.gnome.desktop.interface", "font-name")
GSETTINGS_DOCUMENT_FONT = ("org.gnome.desktop.interface", "document-font-name")
GSETTINGS_MONOSPACE_FONT = ("org.gnome.desktop.interface", "monospace-font-name")
GSETTINGS_BG = ("org.gnome.desktop.background", "picture-uri")
GSETTINGS_BG_DARK = ("org.gnome.desktop.background", "picture-uri-dark")

# Frozen legacy paths. Kept only so old managed swaybg processes started
# before the self-contained theme folders are still recognised and stopped.
# New wallpapers are discovered dynamically from themes/*/wallpapers/ and are
# always launched through the stable WALLPAPER_LINK path.
KNOWN_WALLPAPERS = {
    str(HOME / "Downloads/Mountains.jpeg"),
    str(HOME / "Downloads/nord/Mountains.jpeg"),
    str(HOME / "Downloads/forest.webp"),
    str(HOME / "Downloads/Silent Hill 2.jpg"),
    str(HOME / "Downloads/everforest/Silent Hill 2.jpg"),
    str(HOME / "Downloads/themes/darknight/The Creation of Adam.jpg"),
    str(HOME / "Downloads/themes/darknight/The Dark Water.jpeg"),
    str(WALLPAPER_LINK),
}

GSETTINGS_SPECS = (
    GSETTINGS_INTERFACE_THEME,
    GSETTINGS_COLOR_SCHEME,
    GSETTINGS_FONT,
    GSETTINGS_DOCUMENT_FONT,
    GSETTINGS_MONOSPACE_FONT,
    GSETTINGS_BG,
    GSETTINGS_BG_DARK,
)

# The icon subsystem is a palette consumer only; this engine remains the
# single source of truth and the only component that applies a theme.
sys.path.insert(0, str(ROOT / "icons" / "bin"))
try:
    import icon_renderer as icons  # type: ignore
except ImportError:  # pragma: no cover - only if the icon subsystem is absent
    icons = None  # type: ignore


class ThemeError(Exception):
    """Clear, user-facing theme-system error."""


def run(
    argv: list[str],
    *,
    check: bool = True,
    timeout: int = 15,
    capture: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv,
            check=check,
            text=True,
            capture_output=capture,
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError as exc:
        raise ThemeError(f"required command not found: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ThemeError(f"command timed out: {' '.join(argv)}") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise ThemeError(
            f"command failed ({' '.join(argv)}): {detail or f'exit {exc.returncode}'}"
        ) from exc


def systemctl_user(
    *argv: str, check: bool = True, timeout: int = 10
) -> subprocess.CompletedProcess[str]:
    return run(["systemctl", "--user", *argv], check=check, timeout=timeout)


def graphical_environment() -> dict[str, str]:
    """Return an environment with the active Hyprland Wayland socket."""
    env = os.environ.copy()
    runtime = pathlib.Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    env["XDG_RUNTIME_DIR"] = str(runtime)

    display = env.get("WAYLAND_DISPLAY", "")
    if not display or not (runtime / display).is_socket():
        sockets = sorted(
            (path for path in runtime.glob("wayland-*") if path.is_socket()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        display = sockets[0].name if sockets else ""
    if display:
        env["WAYLAND_DISPLAY"] = display

    env.setdefault("XDG_SESSION_TYPE", "wayland")
    env.setdefault("XDG_CURRENT_DESKTOP", "Hyprland")

    x_socket_root = pathlib.Path("/tmp/.X11-unix")
    x_display = env.get("DISPLAY", "")
    if x_display.startswith(":"):
        x_number = x_display[1:].split(".", 1)[0]
        if x_number.isdigit() and not (x_socket_root / f"X{x_number}").is_socket():
            env.pop("DISPLAY", None)
    if not env.get("DISPLAY") and (x_socket_root / "X0").is_socket():
        env["DISPLAY"] = ":0"

    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        hypr_root = runtime / "hypr"
        if hypr_root.is_dir():
            signatures = sorted(
                (path for path in hypr_root.iterdir() if path.is_dir()),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            if signatures:
                env["HYPRLAND_INSTANCE_SIGNATURE"] = signatures[0].name
    return env


_WALLPAPER_SERVICE_INSTALLED: bool | None = None


def wallpaper_service_installed() -> bool:
    global _WALLPAPER_SERVICE_INSTALLED
    if _WALLPAPER_SERVICE_INSTALLED is None:
        try:
            _WALLPAPER_SERVICE_INSTALLED = (
                systemctl_user("cat", WALLPAPER_SERVICE, check=False).returncode == 0
            )
        except ThemeError:
            _WALLPAPER_SERVICE_INSTALLED = False
    return _WALLPAPER_SERVICE_INSTALLED


def pid_uses_wallpaper(pid: int, wallpaper: str | pathlib.Path) -> bool:
    try:
        raw = (pathlib.Path("/proc") / str(pid) / "cmdline").read_bytes()
    except OSError:
        return False
    args = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
    if not args or pathlib.Path(args[0]).name != "swaybg":
        return False
    return str(wallpaper) in args


def wallpaper_service_state() -> tuple[str, int]:
    result = systemctl_user(
        "show",
        WALLPAPER_SERVICE,
        "-p",
        "ActiveState",
        "-p",
        "MainPID",
        check=False,
    )
    values: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip()
    try:
        pid = int(values.get("MainPID", "0") or 0)
    except ValueError:
        pid = 0
    return values.get("ActiveState", ""), pid


def wallpaper_service_log(limit: int = 10) -> str:
    try:
        result = run(
            [
                "journalctl",
                "--user",
                "-u",
                WALLPAPER_SERVICE,
                "-n",
                str(limit),
                "--no-pager",
                "-o",
                "cat",
            ],
            check=False,
            timeout=10,
        )
    except ThemeError:
        return ""
    return result.stdout.strip()


def stop_wallpaper_service() -> None:
    if not wallpaper_service_installed():
        return
    systemctl_user("stop", WALLPAPER_SERVICE, check=False)


def start_wallpaper_service(wallpaper: str | pathlib.Path) -> int:
    systemctl_user("restart", WALLPAPER_SERVICE, timeout=15)
    for _ in range(100):
        active, pid = wallpaper_service_state()
        if active == "active" and pid > 0 and pid_uses_wallpaper(pid, wallpaper):
            return pid
        time.sleep(0.05)
    detail = wallpaper_service_log()
    message = f"{WALLPAPER_SERVICE} did not start swaybg for {wallpaper}"
    if detail:
        message += f": {detail}"
    raise ThemeError(message)


def atomic_write(path: pathlib.Path, data: str | bytes, *, durable: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = data.encode("utf-8") if isinstance(data, str) else data
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            if durable:
                os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def write_live_stylesheet(path: pathlib.Path, data: str) -> None:
    """Update a GTK stylesheet without replacing its inode.

    GTK CSS monitors (and some GTK builds) watch the existing file rather than
    following an atomic rename. Keep the symlink target inode stable and issue
    one write before truncating any stale tail bytes.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = data.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        view = memoryview(payload)
        offset = 0
        while offset < len(view):
            offset += os.write(fd, view[offset:])
        os.ftruncate(fd, len(payload))
        os.fchmod(fd, 0o644)
    finally:
        os.close(fd)


def atomic_symlink(path: pathlib.Path, target: pathlib.Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.symlink-{os.getpid()}")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(target)
    os.replace(tmp, path)


def read_theme_id() -> str | None:
    if not STATE_CURRENT.exists():
        return None
    value = STATE_CURRENT.read_text(encoding="utf-8").strip()
    return value or None


def font_registry_path() -> pathlib.Path:
    return USER_FONT_REGISTRY if USER_FONT_REGISTRY.is_file() else FONT_REGISTRY


def load_font_registry() -> dict[str, Any]:
    """Load and validate the single authoritative font registry."""
    path = font_registry_path()
    if not path.is_file():
        raise ThemeError(f"font registry not found: {path}")
    try:
        with path.open("rb") as fh:
            doc = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ThemeError(f"invalid TOML in {path}: {exc}") from exc

    meta = doc.get("meta")
    fonts = doc.get("fonts")
    if not isinstance(meta, dict) or not isinstance(fonts, dict) or not fonts:
        raise ThemeError(f"{path}: expected [meta] and a non-empty [fonts] table")
    if meta.get("schema") != 1:
        raise ThemeError(f"{path}: unsupported registry schema {meta.get('schema')!r}")

    required = {"label", "family", "mono", "css", "mono_css", "size"}
    for font_id, entry in fonts.items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", font_id):
            raise ThemeError(f"{path}: invalid font id {font_id!r}")
        if not isinstance(entry, dict) or required - set(entry):
            missing = sorted(required - set(entry)) if isinstance(entry, dict) else sorted(required)
            raise ThemeError(f"{path}: font '{font_id}' missing keys: {', '.join(missing)}")
        for key in ("label", "family", "mono", "css", "mono_css"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise ThemeError(f"{path}: font '{font_id}'.{key} must be a non-empty string")
        size = entry["size"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 6 or size > 72:
            raise ThemeError(f"{path}: font '{font_id}'.size must be an integer 6..72")

    default = meta.get("default")
    if default not in fonts:
        raise ThemeError(f"{path}: meta.default '{default}' is not a registered font")
    return doc


def read_font_id(registry: dict[str, Any] | None = None) -> str | None:
    if not STATE_FONT.exists():
        return None
    value = STATE_FONT.read_text(encoding="utf-8").strip()
    if not value:
        return None
    if registry is not None and value not in registry["fonts"]:
        raise ThemeError(f"state/font contains unregistered font id '{value}'")
    return value


def active_font_id(registry: dict[str, Any]) -> str:
    return read_font_id(registry) or str(registry["meta"]["default"])


def font_tokens(font_id: str, registry: dict[str, Any]) -> dict[str, str]:
    """Resolve one font definition into every token templates may use."""
    entry = registry["fonts"][font_id]
    size = int(entry["size"])
    return {
        "font.family": str(entry["family"]),
        "font.mono": str(entry["mono"]),
        "font.css": str(entry["css"]),
        "font.mono-css": str(entry["mono_css"]),
        "font.pango": f"{entry['family']} {size}",
        "font.mono-pango": f"{entry['mono']} {size}",
        "font.foot": f"{entry['mono']}:size={size}",
        "font.menu-entries": font_menu_entries(registry),
    }


def font_menu_entries(registry: dict[str, Any]) -> str:
    """Render Elephant entries for every registered font."""
    icon = GENERATED_ROOT / "icons/current/menu.font.png"
    blocks: list[str] = []
    for font_id in sorted(registry["fonts"]):
        label = json.dumps(str(registry["fonts"][font_id]["label"]))
        blocks.append(
            "[[entries]]\n"
            f"text = {label}\n"
            f"icon = {json.dumps(str(icon))}\n"
            f"keywords = {json.dumps(['font', 'typography', font_id])}\n"
            "async = \"$HOME/.local/share/znertia/system-control/bin/control-center-status "
            f"font {font_id}\"\n"
            f"value = \"font:{font_id}\"\n"
            "\n[entries.actions]\n"
            "\"menus:default\" = \"$HOME/.local/share/znertia/system-control/bin/control-center-action "
            f"font:{font_id}\"\n"
        )
    return "\n".join(blocks)


def font_available(family: str) -> bool:
    """One-shot fontconfig lookup; never called during a Walker launch."""
    if shutil.which("fc-match") is None:
        return False
    try:
        result = run(["fc-match", "-f", "%{family}", family], check=False)
    except ThemeError:
        return False
    return family in result.stdout


def read_json(path: pathlib.Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ThemeError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ThemeError(f"expected a JSON object in {path}")
    return value


def read_wallpaper_state() -> dict[str, Any]:
    return read_json(STATE_WALLPAPER)


def wallpaper_dir(theme: str) -> pathlib.Path:
    """Core folder of curated wallpaper images for a theme."""
    return THEMES_ROOT / theme / "wallpapers"


def user_wallpaper_dir(theme: str) -> pathlib.Path:
    return USER_THEMES_ROOT / theme / "wallpapers"

def resolve_wallpaper_value(theme: str, value: str) -> pathlib.Path:
    """Resolve a theme-relative wallpaper against user and core theme trees."""
    if theme not in ALLOWED_THEMES:
        raise ThemeError(
            f"unknown theme '{theme}'. Allowed themes: {', '.join(ALLOWED_THEMES)}"
        )
    candidate = pathlib.Path(value)
    if candidate.is_absolute():
        if not candidate.is_file():
            raise ThemeError(f"wallpaper does not exist: {candidate}")
        return candidate
    name = candidate.name
    if str(candidate) not in {name, f"wallpapers/{name}"}:
        raise ThemeError(f"{theme}: wallpaper must name a file in wallpapers/: {value!r}")
    for root in (user_wallpaper_dir(theme), wallpaper_dir(theme)):
        resolved = (root / name).resolve()
        if resolved.parent == root.resolve() and resolved.is_file():
            return resolved
    raise ThemeError(
        f"{theme}: wallpaper must name a file directly in {wallpaper_dir(theme)}: {value!r}"
    )

def list_wallpapers(theme: str) -> list[str]:
    names: set[str] = set()
    for folder in (wallpaper_dir(theme), user_wallpaper_dir(theme)):
        if not folder.is_dir():
            continue
        names.update(
            path.name for path in folder.iterdir() if path.is_file() and not path.name.startswith(".")
        )
    return sorted(names)

def read_wallpaper_selections() -> dict[str, str]:
    """Per-theme wallpaper choice, defaulting to each theme's metadata."""
    stored = read_json(STATE_WALLPAPERS)
    result: dict[str, str] = {}
    for theme in ALLOWED_THEMES:
        value = stored.get(theme)
        if isinstance(value, str) and value:
            result[theme] = value
        else:
            result[theme] = str(load_palette(theme)["metadata"]["wallpaper"])
    return result


def write_wallpaper_selections(selections: dict[str, str]) -> None:
    payload = {theme: selections[theme] for theme in ALLOWED_THEMES}
    atomic_write(STATE_WALLPAPERS, json.dumps(payload, indent=2) + "\n")


def active_wallpaper_path(theme: str) -> pathlib.Path:
    return resolve_wallpaper_value(theme, read_wallpaper_selections()[theme])


def theme_label(theme: str) -> str:
    return {"nord": "Nord", "everforest": "Everforest", "darknight": "Darknight"}.get(theme, theme)


def wallpaper_display_name(name: str) -> str:
    stem = pathlib.Path(name).stem
    return stem.replace("-", " ").replace("_", " ").strip()


def wallpaper_menu_entries(theme: str) -> str:
    """Render only the active theme's curated wallpapers into Elephant entries."""
    icon = GENERATED_ROOT / "icons/current/menu.wallpaper.png"
    selected = read_wallpaper_selections().get(theme, "")
    selected_name = selected.split("/", 1)[-1] if selected else ""
    blocks: list[str] = []
    for name in list_wallpapers(theme):
        label = wallpaper_display_name(name)
        value = f"wallpaper:{theme}:{name}"
        state_line = 'state = ["active"]\n' if name == selected_name else ""
        blocks.append(
            "[[entries]]\n"
            f"text = {json.dumps(label)}\n"
            f"{state_line}"
            f"icon = {json.dumps(str(icon))}\n"
            f"keywords = {json.dumps(['wallpaper', 'background', theme, name])}\n"
            "async = \"$HOME/.local/share/znertia/system-control/bin/control-center-status "
            f"wallpaper-entry {theme} {name}\"\n"
            f"value = {json.dumps(value)}\n"
            "\n[entries.actions]\n"
            "\"menus:default\" = \"$HOME/.local/share/znertia/system-control/bin/control-center-action "
            f"{value}\"\n"
        )
    return "\n".join(blocks)


def load_palette(theme: str) -> dict[str, Any]:
    if theme not in ALLOWED_THEMES:
        raise ThemeError(
            f"unknown theme '{theme}'. Allowed themes: {', '.join(ALLOWED_THEMES)}"
        )
    user_path = USER_THEMES_ROOT / theme / "colors.toml"
    path = user_path if user_path.is_file() else THEMES_ROOT / theme / "colors.toml"
    if not path.is_file():
        raise ThemeError(f"palette not found: {path}")
    try:
        with path.open("rb") as fh:
            doc = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ThemeError(f"invalid TOML in {path}: {exc}") from exc

    metadata = doc.get("metadata")
    palette = doc.get("palette")
    if not isinstance(metadata, dict) or not isinstance(palette, dict):
        raise ThemeError(f"{path}: expected [metadata] and [palette] tables")

    missing_meta = sorted(METADATA_KEYS - set(metadata))
    if missing_meta:
        raise ThemeError(f"{path}: missing metadata keys: {', '.join(missing_meta)}")
    if metadata.get("id") != theme:
        raise ThemeError(f"{path}: metadata.id must be '{theme}'")

    expected_groups = set(EXPECTED_SCHEMA)
    actual_groups = set(palette)
    if actual_groups != expected_groups:
        raise ThemeError(
            f"{path}: palette groups differ. Expected {sorted(expected_groups)}, got {sorted(actual_groups)}"
        )

    for group, expected_keys in EXPECTED_SCHEMA.items():
        values = palette[group]
        if not isinstance(values, dict):
            raise ThemeError(f"{path}: palette.{group} must be a table")
        if set(values) != expected_keys:
            raise ThemeError(
                f"{path}: palette.{group} keys differ. "
                f"Expected {sorted(expected_keys)}, got {sorted(values)}"
            )
        for key, value in values.items():
            if not isinstance(value, str) or not HEX_RE.fullmatch(value):
                raise ThemeError(
                    f"{path}: palette.{group}.{key} must be #RRGGBB, got {value!r}"
                )

    resolve_wallpaper_value(theme, str(metadata["wallpaper"]))
    return doc


def palette_shape(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        group: sorted(values) for group, values in sorted(doc["palette"].items())
    }


def validate_all_palettes() -> dict[str, dict[str, Any]]:
    docs = {theme: load_palette(theme) for theme in ALLOWED_THEMES}
    shapes = {theme: palette_shape(doc) for theme, doc in docs.items()}
    if len({json.dumps(shape, sort_keys=True) for shape in shapes.values()}) != 1:
        raise ThemeError("palette schemas are not identical across themes")
    return docs


def render_template(
    text: str, palette: dict[str, dict[str, str]], *, extra: dict[str, str] | None = None
) -> str:
    extra = extra or {}

    def replace(match: re.Match[str]) -> str:
        token = match.group(1).strip()
        if token in extra:
            return extra[token]
        parsed = TOKEN_RE.fullmatch(token)
        if not parsed:
            raise ThemeError(f"invalid placeholder: {{{{{token}}}}}")
        group, key, derived, alpha = parsed.groups()
        value = palette[group][key]
        if derived is None:
            return value
        if derived == "rgb":
            return value[1:]
        channels = [int(value[i : i + 2], 16) for i in (1, 3, 5)]
        return f"rgba({channels[0]}, {channels[1]}, {channels[2]}, {alpha})"

    rendered = PLACEHOLDER_RE.sub(replace, text)
    if "{{" in rendered or "}}" in rendered:
        raise ThemeError("unresolved or malformed placeholder in rendered output")
    return rendered


def validate_css(text: str, label: str) -> None:
    if text.count("{") != text.count("}"):
        raise ThemeError(f"{label}: unbalanced CSS braces")
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("@define-color") and not stripped.endswith(";"):
            raise ThemeError(f"{label}:{number}: @define-color line must end with ';'")


def validate_ini(text: str, label: str, required_sections: set[str]) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ThemeError(f"{label}: invalid INI: {exc}") from exc
    for section in required_sections:
        if not parser.has_section(section):
            raise ThemeError(f"{label}: missing [{section}] section")


def validate_key_value(text: str, label: str) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise ThemeError(f"{label}:{number}: expected key=value")


def validate_mako(text: str, label: str) -> None:
    validate_key_value(text, label)
    color_re = re.compile(r"^#[0-9A-Fa-f]{8}$")
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, value = stripped.split("=", 1)
        if key.strip().endswith("color") and not color_re.fullmatch(value.strip()):
            raise ThemeError(
                f"{label}:{number}: {key.strip()} must be #RRGGBBAA, got {value.strip()!r}"
            )


def validate_hyprland_colors(text: str, label: str) -> None:
    if text.count("{") != text.count("}"):
        raise ThemeError(f"{label}: unbalanced braces")
    if "col.active_border" not in text or "col.inactive_border" not in text:
        raise ThemeError(f"{label}: missing active/inactive border colours")


def validate_swayosd_css(text: str, label: str) -> None:
    validate_css(text, label)
    required = (
        "window#osd",
        "window#osd #container",
        "window#osd image",
        "window#osd label",
        "window#osd progressbar",
        "window#osd trough",
        "window#osd progress",
    )
    for token in required:
        if token not in text:
            raise ThemeError(f"{label}: missing required selector {token!r}")
    for radius in re.findall(r"border-radius\s*:\s*([^;]+);", text):
        if radius.strip() != "0":
            raise ThemeError(
                f"{label}: border-radius must be 0 for sharp vertices, got {radius.strip()!r}"
            )


def validate_hyprlock_config(text: str, label: str) -> None:
    if text.count("{") != text.count("}"):
        raise ThemeError(f"{label}: unbalanced braces")
    required = ("background", "input-field", "shape", "path =", "Enter Password", 'foreground="##')
    for token in required:
        if token not in text:
            raise ThemeError(f"{label}: missing required token {token!r}")


def validate_selector_config(text: str, label: str) -> None:
    validate_key_value(text, label)
    if "allow_markup=true" not in text.replace(" ", ""):
        raise ThemeError(f"{label}: allow_markup=true is required for active-theme highlight")


def validate_menu(text: str, label: str) -> None:
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ThemeError(f"{label}: invalid TOML: {exc}") from exc
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ThemeError(f"{label}: at least one [[entries]] block is required")
    for entry in entries:
        if not isinstance(entry, dict) or not {"text", "value"} <= set(entry):
            raise ThemeError(f"{label}: each entry needs text and value")
        # Explicit submenu navigation entries open a parent menu
        # through menus:open and must not define a menus:default command.
        submenu = entry.get("submenu")
        if isinstance(submenu, str) and submenu:
            continue
        if "async" not in entry:
            raise ThemeError(f"{label}: entry '{entry['text']}' needs async")
        actions = entry.get("actions")
        if not isinstance(actions, dict) or "menus:default" not in actions:
            raise ThemeError(f"{label}: entry '{entry['text']}' needs a menus:default action")


def validate_nvim_theme(text: str, label: str) -> None:
    if text.count("{") != text.count("}"):
        raise ThemeError(f"{label}: unbalanced Lua braces")
    required = (
        'local palette = {',
        'vim.g.colors_name = "theme-system"',
        'local set = vim.api.nvim_set_hl',
        'set(0, "Normal",',
        'set(0, "DiagnosticError",',
        'set(0, "@function",',
        'vim.g["terminal_color_" .. index] = color',
    )
    for token in required:
        if token not in text:
            raise ThemeError(f"{label}: missing required token {token!r}")
    if len(re.findall(r"(?m)^set\(0, ", text)) < 60:
        raise ThemeError(f"{label}: incomplete Neovim highlight coverage")


_FOOT_DIALECT: str | None = None


def _foot_config_accepted(binary: str, text: str) -> bool:
    """True when ``binary`` accepts ``text`` as a complete foot config."""

    tmp: pathlib.Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".ini", delete=False
        ) as fh:
            fh.write(text)
            tmp = pathlib.Path(fh.name)
        result = subprocess.run(
            [binary, "-C", "-c", str(tmp)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def foot_dialect() -> str:
    """Colour-config dialect of the installed foot binary.

    Debian 13 ships foot 1.21 (``[colors]`` plus a separate ``[cursor]``
    section); newer releases renamed the section to ``[colors-dark]`` and
    folded the cursor into ``cursor=<text> <cursor>``. The two dialects are
    mutually rejected, so the dialect is detected by probing the binary that
    ``foot`` resolves to on PATH instead of assuming one release. Without a
    foot binary the Debian (legacy) dialect is rendered.
    """

    global _FOOT_DIALECT
    if _FOOT_DIALECT is not None:
        return _FOOT_DIALECT
    binary = shutil.which("foot")
    dialect = "legacy"
    if binary is not None and _foot_config_accepted(
        binary, "[colors-dark]\nbackground=112233\nforeground=AABBCC\n"
    ):
        dialect = "dark"
    _FOOT_DIALECT = dialect
    return dialect


def foot_ini_for_dialect(text: str, dialect: str) -> str:
    """Convert the canonical legacy foot template to ``dialect``."""

    if dialect != "dark":
        return text
    cursor_value: str | None = None
    kept: list[str] = []
    in_cursor = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_cursor = stripped == "[cursor]"
            if in_cursor:
                continue
        if in_cursor:
            if stripped.startswith("color="):
                cursor_value = stripped.split("=", 1)[1].strip()
            continue
        if stripped == "[colors]":
            line = "[colors-dark]"
        kept.append(line)
    if cursor_value is None:
        raise ThemeError("foot/foot.ini: [cursor] color=<text> <cursor> is required")
    converted: list[str] = []
    inserted = False
    for line in kept:
        converted.append(line)
        if not inserted and line.strip().startswith("foreground="):
            converted.append(f"cursor={cursor_value}")
            inserted = True
    if not inserted:
        raise ThemeError("foot/foot.ini: foreground= is required to place cursor=")
    return "\n".join(converted).rstrip() + "\n"


def foot_ini_for_installed(text: str) -> str:
    return foot_ini_for_dialect(text, foot_dialect())


def external_validate_foot(text: str) -> None:
    if shutil.which("foot") is None:
        return
    GENERATED_ROOT.joinpath("foot").mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".ini", dir=GENERATED_ROOT / "foot", delete=False
    ) as fh:
        fh.write(text)
        tmp = pathlib.Path(fh.name)
    try:
        run(["foot", "-C", "-c", str(tmp)])
    finally:
        tmp.unlink(missing_ok=True)


def external_validate_hyprlock(text: str) -> None:
    # hyprlock 0.9.x has no parse-only mode and may attempt to lock the active
    # session. Structural validation is handled by validate_hyprlock_config.
    return


def validate_rendered(rendered: dict[str, str]) -> None:
    validators = {
        "hyprland/colors.conf": lambda t: validate_hyprland_colors(t, "hyprland/colors.conf"),
        "hyprlock/hyprlock.conf": lambda t: validate_hyprlock_config(t, "hyprlock/hyprlock.conf"),
        "greetd/gtkgreet.css": lambda t: validate_css(t, "greetd/gtkgreet.css"),
        "waybar/style.css": lambda t: validate_css(t, "waybar/style.css"),
        "walker/style.css": lambda t: validate_css(t, "walker/style.css"),
        "swayosd/style.css": lambda t: validate_swayosd_css(t, "swayosd/style.css"),
        "elephant/font-selector.toml": lambda t: validate_menu(t, "elephant/font-selector.toml"),
        "elephant/wallpaper-selector.toml": lambda t: validate_menu(
            t, "elephant/wallpaper-selector.toml"
        ),
        "wofi/style.css": lambda t: validate_css(t, "wofi/style.css"),
        "wofi/selector-config": lambda t: validate_selector_config(t, "wofi/selector-config"),
        "mako/config": lambda t: validate_mako(t, "mako/config"),
        "gtk/gtk-3.css": lambda t: validate_css(t, "gtk/gtk-3.css"),
        "gtk/gtk-4.css": lambda t: validate_css(t, "gtk/gtk-4.css"),
        "gtk/gtk-user-3.css": lambda t: validate_css(t, "gtk/gtk-user-3.css"),
        "gtk/gtk-user-4.css": lambda t: validate_css(t, "gtk/gtk-user-4.css"),
        "gtk/settings.ini": lambda t: validate_ini(
            t, "gtk/settings.ini", {"Settings"}
        ),
        "btop/theme.theme": lambda t: validate_key_value(t, "btop/theme.theme"),
        "nvim/theme-system.lua": lambda t: validate_nvim_theme(t, "nvim/theme-system.lua"),
    }
    for name, text in rendered.items():
        if name == "foot/foot.ini":
            # Both foot dialects are valid generated output; the renderer
            # selects the one the installed binary accepts (see
            # foot_dialect). Legacy: [colors] + [cursor] color=;
            # modern: [colors-dark] + cursor= inside that section.
            def _has_section(section: str) -> bool:
                return re.search(rf"(?m)^\[{re.escape(section)}\]\s*$", text) is not None

            if _has_section("colors-dark"):
                if _has_section("colors") or _has_section("cursor"):
                    raise ThemeError(f"{name}: mixed legacy/modern colour sections")
                validate_ini(text, name, {"colors-dark", "csd"})
                dark = text.split("[colors-dark]", 1)[1].split("[csd]", 1)[0]
                if not re.search(r"(?m)^cursor=\S+ \S+$", dark):
                    raise ThemeError(f"{name}: colors-dark cursor=<text> <cursor> is required")
            elif _has_section("colors"):
                validate_ini(text, name, {"colors", "csd"})
                if "color=" not in text.split("[cursor]", 1)[-1]:
                    raise ThemeError(f"{name}: [cursor] color=<text> <cursor> is required")
            else:
                raise ThemeError(f"{name}: missing [colors] or [colors-dark] section")
            continue
        validators[name](text)
    external_validate_foot(rendered["foot/foot.ini"])
    external_validate_hyprlock(rendered["hyprlock/hyprlock.conf"])


def render_all(theme: str, font_id: str | None = None) -> dict[str, str]:
    doc = load_palette(theme)
    palette = doc["palette"]
    registry = load_font_registry()
    selected_font = font_id or active_font_id(registry)
    if selected_font not in registry["fonts"]:
        raise ThemeError(f"unknown font '{selected_font}'")
    rendered: dict[str, str] = {}
    extra = {
        "theme_id": theme,
        # Portable generated configuration still needs absolute paths for
        # applications that do not expand shell variables.
        "home": str(HOME),
        "core": str(CORE_ROOT),
        # Stable path: wallpaper swaps flip this symlink, so Hyprlock's config
        # never changes and a theme switch writes one less generated file.
        "wallpaper.path": str(WALLPAPER_LINK),
        "wallpaper.menu-entries": wallpaper_menu_entries(theme),
        **font_tokens(selected_font, registry),
    }
    for generated_rel, template_rel in TEMPLATE_MAP.items():
        template = TEMPLATES_ROOT / template_rel
        if not template.is_file():
            raise ThemeError(f"missing template: {template}")
        rendered[generated_rel] = render_template(
            template.read_text(encoding="utf-8"), palette, extra=extra
        )
    rendered["foot/foot.ini"] = foot_ini_for_installed(rendered["foot/foot.ini"])
    validate_rendered(rendered)
    return rendered


def generated_paths() -> list[pathlib.Path]:
    paths = [GENERATED_ROOT / rel for rel in TEMPLATE_MAP]
    paths.append(WALLPAPER_LINK)
    if icons is not None:
        try:
            paths.extend(icons.generated_paths())
        except Exception as exc:
            raise ThemeError(f"icon generated paths unavailable: {exc}") from exc
    return paths


def generated_match(rendered: dict[str, str], theme: str | None = None) -> bool:
    for rel, text in rendered.items():
        path = GENERATED_ROOT / rel
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            return False
    if icons is not None and theme is not None:
        try:
            if not icons.generated_match(theme, strict_current=True):
                return False
        except Exception:
            return False
    return True


def write_generated(rendered: dict[str, str]) -> None:
    for rel, text in rendered.items():
        path = GENERATED_ROOT / rel
        if rel in {"gtk/gtk-3.css", "gtk/gtk-4.css"}:
            write_live_stylesheet(path, text)
        else:
            # Derived artifacts: atomic replace is enough; fsync here only adds latency.
            atomic_write(path, text, durable=False)


def write_changed(rendered: dict[str, str]) -> list[str]:
    """Write only generated files whose bytes actually changed."""
    changed: list[str] = []
    for rel, text in rendered.items():
        path = GENERATED_ROOT / rel
        if path.is_file() and path.read_bytes() == text.encode("utf-8"):
            continue
        if rel in {"gtk/gtk-3.css", "gtk/gtk-4.css"}:
            write_live_stylesheet(path, text)
        else:
            atomic_write(path, text, durable=False)
        changed.append(rel)
    return changed


def gtk_theme_root() -> pathlib.Path:
    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    base = pathlib.Path(xdg_data_home) if xdg_data_home else HOME / ".local" / "share"
    return base / "themes"


def gtk_named_theme_files(rendered: dict[str, str]) -> dict[str, str]:
    """Relative files for one generated GTK theme bundle with base imports."""
    gtk3 = GTK3_BASE_IMPORT + rendered["gtk/gtk-3.css"]
    gtk4 = GTK4_BASE_IMPORTS + rendered["gtk/gtk-4.css"]
    return {
        "gtk-3.0/gtk.css": gtk3,
        "gtk-3.0/gtk-dark.css": gtk3,
        "gtk-4.0/gtk.css": gtk4,
        "gtk-4.0/gtk-dark.css": gtk4,
    }


def write_gtk_named_theme(name: str, rendered: dict[str, str]) -> None:
    theme_dir = gtk_theme_root() / name
    for rel, text in gtk_named_theme_files(rendered).items():
        path = theme_dir / rel
        if path.is_file() and path.read_bytes() == text.encode("utf-8"):
            continue
        atomic_write(path, text, durable=False)


def current_gtk_theme_name() -> str:
    try:
        return get_gsetting(*GSETTINGS_INTERFACE_THEME)
    except ThemeError:
        return ""


def next_gtk_theme_name(current: str | None = None) -> str:
    if current is None:
        current = current_gtk_theme_name()
    if current == GTK_LIVE_THEME_NAMES[0]:
        return GTK_LIVE_THEME_NAMES[1]
    return GTK_LIVE_THEME_NAMES[0]


def gtk_live_theme_matches(rendered: dict[str, str]) -> bool:
    name = current_gtk_theme_name()
    if name not in GTK_LIVE_THEME_NAMES:
        return False
    theme_dir = gtk_theme_root() / name
    for rel, text in gtk_named_theme_files(rendered).items():
        path = theme_dir / rel
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            return False
    return True


def render_icons(theme: str, *, fast: bool = False) -> None:
    """Select cached icons on a switch; regenerate only for prepare or stale caches."""
    if icons is None:
        raise ThemeError("icon subsystem is unavailable: icons/bin/icon_renderer.py not found")
    try:
        if fast and hasattr(icons, "select_theme"):
            icons.select_theme(theme)
        else:
            icons.render_theme(theme)
    except Exception as exc:
        raise ThemeError(f"icon rendering failed: {exc}") from exc


def validate_icons() -> None:
    if icons is None:
        raise ThemeError("icon subsystem is unavailable: icons/bin/icon_renderer.py not found")
    try:
        icons.validate_all()
    except Exception as exc:
        raise ThemeError(f"icon validation failed: {exc}") from exc


def install_symlinks() -> None:
    for live, target in LIVE_SYMLINKS.items():
        if live.is_symlink() and os.readlink(live) == str(target):
            continue
        atomic_symlink(live, target)


def get_gsetting(schema: str, key: str) -> str:
    value = run(["gsettings", "get", schema, key]).stdout.strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1]
    return value


def set_gsetting(schema: str, key: str, value: str) -> None:
    run(["gsettings", "set", schema, key, value])


def relative_backup_path(path: pathlib.Path) -> str:
    try:
        return path.relative_to(HOME).as_posix()
    except ValueError:
        return path.as_posix().lstrip("/")


def backup_one(path: pathlib.Path, backup_dir: pathlib.Path) -> dict[str, Any]:
    rel = relative_backup_path(path)
    if path.is_symlink():
        return {"kind": "symlink", "target": os.readlink(path)}
    if path.is_dir():
        raise ThemeError(f"refusing to back up a directory as a file: {path}")
    if not path.exists():
        return {"kind": "absent"}
    target = backup_dir / "files" / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)
    return {
        "kind": "file",
        "backup": target.relative_to(backup_dir).as_posix(),
        "mode": oct(path.stat().st_mode & 0o777),
    }


def unique_backup_dir() -> pathlib.Path:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = BACKUPS_ROOT / stamp
    suffix = 1
    while candidate.exists():
        candidate = BACKUPS_ROOT / f"{stamp}-{suffix}"
        suffix += 1
    candidate.mkdir(parents=True)
    return candidate


def create_backup(previous_theme: str | None, *, fast_icons: bool = False) -> dict[str, Any]:
    backup_dir = unique_backup_dir()
    paths = [
        STATE_CURRENT,
        STATE_FONT,
        STATE_LAST_APPLY,
        STATE_WALLPAPER,
        STATE_WALLPAPERS,
    ]
    generated = generated_paths()
    if fast_icons:
        # Fast switches only flip the icon symlink/manifest; PNGs are untouched.
        generated = [
            path
            for path in generated
            if not (path.parent.name in ALLOWED_THEMES and path.suffix == ".png")
        ]
    paths.extend(generated)
    paths.extend(LIVE_SYMLINKS)

    files: dict[str, Any] = {}
    for path in dict.fromkeys(paths):
        files[str(path)] = backup_one(path, backup_dir)

    gsettings: dict[str, str] = {}
    for schema, key in GSETTINGS_SPECS:
        gsettings[f"{schema} {key}"] = get_gsetting(schema, key)

    manifest: dict[str, Any] = {
        "backup_id": backup_dir.name,
        "created_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "previous_theme": previous_theme,
        "files": files,
        "gsettings": gsettings,
        "wallpaper": read_wallpaper_state() or None,
    }
    atomic_write(backup_dir / "backup-manifest.json", json.dumps(manifest, indent=2) + "\n")
    return manifest


def remove_path(path: pathlib.Path) -> None:
    if path.is_symlink() or path.exists():
        path.unlink()


def pids_for_comm(comm: str) -> list[int]:
    result: list[int] = []
    for proc in pathlib.Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if (proc / "comm").read_text(encoding="utf-8").strip() == comm:
                result.append(int(proc.name))
        except (OSError, UnicodeDecodeError):
            continue
    return sorted(result)


def pid_has_empty_gtk_theme(pid: int) -> bool:
    try:
        entries = (pathlib.Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0")
    except OSError:
        return False
    return b"GTK_THEME=" in entries


def sync_gtk_live_environment() -> list[str]:
    """Propagate empty GTK_THEME so libadwaita apps use the live named theme.

    Libadwaita otherwise installs its own fixed theme provider and ignores the
    gsettings theme name. An *empty* GTK_THEME makes libadwaita skip that
    override while GTK still reads gsettings and reloads named themes live.
    """
    warnings: list[str] = []
    os.environ["GTK_THEME"] = ""
    env = graphical_environment()
    env["GTK_THEME"] = ""
    for label, argv in (
        (
            "systemd user environment",
            ["systemctl", "--user", "set-environment", "GTK_THEME="],
        ),
        (
            "D-Bus activation environment",
            ["dbus-update-activation-environment", "--systemd", "GTK_THEME"],
        ),
    ):
        try:
            result = run(argv, check=False, timeout=10, env=env)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                warnings.append(f"{label}: {detail or f'exit {result.returncode}'}")
        except Exception as exc:
            warnings.append(f"{label}: {exc}")

    stale_services: list[str] = []
    for unit, comms in (
        ("walker.service", ("walker", "walker.bin")),
        ("elephant.service", ("elephant",)),
    ):
        pids = [pid for comm in comms for pid in pids_for_comm(comm)]
        if not pids:
            continue
        try:
            if systemctl_user("cat", unit, check=False).returncode != 0:
                continue
        except Exception:
            continue
        if any(not pid_has_empty_gtk_theme(pid) for pid in pids):
            stale_services.append(unit)
    if stale_services:
        # A theme selection can be launched from Walker/Elephant. Restarting
        # those services synchronously would kill the running action, so defer
        # the refresh to a transient unit after this process exits.
        unit = f"znertia-gtk-env-{os.getpid()}"
        script = "sleep 1; systemctl --user restart " + " ".join(stale_services)
        try:
            result = run(
                [
                    "systemd-run",
                    "--user",
                    "--collect",
                    "--unit",
                    unit,
                    "/bin/sh",
                    "-c",
                    script,
                ],
                check=False,
                timeout=10,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                warnings.append(
                    "Walker/Elephant environment restart: "
                    + (detail or f"exit {result.returncode}")
                )
        except Exception as exc:
            warnings.append(f"Walker/Elephant environment restart: {exc}")
    return warnings


def terminate_pids(pids: list[int], *, grace: float = 3.0) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        alive = [pid for pid in pids if pid in pids_for_comm("waybar")]
        if not alive:
            return
        time.sleep(0.1)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def managed_wallpaper_paths() -> set[str]:
    """Every curated image plus the stable link — no hardcoded path list."""
    paths = {str(WALLPAPER_LINK)}
    for theme in ALLOWED_THEMES:
        folder = wallpaper_dir(theme)
        if not folder.is_dir():
            continue
        paths.update(str(path) for path in folder.iterdir() if path.is_file())
    return paths


def is_engine_swaybg(pid: int) -> bool:
    try:
        raw = (pathlib.Path("/proc") / str(pid) / "cmdline").read_bytes()
    except OSError:
        return False
    args = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
    if not args or pathlib.Path(args[0]).name != "swaybg":
        return False
    known = managed_wallpaper_paths() | KNOWN_WALLPAPERS
    return any(arg in known for arg in args)


def _wait_pid_exit(pid: int, timeout: float = 0.12) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.01)


def terminate_swaybg(wallpaper_state: dict[str, Any] | None) -> None:
    stop_wallpaper_service()
    pid = int(wallpaper_state.get("pid", 0) or 0) if wallpaper_state else 0
    if pid and is_engine_swaybg(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        _wait_pid_exit(pid)


def start_swaybg(wallpaper: str | pathlib.Path) -> int:
    """Fallback direct launcher used when the wallpaper service is unavailable."""
    path = pathlib.Path(wallpaper)
    if not path.is_file():
        raise ThemeError(f"wallpaper not found: {path}")
    env = graphical_environment()
    if not env.get("WAYLAND_DISPLAY"):
        raise ThemeError("no Wayland display available for swaybg")
    with tempfile.TemporaryFile("w+", encoding="utf-8") as stderr_file:
        proc = subprocess.Popen(
            ["swaybg", "-i", str(path), "-m", "fill"],
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
            env=env,
            start_new_session=True,
        )
        # swaybg maps its buffer almost immediately; one short check is enough.
        time.sleep(0.02)
        if proc.poll() is not None:
            stderr_file.seek(0)
            detail = stderr_file.read().strip()
            message = f"swaybg exited immediately with code {proc.returncode}"
            if detail:
                message += f": {detail}"
            raise ThemeError(message)
    return proc.pid


def apply_wallpaper(theme: str, previous: dict[str, Any] | None) -> dict[str, Any]:
    terminate_swaybg(previous)
    target = active_wallpaper_path(theme)
    atomic_symlink(WALLPAPER_LINK, target)
    path = str(WALLPAPER_LINK)
    selected = read_wallpaper_selections()[theme]
    initial = {"theme": theme, "path": path, "image": selected, "pid": 0}
    atomic_write(
        STATE_WALLPAPER,
        json.dumps(initial, indent=2) + "\n",
        durable=False,
    )
    # Own swaybg in theme-wallpaper.service, not in the caller's cgroup. Elephant
    # runs menu actions in its own service cgroup, so a direct launch there would
    # be killed when the menu provider is refreshed after a theme switch.
    if wallpaper_service_installed():
        pid = start_wallpaper_service(path)
    else:
        pid = start_swaybg(path)
    uri = pathlib.Path(path).as_uri()
    set_gsetting(*GSETTINGS_BG, uri)
    set_gsetting(*GSETTINGS_BG_DARK, uri)
    state = {**initial, "pid": pid}
    atomic_write(STATE_WALLPAPER, json.dumps(state, indent=2) + "\n", durable=False)
    return state


def font_settings_specs(font_id: str, registry: dict[str, Any]) -> tuple[tuple[tuple[str, str], str], ...]:
    tokens = font_tokens(font_id, registry)
    return (
        (GSETTINGS_FONT, tokens["font.pango"]),
        (GSETTINGS_DOCUMENT_FONT, tokens["font.pango"]),
        (GSETTINGS_MONOSPACE_FONT, tokens["font.mono-pango"]),
    )


def font_settings_match(font_id: str, registry: dict[str, Any]) -> bool:
    return all(get_gsetting(spec[0], spec[1]) == value for spec, value in font_settings_specs(font_id, registry))


def apply_font_settings(font_id: str, registry: dict[str, Any]) -> None:
    for (schema, key), value in font_settings_specs(font_id, registry):
        set_gsetting(schema, key, value)


def apply_interface_settings(gtk_theme_name: str | None = None) -> None:
    if gtk_theme_name:
        set_gsetting(*GSETTINGS_INTERFACE_THEME, gtk_theme_name)
    set_gsetting(*GSETTINGS_COLOR_SCHEME, "prefer-dark")
    registry = load_font_registry()
    apply_font_settings(active_font_id(registry), registry)


def switch_gtk_live_theme(rendered: dict[str, str]) -> tuple[str, list[str]]:
    """Write the inactive named theme, then expose its name to gsettings."""
    name = next_gtk_theme_name()
    write_gtk_named_theme(name, rendered)
    warnings = sync_gtk_live_environment()
    return name, warnings


def reload_hyprland() -> None:
    env = graphical_environment()
    run(["hyprctl", "reload", "config-only"], env=env)
    errors = run(["hyprctl", "configerrors"], check=False, env=env).stdout.strip()
    if errors:
        raise ThemeError(f"Hyprland reported config errors: {errors}")


def reload_mako() -> None:
    if not pids_for_comm("mako"):
        raise ThemeError("mako is not running; refusing to claim a successful reload")
    run(["makoctl", "reload"], env=graphical_environment())


def reload_waybar_style() -> None:
    """Native Waybar CSS reload; no process churn (SIGUSR2 resets the bar)."""
    for pid in pids_for_comm("waybar"):
        try:
            os.kill(pid, signal.SIGUSR2)
        except ProcessLookupError:
            pass


TERMINAL_COMMS = frozenset(
    {
        "foot",
        "footclient",
        "kitty",
        "alacritty",
        "wezterm",
        "wezterm-gui",
        "xterm",
        "kgx",
        "gnome-terminal-server",
        "konsole",
        "tilix",
    }
)


def _process_table(proc_root: pathlib.Path) -> tuple[set[int], dict[int, int]]:
    """Return terminal PID candidates and child map from /proc."""
    terminals: set[int] = set()
    children: dict[int, int] = {}
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            pid = int(entry.name)
            comm = (entry / "comm").read_text(encoding="utf-8").strip()
            stat = (entry / "stat").read_text(encoding="utf-8")
            # /proc/<pid>/stat: pid (comm) state ppid ...; comm may contain spaces.
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        children[pid] = ppid
        if comm in TERMINAL_COMMS:
            terminals.add(pid)
    return terminals, children


def terminal_ptys(proc_root: pathlib.Path = pathlib.Path("/proc")) -> list[str]:
    """Slave PTY paths of running terminal processes and their descendants."""
    terminals, parents = _process_table(proc_root)
    descendants: set[int] = set(terminals)
    changed = True
    while changed:
        changed = False
        for pid, ppid in parents.items():
            if ppid in descendants and pid not in descendants:
                descendants.add(pid)
                changed = True
    ptys: set[str] = set()
    for pid in descendants:
        for fd in ("0", "1", "2"):
            try:
                target = os.readlink(proc_root / str(pid) / "fd" / fd)
            except OSError:
                continue
            match = re.fullmatch(r"/dev/pts/[0-9]+", target)
            if match:
                ptys.add(target)
    return sorted(ptys)


def opencode_tui_pids(proc_root: pathlib.Path = pathlib.Path("/proc")) -> list[int]:
    """OpenCode TUI PIDs attached to a detected terminal's slave PTY."""
    terminals, parents = _process_table(proc_root)
    descendants: set[int] = set(terminals)
    changed = True
    while changed:
        changed = False
        for pid, ppid in parents.items():
            if ppid in descendants and pid not in descendants:
                descendants.add(pid)
                changed = True

    result: set[int] = set()
    for pid in descendants:
        try:
            comm = (proc_root / str(pid) / "comm").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if comm != "opencode":
            continue
        for fd in ("0", "1", "2"):
            try:
                target = os.readlink(proc_root / str(pid) / "fd" / fd)
            except OSError:
                continue
            if re.fullmatch(r"/dev/pts/[0-9]+", target):
                result.add(pid)
                break
    return sorted(result)


def opencode_uses_system_theme() -> bool:
    """Whether OpenCode is configured to derive its TUI theme from the terminal."""
    opencode_config_dir = os.environ.get("OPENCODE_CONFIG_DIR")
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    if opencode_config_dir:
        config_root = pathlib.Path(opencode_config_dir)
    elif xdg_config_home:
        config_root = pathlib.Path(xdg_config_home) / "opencode"
    else:
        config_root = HOME / ".config" / "opencode"
    config = config_root / "cli.json"
    try:
        document = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(document, dict):
        return False
    theme = document.get("theme", {})
    return isinstance(theme, dict) and theme.get("name") == "system"


def _xparse_color(value: str) -> str:
    text = value.lstrip("#")
    if len(text) != 6:
        return "rgb:ffff/ffff/ffff"
    r, g, b = text[0:2], text[2:4], text[4:6]
    return f"rgb:{r}{r}/{g}{g}/{b}{b}"


def foot_osc_payload(palette: dict[str, dict[str, str]]) -> bytes:
    """OSC 4/10/11/12/17/19 palette update for running Foot terminals."""
    bg = palette["background"]["primary"]
    fg = palette["foreground"]["primary"]
    ansi = (
        bg,
        palette["status"]["error"],
        palette["status"]["success"],
        palette["status"]["warning"],
        palette["status"]["info"],
        palette["accent"]["secondary"],
        palette["accent"]["primary"],
        palette["foreground"]["primary"],
        palette["background"]["tertiary"],
        palette["status"]["error"],
        palette["status"]["success"],
        palette["status"]["warning"],
        palette["border"]["active"],
        palette["accent"]["secondary"],
        palette["accent"]["primary"],
        palette["foreground"]["secondary"],
    )
    st = "\x1b\\"
    parts = [f"\x1b]4;{index};{_xparse_color(value)}{st}" for index, value in enumerate(ansi)]
    parts.extend(
        [
            f"\x1b]10;{_xparse_color(fg)}{st}",
            f"\x1b]11;{_xparse_color(bg)}{st}",
            f"\x1b]12;{_xparse_color(fg)}{st}",
            f"\x1b]17;{_xparse_color(palette['selection']['background'])}{st}",
            f"\x1b]19;{_xparse_color(palette['selection']['foreground'])}{st}",
        ]
    )
    return "".join(parts).encode("ascii")


def sync_running_terminals(palette: dict[str, dict[str, str]] | None = None) -> None:
    """Push the active palette into already-running terminal windows via OSC."""
    if palette is None:
        theme = read_theme_id() or "nord"
        palette = load_palette(theme)["palette"]
    payload = foot_osc_payload(palette)
    for pty in terminal_ptys():
        try:
            fd = os.open(pty, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            os.write(fd, payload)
        except OSError:
            pass
        finally:
            os.close(fd)
    # OpenCode's `system` theme caches the palette queried from its terminal.
    # SIGUSR2 asks its TUI to re-query and repaint; scope it to an OpenCode
    # process attached to a terminal PTY so background servers are untouched.
    if opencode_uses_system_theme():
        for pid in opencode_tui_pids():
            try:
                os.kill(pid, signal.SIGUSR2)
            except ProcessLookupError:
                pass


def restart_walker() -> None:
    """Walker 2.17 has no CSS file monitor; its service owns the loaded style."""
    if systemctl_user("cat", WALKER_SERVICE, check=False).returncode != 0:
        return
    result = systemctl_user("restart", WALKER_SERVICE, check=False, timeout=15)
    if result.returncode != 0:
        raise ThemeError(f"failed to restart {WALKER_SERVICE}")


def restart_swayosd() -> None:
    """SwayOSD loads its stylesheet at startup; restart the user service to rebind."""
    if systemctl_user("cat", SWAYOSD_SERVICE, check=False).returncode != 0:
        return
    result = systemctl_user("restart", SWAYOSD_SERVICE, check=False, timeout=15)
    if result.returncode != 0:
        raise ThemeError(f"failed to restart {SWAYOSD_SERVICE}")


def sync_static_menu_state(menu_file: str, active_value: str) -> bool:
    """Mark the active entry in a static Elephant menu TOML with state=["active"]."""
    candidates = (
        CORE_ROOT / "system-control/bin/control-center-menu-state",
        CONFIG_HOME / "system-control/bin/control-center-menu-state",
        HOME / ".config/system-control/bin/control-center-menu-state",
    )
    helper = next((path for path in candidates if path.is_file()), None)
    if helper is None:
        return False
    result = run(
        [str(helper), menu_file, active_value],
        check=False,
        timeout=10,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        if detail:
            print(f"theme-engine: warning: menu state sync failed: {detail}", file=sys.stderr)
        return False
    return True


def schedule_menu_refresh() -> None:
    """Restart Elephant after the current menu action has exited.

    Elephant executes menu actions inside elephant.service's cgroup. Restarting
    that service synchronously from the action would kill the action itself and
    any swaybg it had just started, so the restart is deferred to a separate
    transient unit. Walker reconnects to Elephant automatically.
    """
    if systemctl_user("cat", ELEPHANT_SERVICE, check=False).returncode != 0:
        return
    unit = f"{MENU_REFRESH_UNIT_PREFIX}-{os.getpid()}"
    script = f"sleep 1; systemctl --user restart {ELEPHANT_SERVICE}"
    result = run(
        [
            "systemd-run",
            "--user",
            "--collect",
            "--unit",
            unit,
            "/bin/sh",
            "-c",
            script,
        ],
        check=False,
        timeout=10,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        message = f"failed to schedule {ELEPHANT_SERVICE} menu refresh"
        if detail:
            message += f": {detail}"
        raise ThemeError(message)


def restart_waybar() -> None:
    """Restart Waybar with a fresh Pango/fontconfig font map.

    A CSS-only reload keeps the old process font map, so a font bundle
    installed after Waybar started is missing and GTK silently falls back to
    another Nerd Font with different glyph proportions. Launch the new bar in
    its own transient user unit so it is not tied to a menu action's service
    cgroup (Elephant runs actions from elephant.service), which would kill the
    bar on a later menu-provider restart.
    """
    old = pids_for_comm("waybar")
    terminate_pids(old)
    env = graphical_environment()
    if not env.get("WAYLAND_DISPLAY"):
        raise ThemeError("no Wayland display available for waybar")

    waybar = shutil.which("waybar") or "waybar"
    graphical_env = CORE_ROOT / "system-control" / "bin" / "graphical-env"
    command = [waybar]
    if graphical_env.is_file() and os.access(graphical_env, os.X_OK):
        command = [str(graphical_env), waybar]

    started_via_systemd = False
    if shutil.which("systemd-run") is not None:
        unit = f"{WAYBAR_UNIT_PREFIX}-{os.getpid()}-{int(time.time() * 1000)}"
        result = run(
            [
                "systemd-run",
                "--user",
                "--collect",
                f"--unit={unit}",
                "--description=ZNERTIA Waybar",
                *command,
            ],
            check=False,
            timeout=15,
            env=env,
        )
        started_via_systemd = result.returncode == 0

    if started_via_systemd:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            current = pids_for_comm("waybar")
            if current:
                time.sleep(0.2)
                if pids_for_comm("waybar"):
                    return
                break
            time.sleep(0.05)
        raise ThemeError("waybar failed to start via systemd-run")

    # Fallback for environments without a user systemd manager.
    with tempfile.TemporaryFile("w+", encoding="utf-8") as stderr_file:
        proc = subprocess.Popen(
            [waybar],
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
            env=env,
            start_new_session=True,
        )
        time.sleep(0.8)
        failed = proc.poll() is not None or not pids_for_comm("waybar")
        if failed:
            stderr_file.seek(0)
            detail = stderr_file.read().strip()
            message = f"waybar failed to restart (exit {proc.returncode})"
            if detail:
                message += f": {detail.splitlines()[-1]}"
            raise ThemeError(message)


def refresh_applications() -> list[str]:
    """Best-effort live refresh after a successful apply or rollback."""
    errors: list[str] = []
    for label, action in (
        ("hyprland", reload_hyprland),
        ("mako", reload_mako),
        ("waybar", reload_waybar_style),
        ("swayosd", restart_swayosd),
        ("terminals", lambda: sync_running_terminals()),
    ):
        try:
            action()
        except Exception as exc:
            errors.append(f"{label}: {exc}")
    return errors


def refresh_font_applications() -> list[str]:
    """Reload only components that consume the managed font."""
    errors: list[str] = []
    for label, action in (
        ("mako", reload_mako),
        ("waybar", restart_waybar),
        ("swayosd", restart_swayosd),
        ("walker", restart_walker),
    ):
        try:
            action()
        except Exception as exc:
            errors.append(f"{label}: {exc}")
    return errors


def restore_backup(
    manifest: dict[str, Any],
    current_wallpaper: dict[str, Any] | None,
    *,
    restore_wallpaper: bool = True,
) -> list[str]:
    backup_dir = BACKUPS_ROOT / str(manifest["backup_id"])
    warnings: list[str] = []
    if restore_wallpaper:
        terminate_swaybg(current_wallpaper)

    for path_str, entry in manifest.get("files", {}).items():
        path = pathlib.Path(path_str)
        kind = entry.get("kind")
        remove_path(path)
        if kind == "file":
            source = backup_dir / entry["backup"]
            if not source.is_file():
                raise ThemeError(f"backup file missing during rollback: {source}")
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, path)
            try:
                os.chmod(path, int(entry.get("mode", "0o644"), 8))
            except (TypeError, ValueError):
                os.chmod(path, 0o644)
        elif kind == "symlink":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(entry["target"])
        elif kind == "absent":
            continue
        else:
            raise ThemeError(f"unknown backup kind {kind!r} for {path}")

    for spec, value in manifest.get("gsettings", {}).items():
        schema, key = spec.split()
        set_gsetting(schema, key, value)

    previous_wallpaper = manifest.get("wallpaper")
    if restore_wallpaper and isinstance(previous_wallpaper, dict) and previous_wallpaper.get("path"):
        path = str(previous_wallpaper["path"])
        restored = dict(previous_wallpaper)
        restored["path"] = path
        restored["pid"] = 0
        atomic_write(STATE_WALLPAPER, json.dumps(restored, indent=2) + "\n")
        try:
            if wallpaper_service_installed():
                restored["pid"] = start_wallpaper_service(path)
            else:
                restored["pid"] = start_swaybg(path)
            atomic_write(
                STATE_WALLPAPER,
                json.dumps(restored, indent=2) + "\n",
                durable=False,
            )
        except Exception as exc:
            warnings.append(f"wallpaper restore: {exc}")
    if icons is not None and manifest.get("previous_theme") in ALLOWED_THEMES:
        try:
            icons.render_theme(str(manifest["previous_theme"]))
        except Exception as exc:
            warnings.append(f"icons restore: {exc}")
    if manifest.get("previous_theme") in ALLOWED_THEMES:
        try:
            restored_theme = str(manifest["previous_theme"])
            rendered = render_all(restored_theme)
            for rel in ("gtk/gtk-user-3.css", "gtk/gtk-user-4.css"):
                path = GENERATED_ROOT / rel
                if not path.is_file():
                    atomic_write(path, rendered[rel], durable=False)
            install_symlinks()
            name = next_gtk_theme_name()
            write_gtk_named_theme(name, rendered)
            set_gsetting(*GSETTINGS_INTERFACE_THEME, name)
            warnings.extend(sync_gtk_live_environment())
        except Exception as exc:
            warnings.append(f"GTK live theme restore: {exc}")
    return warnings


def cmd_prepare(theme: str | None) -> int:
    selected = theme or read_theme_id() or "nord"
    rendered = render_all(selected)
    write_generated(rendered)
    for name in GTK_LIVE_THEME_NAMES:
        write_gtk_named_theme(name, rendered)
    # Icon validation resolves live Elephant menu paths. Point those links at
    # the generated files now so a first install validates against real menus
    # instead of a half-deployed tree. Stage D would create the same links.
    install_symlinks()
    render_icons(selected)
    atomic_symlink(WALLPAPER_LINK, active_wallpaper_path(selected))
    print(f"Prepared generated files for '{selected}' (state unchanged).")
    return 0


def cmd_set(theme: str, *, force: bool = False) -> int:
    if theme not in ALLOWED_THEMES:
        raise ThemeError(
            f"unknown theme '{theme}'. Allowed themes: {', '.join(ALLOWED_THEMES)}"
        )
    doc = load_palette(theme)
    rendered = render_all(theme)
    previous_theme = read_theme_id()

    if (
        previous_theme == theme
        and not force
        and generated_match(rendered, theme)
        and gtk_live_theme_matches(rendered)
    ):
        print(f"Theme '{theme}' is already active; nothing to do.")
        return 0

    if not STATE_WALLPAPERS.is_file():
        write_wallpaper_selections(read_wallpaper_selections())
    backup = create_backup(previous_theme, fast_icons=True)
    current_wallpaper = backup.get("wallpaper") or read_wallpaper_state() or None
    active_wallpaper = current_wallpaper
    changed: list[str] = []
    menu_warnings: list[str] = []
    env_warnings: list[str] = []
    theme_menu_synced = False
    gtk_theme_name = ""

    try:
        changed = write_changed(rendered)
        render_icons(theme, fast=True)
        install_symlinks()
        gtk_theme_name, env_warnings = switch_gtk_live_theme(rendered)
        apply_interface_settings(gtk_theme_name=gtk_theme_name)
        wallpaper = apply_wallpaper(theme, current_wallpaper)
        active_wallpaper = wallpaper
        reload_hyprland()
        reload_mako()
        reload_waybar_style()
        restart_swayosd()
        sync_running_terminals(doc["palette"])

        atomic_write(STATE_CURRENT, theme + "\n")
        theme_menu_synced = sync_static_menu_state("theme-selector.toml", f"theme:{theme}")
        registry = load_font_registry()
        font_id = active_font_id(registry)
        last_apply = {
            "theme": theme,
            "gtk_theme": gtk_theme_name,
            "font": font_id,
            "font_applied_at": (
                read_json(STATE_LAST_APPLY).get("font_applied_at")
                if STATE_LAST_APPLY.is_file()
                else None
            ),
            "applied_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "backup_id": backup["backup_id"],
            "generated": sorted(str(GENERATED_ROOT / rel) for rel in rendered),
            "icons": (
                {
                    "theme": theme,
                    "generated": sorted(str(path) for path in icons.generated_paths()),
                }
                if icons is not None
                else None
            ),
            "live_symlinks": sorted(str(path) for path in LIVE_SYMLINKS),
            "gsettings": {
                f"{schema} {key}": get_gsetting(schema, key)
                for schema, key in GSETTINGS_SPECS
            },
            "wallpaper": wallpaper,
        }
        atomic_write(STATE_LAST_APPLY, json.dumps(last_apply, indent=2) + "\n")
    except Exception as exc:
        rollback_error: str | None = None
        try:
            restore_warnings = restore_backup(backup, active_wallpaper)
            refresh_warnings = restore_warnings + refresh_applications()
            if refresh_warnings:
                rollback_error = "rollback warnings: " + "; ".join(refresh_warnings)
        except Exception as rb_exc:
            rollback_error = str(rb_exc)
        message = f"failed to apply theme '{theme}': {exc}"
        if rollback_error:
            message += f"; ROLLBACK WARNING: {rollback_error}"
        else:
            message += "; previous configuration restored"
        raise ThemeError(message) from exc

    # Elephant loads static TOML menus once at startup. When a theme switch
    # rewrites the active-theme wallpaper selector, restart the provider after
    # this action exits so the live menu is not stuck on the old theme.
    if "elephant/wallpaper-selector.toml" in changed or theme_menu_synced:
        try:
            schedule_menu_refresh()
        except Exception as exc:
            menu_warnings.append(f"menu refresh: {exc}")
    if menu_warnings:
        print(
            "Menu refresh warnings: " + "; ".join(menu_warnings),
            file=sys.stderr,
        )
    if env_warnings:
        print(
            "GTK live-environment warnings: " + "; ".join(env_warnings),
            file=sys.stderr,
        )

    print(f"Applied theme '{theme}'.")
    print(f"Backup: {BACKUPS_ROOT / backup['backup_id']}")
    print(f"State: {STATE_CURRENT}")
    return 0


def cmd_current() -> int:
    current = read_theme_id()
    if not current:
        return 1
    print(current)
    return 0


def cmd_font_list() -> int:
    registry = load_font_registry()
    for font_id in sorted(registry["fonts"]):
        print(f"{font_id}\t{registry['fonts'][font_id]['label']}")
    return 0


def cmd_font_current() -> int:
    print(active_font_id(load_font_registry()))
    return 0


def cmd_font_status(font_id: str) -> int:
    registry = load_font_registry()
    if font_id not in registry["fonts"]:
        raise ThemeError(f"unknown font '{font_id}'")
    label = registry["fonts"][font_id]["label"]
    suffix = " - active" if active_font_id(registry) == font_id else ""
    print(f"{label}{suffix}")
    return 0


def cmd_font_set(font_id: str, *, force: bool = False) -> int:
    """Apply one registered font without touching theme state or wallpaper."""
    registry = load_font_registry()
    if font_id not in registry["fonts"]:
        raise ThemeError(
            f"unknown font '{font_id}'. Allowed fonts: {', '.join(sorted(registry['fonts']))}"
        )
    entry = registry["fonts"][font_id]
    for family in (str(entry["family"]), str(entry["mono"])):
        if not font_available(family):
            raise ThemeError(f"font family '{family}' is not available via fontconfig")

    theme = read_theme_id() or "nord"
    rendered = render_all(theme, font_id=font_id)
    previous = active_font_id(registry)
    if (
        not force
        and STATE_FONT.is_file()
        and previous == font_id
        and generated_match(rendered)
        and font_settings_match(font_id, registry)
        and gtk_live_theme_matches(rendered)
    ):
        print(f"Font '{entry['label']}' is already active; nothing to do.")
        return 0

    backup = create_backup(previous_theme=theme, fast_icons=True)
    gtk_theme_name = ""
    env_warnings: list[str] = []
    try:
        changed = write_changed(rendered)
        install_symlinks()
        apply_font_settings(font_id, registry)
        gtk_theme_name, env_warnings = switch_gtk_live_theme(rendered)
        apply_interface_settings(gtk_theme_name=gtk_theme_name)
        reload_mako()
        # Full restart, not CSS-only reload: Pango caches the font map per
        # process, so a newly installed font needs a fresh Waybar process.
        restart_waybar()
        restart_swayosd()
        restart_walker()
        atomic_write(STATE_FONT, font_id + "\n")
        last_apply = read_json(STATE_LAST_APPLY)
        last_apply["font"] = font_id
        last_apply["gtk_theme"] = gtk_theme_name
        last_apply["font_applied_at"] = (
            dt.datetime.now().astimezone().isoformat(timespec="seconds")
        )
        # Keep `rollback` aligned with the most recent mutation, whether it was
        # a theme or a font apply. The backup is a full snapshot, so restoring
        # it also restores the previous font state and gsettings.
        last_apply["backup_id"] = backup["backup_id"]
        last_apply["gsettings"] = {
            f"{schema} {key}": get_gsetting(schema, key) for schema, key in GSETTINGS_SPECS
        }
        atomic_write(STATE_LAST_APPLY, json.dumps(last_apply, indent=2) + "\n")
    except Exception as exc:
        rollback_error: str | None = None
        try:
            warnings = restore_backup(backup, None, restore_wallpaper=False)
            warnings.extend(refresh_font_applications())
            if warnings:
                rollback_error = "rollback warnings: " + "; ".join(warnings)
        except Exception as rb_exc:
            rollback_error = str(rb_exc)
        message = f"failed to apply font '{font_id}': {exc}"
        message += f"; ROLLBACK WARNING: {rollback_error}" if rollback_error else "; previous font restored"
        raise ThemeError(message) from exc

    if env_warnings:
        print(
            "GTK live-environment warnings: " + "; ".join(env_warnings),
            file=sys.stderr,
        )
    print(f"Applied font '{entry['label']}'.")
    print(f"Updated generated files: {', '.join(changed) or 'none'}")
    print(f"Backup: {BACKUPS_ROOT / backup['backup_id']}")
    return 0


def cmd_accent(theme: str) -> int:
    doc = load_palette(theme)
    print(doc["palette"]["accent"]["primary"])
    return 0


def cmd_wallpapers(theme: str | None) -> int:
    """List curated wallpapers; '*' marks each theme's remembered choice."""
    selections = read_wallpaper_selections()
    for theme_id in ([theme] if theme else list(ALLOWED_THEMES)):
        if theme_id not in ALLOWED_THEMES:
            raise ThemeError(
                f"unknown theme '{theme_id}'. Allowed themes: {', '.join(ALLOWED_THEMES)}"
            )
        for name in list_wallpapers(theme_id):
            marker = " *" if selections[theme_id] == f"wallpapers/{name}" else ""
            print(f"{theme_id}\t{name}{marker}")
    return 0


def cmd_wallpaper_current() -> int:
    theme = read_theme_id() or "nord"
    print(active_wallpaper_path(theme))
    return 0


def cmd_wallpaper_set(theme: str, name: str) -> int:
    if theme not in ALLOWED_THEMES:
        raise ThemeError(
            f"unknown theme '{theme}'. Allowed themes: {', '.join(ALLOWED_THEMES)}"
        )
    if name not in list_wallpapers(theme):
        raise ThemeError(
            f"unknown wallpaper '{name}' for '{theme}'. Available: "
            f"{', '.join(list_wallpapers(theme)) or 'none'}"
        )

    selections = read_wallpaper_selections()
    selections[theme] = f"wallpapers/{name}"
    current_theme = read_theme_id()

    if current_theme != theme:
        write_wallpaper_selections(selections)
        print(f"Remembered {theme_label(theme)} / {name} for the next theme switch.")
        return 0

    backup = create_backup(previous_theme=theme, fast_icons=True)
    current_wallpaper = backup.get("wallpaper") or read_wallpaper_state() or None
    wallpaper_menu_changed: list[str] = []
    try:
        write_wallpaper_selections(selections)
        wallpaper_menu_changed = write_changed(render_all(theme))
        wallpaper = apply_wallpaper(theme, current_wallpaper)
        last_apply = read_json(STATE_LAST_APPLY)
        last_apply["backup_id"] = backup["backup_id"]
        last_apply["wallpaper"] = wallpaper
        gsettings = dict(last_apply.get("gsettings", {}))
        uri = pathlib.Path(str(WALLPAPER_LINK)).as_uri()
        for schema, key in (GSETTINGS_BG, GSETTINGS_BG_DARK):
            gsettings[f"{schema} {key}"] = uri
        last_apply["gsettings"] = gsettings
        atomic_write(STATE_LAST_APPLY, json.dumps(last_apply, indent=2) + "\n")
    except Exception as exc:
        rollback_error: str | None = None
        try:
            warnings = restore_backup(backup, current_wallpaper)
            warnings.extend(refresh_applications())
            if warnings:
                rollback_error = "rollback warnings: " + "; ".join(warnings)
        except Exception as rb_exc:
            rollback_error = str(rb_exc)
        message = f"failed to set wallpaper '{name}': {exc}"
        message += (
            f"; ROLLBACK WARNING: {rollback_error}"
            if rollback_error
            else "; previous wallpaper restored"
        )
        raise ThemeError(message) from exc

    if "elephant/wallpaper-selector.toml" in wallpaper_menu_changed:
        try:
            schedule_menu_refresh()
        except Exception as exc:
            print(f"Menu refresh warnings: {exc}", file=sys.stderr)
    print(f"Wallpaper set to {theme_label(theme)} / {name}.")
    print(f"Backup: {BACKUPS_ROOT / backup['backup_id']}")
    return 0


def cmd_validate() -> int:
    docs = validate_all_palettes()
    registry = load_font_registry()
    for theme in ALLOWED_THEMES:
        rendered = render_all(theme)
        print(f"{theme}: TOML OK, schema OK, {len(rendered)} templates rendered and validated")
    for font_id, entry in sorted(registry["fonts"].items()):
        for family in (str(entry["family"]), str(entry["mono"])):
            if not font_available(family):
                raise ThemeError(f"font '{font_id}': '{family}' is not available via fontconfig")
    validate_icons()
    print("icons: registry, assets, palettes and menu mappings OK")
    print(
        f"fonts: {len(registry['fonts'])} registered, default '{registry['meta']['default']}', "
        f"menu entries and fontconfig resolution OK"
    )
    print(f"Shared schema: {len(EXPECTED_SCHEMA)} groups, 19 colour keys")
    return 0


def cmd_dry_run(theme: str) -> int:
    rendered = render_all(theme)
    print(f"Dry run for '{theme}':")
    for rel, text in sorted(rendered.items()):
        print(f"  {rel}: {len(text)} bytes, 0 unresolved placeholders")
    return 0


def cmd_rollback() -> int:
    if not STATE_LAST_APPLY.is_file():
        raise ThemeError("no recorded apply to roll back (state/last-apply.json is missing)")
    last = read_json(STATE_LAST_APPLY)
    backup_id = last.get("backup_id")
    if not backup_id:
        raise ThemeError("state/last-apply.json has no backup_id")
    manifest_path = BACKUPS_ROOT / str(backup_id) / "backup-manifest.json"
    if not manifest_path.is_file():
        raise ThemeError(f"backup manifest not found: {manifest_path}")
    manifest = read_json(manifest_path)
    current_wallpaper = read_wallpaper_state() or None
    warnings = restore_backup(manifest, current_wallpaper)
    warnings.extend(refresh_applications())
    print(f"Rolled back using {manifest_path}")
    for warning in warnings:
        print(f"theme-engine: warning: {warning}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render and apply the lightweight theme-system palettes."
    )
    parser.add_argument(
        "action",
        choices=(
            "set",
            "current",
            "accent",
            "validate",
            "dry-run",
            "prepare",
            "rollback",
            "font-list",
            "font-current",
            "font-status",
            "font-set",
            "wallpapers",
            "wallpaper-current",
            "wallpaper-set",
        ),
        help="action to perform",
    )
    parser.add_argument(
        "theme", nargs="?", help="theme id, font id or wallpaper name for the selected action"
    )
    parser.add_argument(
        "value", nargs="?", help="wallpaper filename for wallpaper-set"
    )
    parser.add_argument(
        "--force", action="store_true", help="re-apply even if this theme is already active"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.action == "set":
            if not args.theme:
                parser.error("set requires a theme id")
            return cmd_set(args.theme, force=args.force)
        if args.action == "current":
            return cmd_current()
        if args.action == "accent":
            if not args.theme:
                parser.error("accent requires a theme id")
            return cmd_accent(args.theme)
        if args.action == "validate":
            return cmd_validate()
        if args.action == "dry-run":
            if not args.theme:
                parser.error("dry-run requires a theme id")
            return cmd_dry_run(args.theme)
        if args.action == "prepare":
            return cmd_prepare(args.theme)
        if args.action == "rollback":
            return cmd_rollback()
        if args.action == "font-list":
            return cmd_font_list()
        if args.action == "font-current":
            return cmd_font_current()
        if args.action == "font-status":
            if not args.theme:
                parser.error("font-status requires a font id")
            return cmd_font_status(args.theme)
        if args.action == "font-set":
            if not args.theme:
                parser.error("font-set requires a font id")
            return cmd_font_set(args.theme, force=args.force)
        if args.action == "wallpapers":
            return cmd_wallpapers(args.theme)
        if args.action == "wallpaper-current":
            return cmd_wallpaper_current()
        if args.action == "wallpaper-set":
            if not args.theme or not args.value:
                parser.error("wallpaper-set requires a theme id and a wallpaper filename")
            return cmd_wallpaper_set(args.theme, args.value)
        parser.error(f"unsupported action: {args.action}")
    except ThemeError as exc:
        print(f"theme-engine: error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
