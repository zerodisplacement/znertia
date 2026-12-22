"""Desktop notifications through the existing Mako D-Bus service."""

from __future__ import annotations

import shutil
import subprocess

from .cache import log


def available() -> bool:
    return shutil.which("gdbus") is not None


def send(summary: str, body: str, timeout_ms: int = 5000) -> bool:
    """Send a notification without adding a libnotify dependency."""

    if not available():
        log(f"notification unavailable: {summary} - {body}")
        return False

    argv = [
        "gdbus",
        "call",
        "--session",
        "--dest",
        "org.freedesktop.Notifications",
        "--object-path",
        "/org/freedesktop/Notifications",
        "--method",
        "org.freedesktop.Notifications.Notify",
        "ZNERTIA Software",
        "0",
        "",
        summary,
        body,
        "[]",
        "{}",
        str(timeout_ms),
    ]
    try:
        result = subprocess.run(
            argv,
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if result.returncode != 0:
            log(f"notification failed: {result.stderr.strip()[:300]}")
            return False
        return True
    except Exception as exc:
        log(f"notification failed: {exc}")
        return False
