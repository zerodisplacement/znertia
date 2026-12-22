"""Palette binding from the existing theme system into curses.

The installer does not own a theme. It reads the active theme through the
theme engine in ``~/.local/share/znertia/theme-system/bin/theme-engine.py`` and maps that
semantic palette onto the curses colour pairs used by the TUI.

Fallback order:

1. Active theme from ``state/current-theme``.
2. The theme engine's first registered theme (normally Nord).
3. Basic curses colours if the theme system is unavailable.

No generated theme file is edited and no palette is duplicated here.
"""

from __future__ import annotations

import curses
import importlib.util
import os
import pathlib
from typing import Any

HOME = pathlib.Path.home()
DATA_HOME = pathlib.Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local" / "share"))
CONFIG_HOME = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or (HOME / ".config"))
THEME_ROOT = DATA_HOME / "znertia" / "theme-system"
USER_THEME_ROOT = CONFIG_HOME / "theme-system"
THEME_ENGINE = THEME_ROOT / "bin" / "theme-engine.py"

PAIR_IDS: dict[str, int] = {
    "base": 1,
    "muted": 2,
    "green": 3,
    "green_bright": 4,
    "border": 5,
    "selected": 6,
    "selected_green": 7,
    "tab_active": 8,
    "tab_inactive": 9,
    "panel": 10,
    "panel_muted": 11,
    "panel_green": 12,
    "error": 13,
    "warn": 14,
    "info": 15,
    "modal": 16,
    "modal_border": 17,
    "modal_muted": 18,
    "selected_muted": 19,
    "modal_warn": 20,
    "modal_error": 21,
    "panel_border": 22,
    "green_dim": 23,
    "selected_info": 24,
    "modal_green": 25,
    "window": 26,
    "window_muted": 27,
    "window_accent": 28,
    "window_border": 29,
    "window_active": 30,
    "window_info": 31,
    "window_warn": 32,
    "panel_info": 33,
    "panel_warn": 34,
    "danger": 35,
    "window_soft": 36,
    "window_subtle": 37,
    "panel_soft": 38,
    "panel_subtle": 39,
    "selected_soft": 40,
    "selected_subtle": 41,
    "modal_soft": 42,
    "modal_subtle": 43,
}

# Semantic role -> (palette group, palette key). This is a view, not a theme:
# every colour value still comes from themes/<id>/colors.toml.
PALETTE_ROLES: dict[str, tuple[str, str]] = {
    "bg": ("background", "primary"),
    "surface": ("surface", "primary"),
    "modal_bg": ("surface", "secondary"),
    "selection_bg": ("selection", "background"),
    "fg": ("foreground", "primary"),
    "muted": ("foreground", "muted"),
    "accent": ("accent", "primary"),
    "accent_bright": ("accent", "secondary"),
    "soft": ("foreground", "secondary"),
    "subtle": ("border", "active"),
    "border": ("border", "inactive"),
    "border_active": ("border", "active"),
    "selection_fg": ("selection", "foreground"),
    "error": ("status", "error"),
    "warn": ("status", "warning"),
    "info": ("status", "info"),
}

# Curses pair -> (foreground role, background role).
PAIR_ROLES: dict[str, tuple[str, str]] = {
    "base": ("fg", "bg"),
    "muted": ("muted", "bg"),
    "green": ("accent", "bg"),
    "green_bright": ("accent_bright", "bg"),
    "border": ("border", "bg"),
    "selected": ("selection_fg", "selection_bg"),
    "selected_green": ("accent", "selection_bg"),
    "tab_active": ("bg", "accent"),
    "tab_inactive": ("muted", "bg"),
    "panel": ("fg", "surface"),
    "panel_muted": ("muted", "surface"),
    "panel_green": ("accent", "surface"),
    "error": ("error", "bg"),
    "warn": ("warn", "bg"),
    "info": ("info", "bg"),
    "modal": ("fg", "modal_bg"),
    "modal_border": ("border_active", "modal_bg"),
    "modal_muted": ("muted", "modal_bg"),
    "selected_muted": ("muted", "selection_bg"),
    "modal_warn": ("warn", "modal_bg"),
    "modal_error": ("error", "modal_bg"),
    "panel_border": ("border", "surface"),
    "green_dim": ("border_active", "bg"),
    "selected_info": ("info", "selection_bg"),
    "modal_green": ("accent", "modal_bg"),
    # Framed terminal window. The background role is curses' default colour
    # (-1), so the active theme's real terminal background shows through
    # instead of an opaque charcoal approximation.
    "window": ("fg", "transparent"),
    "window_muted": ("muted", "transparent"),
    "window_accent": ("accent", "transparent"),
    "window_border": ("border", "transparent"),
    "window_active": ("border_active", "transparent"),
    "window_info": ("info", "transparent"),
    "window_warn": ("warn", "transparent"),
    "panel_info": ("info", "surface"),
    "panel_warn": ("warn", "surface"),
    # Refined hierarchy for the redesigned shell. `soft` is readable secondary
    # text and `subtle` is a cool tertiary tone taken from the active border
    # colour, so both remain part of the selected theme rather than a local
    # palette. `muted` stays available for deliberately quiet decoration.
    "window_soft": ("soft", "transparent"),
    "window_subtle": ("subtle", "transparent"),
    "panel_soft": ("soft", "surface"),
    "panel_subtle": ("subtle", "surface"),
    "selected_soft": ("soft", "selection_bg"),
    "selected_subtle": ("subtle", "selection_bg"),
    "modal_soft": ("soft", "modal_bg"),
    "modal_subtle": ("subtle", "modal_bg"),
    "danger": ("bg", "error"),
}

