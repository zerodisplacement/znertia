"""Declarative system-layer planning and application.

The system layer owns root files (helper, polkit policy, systemd units, APT
source list, installed source tree). It is planned from a verified target
revision checkout and applied under an explicit root so unit tests can run
against a temporary directory.

Drift policy:

* ``override`` files: a direct user edit that differs from the last deployed
  hash is copied to ``/var/lib/znertia/overrides/<relative path>`` and the
  managed target is then written. Every preserved override is reported.
* ``structural`` files: a direct edit stops the whole update before any file
  is written. The original is kept, a copy is saved under
  ``/var/lib/znertia/conflicts/<timestamp>/`` and each conflict is listed.
* ``package`` trees: owned package-like files are updated with a backup of
  any differing copy; they never block on drift.
"""

from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping

MANIFEST_PATH = Path(__file__).resolve().parent / "system-manifest.toml"
SCHEMA_VERSION = 1
STRATEGIES = frozenset({"override", "structural", "package"})


class SystemLayerError(RuntimeError):
    def __init__(self, message: str, *, conflicts: Iterable["SystemChange"] = ()) -> None:
        super().__init__(message)
        self.message = message
        self.conflicts = list(conflicts)


@dataclass(frozen=True)
class SystemEntry:
    live: str
    source: str
    kind: str = "file"  # file | symlink
    target: str = ""
    strategy: str = "override"
    mode: int = 0o644
    component: str = ""
    services: tuple[str, ...] = ()


@dataclass
class SystemChange:
    live: str
    source: str
    kind: str
    strategy: str
    component: str
    mode: int
    action: str  # create | update | unchanged | conflict
    content: bytes | None = None
    target: str = ""
    sha256: str = ""
    override_path: str = ""
    backup_path: str = ""
    services: tuple[str, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "live": self.live,
            "source": self.source,
            "kind": self.kind,
            "strategy": self.strategy,
            "component": self.component,
            "mode": f"{self.mode:04o}",
            "action": self.action,
            "sha256": self.sha256,
            "target": self.target,
            "override_path": self.override_path,
            "backup_path": self.backup_path,
            "services": list(self.services),
            "reason": self.reason,
        }


