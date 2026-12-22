"""Paths, JSON cache helpers and the installer action log."""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import tempfile
import time
from typing import Any

HOME = pathlib.Path.home()
DATA_DIR = pathlib.Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share")) / "znertia" / "znertia-installer"
CACHE_DIR = pathlib.Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "znertia-installer"
STATE_DIR = pathlib.Path(os.environ.get("XDG_STATE_HOME", HOME / ".local" / "state")) / "znertia-installer"
LOG_PATH = STATE_DIR / "installer.log"


def ensure_dirs() -> None:
    for path in (CACHE_DIR, STATE_DIR):
        path.mkdir(parents=True, exist_ok=True)


def log(message: str) -> None:
    """Append one timestamped line to the installer log. Never raises."""

    try:
        ensure_dirs()
        stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except Exception:
        pass


def load_json(name: str) -> dict[str, Any] | None:
    path = CACHE_DIR / name
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_json(name: str, data: dict[str, Any]) -> None:
    ensure_dirs()
    path = CACHE_DIR / name
    temp_name: str | None = None
    try:
        fd, temp_name = tempfile.mkstemp(prefix=f".{name}.", dir=str(CACHE_DIR))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(temp_name, path)
    except Exception as exc:
        log(f"cache write failed for {name}: {exc}")
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def cache_age(name: str) -> float | None:
    path = CACHE_DIR / name
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return None


def cache_timestamp(name: str) -> str:
    age = cache_age(name)
    if age is None:
        return "no cache"
    if age < 120:
        return "just now"
    if age < 3600:
        return f"{int(age // 60)} min ago"
    if age < 86400:
        return f"{int(age // 3600)} h ago"
    return f"{int(age // 86400)} d ago"
