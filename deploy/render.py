"""Portable token rendering.

Source files use ``{{TOKEN}}`` placeholders for values that differ between
machines. Rendering is strict: an unknown token is an error, because silently
shipping an unreplaced placeholder into a live configuration is worse than
stopping the deploy.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Mapping

from ._system_control_core import config_home_dir

TOKEN_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")

KNOWN_TOKENS = (
    "HOME",
    "CONFIG_HOME",
    "DATA_HOME",
    "CORE_HOME",
    "STATE_HOME",
    "CACHE_HOME",
    "RUNTIME_DIR",
    "USER",
    "BACKLIGHT_DEVICE",
    "KEYBOARD_LAYOUT",
    "LOCALE",
    "SESSION_ID",
)


class TokenError(ValueError):
    """A token is unknown or has no usable value."""


def _xdg(env: Mapping[str, str], name: str, fallback: Path) -> Path:
    value = env.get(name)
    if value:
        return Path(value)
    return fallback


def detect_backlight(root: Path = Path("/")) -> str:
    directory = root / "sys" / "class" / "backlight"
    try:
        candidates = sorted(
            path.name for path in directory.iterdir() if path.is_dir()
        )
    except OSError:
        return ""
    return candidates[0] if candidates else ""


def _parse_keyboard_file(path: Path) -> str:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == "XKBLAYOUT":
            return value.strip().strip('"').strip("'")
    return ""


def detect_keyboard_layout(
    env: Mapping[str, str] | None = None,
    root: Path = Path("/"),
) -> str:
    active = env if env is not None else os.environ
    for name in ("XKB_DEFAULT_LAYOUT", "KEYBOARD_LAYOUT"):
        value = active.get(name)
        if value:
            return value
    layout = _parse_keyboard_file(root / "etc" / "default" / "keyboard")
    return layout or "us"


def detect_locale(env: Mapping[str, str] | None = None) -> str:
    active = env if env is not None else os.environ
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = active.get(name)
        if value:
            return value
    return "C.UTF-8"


def build_tokens(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    local: Mapping[str, str] | None = None,
    root: Path = Path("/"),
    session_id: str = "znertia",
) -> dict[str, str]:
    """Resolve every supported token to a deterministic string value."""

    active = dict(env if env is not None else os.environ)
    overrides = {str(key): str(value) for key, value in (local or {}).items()}

    config_home = config_home_dir(active, home=home)
    data_home = _xdg(active, "XDG_DATA_HOME", home / ".local" / "share")
    core_home = data_home / "znertia"
    state_home = _xdg(active, "XDG_STATE_HOME", home / ".local" / "state")
    cache_home = _xdg(active, "XDG_CACHE_HOME", home / ".cache")

    tokens = {
        "HOME": str(home),
        "CONFIG_HOME": str(config_home),
        "DATA_HOME": str(data_home),
        "CORE_HOME": str(core_home),
        "STATE_HOME": str(state_home),
        "CACHE_HOME": str(cache_home),
        "RUNTIME_DIR": active.get("XDG_RUNTIME_DIR")
        or f"/run/user/{os.getuid()}",
        "USER": active.get("USER") or active.get("LOGNAME") or home.name,
        "BACKLIGHT_DEVICE": detect_backlight(root),
        "KEYBOARD_LAYOUT": detect_keyboard_layout(active, root),
        "LOCALE": detect_locale(active),
        "SESSION_ID": session_id,
    }
    for key, value in overrides.items():
        if key not in tokens:
            raise TokenError(f"unknown local token override '{key}'")
        if value:
            tokens[key] = value
    return tokens


def render_text(text: str, tokens: Mapping[str, str], *, origin: str = "<text>") -> str:
    missing: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in tokens:
            missing.add(name)
            return match.group(0)
        return str(tokens[name])

    rendered = TOKEN_RE.sub(replace, text)
    if missing:
        names = ", ".join(sorted(missing))
        raise TokenError(f"{origin}: unknown token(s): {names}")
    return rendered


def render_bytes(
    data: bytes, tokens: Mapping[str, str], *, origin: str = "<bytes>"
) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TokenError(f"{origin}: cannot render non-UTF-8 source: {exc}") from exc
    return render_text(text, tokens, origin=origin).encode("utf-8")
