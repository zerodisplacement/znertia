"""Versioned, declarative, idempotent system migrations.

Migrations live in the target revision's ``migrations/`` directory as TOML
files. They are *declarative*: the privileged helper interprets a small fixed
set of safe actions instead of executing arbitrary scripts from the target
revision as root.

Each migration id is recorded in ``/var/lib/znertia/migrations.json`` only
after every action succeeds. Re-running a partly applied migration is safe
because every action is idempotent. A previously applied migration whose file
checksum changed is rejected (migration history is immutable; add a new id).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping

SCHEMA_VERSION = 1
MIGRATION_ID_RE = __import__("re").compile(r"^[a-z0-9][a-z0-9._-]{2,80}$")
ACTION_TYPES = frozenset({"ensure_dir", "write_file", "ensure_symlink"})


class MigrationError(RuntimeError):
    def __init__(self, message: str, *, migration_id: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.migration_id = migration_id


@dataclass
class Migration:
    id: str
    description: str
    actions: list[dict[str, Any]]
    checksum: str
    source: Path

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "actions": self.actions,
            "checksum": self.checksum,
        }


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _safe_relative(value: object, *, where: str, migration_id: str) -> PurePosixPath:
    if not isinstance(value, str) or not value:
        raise MigrationError(f"{where}: path must be a non-empty string", migration_id=migration_id)
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\x00" in value:
        raise MigrationError(
            f"{where}: unsafe relative path {value!r}", migration_id=migration_id
        )
    return path


def _safe_absolute(value: object, *, where: str, migration_id: str) -> str:
    if not isinstance(value, str) or not value.startswith("/"):
        raise MigrationError(
            f"{where}: path must be absolute", migration_id=migration_id
        )
    path = PurePosixPath(value)
    if ".." in path.parts or "\x00" in value:
        raise MigrationError(f"{where}: unsafe path {value!r}", migration_id=migration_id)
    return str(path)


def _mode(value: object, *, default: int, where: str, migration_id: str) -> int:
    if value is None:
        return default
    if isinstance(value, int):
        mode = value
    elif isinstance(value, str):
        try:
            mode = int(value, 8)
        except ValueError as exc:
            raise MigrationError(
                f"{where}: invalid octal mode {value!r}", migration_id=migration_id
            ) from exc
    else:
        raise MigrationError(f"{where}: invalid mode {value!r}", migration_id=migration_id)
    if mode < 0 or mode > 0o7777:
        raise MigrationError(f"{where}: mode out of range", migration_id=migration_id)
    return mode


def _validate_actions(
    raw_actions: object, *, migration_dir: Path, migration_id: str
) -> list[dict[str, Any]]:
    if not isinstance(raw_actions, list) or not raw_actions:
        raise MigrationError(
            f"migration {migration_id} must declare at least one action",
            migration_id=migration_id,
        )
    actions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_actions):
        where = f"migration {migration_id} action {index}"
        if not isinstance(raw, dict):
            raise MigrationError(f"{where}: action must be a table", migration_id=migration_id)
        kind = raw.get("type")
        if kind not in ACTION_TYPES:
            raise MigrationError(
                f"{where}: unsupported action type {kind!r}", migration_id=migration_id
            )
        if kind == "ensure_dir":
            action = {
                "type": kind,
                "path": _safe_absolute(raw.get("path"), where=where, migration_id=migration_id),
                "mode": _mode(raw.get("mode"), default=0o755, where=where, migration_id=migration_id),
            }
        elif kind == "write_file":
            path = _safe_absolute(raw.get("path"), where=where, migration_id=migration_id)
            source = _safe_relative(raw.get("source"), where=where, migration_id=migration_id)
            source_path = (migration_dir / source).resolve()
            try:
                source_path.relative_to(migration_dir.resolve())
            except ValueError as exc:
                raise MigrationError(
                    f"{where}: source escapes migration directory",
                    migration_id=migration_id,
                ) from exc
            if not source_path.is_file():
                raise MigrationError(
                    f"{where}: migration source file missing: {source}",
                    migration_id=migration_id,
                )
            data = source_path.read_bytes()
            action = {
                "type": kind,
                "path": path,
                "content": data.decode("utf-8"),
                "sha256": hashlib.sha256(data).hexdigest(),
                "mode": _mode(raw.get("mode"), default=0o644, where=where, migration_id=migration_id),
                "backup": bool(raw.get("backup", True)),
            }
        else:  # ensure_symlink
            action = {
                "type": kind,
                "path": _safe_absolute(raw.get("path"), where=where, migration_id=migration_id),
                "target": _safe_absolute(raw.get("target"), where=where, migration_id=migration_id),
            }
        actions.append(action)
    return actions


def discover_migrations(repo_root: Path) -> list[Migration]:
    directory = Path(repo_root) / "migrations"
    if not directory.is_dir():
        return []
    migrations: list[Migration] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.toml")):
        try:
            raw_bytes = path.read_bytes()
            data = tomllib.loads(raw_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise MigrationError(f"cannot read migration {path.name}: {exc}") from exc
        if data.get("schema_version") != SCHEMA_VERSION:
            raise MigrationError(
                f"migration {path.name} has unsupported schema_version {data.get('schema_version')!r}"
            )
        entries = data.get("migration")
        if not isinstance(entries, list) or not entries:
            raise MigrationError(f"migration file {path.name} has no [[migration]] entries")
        for entry in entries:
            if not isinstance(entry, dict):
                raise MigrationError(f"migration file {path.name} has a non-table entry")
            migration_id = entry.get("id")
            if not isinstance(migration_id, str) or not MIGRATION_ID_RE.fullmatch(migration_id):
                raise MigrationError(
                    f"migration file {path.name} has invalid id {migration_id!r}"
                )
            if migration_id in seen:
                raise MigrationError(f"duplicate migration id {migration_id!r}")
            seen.add(migration_id)
            description = entry.get("description")
            if not isinstance(description, str) or not description.strip():
                raise MigrationError(f"migration {migration_id} needs a description")
            actions = _validate_actions(
                entry.get("actions"), migration_dir=directory, migration_id=migration_id
            )
            checksum = hashlib.sha256(
                json.dumps(
                    {"id": migration_id, "description": description, "actions": actions},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            migrations.append(
                Migration(
                    id=migration_id,
                    description=description.strip(),
                    actions=actions,
                    checksum=checksum,
                    source=path,
                )
            )
    migrations.sort(key=lambda item: item.id)
    return migrations


def load_marker(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"schema_version": SCHEMA_VERSION, "applied": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MigrationError(f"cannot read migration marker {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise MigrationError(f"unsupported migration marker in {path}")
    applied = data.get("applied")
    if not isinstance(applied, dict):
        raise MigrationError(f"malformed migration marker in {path}")
    return data


def _save_marker(path: Path, marker: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            json.dump(marker, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        Path(temp).unlink(missing_ok=True)
        raise


def _target(root: Path, absolute: str) -> Path:
    relative = absolute.lstrip("/")
    target = root / relative if relative else root
    # Resolve parent symlinks without requiring the target to exist.
    parent = target.parent.resolve() if target.parent.exists() else target.parent
    resolved_root = root.resolve()
    if parent != resolved_root and resolved_root not in parent.parents:
        raise MigrationError(f"migration path escapes root: {absolute}")
    return target


def _apply_action(
    action: Mapping[str, Any],
    *,
    root: Path,
    backup_dir: Path,
    migration_id: str,
) -> dict[str, Any]:
    kind = action["type"]
    target = _target(root, str(action["path"]))
    changed = False
    if kind == "ensure_dir":
        mode = int(action["mode"])
        if target.is_symlink():
            raise MigrationError(
                f"migration {migration_id}: symlink where directory expected: {action['path']}",
                migration_id=migration_id,
            )
        if not target.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            changed = True
        current_mode = target.stat().st_mode & 0o7777
        if current_mode != mode:
            os.chmod(target, mode)
            changed = True
        return {"type": kind, "path": action["path"], "changed": changed}

    if kind == "ensure_symlink":
        desired = str(action["target"])
        if target.is_symlink() and os.readlink(target) == desired:
            return {"type": kind, "path": action["path"], "changed": False}
        if target.exists() and target.is_dir() and not target.is_symlink():
            raise MigrationError(
                f"migration {migration_id}: directory at symlink path {action['path']}",
                migration_id=migration_id,
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.exists():
            target.unlink()
        target.symlink_to(desired)
        return {"type": kind, "path": action["path"], "changed": True, "target": desired}

    content = str(action["content"]).encode("utf-8")
    mode = int(action["mode"])
    if target.is_symlink() or (target.exists() and target.is_dir()):
        raise MigrationError(
            f"migration {migration_id}: cannot write file over special path {action['path']}",
            migration_id=migration_id,
        )
    if target.is_file():
        if target.read_bytes() == content and (target.stat().st_mode & 0o777) == mode:
            return {"type": kind, "path": action["path"], "changed": False}
        if action.get("backup", True):
            backup_dir.mkdir(parents=True, exist_ok=True)
            name = hashlib.sha256(str(action["path"]).encode("utf-8")).hexdigest()[:16]
            backup = backup_dir / name
            if not backup.exists():
                shutil.copy2(target, backup)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    temp_path = Path(temp)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        temp_path.unlink(missing_ok=True)
        raise
    return {"type": kind, "path": action["path"], "changed": True, "sha256": action["sha256"]}


def run_migrations(
    repo_root: Path,
    *,
    root: Path = Path("/"),
    marker_path: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Apply pending migrations under ``root``; safe to repeat after crashes."""

    root = Path(root)
    progress = on_progress or (lambda _message: None)
    marker_file = Path(marker_path) if marker_path is not None else root / "var/lib/znertia/migrations.json"
    backup_dir = root / "var/lib/znertia/backups/migrations"
    migrations = discover_migrations(repo_root)
    marker = load_marker(marker_file)
    applied = dict(marker.get("applied", {}))
    results: list[dict[str, Any]] = []

    for migration in migrations:
        previous = applied.get(migration.id)
        if isinstance(previous, dict):
            recorded = str(previous.get("checksum", "") or "")
            if recorded and recorded != migration.checksum:
                raise MigrationError(
                    f"previously applied migration {migration.id} changed; add a new migration id instead",
                    migration_id=migration.id,
                )
            results.append({"id": migration.id, "status": "already-applied"})
            continue
        progress(f"Migration {migration.id}: {migration.description}")
        action_results = []
        for action in migration.actions:
            action_results.append(
                _apply_action(
                    action,
                    root=root,
                    backup_dir=backup_dir,
                    migration_id=migration.id,
                )
            )
        applied[migration.id] = {
            "applied_at": _now(),
            "checksum": migration.checksum,
            "description": migration.description,
        }
        marker = {"schema_version": SCHEMA_VERSION, "applied": applied}
        _save_marker(marker_file, marker)
        results.append(
            {
                "id": migration.id,
                "status": "applied",
                "actions": action_results,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "applied": [item["id"] for item in results if item["status"] == "applied"],
        "results": results,
    }


__all__ = [
    "Migration",
    "MigrationError",
    "SCHEMA_VERSION",
    "discover_migrations",
    "load_marker",
    "run_migrations",
]
