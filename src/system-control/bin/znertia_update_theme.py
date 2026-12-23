"""Palette binding from the theme system into curses for the ZNERTIA Updates TUI.

This mirrors the packages TUI (``znertia-installer``) theming: the Updates TUI
does not own a theme. It reads the active theme through the theme engine and
maps that semantic palette onto the curses colour pairs used by the shell, so
both TUIs share one look. The framed window uses curses' default background
(-1) so the active theme's real terminal background (Foot palette) shows
through instead of an opaque approximation.

Engine discovery order:

1. ``ZNERTIA_THEME_ENGINE`` environment variable.
2. The live theme system at ``~/.local/share/znertia/theme-system/bin/theme-engine.py``.
3. ``ZNERTIA_SOURCE_DIR`` / the znertia checkout next to this file.
4. Basic curses colours if the theme system is unavailable.

No generated theme file is edited and no palette is duplicated here.
"""

from __future__ import annotations

import curses
import importlib.util
import os
import pathlib
from typing import Any

HOME = pathlib.Path.home()

PAIR_IDS: dict[str, int] = {
    "window": 1,
    "window_muted": 2,
    "window_soft": 3,
    "window_subtle": 4,
    "window_accent": 5,
    "window_border": 6,
    "window_active": 7,
    "window_info": 8,
    "window_warn": 9,
    "window_error": 10,
    "selected": 11,
    "tab_active": 12,
    "danger": 13,
    "selected_green": 14,
    "selected_muted": 15,
    "selected_soft": 16,
    "panel": 17,
    "panel_muted": 18,
    "panel_green": 19,
    "panel_border": 20,
    "panel_soft": 21,
    "panel_subtle": 22,
    "panel_info": 23,
    "panel_warn": 24,
}

# Semantic role -> (palette group, palette key). This is a view, not a theme:
# every colour value still comes from themes/<id>/colors.toml.
PALETTE_ROLES: dict[str, tuple[str, str]] = {
    "bg": ("background", "primary"),
    "surface": ("surface", "primary"),
    "selection_bg": ("selection", "background"),
    "fg": ("foreground", "primary"),
    "muted": ("foreground", "muted"),
    "accent": ("accent", "primary"),
    "accent_bright": ("accent", "secondary"),
    "success": ("status", "success"),
    "soft": ("foreground", "secondary"),
    "subtle": ("border", "active"),
    "border": ("border", "inactive"),
    "border_active": ("border", "active"),
    "selection_fg": ("selection", "foreground"),
    "error": ("status", "error"),
    "warn": ("status", "warning"),
    "info": ("status", "info"),
}

# Curses pair -> (foreground role, background role). The window family keeps
# the terminal background transparent so Foot's themed palette shows through.
PAIR_ROLES: dict[str, tuple[str, str]] = {
    "window": ("fg", "transparent"),
    "window_muted": ("muted", "transparent"),
    "window_soft": ("soft", "transparent"),
    "window_subtle": ("subtle", "transparent"),
    "window_accent": ("accent", "transparent"),
    "window_border": ("border", "transparent"),
    "window_active": ("border_active", "transparent"),
    "window_info": ("info", "transparent"),
    "window_warn": ("warn", "transparent"),
    "window_error": ("error", "transparent"),
    "selected": ("selection_fg", "selection_bg"),
    "selected_green": ("accent", "selection_bg"),
    "selected_muted": ("muted", "selection_bg"),
    "selected_soft": ("soft", "selection_bg"),
    "panel": ("fg", "surface"),
    "panel_muted": ("muted", "surface"),
    "panel_green": ("accent", "surface"),
    "panel_border": ("border", "surface"),
    "panel_soft": ("soft", "surface"),
    "panel_subtle": ("subtle", "surface"),
    "panel_info": ("info", "surface"),
    "panel_warn": ("warn", "surface"),
    "tab_active": ("bg", "accent"),
    "danger": ("bg", "error"),
}

_ENGINE_MISSING = object()
_engine_cache: Any = None
_engine_path: pathlib.Path | None = None
_signature: tuple | None = None
_roles: dict[str, Any] = {}
_theme_name = "terminal-default"
_theme_source = "fallback"
_pairs_ready = False