_ENGINE_MISSING = object()
_engine_cache: Any = None
_signature: tuple | None = None
_roles: dict[str, Any] = {}
_theme_name = "terminal-default"
_theme_source = "fallback"


def _theme_engine() -> Any | None:
    """Import the theme-system engine once, without applying any theme."""

    global _engine_cache
    if _engine_cache is None:
        if not THEME_ENGINE.is_file():
            _engine_cache = _ENGINE_MISSING
        else:
            try:
                spec = importlib.util.spec_from_file_location(
                    "znertia_theme_system_engine", THEME_ENGINE
                )
                if spec is None or spec.loader is None:
                    raise ImportError("no loader for theme-engine.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                _engine_cache = module
            except Exception:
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
        "modal_bg": curses.COLOR_BLACK,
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
    try:
        theme_id = engine.read_theme_id() or (themes[0] if themes else None)
        if not theme_id:
            raise ValueError("no theme id available")
        doc = engine.load_palette(theme_id)
        roles = _roles_from_palette(doc["palette"])
        roles["transparent"] = -1
        name = str(doc.get("metadata", {}).get("name", theme_id))
        sig = ("theme-system", theme_id, _file_signature((USER_THEME_ROOT / "themes" / theme_id / "colors.toml" if (USER_THEME_ROOT / "themes" / theme_id / "colors.toml").is_file() else THEME_ROOT / "themes" / theme_id / "colors.toml")))
        return sig, roles, name, "theme-system"
    except Exception:
        pass

    for theme_id in themes:
        try:
            doc = engine.load_palette(theme_id)
            roles = _roles_from_palette(doc["palette"])
            roles["transparent"] = -1
            name = str(doc.get("metadata", {}).get("name", theme_id))
            sig = (
                "theme-system-fallback",
                theme_id,
                _file_signature((USER_THEME_ROOT / "themes" / theme_id / "colors.toml" if (USER_THEME_ROOT / "themes" / theme_id / "colors.toml").is_file() else THEME_ROOT / "themes" / theme_id / "colors.toml")),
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

    global _signature, _roles, _theme_name, _theme_source
    curses.start_color()
    try:
        curses.use_default_colors()
    except curses.error:
        pass
    _signature, _roles, _theme_name, _theme_source = _snapshot()
    _apply_pairs(_roles)


def refresh_if_changed() -> bool:
    """Rebind pairs if the active theme changed. Returns True on change."""

    global _signature, _roles, _theme_name, _theme_source
    snapshot = _snapshot()
    if snapshot[0] == _signature:
        return False
    _signature, _roles, _theme_name, _theme_source = snapshot
    _apply_pairs(_roles)
    return True


def current_theme() -> str:
    return _theme_name


def theme_source() -> str:
    return _theme_source


def describe() -> str:
    return f"{_theme_name} ({_theme_source})"


def attr(name: str, *flags: int) -> int:
    value = curses.color_pair(PAIR_IDS.get(name, 1))
    for flag in flags:
        value |= flag
    return value


def bold(name: str) -> int:
    return attr(name, curses.A_BOLD)


def dim(name: str) -> int:
    return attr(name, curses.A_DIM)