@dataclass
class SystemPlan:
    changes: list[SystemChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    manifest_version: str = ""

    @property
    def conflicts(self) -> list[SystemChange]:
        return [change for change in self.changes if change.action == "conflict"]

    @property
    def material(self) -> list[SystemChange]:
        return [change for change in self.changes if change.action in {"create", "update"}]

    @property
    def unchanged(self) -> list[SystemChange]:
        return [change for change in self.changes if change.action == "unchanged"]

    @property
    def affected_services(self) -> list[str]:
        return sorted(
            {
                service
                for change in self.material
                for service in change.services
                if service
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "changes": [change.to_dict() for change in self.changes],
            "material": [change.to_dict() for change in self.material],
            "unchanged": len(self.unchanged),
            "conflicts": [change.to_dict() for change in self.conflicts],
            "warnings": list(self.warnings),
        }


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def atomic_write_bytes(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp = Path(temporary)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        temp.unlink(missing_ok=True)
        raise


def _safe_relative_source(value: object, *, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise SystemLayerError(f"{where}: source must be a non-empty relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise SystemLayerError(f"{where}: unsafe source path {value!r}")
    return value


def _safe_live(value: object, *, where: str) -> str:
    if not isinstance(value, str) or not value.startswith("/"):
        raise SystemLayerError(f"{where}: live path must be absolute")
    path = PurePosixPath(value)
    if ".." in path.parts or "\x00" in value:
        raise SystemLayerError(f"{where}: unsafe live path {value!r}")
    return str(path)


def _parse_mode(value: object, *, where: str) -> int:
    if value is None:
        return 0o644
    if isinstance(value, int):
        mode = value
    elif isinstance(value, str):
        try:
            mode = int(value, 8)
        except ValueError as exc:
            raise SystemLayerError(f"{where}: invalid mode {value!r}") from exc
    else:
        raise SystemLayerError(f"{where}: invalid mode {value!r}")
    if mode < 0 or mode > 0o7777:
        raise SystemLayerError(f"{where}: mode out of range")
    return mode


def _excluded(relative: str, patterns: Iterable[str]) -> bool:
    path = PurePosixPath(relative)
    for pattern in patterns:
        if pattern.startswith("/"):
            if fnmatch.fnmatch(relative, pattern.lstrip("/")):
                return True
        elif any(fnmatch.fnmatch(part, pattern) for part in path.parts):
            return True
    return False


def load_manifest(
    repo_root: Path, manifest_path: Path | None = None
) -> tuple[str, list[SystemEntry]]:
    repo_root = Path(repo_root)
    if manifest_path is None:
        manifest_path = repo_root / "deploy" / "system-manifest.toml"
    try:
        raw = manifest_path.read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
    except FileNotFoundError as exc:
        raise SystemLayerError(f"system manifest missing: {manifest_path}") from exc
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise SystemLayerError(f"cannot read system manifest {manifest_path}: {exc}") from exc
    if data.get("schema_version") != SCHEMA_VERSION:
        raise SystemLayerError("unsupported system manifest schema_version")
    entries: list[SystemEntry] = []
    seen_live: set[str] = set()

    for index, item in enumerate(data.get("files", [])):
        where = f"files[{index}]"
        if not isinstance(item, dict):
            raise SystemLayerError(f"{where}: entry must be a table")
        live = _safe_live(item.get("live"), where=where)
        source = _safe_relative_source(item.get("source"), where=where)
        kind = str(item.get("kind", "file") or "file")
        if kind not in {"file", "symlink"}:
            raise SystemLayerError(f"{where}: unsupported kind {kind!r}")
        strategy = str(item.get("strategy", "override") or "override")
        if strategy not in STRATEGIES:
            raise SystemLayerError(f"{where}: unsupported strategy {strategy!r}")
        target = ""
        if kind == "symlink":
            target = _safe_live(item.get("target"), where=where)
        mode = _parse_mode(item.get("mode"), where=where)
        services = item.get("services", [])
        if not isinstance(services, list) or not all(isinstance(s, str) and s for s in services):
            raise SystemLayerError(f"{where}: services must be a list of unit names")
        if live in seen_live:
            raise SystemLayerError(f"{where}: duplicate live path {live}")
        seen_live.add(live)
        entries.append(
            SystemEntry(
                live=live,
                source=source,
                kind=kind,
                target=target,
                strategy=strategy,
                mode=mode,
                component=str(item.get("component", "") or ""),
                services=tuple(services),
            )
        )

    for index, item in enumerate(data.get("trees", [])):
        where = f"trees[{index}]"
        if not isinstance(item, dict):
            raise SystemLayerError(f"{where}: entry must be a table")
        live = _safe_live(item.get("live"), where=where)
        source = _safe_relative_source(item.get("source"), where=where)
        strategy = str(item.get("strategy", "structural") or "structural")
        if strategy not in STRATEGIES:
            raise SystemLayerError(f"{where}: unsupported strategy {strategy!r}")
        excludes = item.get("exclude", [])
        if not isinstance(excludes, list) or not all(isinstance(x, str) and x for x in excludes):
            raise SystemLayerError(f"{where}: exclude must be a list of patterns")
        component = str(item.get("component", "") or "")
        tree_source = (repo_root / source).resolve()
        try:
            tree_source.relative_to(repo_root.resolve())
        except ValueError as exc:
            raise SystemLayerError(f"{where}: source tree escapes revision") from exc
        if not tree_source.is_dir():
            raise SystemLayerError(f"{where}: source tree missing: {source}")
        for path in sorted(tree_source.rglob("*")):
            relative = path.relative_to(tree_source).as_posix()
            if _excluded(relative, excludes):
                continue
            if path.is_symlink():
                try:
                    link_target = os.readlink(path)
                except OSError:
                    continue
                live_path = PurePosixPath(live) / relative
                if str(live_path) in seen_live:
                    raise SystemLayerError(f"{where}: duplicate live path {live_path}")
                seen_live.add(str(live_path))
                entries.append(
                    SystemEntry(
                        live=str(live_path),
                        source=(PurePosixPath(source) / relative).as_posix(),
                        kind="symlink",
                        target=link_target,
                        strategy=strategy,
                        mode=0o777,
                        component=component,
                    )
                )
                continue
            if not path.is_file():
                continue
            live_path = PurePosixPath(live) / relative
            if str(live_path) in seen_live:
                raise SystemLayerError(f"{where}: duplicate live path {live_path}")
            seen_live.add(str(live_path))
            mode = stat.S_IMODE(path.stat().st_mode) or 0o644
            entries.append(
                SystemEntry(
                    live=str(live_path),
                    source=(PurePosixPath(source) / relative).as_posix(),
                    kind="file",
                    strategy=strategy,
                    mode=mode,
                    component=component,
                )
            )
    return str(data.get("manifest_version", "") or ""), entries


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"schema_version": SCHEMA_VERSION, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemLayerError(f"cannot read system state {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise SystemLayerError(f"unsupported system state file {path}")
    if not isinstance(data.get("files"), dict):
        raise SystemLayerError(f"malformed system state file {path}")
    return data


def save_state(path: Path, state: Mapping[str, Any]) -> None:
    payload = json.dumps(state, indent=2, sort_keys=True)
    atomic_write_bytes(path, (payload + "\n").encode("utf-8"), 0o600)


def _live_path(live_root: Path, live_abs: str) -> Path:
    return Path(live_root) / live_abs.lstrip("/")


def _rooted_path(root: Path, absolute: str) -> Path:
    return Path(root) / absolute.lstrip("/")


def _read_live(path: Path) -> tuple[str, bytes | str | None]:
    if path.is_symlink():
        try:
            return "symlink", os.readlink(path)
        except OSError:
            return "unreadable", None
    if not path.exists():
        return "missing", None
    if path.is_dir():
        return "directory", None
    if path.is_file():
        try:
            return "file", path.read_bytes()
        except OSError:
            return "unreadable", None
    return "special", None


def _matches(entry: SystemEntry, content: bytes | None, target: str, live_path: Path) -> bool:
    kind, observed = _read_live(live_path)
    if entry.kind == "symlink":
        return kind == "symlink" and observed == target
    if kind != "file" or content is None:
        return False
    return observed == content and stat.S_IMODE(live_path.stat().st_mode) == entry.mode


def plan_system(
    repo_root: Path,
    *,
    live_root: Path = Path("/"),
    state_path: Path | None = None,
    overrides_dir: Path | None = None,
    backups_dir: Path | None = None,
    manifest_path: Path | None = None,
    timestamp: str = "",
    entries: Iterable[SystemEntry] | None = None,
) -> SystemPlan:
    """Read-only plan for updating the system layer from ``repo_root``."""

    repo_root = Path(repo_root)
    live_root = Path(live_root)
    state_file = Path(state_path) if state_path is not None else _rooted_path(live_root, "/var/lib/znertia/system-state.json")
    override_root = (
        Path(overrides_dir)
        if overrides_dir is not None
        else _rooted_path(live_root, "/var/lib/znertia/overrides")
    )
    backup_root = (
        Path(backups_dir)
        if backups_dir is not None
        else _rooted_path(live_root, "/var/lib/znertia/backups/system")
    )
    stamp = timestamp or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest_version, loaded = (
        load_manifest(repo_root, manifest_path) if entries is None else ("", list(entries))
    )
    state = load_state(state_file)
    owned = state["files"]
    plan = SystemPlan(manifest_version=manifest_version)

    for entry in loaded:
        source_path = repo_root / entry.source
        if entry.kind == "file":
            if not source_path.is_file() or source_path.is_symlink():
                raise SystemLayerError(f"managed system source missing: {entry.source}")
            content = source_path.read_bytes()
            target = ""
            digest = _sha256(content)
        else:
            if not source_path.exists() and not source_path.is_symlink():
                raise SystemLayerError(f"managed system source missing: {entry.source}")
            content = None
            target = entry.target
            digest = _sha256(f"symlink:{target}".encode("utf-8"))
        live_path = _live_path(live_root, entry.live)
        if _matches(entry, content, target, live_path):
            plan.changes.append(
                SystemChange(
                    live=entry.live,
                    source=entry.source,
                    kind=entry.kind,
                    strategy=entry.strategy,
                    component=entry.component,
                    mode=entry.mode,
                    action="unchanged",
                    content=content,
                    target=target,
                    sha256=digest,
                    services=entry.services,
                    reason="content already matches",
                )
            )
            continue

        kind, observed = _read_live(live_path)
        create = kind == "missing"
        if create:
            plan.changes.append(
                SystemChange(
                    live=entry.live,
                    source=entry.source,
                    kind=entry.kind,
                    strategy=entry.strategy,
                    component=entry.component,
                    mode=entry.mode,
                    action="create",
                    content=content,
                    target=target,
                    sha256=digest,
                    services=entry.services,
                    reason="new managed system file",
                )
            )
            continue

        previous = owned.get(entry.live)
        previous_sha = str(previous.get("sha256", "")) if isinstance(previous, Mapping) else ""
        observed_sha = ""
        if kind == "file" and isinstance(observed, bytes):
            observed_sha = _sha256(observed)
        elif kind == "symlink" and isinstance(observed, str):
            observed_sha = _sha256(f"symlink:{observed}".encode("utf-8"))
        drifted = (
            (bool(previous_sha) and observed_sha != previous_sha)
            or (not previous_sha and observed_sha != digest)
        )

        if entry.strategy == "structural" and (drifted or previous_sha == ""):
            backup = _rooted_path(backup_root, f"{stamp}/{entry.live.lstrip('/')}")
            plan.changes.append(
                SystemChange(
                    live=entry.live,
                    source=entry.source,
                    kind=entry.kind,
                    strategy=entry.strategy,
                    component=entry.component,
                    mode=entry.mode,
                    action="conflict",
                    content=content,
                    target=target,
                    sha256=digest,
                    backup_path=str(backup),
                    services=entry.services,
                    reason=(
                        "structural system file differs from the managed target "
                        f"({kind}); original file preserved"
                    ),
                )
            )
            plan.warnings.append(f"conflict at {entry.live}: original preserved")
            continue

        if entry.strategy == "override":
            override_path = ""
            if drifted or kind in {"directory", "special", "unreadable"}:
                if kind in {"directory", "special", "unreadable"}:
                    plan.changes.append(
                        SystemChange(
                            live=entry.live,
                            source=entry.source,
                            kind=entry.kind,
                            strategy=entry.strategy,
                            component=entry.component,
                            mode=entry.mode,
                            action="conflict",
                            content=content,
                            target=target,
                            sha256=digest,
                            backup_path=str(
                                _rooted_path(
                                    backup_root,
                                    f"{stamp}/{entry.live.lstrip('/')}",
                                )
                            ),
                            services=entry.services,
                            reason=f"{kind} at managed override path; original preserved",
                        )
                    )
                    plan.warnings.append(f"conflict at {entry.live}: not a regular file")
                    continue
                if kind == "file" and isinstance(observed, bytes):
                    override_file = _rooted_path(override_root, entry.live.lstrip("/"))
                    override_path = str(override_file)
                    # Record the desired override payload in memory; it is
                    # written by apply_system before the managed file changes.
                    plan.changes.append(
                        SystemChange(
                            live=entry.live,
                            source=entry.source,
                            kind=entry.kind,
                            strategy=entry.strategy,
                            component=entry.component,
                            mode=entry.mode,
                            action="update",
                            content=content,
                            target=target,
                            sha256=digest,
                            override_path=override_path,
                            services=entry.services,
                            reason=(
                                "user edit preserved as override "
                                f"({override_file}); managed file updated"
                            ),
                        )
                    )
                    plan.warnings.append(
                        f"{entry.live}: user edit preserved as override {override_file}"
                    )
                    continue
                # Symlink observed where a regular file is managed: preserve as
                # a conflict rather than silently deleting the link.
                plan.changes.append(
                    SystemChange(
                        live=entry.live,
                        source=entry.source,
                        kind=entry.kind,
                        strategy=entry.strategy,
                        component=entry.component,
                        mode=entry.mode,
                        action="conflict",
                        content=content,
                        target=target,
                        sha256=digest,
                        backup_path=str(
                            _rooted_path(backup_root, f"{stamp}/{entry.live.lstrip('/')}")
                        ),
                        services=entry.services,
                        reason="symlink at managed file path; original preserved",
                    )
                )
                plan.warnings.append(f"conflict at {entry.live}: symlink at managed file path")
                continue
            plan.changes.append(
                SystemChange(
                    live=entry.live,
                    source=entry.source,
                    kind=entry.kind,
                    strategy=entry.strategy,
                    component=entry.component,
                    mode=entry.mode,
                    action="update",
                    content=content,
                    target=target,
                    sha256=digest,
                    override_path=override_path,
                    services=entry.services,
                    reason="managed file changed in source",
                )
            )
            continue

        # package strategy: back up any differing copy, then update.
        backup_path = ""
        if kind == "file" and isinstance(observed, bytes):
            backup_path = str(
                _rooted_path(backup_root, f"{stamp}/{entry.live.lstrip('/')}")
            )
            plan.warnings.append(
                f"{entry.live}: differed from managed package file; backup will be saved at {backup_path}"
            )
        elif kind == "symlink" and isinstance(observed, str):
            backup_path = str(
                _rooted_path(backup_root, f"{stamp}/{entry.live.lstrip('/')}")
            )
        elif kind != "missing":
            plan.changes.append(
                SystemChange(
                    live=entry.live,
                    source=entry.source,
                    kind=entry.kind,
                    strategy=entry.strategy,
                    component=entry.component,
                    mode=entry.mode,
                    action="conflict",
                    content=content,
                    target=target,
                    sha256=digest,
                    backup_path=str(
                        _rooted_path(backup_root, f"{stamp}/{entry.live.lstrip('/')}")
                    ),
                    services=entry.services,
                    reason=f"{kind} at managed package path; original preserved",
                )
            )
            plan.warnings.append(f"conflict at {entry.live}: not a regular file")
            continue
        plan.changes.append(
            SystemChange(
                live=entry.live,
                source=entry.source,
                kind=entry.kind,
                strategy=entry.strategy,
                component=entry.component,
                mode=entry.mode,
                action="update",
                content=content,
                target=target,
                sha256=digest,
                backup_path=backup_path,
                services=entry.services,
                reason="managed package file updated",
            )
        )
    return plan


def record_conflicts(
    plan: SystemPlan,
    *,
    live_root: Path = Path("/"),
    conflict_root: Path | None = None,
    timestamp: str = "",
) -> list[dict[str, str]]:
    """Save copies of conflicting originals without modifying live files."""

    if not plan.conflicts:
        return []
    live_root = Path(live_root)
    root = (
        Path(conflict_root)
        if conflict_root is not None
        else _rooted_path(live_root, "/var/lib/znertia/conflicts")
    )
    stamp = timestamp or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    recorded: list[dict[str, str]] = []
    for change in plan.conflicts:
        source = _live_path(live_root, change.live)
        destination = _rooted_path(root, f"{stamp}/{change.live.lstrip('/')}")
        kind, observed = _read_live(source)
        if kind == "file" and isinstance(observed, bytes):
            atomic_write_bytes(destination, observed, 0o600)
            recorded.append(
                {
                    "live": change.live,
                    "backup": str(destination),
                    "reason": change.reason,
                }
            )
        elif kind == "symlink" and isinstance(observed, str):
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                destination.unlink()
            except FileNotFoundError:
                pass
            os.symlink(observed, destination)
            recorded.append(
                {
                    "live": change.live,
                    "backup": str(destination),
                    "reason": change.reason,
                }
            )
        else:
            recorded.append(
                {
                    "live": change.live,
                    "backup": "",
                    "reason": change.reason,
                }
            )
    return recorded


def snapshot_live_files(
    plan: SystemPlan,
    *,
    live_root: Path = Path("/"),
    snapshot_dir: Path,
    state_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Copy live files that ``apply_system`` may change, for crash recovery."""

    live_root = Path(live_root)
    snapshot_dir = Path(snapshot_dir)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    paths = [change.live for change in plan.material]
    seen: set[str] = set()
    index = 0
    for live in paths:
        if live in seen:
            continue
        seen.add(live)
        source = _live_path(live_root, live)
        kind, observed = _read_live(source)
        entry: dict[str, Any] = {"path": live, "kind": kind, "mode": 0}
        if kind == "file" and isinstance(observed, bytes):
            backup = snapshot_dir / f"file-{index:04d}"
            atomic_write_bytes(backup, observed, 0o600)
            entry["backup"] = str(backup)
            entry["mode"] = stat.S_IMODE(source.stat().st_mode)
        elif kind == "symlink" and isinstance(observed, str):
            entry["target"] = observed
        entries.append(entry)
        index += 1
    if state_path is not None:
        state_file = Path(state_path)
        if state_file.is_file():
            backup = snapshot_dir / "system-state.json"
            atomic_write_bytes(backup, state_file.read_bytes(), 0o600)
            entries.append(
                {
                    "path": "@state",
                    "kind": "file",
                    "backup": str(backup),
                    "mode": stat.S_IMODE(state_file.stat().st_mode),
                }
            )
    return entries


def restore_live_files(
    entries: Iterable[Mapping[str, Any]],
    *,
    live_root: Path = Path("/"),
    state_path: Path | None = None,
) -> None:
    live_root = Path(live_root)
    for entry in reversed(list(entries)):
        live = str(entry.get("path", "") or "")
        kind = str(entry.get("kind", "missing") or "missing")
        if live == "@state" and state_path is not None:
            target = Path(state_path)
            if kind == "missing":
                target.unlink(missing_ok=True)
                continue
        elif live.startswith("/"):
            target = _live_path(live_root, live)
        else:
            continue
        if target.is_symlink() or target.is_file():
            target.unlink(missing_ok=True)
        elif target.is_dir():
            shutil.rmtree(target)
        if kind == "missing":
            continue
        if kind == "file":
            backup = Path(str(entry.get("backup", "")))
            if not backup.is_file():
                raise SystemLayerError(f"system snapshot backup missing: {backup}")
            atomic_write_bytes(target, backup.read_bytes(), int(entry.get("mode", 0o644)))
        elif kind == "symlink":
            target.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(str(entry.get("target", "")), target)


def apply_system(
    plan: SystemPlan,
    *,
    live_root: Path = Path("/"),
    state_path: Path | None = None,
    timestamp: str = "",
) -> dict[str, Any]:
    live_root = Path(live_root)
    if plan.conflicts:
        live_list = ", ".join(change.live for change in plan.conflicts[:5])
        raise SystemLayerError(
            f"system layer conflicts; no files were changed: {live_list}",
            conflicts=plan.conflicts,
        )
    state_file = (
        Path(state_path)
        if state_path is not None
        else _rooted_path(live_root, "/var/lib/znertia/system-state.json")
    )
    state = load_state(state_file)
    owned = dict(state.get("files", {}))
    changed: list[str] = []
    written_overrides: list[str] = []
    written_backups: list[str] = []
    stamp = timestamp or _now()

    for change in plan.material:
        target = _live_path(live_root, change.live)
        if change.override_path:
            # override_path is an absolute host path under live_root.
            override_target = Path(change.override_path)
            kind, observed = _read_live(target)
            if kind == "file" and isinstance(observed, bytes):
                atomic_write_bytes(override_target, observed, 0o600)
                written_overrides.append(change.live)
        if change.backup_path:
            backup = Path(change.backup_path)
            kind, observed = _read_live(target)
            if kind == "file" and isinstance(observed, bytes):
                atomic_write_bytes(backup, observed, 0o600)
                written_backups.append(change.live)
            elif kind == "symlink" and isinstance(observed, str):
                backup.parent.mkdir(parents=True, exist_ok=True)
                try:
                    backup.unlink()
                except FileNotFoundError:
                    pass
                os.symlink(observed, backup)
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            raise SystemLayerError(f"refusing to replace directory at {change.live}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if change.kind == "symlink":
            os.symlink(change.target, target)
            digest = _sha256(f"symlink:{change.target}".encode("utf-8"))
        else:
            if change.content is None:
                raise SystemLayerError(f"no content for managed file {change.live}")
            atomic_write_bytes(target, change.content, change.mode)
            digest = change.sha256 or _sha256(change.content)
        owned[change.live] = {
            "sha256": digest,
            "kind": change.kind,
            "mode": change.mode,
            "strategy": change.strategy,
            "deployed_at": stamp,
        }
        changed.append(change.live)

    state = {"schema_version": SCHEMA_VERSION, "files": owned, "updated_at": stamp}
    save_state(state_file, state)
    return {
        "changed": changed,
        "unchanged": len(plan.unchanged),
        "overrides": written_overrides,
        "backups": written_backups,
        "conflicts": [],
        "services": plan.affected_services,
        "warnings": list(plan.warnings),
    }


def seed_system_state(
    repo_root: Path,
    *,
    live_root: Path = Path("/"),
    state_path: Path | None = None,
    manifest_path: Path | None = None,
    timestamp: str = "",
) -> dict[str, Any]:
    """Record installed live hashes as the baseline for drift detection.

    Called by the installer after the system files have been written. The
    baseline records what ZNERTIA actually installed, so the first update can
    distinguish a user edit from an upstream change.
    """

    repo_root = Path(repo_root)
    live_root = Path(live_root)
    state_file = (
        Path(state_path)
        if state_path is not None
        else _rooted_path(live_root, "/var/lib/znertia/system-state.json")
    )
    _, entries = load_manifest(repo_root, manifest_path)
    stamp = timestamp or _now()
    owned: dict[str, Any] = {}
    for entry in entries:
        live_path = _live_path(live_root, entry.live)
        kind, observed = _read_live(live_path)
        if kind == "file" and isinstance(observed, bytes):
            digest = _sha256(observed)
            mode = stat.S_IMODE(live_path.stat().st_mode)
        elif kind == "symlink" and isinstance(observed, str):
            digest = _sha256(f"symlink:{observed}".encode("utf-8"))
            mode = 0o777
        else:
            continue
        owned[entry.live] = {
            "sha256": digest,
            "kind": kind,
            "mode": mode,
            "strategy": entry.strategy,
            "deployed_at": stamp,
        }
    state = {"schema_version": SCHEMA_VERSION, "files": owned, "updated_at": stamp}
    save_state(state_file, state)
    return state


__all__ = [
    "MANIFEST_PATH",
    "SCHEMA_VERSION",
    "SystemChange",
    "SystemEntry",
    "SystemLayerError",
    "SystemPlan",
    "apply_system",
    "atomic_write_bytes",
    "load_manifest",
    "load_state",
    "plan_system",
    "record_conflicts",
    "restore_live_files",
    "save_state",
    "seed_system_state",
    "snapshot_live_files",
]
