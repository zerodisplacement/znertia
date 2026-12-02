"""Install journal and lock handling.

The journal records stage progress so an interrupted installation can be
inspected and resumed. It is written atomically and contains no secrets.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .lib.errors import LockBusyError, ValidationError
from .lib.fs import atomic_write_json, ensure_dir, read_json


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


@dataclass
class Journal:
    path: Path
    install_id: str
    channel: str
    version: str
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    status: str = "in-progress"
    stages: dict[str, dict[str, Any]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    recovery: str | None = None

    @classmethod
    def create(
        cls,
        path: Path,
        *,
        channel: str,
        version: str,
        install_id: str | None = None,
    ) -> "Journal":
        return cls(
            path=path,
            install_id=install_id or uuid.uuid4().hex,
            channel=channel,
            version=version,
        )

    @classmethod
    def load(cls, path: Path) -> "Journal":
        try:
            data = read_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            raise ValidationError(f"cannot read install journal {path}: {exc}") from exc
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            raise ValidationError(f"unsupported install journal in {path}")
        try:
            return cls(
                path=path,
                install_id=str(data["install_id"]),
                channel=str(data["channel"]),
                version=str(data["version"]),
                created_at=str(data["created_at"]),
                updated_at=str(data["updated_at"]),
                status=str(data["status"]),
                stages=dict(data.get("stages", {})),
                warnings=list(data.get("warnings", [])),
                recovery=data.get("recovery"),
            )
        except (KeyError, TypeError) as exc:
            raise ValidationError(f"malformed install journal {path}: {exc}") from exc

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "install_id": self.install_id,
            "channel": self.channel,
            "version": self.version,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "status": self.status,
            "stages": self.stages,
            "warnings": self.warnings,
            "recovery": self.recovery,
        }

    def save(self) -> None:
        self.updated_at = utc_now()
        atomic_write_json(self.path, self.to_dict())

    def stage_started(self, name: str) -> None:
        self.stages[name] = {
            "status": "running",
            "started_at": utc_now(),
            "finished_at": None,
            "detail": None,
        }
        self.save()

    def stage_finished(self, name: str, status: str, detail: str | None = None) -> None:
        record = self.stages.setdefault(name, {})
        record.update(
            {
                "status": status,
                "finished_at": utc_now(),
                "detail": detail,
            }
        )
        record.setdefault("started_at", utc_now())
        self.stages[name] = record
        self.save()

    def add_warning(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)
            self.save()

    def finish(self, status: str, *, recovery: str | None = None) -> None:
        self.status = status
        self.recovery = recovery
        self.save()


class InstallLock:
    """Exclusive, non-blocking install lock.

    The lock file is intentionally left in place after release. Removing it
    would race with another process opening the same path. ``flock`` is tied to
    the open file description, so a crashed process releases it automatically.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def __enter__(self) -> "InstallLock":
        ensure_dir(self.path.parent)
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as exc:
            raise LockBusyError(f"cannot open install lock {self.path}: {exc}") from exc

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            owner = self._read_owner(fd)
            os.close(fd)
            detail = f" ({owner})" if owner else ""
            raise LockBusyError(
                f"another installer instance holds {self.path}{detail}",
                hint="wait for it to finish, or inspect and remove a stale lock only after confirming no installer is running",
            ) from exc
        except OSError:
            os.close(fd)
            raise

        os.ftruncate(fd, 0)
        os.write(fd, f"pid={os.getpid()}\n".encode("utf-8"))
        os.fsync(fd)
        self._fd = fd
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if self._fd is None:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None

    @staticmethod
    def _read_owner(fd: int) -> str:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            data = os.read(fd, 512).decode("utf-8", errors="replace").strip()
            return data.replace("\n", ", ")
        except OSError:
            return ""
