"""Small, conservative filesystem helpers.

Atomic writes are used for the install journal and future deployment state.
The helpers create parent directories with restrictive permissions and never
remove or overwrite a directory tree.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def ensure_dir(path: Path, *, mode: int = 0o700) -> Path:
    """Create a directory and its parents if needed."""

    path.mkdir(parents=True, exist_ok=True, mode=mode)
    return path


def atomic_write_bytes(path: Path, data: bytes, *, mode: int = 0o600) -> None:
    """Write *data* to *path* atomically with ``os.replace``."""

    ensure_dir(path.parent)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp_path = Path(temp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_text(
    path: Path,
    text: str,
    *,
    mode: int = 0o600,
    encoding: str = "utf-8",
) -> None:
    atomic_write_bytes(path, text.encode(encoding), mode=mode)


def atomic_write_json(path: Path, payload: Any, *, mode: int = 0o600) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    atomic_write_text(path, text, mode=mode)


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)
