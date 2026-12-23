"""Reversible deployment execution.

The engine writes only what the plan approved. Every changed path is backed up
first, files are staged as ``<name>.znertia-new`` and atomically renamed, and
any failure triggers an automatic rollback of this run.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from .manifest import PathEntry
from .plan import Action, Operation, Plan, PlanConflict

GENERATOR = Callable[[Path, PathEntry], None]
STAGING_SUFFIX = ".znertia-new"
STATE_SCHEMA_VERSION = 1


class DeployError(RuntimeError):
    """A deployment failed and was rolled back."""

    exit_code = 70


class RollbackError(DeployError):
    """A deployment failed and the automatic rollback also failed."""

    exit_code = 90


@dataclass
class ApplyResult:
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    generated: int = 0
    backup_dir: Path | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "changed": list(self.changed),
            "removed": list(self.removed),
            "unchanged": self.unchanged,
            "generated": self.generated,
            "backup_dir": None if self.backup_dir is None else str(self.backup_dir),
        }


class _FileLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def __enter__(self) -> "_FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise DeployError(
                f"another deployment holds {self.path}"
            ) from exc
        os.ftruncate(fd, 0)
        os.write(fd, f"pid={os.getpid()}\n".encode("utf-8"))
        self._fd = fd
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._fd is None:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp = Path(name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        os.chmod(path, mode)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    _atomic_write_bytes(path, text.encode("utf-8"), 0o600)


def _load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DeployError(f"cannot read deployment state {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != STATE_SCHEMA_VERSION:
        raise DeployError(f"unsupported deployment state in {path}")
    return data


def load_state(path: Path) -> dict[str, Any]:
    """Read deployment state for a later idempotent run.

    An absent state file is a valid first deploy and returns an empty mapping.
    A malformed state file is fatal: silently forgetting ownership could turn a
    managed update into an unowned conflict or, worse, an overwrite.
    """

    return _load_state(path)


def owned_mappings(
    state: Mapping[str, Any],
) -> tuple[dict[str, str], dict[str, str]]:
    files = state.get("files", {})
    links = state.get("links", {})
    if not isinstance(files, dict) or not isinstance(links, dict):
        raise DeployError("deployment state has malformed files/links ownership")
    return dict(files), dict(links)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _phase(operation: Operation) -> int:
    if operation.entry.cls in {"source", "default"}:
        return 0
    if operation.action is Action.GENERATE:
        return 1
    if operation.entry.cls == "link":
        return 2
    return 3


def ordered(plan: Plan) -> list[Operation]:
    return sorted(plan.operations, key=_phase)


class DeployEngine:
    def __init__(
        self,
        *,
        repo_root: Path,
        home: Path,
        state_path: Path,
        backup_root: Path,
        generator: GENERATOR | None = None,
        logger: Any | None = None,
        install_id: str | None = None,
        lock_path: Path | None = None,
    ) -> None:
        self.repo_root = repo_root
        self.home = home
        self.state_path = state_path
        self.backup_root = backup_root
        self.generator = generator
        self.logger = logger
        self.install_id = install_id or uuid.uuid4().hex
        self.lock_path = lock_path

    # -- public API ---------------------------------------------------------

    def apply(self, plan: Plan) -> ApplyResult:
        if plan.conflicts:
            raise PlanConflict(plan.conflicts)
        if plan.missing_sources:
            raise DeployError(
                "cannot deploy; missing source(s): " + "; ".join(plan.missing_sources)
            )
        if plan.override_errors:
            raise DeployError(
                "cannot deploy; invalid override(s): " + "; ".join(plan.override_errors)
            )

        lock_cm = _FileLock(self.lock_path) if self.lock_path else _NullLock()
        with lock_cm:
            return self._apply_locked(plan)

    def verify(self, plan: Plan) -> list[str]:
        problems: list[str] = []
        for operation in ordered(plan):
            if operation.action in {Action.SKIP, Action.SERVICE}:
                continue
            if operation.action is Action.RUNTIME:
                continue
            if operation.action is Action.GENERATE:
                if not operation.live.exists():
                    problems.append(f"generated output missing: {operation.live}")
                continue
            if operation.entry.cls == "link" and operation.target is not None:
                problems.extend(self._verify_link(operation))
                continue
            if operation.entry.cls in {"source", "default"}:
                problems.extend(self._verify_file(operation))
                continue
        problems.extend(self._verify_no_staging(plan))
        return problems

    def rollback(self) -> list[str]:
        state = _load_state(self.state_path)
        if not state:
            return []
        restored = self._restore_state(state)
        try:
            self.state_path.unlink()
        except FileNotFoundError:
            pass
        return restored

    # -- apply --------------------------------------------------------------

    def _apply_locked(self, plan: Plan) -> ApplyResult:
        previous_state = None
        if self.state_path.is_file():
            previous_state = self.state_path.read_bytes()

        backup_dir = self.backup_root / self.install_id
        backups: dict[str, dict[str, Any]] = {}
        created: list[str] = []
        applied: list[tuple[str, Operation, dict[str, Any] | None]] = []
        result = ApplyResult(backup_dir=backup_dir)

        try:
            for operation in ordered(plan):
                if operation.action in {
                    Action.UNCHANGED,
                    Action.SKIP,
                    Action.RUNTIME,
                    Action.SERVICE,
                }:
                    continue

                if operation.action is Action.GENERATE:
                    self._generate(operation)
                    applied.append(("generate", operation, None))
                    result.generated += 1
                    continue

                if operation.action not in {Action.CREATE, Action.UPDATE}:
                    continue

                live_key = str(operation.live)
                backup = backups.get(live_key)
                if backup is None:
                    backup = self._backup(operation.live, backup_dir)
                    if backup is not None:
                        backups[live_key] = backup
                    else:
                        created.append(live_key)

                if operation.entry.cls == "link" and operation.target is not None:
                    self._write_link(operation.live, operation.target)
                else:
                    self._write_file(
                        operation.live, operation.content or b"", operation.mode
                    )
                applied.append(("write", operation, backup))
                result.changed.append(live_key)

            problems = self.verify(plan)
            if problems:
                raise DeployError(
                    "post-deploy verification failed: " + "; ".join(problems)
                )

            self._save_state(plan, backups, created, result)
            result.unchanged = len(plan.unchanged())
            return result
        except BaseException:
            try:
                self._restore_applied(applied)
            except BaseException as rollback_exc:  # noqa: BLE001
                raise RollbackError(
                    f"deployment failed and rollback also failed: {rollback_exc}"
                ) from rollback_exc
            if previous_state is not None:
                _atomic_write_bytes(self.state_path, previous_state, 0o600)
            else:
                try:
                    self.state_path.unlink()
                except FileNotFoundError:
                    pass
            raise

    # -- generators and writes ---------------------------------------------

    def _generate(self, operation: Operation) -> None:
        if self.generator is None:
            raise DeployError(
                f"no generator configured for {operation.entry.live}; "
                "generated output cannot be produced"
            )
        self._log("info", f"generate {operation.entry.component} -> {operation.live}")
        self.generator(operation.live, operation.entry)

    def _write_file(self, path: Path, data: bytes, mode: int) -> None:
        self._log("info", f"write {path}")
        staging = path.with_name(path.name + STAGING_SUFFIX)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            os.fchmod(fd, mode)
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(staging, path)
            os.chmod(path, mode)
        except BaseException:
            if fd >= 0:
                os.close(fd)
            try:
                staging.unlink()
            except OSError:
                pass
            raise

    def _write_link(self, path: Path, target: Path) -> None:
        self._log("info", f"link {path} -> {target}")
        staging = path.with_name(path.name + STAGING_SUFFIX)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            staging.unlink()
        except FileNotFoundError:
            pass
        try:
            os.symlink(str(target), staging)
            os.replace(staging, path)
        except BaseException:
            try:
                staging.unlink()
            except OSError:
                pass
            raise

    # -- backup and restore -------------------------------------------------

    def _relative(self, path: Path) -> Path:
        try:
            return path.relative_to(self.home)
        except ValueError:
            return Path("_absolute") / path.relative_to("/")

    def _backup(self, live: Path, backup_dir: Path) -> dict[str, Any] | None:
        if not live.exists() and not live.is_symlink():
            return None
        destination = backup_dir / self._relative(live)
        if live.is_symlink():
            return {"kind": "symlink", "target": os.readlink(live)}
        if live.is_file():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(live, destination)
            return {
                "kind": "file",
                "path": str(destination),
                "mode": f"{live.stat().st_mode & 0o777:04o}",
            }
        if live.is_dir():
            if destination.exists() or destination.is_symlink():
                self._remove_path(destination)
            shutil.copytree(live, destination, symlinks=True)
            return {"kind": "directory", "path": str(destination)}
        return {"kind": "unknown"}

    def _restore_applied(
        self, applied: list[tuple[str, Operation, dict[str, Any] | None]]
    ) -> None:
        for kind, operation, backup in reversed(applied):
            if kind == "generate":
                # Generated output is disposable; a later run regenerates it.
                continue
            self._restore_one(operation.live, backup, remove_if_missing=True)

    def _restore_state(self, state: Mapping[str, Any]) -> list[str]:
        restored: list[str] = []
        backups = state.get("backups")
        if isinstance(backups, dict):
            for live_str, info in reversed(list(backups.items())):
                if isinstance(info, dict):
                    self._restore_one(Path(live_str), info, remove_if_missing=False)
                    restored.append(live_str)
        created = state.get("created")
        if isinstance(created, list):
            for live_str in reversed(created):
                path = Path(live_str)
                self._remove_path(path)
                self._remove_staging(path)
                restored.append(live_str)
        return restored

    def _restore_one(
        self,
        live: Path,
        backup: Mapping[str, Any] | None,
        *,
        remove_if_missing: bool,
    ) -> None:
        self._remove_staging(live)
        if not backup:
            if remove_if_missing:
                self._remove_path(live)
            return

        kind = backup.get("kind")
        if kind == "file":
            source = Path(str(backup["path"]))
            live.parent.mkdir(parents=True, exist_ok=True)
            self._remove_path(live)
            shutil.copy2(source, live)
        elif kind == "symlink":
            live.parent.mkdir(parents=True, exist_ok=True)
            self._remove_path(live)
            os.symlink(str(backup["target"]), live)
        elif kind == "directory":
            source = Path(str(backup["path"]))
            if not source.is_dir():
                raise RollbackError(f"backup directory is missing: {source}")
            self._remove_path(live)
            live.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, live, symlinks=True)
        else:
            raise RollbackError(f"cannot restore unknown backup kind {kind!r}")

    @staticmethod
    def _remove_path(path: Path) -> None:
        try:
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
        except FileNotFoundError:
            pass

    def _remove_staging(self, path: Path) -> None:
        staging = path.with_name(path.name + STAGING_SUFFIX)
        try:
            if staging.is_symlink() or staging.is_file():
                staging.unlink()
        except FileNotFoundError:
            pass

    # -- state --------------------------------------------------------------

    def _save_state(
        self,
        plan: Plan,
        backups: Mapping[str, dict[str, Any]],
        created: list[str],
        result: ApplyResult,
    ) -> None:
        files: dict[str, dict[str, Any]] = {}
        links: dict[str, str] = {}
        generated: list[str] = []

        for operation in plan.operations:
            if operation.entry.cls in {"source", "default"} and operation.action in {
                Action.CREATE,
                Action.UPDATE,
                Action.UNCHANGED,
            }:
                files[str(operation.live)] = {
                    "sha256": operation.sha256,
                    "mode": f"{operation.mode:04o}",
                    "component": operation.entry.component,
                    "repo": operation.entry.repo,
                    "class": operation.entry.cls,
                }
            elif operation.entry.cls == "link" and operation.target is not None:
                if operation.action in {
                    Action.CREATE,
                    Action.UPDATE,
                    Action.UNCHANGED,
                }:
                    links[str(operation.live)] = str(operation.target)
            elif operation.action is Action.GENERATE:
                generated.append(str(operation.live))

        payload = {
            "schema_version": STATE_SCHEMA_VERSION,
            "project": "znertia",
            "install_id": self.install_id,
            "manifest_version": plan.manifest_version,
            "status": "deployed",
            "deployed_at": _now(),
            "files": files,
            "links": links,
            "generated": generated,
            "backups": dict(backups),
            "created": list(created),
        }
        self.logger_state(payload)
        _atomic_write_json(self.state_path, payload)

    def logger_state(self, payload: Mapping[str, Any]) -> None:
        self._log(
            "info",
            f"state {self.state_path} "
            f"({len(payload.get('files', {}))} files, "
            f"{len(payload.get('links', {}))} links)",
        )

    # -- verification -------------------------------------------------------

    def _verify_file(self, operation: Operation) -> list[str]:
        path = operation.live
        if path.is_symlink() or not path.is_file():
            return [f"expected regular file missing: {path}"]
        if operation.content is None:
            return []
        try:
            current = path.read_bytes()
        except OSError as exc:
            return [f"cannot read {path}: {exc}"]
        if _sha256_bytes(current) != _sha256_bytes(operation.content):
            return [f"content drift: {path}"]
        return []

    def _verify_link(self, operation: Operation) -> list[str]:
        path = operation.live
        target = operation.target
        problems: list[str] = []
        if not path.is_symlink():
            problems.append(f"expected symlink missing: {path}")
            return problems
        assert target is not None
        if os.path.realpath(path) != os.path.realpath(target):
            problems.append(f"symlink drift: {path} -> {os.readlink(path)}")
        if not (target.exists() or target.is_symlink()):
            problems.append(f"symlink target missing: {target}")
        return problems

    def _verify_no_staging(self, plan: Plan) -> list[str]:
        problems: list[str] = []
        for operation in plan.operations:
            if operation.action not in {Action.CREATE, Action.UPDATE}:
                continue
            staging = operation.live.with_name(
                operation.live.name + STAGING_SUFFIX
            )
            if staging.exists() or staging.is_symlink():
                problems.append(f"staging file left behind: {staging}")
        return problems

    # -- logging ------------------------------------------------------------

    def _log(self, level: str, message: str) -> None:
        if self.logger is None:
            return
        method = getattr(self.logger, level, None)
        if callable(method):
            method(message)


class _NullLock:
    def __enter__(self) -> "_NullLock":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None