def _engine_candidates() -> list[pathlib.Path]:
    candidates: list[pathlib.Path] = []
    env = os.environ.get("ZNERTIA_THEME_ENGINE", "").strip()
    if env:
        candidates.append(pathlib.Path(env).expanduser())
    candidates.append(pathlib.Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share")) / "znertia" / "theme-system" / "bin" / "theme-engine.py")
    source = os.environ.get("ZNERTIA_SOURCE_DIR", "").strip()
    if source:
        candidates.append(
            pathlib.Path(source).expanduser() / "src" / "theme-system" / "bin" / "theme-engine.py"
        )
    here = pathlib.Path(__file__).resolve()
    # Live layout: ~/.local/share/znertia/system-control/bin/ -> ~/.local/share/znertia/theme-system/...
    # Repo layout: <root>/src/system-control/bin/ -> <root>/src/theme-system/...
    for parent in here.parents:
        candidates.append(parent / "theme-system" / "bin" / "theme-engine.py")
        candidates.append(parent / "src" / "theme-system" / "bin" / "theme-engine.py")
    seen: set[pathlib.Path] = set()
    unique: list[pathlib.Path] = []
    for candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique


def _theme_engine() -> Any | None:
    """Import the theme-system engine once, without applying any theme."""

    global _engine_cache, _engine_path
    if _engine_cache is None:
        for candidate in _engine_candidates():
            if not candidate.is_file():
                continue
            try:
                spec = importlib.util.spec_from_file_location(
                    "znertia_theme_system_engine", candidate
                )
                if spec is None or spec.loader is None:
                    continue
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                _engine_cache = module
                _engine_path = candidate
                break
            except Exception:
                continue
        if _engine_cache is None:
            _engine_cache = _ENGINE_MISSING
    return None if _engine_cache is _ENGINE_MISSING else _engine_cache


def _file_signature(path: pathlib.Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _roles_from_palette(palette: dict[str, dict[str, str]]) -> dict[str, str]:
    roles: dict[str, str] = {}
    for role, (group, key) in PALETTE_ROLES.items():
        value = palette.get(group, {}).get(key)
        if not isinstance(value, str) or not value.startswith("#"):
            raise ValueError(f"missing palette value: {group}.{key}")
        roles[role] = value
    return roles


def _basic_roles() -> dict[str, int]:
    """Readable terminal-default fallback; not a duplicate theme palette."""

    return {
        "bg": curses.COLOR_BLACK,
        "surface": curses.COLOR_BLACK,
        "selection_bg": curses.COLOR_GREEN,
        "fg": curses.COLOR_WHITE,
        "muted": curses.COLOR_WHITE,
        "accent": curses.COLOR_GREEN,
        "accent_bright": curses.COLOR_GREEN,
        "soft": curses.COLOR_WHITE,
        "subtle": curses.COLOR_CYAN,
        "border": curses.COLOR_BLUE,
        "border_active": curses.COLOR_GREEN,
        "selection_fg": curses.COLOR_BLACK,
        "error": curses.COLOR_RED,
        "warn": curses.COLOR_YELLOW,
        "info": curses.COLOR_CYAN,
        "transparent": -1,
    }


def _snapshot() -> tuple[tuple, dict[str, Any], str, str]:
    engine = _theme_engine()
    if engine is None:
        return (("unavailable",), _basic_roles(), "terminal-default", "fallback")

    themes = tuple(getattr(engine, "ALLOWED_THEMES", ()) or ())
    themes_root = getattr(engine, "THEMES_ROOT", None)
    try:
        theme_id = engine.read_theme_id() or (themes[0] if themes else None)
        if not theme_id:
            raise ValueError("no theme id available")
        doc = engine.load_palette(theme_id)
        roles = _roles_from_palette(doc["palette"])
        roles["transparent"] = -1
        name = str(doc.get("metadata", {}).get("name", theme_id))
        palette_path = (
            pathlib.Path(themes_root) / theme_id / "colors.toml"
            if themes_root is not None
            else None
        )
        sig = (
            "theme-system",
            theme_id,
            _file_signature(palette_path) if palette_path else _file_signature(_engine_path or HOME),
        )
        return sig, roles, name, "theme-system"
    except Exception:
        pass

    for theme_id in themes:
        try:
            doc = engine.load_palette(theme_id)
            roles = _roles_from_palette(doc["palette"])
            roles["transparent"] = -1
            name = str(doc.get("metadata", {}).get("name", theme_id))
            palette_path = (
                pathlib.Path(themes_root) / theme_id / "colors.toml"
                if themes_root is not None
                else None
            )
            sig = (
                "theme-system-fallback",
                theme_id,
                _file_signature(palette_path) if palette_path else _file_signature(_engine_path or HOME),
            )
            return sig, roles, f"{name} (fallback)", "fallback"
        except Exception:
            continue

    return (("unavailable",), _basic_roles(), "terminal-default", "fallback")


def _hex_rgb(value: str) -> tuple[int, int, int]:
    text = value.lstrip("#")
    if len(text) != 6:
        return (255, 255, 255)
    try:
        return tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (255, 255, 255)


_CUBE_LEVELS = (0, 95, 135, 175, 215, 255)
_BASIC_RGB = {
    curses.COLOR_BLACK: (0, 0, 0),
    curses.COLOR_RED: (128, 0, 0),
    curses.COLOR_GREEN: (0, 128, 0),
    curses.COLOR_YELLOW: (128, 128, 0),
    curses.COLOR_BLUE: (0, 0, 128),
    curses.COLOR_MAGENTA: (128, 0, 128),
    curses.COLOR_CYAN: (0, 128, 128),
    curses.COLOR_WHITE: (192, 192, 192),
}


def _distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return sum((left - right) ** 2 for left, right in zip(a, b))


def rgb_to_256(value: str) -> int:
    """Nearest xterm-256 colour for a #RRGGBB palette value."""

    rgb = _hex_rgb(value)
    cube_rgb: list[int] = []
    for channel in rgb:
        level = min(_CUBE_LEVELS, key=lambda candidate: (channel - candidate) ** 2)
        cube_rgb.append(level)
    cube_index = (
        16
        + 36 * _CUBE_LEVELS.index(cube_rgb[0])
        + 6 * _CUBE_LEVELS.index(cube_rgb[1])
        + _CUBE_LEVELS.index(cube_rgb[2])
    )

    gray_steps = [8 + 10 * step for step in range(24)]
    gray_level = min(gray_steps, key=lambda candidate: _distance(rgb, (candidate, candidate, candidate)))
    gray_index = 232 + gray_steps.index(gray_level)

    if _distance(rgb, tuple(cube_rgb)) <= _distance(rgb, (gray_level, gray_level, gray_level)):
        return cube_index
    return gray_index


def _resolve_color(spec: Any) -> int:
    if isinstance(spec, int):
        return spec
    if not isinstance(spec, str) or not spec.startswith("#"):
        return curses.COLOR_WHITE
    if curses.COLORS >= 256:
        return rgb_to_256(spec)
    rgb = _hex_rgb(spec)
    return min(_BASIC_RGB, key=lambda color: _distance(_BASIC_RGB[color], rgb))


def _apply_pairs(active_roles: dict[str, Any]) -> None:
    for name, pair_id in PAIR_IDS.items():
        fg_role, bg_role = PAIR_ROLES[name]
        try:
            foreground = _resolve_color(active_roles[fg_role])
            background = _resolve_color(active_roles[bg_role])
            curses.init_pair(pair_id, foreground, background)
        except (KeyError, curses.error):
            try:
                curses.init_pair(pair_id, curses.COLOR_WHITE, curses.COLOR_BLACK)
            except curses.error:
                pass


def init_colors() -> None:
    """Initialize curses pairs from the active desktop theme."""

    global _signature, _roles, _theme_name, _theme_source, _pairs_ready
    curses.start_color()
    try:
        curses.use_default_colors()
    except curses.error:
        pass
    _signature, _roles, _theme_name, _theme_source = _snapshot()
    _apply_pairs(_roles)
    _pairs_ready = True


def refresh_if_changed() -> bool:
    """Rebind pairs if the active theme changed. Returns True on change."""

    global _signature, _roles, _theme_name, _theme_source
    snapshot = _snapshot()
    if snapshot[0] == _signature:
        return False
    _signature, _roles, _theme_name, _theme_source = snapshot
    if _pairs_ready:
        _apply_pairs(_roles)
    return True


def role_hexes() -> dict[str, str]:
    """Return the active theme's semantic role colours as ``#RRGGBB`` values.

    Used by the terminal-native live update renderer so its ANSI truecolour
    output stays bound to the active theme-system ``colors.toml`` instead of
    hardcoding a palette. Empty when only the basic curses fallback exists.
    """

    _, roles, _, _ = _snapshot()
    return {
        str(role): str(value)
        for role, value in roles.items()
        if isinstance(value, str) and value.startswith("#")
    }


def current_theme() -> str:
    return _theme_name


def theme_source() -> str:
    return _theme_source


def describe() -> str:
    return f"{_theme_name} ({_theme_source})"


def attr(name: str, *flags: int) -> int:
    value = curses.color_pair(PAIR_IDS.get(name, 1)) if _pairs_ready else 0
    for flag in flags:
        value |= flag
    return value


def bold(name: str) -> int:
    return attr(name, curses.A_BOLD)


def dim(name: str) -> int:
    return attr(name, curses.A_DIM)
