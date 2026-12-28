"""Incremental ZNERTIA updates on top of the existing deployment engine.

The update engine deliberately keeps repository acquisition separate from
rendering. It fetches only the configured GitHub repository's selected channel
(``main`` by default, or ``develop``) into a temporary checkout, reuses
:func:`deploy.plan_deploy`, and
applies only :class:`~deploy.engine.DeployEngine` operations that are actually
needed. User checkouts, unrelated files, overrides, and rendered user state are
never reset, cleaned, stashed, or overwritten.

A small transaction journal plus snapshots covers interruptions that prevent
in-process rollback. The existing DeployEngine remains responsible for atomic
writes, ownership checks, backups, generated output, validation hooks, and
in-process rollback.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

from .engine import (
    Action,
    DeployEngine,
    DeployError,
    RollbackError as DeployRollbackError,
    _FileLock,
)
from .engine import Operation, Plan
from .plan import PlanConflict
from .privileged import HELPER_PATH, HelperClient, PrivilegedError, helper_available
from installer.stages.deploy import plan_deploy

REPO_URL = "https://github.com/zerodisplacement/znertia.git"
CHANNELS = ("main", "develop")
DEFAULT_CHANNEL = "main"
REPO_REF = DEFAULT_CHANNEL
REPO_NAME = "zerodisplacement/znertia"
SCHEMA_VERSION = 1
STATE_NAME = "update-state.json"
TRANSACTION_NAME = "update-transaction.json"
HISTORY_LIMIT = 50

_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")

Progress = Callable[[str], None]
Validator = Callable[..., Any]

_MATERIAL_ACTIONS = frozenset({Action.CREATE, Action.UPDATE})
_NOOP_PROGRESS: Progress = lambda _message: None


class UpdateError(RuntimeError):
    """Concise user-facing update failure."""

    def __init__(self, message: str, *, hint: str = "", recovery: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.recovery = recovery or hint or "No changes were applied. Run CHECK FOR UPDATES again."


class UpdateConflict(UpdateError):
    """A safe deployment plan could not be produced."""


class UpdateRollbackError(UpdateError):
    """Rollback or interrupted-update recovery failed."""


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _short(revision: str | None, length: int = 12) -> str:
    value = (revision or "").strip()
    if not value:
        return "unknown"
    return value[:length]


def _atomic_write_bytes(path: Path, data: bytes, mode: int = 0o600) -> None:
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
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    _atomic_write_bytes(path, text.encode("utf-8"), 0o600)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UpdateError(f"cannot read update state {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise UpdateError(f"unsupported update state in {path}")
    return data


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_PAGER": "cat",
            "PAGER": "cat",
            "LC_ALL": "C",
            "LANG": "C",
        }
    )
    return env


def _first_line(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:500]
    return fallback


def _git_result(
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *argv],
            cwd=str(cwd) if cwd is not None else None,
            env=_git_env(),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise UpdateError("required command not found: git", hint="install git and retry") from exc
    except subprocess.TimeoutExpired as exc:
        raise UpdateError(f"git {argv[0] if argv else 'command'} timed out") from exc


def _git(argv: list[str], *, cwd: Path | None = None, timeout: float = 30.0) -> str:
    result = _git_result(argv, cwd=cwd, timeout=timeout)
    if result.returncode != 0:
        operation = argv[0] if argv else "command"
        detail = _first_line(result.stderr, _first_line(result.stdout, f"exit {result.returncode}"))
        raise UpdateError(f"git {operation} failed: {detail}")
    return result.stdout


def _repo_url_allowed(repo_url: str, *, allow_local_remote: bool) -> bool:
    if allow_local_remote:
        return True
    allowed = {REPO_URL, REPO_URL.removesuffix(".git")}
    return repo_url in allowed


def _validate_remote_ref(ref: str) -> None:
    if ref not in CHANNELS:
        raise UpdateError(
            f"unsupported update channel {ref!r}; expected one of {', '.join(CHANNELS)}",
            hint=f"select a supported channel ({', '.join(CHANNELS)})",
        )
    if not _SAFE_REF_RE.fullmatch(ref) or ref.startswith("-") or ".." in ref:
        raise UpdateError("invalid update channel")


def _remote_revision(repo_url: str, ref: str) -> str:
    _validate_remote_ref(ref)
    query = f"refs/heads/{ref}"
    result = _git_result(["ls-remote", repo_url, query], timeout=45.0)
    if result.returncode != 0:
        detail = _first_line(result.stderr, _first_line(result.stdout, f"exit {result.returncode}"))
        raise UpdateError(f"remote unavailable: {detail}", hint="check network, repository access, and the selected channel")
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        raise UpdateError(
            f"remote reference {query} was not found in {repo_url}",
            hint=f"verify repository zerodisplacement/znertia and channel {ref!r}",
        )
    fields = lines[0].split()
    if len(fields) < 2:
        raise UpdateError("malformed output from git ls-remote")
    revision, found_ref = fields[0], fields[1]
    if not _SHA_RE.fullmatch(revision):
        raise UpdateError(f"invalid revision returned for remote reference {query}")
    if found_ref != query:
        raise UpdateError(f"remote returned unexpected reference {found_ref!r}; expected {query!r}")
    return revision.lower()


@contextmanager
def _checkout(repo_url: str, ref: str, revision: str) -> Iterator[Path]:
    _validate_remote_ref(ref)
    if not _SHA_RE.fullmatch(revision):
        raise UpdateError(f"invalid intended revision {revision!r}")
    with tempfile.TemporaryDirectory(prefix="znertia-update-") as tmp:
        checkout = Path(tmp) / "checkout"
        try:
            _git(
                ["clone", "--single-branch", "--branch", ref, repo_url, str(checkout)],
                timeout=120.0,
            )
            cloned_origin = _git(["remote", "get-url", "origin"], cwd=checkout).strip()
            if cloned_origin != repo_url:
                raise UpdateError(
                    f"cloned repository origin mismatch: {cloned_origin!r}; expected {repo_url!r}"
                )
            _git(["checkout", "--detach", revision], cwd=checkout, timeout=30.0)
            verified = _git(["rev-parse", "HEAD"], cwd=checkout).strip().lower()
            if verified != revision.lower():
                raise UpdateError(
                    f"intended revision verification failed: got {verified or 'unknown'}, expected {revision}"
                )
        except Exception as exc:
            if isinstance(exc, UpdateError):
                raise
            raise UpdateError(f"cannot prepare verified checkout: {exc}") from exc
        yield checkout


@dataclass
class UpdateCheck:
    installed_revision: str
    available_revision: str
    status: str
    checked_at: str
    last_successful_update: str = ""
    channel: str = DEFAULT_CHANNEL
    repo_url: str = REPO_URL
    repo_name: str = REPO_NAME
    changelog: list[str] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)
    changed_components: list[str] = field(default_factory=list)
    unchanged_count: int = 0
    conflicts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    recovery: str = ""

    @property
    def update_available(self) -> bool:
        return self.status == "update_available" or bool(
            self.available_revision
            and self.installed_revision != self.available_revision
            and self.status == "conflict"
        )

    @property
    def can_apply(self) -> bool:
        return self.status == "update_available"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["update_available"] = self.update_available
        data["can_apply"] = self.can_apply
        return data


@dataclass
class UpdateResult:
    ok: bool
    status: str
    previous_revision: str
    installed_revision: str
    target_revision: str
    changed: list[str] = field(default_factory=list)
    unchanged: int = 0
    changed_components: list[str] = field(default_factory=list)
    backup_dir: str = ""
    validation: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    message: str = ""
    recovery: str = ""
    timestamp: str = field(default_factory=_now)
    packages_updated: int = 0
    package_changes: dict[str, Any] = field(default_factory=dict)
    snapshot_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SnapshotEntry:
    path: str
    kind: str
    backup: str = ""
    target: str = ""
    mode: int = 0o644

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SnapshotEntry":
        return cls(
            path=str(data.get("path", "")),
            kind=str(data.get("kind", "missing")),
            backup=str(data.get("backup", "")),
            target=str(data.get("target", "")),
            mode=int(data.get("mode", 0o644) or 0o644),
        )


def _remove_path(path: Path) -> None:
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    except FileNotFoundError:
        pass


def _snapshot_paths(paths: Iterable[Path], snapshot_dir: Path) -> list[SnapshotEntry]:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    unique = sorted({Path(p) for p in paths}, key=lambda p: str(p))
    entries: list[SnapshotEntry] = []
    for index, path in enumerate(unique):
        path_key = str(path)
        if not path.exists() and not path.is_symlink():
            entries.append(SnapshotEntry(path=path_key, kind="missing"))
            continue
        if path.is_symlink():
            entries.append(
                SnapshotEntry(path=path_key, kind="symlink", target=os.readlink(path))
            )
            continue
        if path.is_file():
            backup = snapshot_dir / f"payload-{index:04d}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup)
            entries.append(
                SnapshotEntry(
                    path=path_key,
                    kind="file",
                    backup=str(backup),
                    mode=path.stat().st_mode & 0o777,
                )
            )
            continue
        if path.is_dir():
            backup = snapshot_dir / f"payload-{index:04d}"
            if backup.exists() or backup.is_symlink():
                _remove_path(backup)
            shutil.copytree(path, backup, symlinks=True)
            entries.append(SnapshotEntry(path=path_key, kind="directory", backup=str(backup)))
            continue
        raise UpdateError(f"cannot snapshot special file: {path}")
    return entries


def _restore_snapshot(entries: Iterable[SnapshotEntry | Mapping[str, Any]]) -> None:
    parsed = [
        item if isinstance(item, SnapshotEntry) else SnapshotEntry.from_dict(item)
        for item in entries
    ]
    for entry in reversed(parsed):
        if not entry.path:
            raise UpdateRollbackError("transaction snapshot has an empty path")
        path = Path(entry.path)
        _remove_path(path)
        kind = entry.kind
        if kind == "missing":
            pass
        elif kind == "symlink":
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(entry.target, path)
        elif kind == "file":
            source = Path(entry.backup)
            if not source.is_file():
                raise UpdateRollbackError(f"backup file is missing: {source}")
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, path)
            os.chmod(path, entry.mode or 0o644)
        elif kind == "directory":
            source = Path(entry.backup)
            if not source.is_dir():
                raise UpdateRollbackError(f"backup directory is missing: {source}")
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, path, symlinks=True)
        else:
            raise UpdateRollbackError(f"unknown snapshot kind {kind!r}")


def _operation_label(operation: Operation) -> str:
    action = operation.action.value
    try:
        live = str(operation.live)
    except Exception:
        live = operation.live
    return f"{action}: {live}" + (f" ({operation.reason})" if operation.reason else "")


def _material_changes(plan: Plan) -> list[Operation]:
    return [operation for operation in plan.operations if operation.action in _MATERIAL_ACTIONS]


def _conflict_lines(plan: Plan) -> list[str]:
    return [_operation_label(operation) for operation in plan.conflicts]


def _component_names(operations: Iterable[Operation]) -> list[str]:
    return sorted({operation.entry.component for operation in operations if operation.entry.component})


def _relative_display(path: Path, home: Path) -> str:
    try:
        return "~/" + str(path.relative_to(home))
    except ValueError:
        return str(path)


def _changelog(checkout: Path, revision: str, *, max_entries: int = 10) -> list[str]:
    result = _git_result(
        ["log", "--format=%h %s", f"--max-count={max_entries}", revision],
        cwd=checkout,
        timeout=15.0,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _condense(lines: list[str], limit: int) -> list[str]:
    return [line[:240] for line in lines[:limit]]


class UpdateEngine:
    """Check and apply verified remote channel revisions."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        home: Path | None = None,
        state_dir: Path | None = None,
        repo_url: str = REPO_URL,
        remote_ref: str | None = None,
        session_id: str = "znertia",
        theme: str | None = None,
        env: Mapping[str, str] | None = None,
        local_path: Path | None = None,
        validator: Validator | None = None,
        generator: Callable[[Path, Any], None] | None = None,
        allow_local_remote: bool = False,
        privileged: Any | None = None,
        use_helper: bool | None = None,
        helper_client_factory: Callable[[], Any] | None = None,
        runtime_installer: Callable[..., Any] | None = None,
        install_marker: Path | None = None,
    ) -> None:
        self.repo_root = Path(repo_root) if repo_root is not None else Path.cwd()
        self.home = Path(home) if home is not None else Path.home()
        if state_dir is not None:
            self.state_dir = Path(state_dir)
        else:
            xdg_state = (os.environ if env is None else env).get(
                "XDG_STATE_HOME", str(self.home / ".local" / "state")
            )
            self.state_dir = Path(xdg_state) / "znertia"
        self.repo_url = repo_url
        self.session_id = session_id
        self.theme = theme or self._current_theme()
        self.env = dict(os.environ if env is None else env)
        self.local_path = local_path
        self.validator = validator
        self.generator = generator
        self.allow_local_remote = allow_local_remote
        self.runtime_installer = runtime_installer
        self.use_helper = False
        self.privileged: Any | None = None
        if privileged is not None:
            self.privileged = privileged
            self.use_helper = True
        elif use_helper is True:
            if helper_client_factory is not None:
                self.privileged = helper_client_factory()
                self.use_helper = True
            elif helper_available():
                self.privileged = HelperClient()
                self.use_helper = True
            else:
                raise UpdateError(
                    "privileged update helper is not installed; cannot perform a system update",
                    recovery="Repair the ZNERTIA update support files or reinstall from a current ISO.",
                )
        elif use_helper is False:
            self.use_helper = False
        else:
            marker = (
                Path(install_marker)
                if install_marker is not None
                else Path("/var/lib/znertia/install.json")
            )
            installed_marker = False
            try:
                installed_marker = marker.is_file()
            except PermissionError:
                # /var/lib/znertia is root-owned 0700 on installed systems.
                # An unprivileged TUI process cannot stat inside it; the
                # permission denial itself proves the installer-owned state
                # directory exists, so treat the system as installed and let
                # the Polkit/sudo helper perform root-side checks.
                installed_marker = True
            except OSError:
                installed_marker = False
            if not allow_local_remote and installed_marker:
                if helper_client_factory is not None:
                    self.privileged = helper_client_factory()
                    self.use_helper = True
                elif helper_available():
                    self.privileged = HelperClient()
                    self.use_helper = True
                else:
                    raise UpdateError(
                        "installed system requires the privileged update helper, but it is missing",
                        recovery="Reinstall or repair /usr/libexec/znertia-update-helper, then retry.",
                    )
        self.state_path = self.state_dir / STATE_NAME
        self.transaction_path = self.state_dir / TRANSACTION_NAME
        self.deploy_state_path, self.backup_root, self.deploy_lock_path = self._deploy_paths()

        if remote_ref is None:
            saved_state = self._load_state()
            channel = str(saved_state.get("channel") or "").strip().lower()
            if not channel:
                # Pre-refactor/legacy state could track exactly one channel in
                # installed_revisions without a flat channel key. Prefer that
                # recorded channel instead of falling back to main and probing
                # a branch the machine was never installed from.
                revisions = saved_state.get("installed_revisions")
                if isinstance(revisions, Mapping):
                    recorded = [
                        name
                        for name in CHANNELS
                        if _SHA_RE.fullmatch(str(revisions.get(name, "") or ""))
                    ]
                    if len(recorded) == 1:
                        channel = recorded[0]
            if not channel:
                channel = DEFAULT_CHANNEL
        else:
            channel = remote_ref
        channel = channel.strip().lower()
        _validate_remote_ref(channel)
        self.remote_ref = channel
        if not _repo_url_allowed(repo_url, allow_local_remote=allow_local_remote):
            raise UpdateError(
                f"untrusted remote repository {repo_url!r}; expected {REPO_URL!r}",
                hint="ZNERTIA updates only fetch zerodisplacement/znertia",
            )
        self.state_dir.mkdir(parents=True, exist_ok=True)

    @property
    def channel(self) -> str:
        """Currently selected update channel (``main`` or ``develop``)."""

        return self.remote_ref

    def set_channel(self, channel: str) -> str:
        """Persist a channel selection without checking or applying anything."""

        value = (channel or "").strip().lower()
        _validate_remote_ref(value)
        old_channel = self.remote_ref
        old_revision = self._installed_revision()
        state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        revisions = self._revisions_with(state, old_channel, old_revision)
        if revisions:
            state["installed_revisions"] = revisions
        self.remote_ref = value
        state["channel"] = value
        state["installed_revision"] = revisions.get(value, "")
        state["available_revision"] = ""
        state["last_result"] = "channel_changed"
        self._save_state(state)
        return value

    def _deploy_paths(self) -> tuple[Path, Path, Path]:
        return (
            self.state_dir / "deploy-state.json",
            self.state_dir / "backups",
            self.state_dir / "deploy.lock",
        )

    def _current_theme(self) -> str:
        # Current layout: ~/.local/state/znertia/theme/state/current-theme.
        # Keep the legacy ~/.config path as a read-only fallback for older
        # installations so updates do not silently regenerate Nord output.
        candidates = (
            self.state_dir / "theme" / "state" / "current-theme",
            self.home / ".local" / "state" / "znertia" / "theme" / "state" / "current-theme",
            self.home / ".config" / "theme-system" / "state" / "current-theme",
        )
        for path in candidates:
            try:
                value = path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if value in {"nord", "everforest", "darknight"}:
                return value
        return "nord"

    def _load_state(self) -> dict[str, Any]:
        state = _read_json(self.state_path)
        if state and state.get("schema_version") != SCHEMA_VERSION:
            raise UpdateError(f"unsupported update state schema in {self.state_path}")
        return state

    def _install_marker(self) -> dict[str, Any]:
        """Read the root-owned install markers if readable; unprivileged callers may get {}."""
        try:
            data = json.loads(
                Path("/var/lib/znertia/install.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_state(self, state: Mapping[str, Any]) -> None:
        payload = dict(state)
        revisions = payload.get("installed_revisions")
        if not isinstance(revisions, Mapping):
            revisions = {}
            flat = str(payload.get("installed_revision", "") or "")
            if _SHA_RE.fullmatch(flat):
                # Legacy flat state predates per-channel tracking and was
                # tracked from develop unless a channel was recorded.
                origin = str(payload.get("channel", "") or "").strip().lower()
                if origin not in CHANNELS:
                    origin = "develop"
                revisions[origin] = flat.lower()
            if revisions:
                payload["installed_revisions"] = dict(revisions)
        payload["installed_revision"] = str(dict(revisions).get(self.remote_ref, "") or "")
        payload["channel"] = self.remote_ref
        _atomic_write_json(self.state_path, payload)

    def _revisions_with(
        self, state: Mapping[str, Any], channel: str, revision: str
    ) -> dict[str, str]:
        raw = state.get("installed_revisions")
        revisions = {str(key): str(value) for key, value in raw.items()} if isinstance(raw, Mapping) else {}
        if revision:
            revisions[channel] = revision
        else:
            revisions.pop(channel, None)
        return revisions

    def installed_revision(self) -> str:
        """Return the verified revision recorded by update history or checkout."""

        return self._installed_revision()

    def last_successful_update(self) -> str:
        """Return the last successful update timestamp, if any."""

        return self._last_successful_update()

    def _installed_revision(self) -> str:
        state = self._load_state()
        revisions = state.get("installed_revisions")
        if isinstance(revisions, Mapping):
            revision = str(revisions.get(self.remote_ref, "") or "")
            if _SHA_RE.fullmatch(revision):
                return revision.lower()
            # Per-channel map is authoritative; never fall back to the flat
            # mirror, which belongs to whichever channel was last selected.
            revisions = None
            revision = ""
            state = {"installed_revision": revision}
        revision = str(state.get("installed_revision", "") or "")
        if _SHA_RE.fullmatch(revision):
            recorded_channel = str(state.get("channel", "") or "")
            # Legacy state predates channel selection; those revisions were
            # tracked from develop. Never attribute them to stable main.
            if recorded_channel == self.remote_ref or (
                not recorded_channel and self.remote_ref == "develop"
            ):
                return revision.lower()
        # During development a checkout revision is useful when no update has
        # been recorded for the selected channel. Installed deployment itself
        # remains authoritative, and only a checkout on the selected branch is
        # evidence for that channel.
        checkout = self.repo_root
        if (checkout / ".git").exists():
            branch = _git_result(
                ["symbolic-ref", "--quiet", "--short", "HEAD"], cwd=checkout, timeout=5.0
            )
            if branch.returncode == 0 and branch.stdout.strip() == self.remote_ref:
                result = _git_result(["rev-parse", "HEAD"], cwd=checkout, timeout=5.0)
                if result.returncode == 0:
                    candidate = result.stdout.strip().lower()
                    if _SHA_RE.fullmatch(candidate):
                        return candidate
        return ""

    def _last_successful_update(self) -> str:
        return str(self._load_state().get("last_successful_update", "") or "")

    def _default_local_profile(self) -> Path:
        config_home = Path(self.env.get("XDG_CONFIG_HOME", str(self.home / ".config")))
        if not config_home.is_absolute():
            config_home = self.home / ".config"
        return config_home / "znertia" / "local.toml"

    def _plan(self, checkout: Path) -> tuple[Plan, dict[str, str]]:
        plan, tokens = plan_deploy(
            repo_root=checkout,
            home=self.home,
            state_dir=self.state_dir,
            session_id=self.session_id,
            env=self.env,
            local_path=self.local_path or self._default_local_profile(),
        )
        return plan, tokens

    def _fatal_lines(self, plan: Plan) -> list[str]:
        return (
            _conflict_lines(plan)
            + [f"missing source: {item}" for item in plan.missing_sources]
            + [f"invalid override: {item}" for item in plan.override_errors]
        )

    # -- privileged helper orchestration ----------------------------------

    def _helper_client(self) -> Any:
        if not self.use_helper or self.privileged is None:
            raise UpdateError("privileged update helper is not enabled for this update engine")
        return self.privileged

    def _helper_call(
        self,
        verb: str,
        *,
        on_progress: Progress | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        client = self._helper_client()
        method = getattr(client, verb, None)
        if method is None:
            raise UpdateError(f"privileged update helper does not implement {verb!r}")
        if on_progress is not None:
            try:
                payload = method(on_progress=on_progress, **kwargs)
            except TypeError as exc:
                if "on_progress" not in str(exc):
                    raise
                payload = method(**kwargs)
        else:
            payload = method(**kwargs)
        if not isinstance(payload, Mapping):
            raise UpdateError(f"privileged update helper returned malformed {verb!r} result")
        return dict(payload)

    def _raise_privileged(self, exc: PrivilegedError, *, context: str = "") -> None:
        code = str(getattr(exc, "code", "") or "")
        message = str(getattr(exc, "message", "") or str(exc))
        recovery = str(getattr(exc, "recovery", "") or "")
        conflicts = getattr(exc, "conflicts", [])
        detail = message
        if isinstance(conflicts, list) and conflicts:
            parts: list[str] = []
            for item in conflicts:
                if isinstance(item, Mapping):
                    live = str(item.get("live", "") or item.get("path", ""))
                    reason = str(item.get("reason", "") or "")
                    saved = str(item.get("saved_copy", "") or item.get("backup", "") or "")
                    label = live + (f": {reason}" if reason else "")
                    if saved:
                        label += f" (saved copy: {saved})"
                    parts.append(label or str(item))
                else:
                    parts.append(str(item))
            detail = message + ": " + "; ".join(parts)
        if context:
            detail = f"{context}: {detail}"
        if code == "conflict":
            raise UpdateConflict(
                detail,
                hint=recovery,
                recovery=recovery or "Resolve conflicts explicitly; originals were preserved and no force mode is used.",
            ) from exc
        raise UpdateError(detail, recovery=recovery) from exc

    def _runtime_snapshot_roots(self, checkout: Path) -> list[Path]:
        try:
            from deploy.manifest import expand_path
            from installer.lib.upstream import load_upstream

            upstream = load_upstream(checkout / "bootstrap" / "upstream.toml")
        except Exception:  # noqa: BLE001 - runtime manifest is optional in minimal checkouts
            return []
        candidates: list[Path] = []
        for spec in (*upstream.runtimes, *upstream.fonts):
            try:
                root = expand_path(spec.install_root, self.home)
            except Exception:  # noqa: BLE001 - invalid optional runtime entry
                continue
            if root not in candidates:
                candidates.append(root)
        ordered = sorted(candidates, key=lambda item: len(item.parts))
        roots: list[Path] = []
        for candidate in ordered:
            if any(candidate == existing or existing in candidate.parents for existing in roots):
                continue
            roots.append(candidate)
        return roots

    def _run_runtime_phase(self, checkout: Path, progress: Progress) -> Any:
        if self.runtime_installer is not None:
            return self.runtime_installer(
                repo_root=checkout,
                home=self.home,
                env=self.env,
                on_progress=progress,
            )
        from installer.lib.log import Logger
        from installer.lib.runner import Runner
        from installer.stages.runtime import run_runtime

        logger = Logger(quiet=True)
        try:
            report = run_runtime(
                repo_root=checkout,
                home=self.home,
                logger=logger,
                runner=Runner(logger=None, env=dict(self.env)),
                offline=False,
            )
        finally:
            logger.close()
        progress(
            f"Runtime artifacts: {len(report.skipped)} already current, "
            f"{len(report.installed)} installed"
        )
        return {
            "installed": list(report.installed),
            "skipped": list(report.skipped),
            "planned": list(report.planned),
            "unresolved": list(report.unresolved),
        }

    def _apply_user_plan(
        self,
        checkout: Path,
        plan: Plan,
        tokens: Mapping[str, str],
        transaction_id: str,
        progress: Progress,
    ) -> tuple[list[str], int, str]:
        engine = DeployEngine(
            repo_root=checkout,
            home=self.home,
            state_path=self.deploy_state_path,
            backup_root=self.backup_root,
            generator=self.generator
            or _default_generator(
                checkout=checkout,
                home=self.home,
                state_dir=self.state_dir,
                tokens=tokens,
                session_id=self.session_id,
                theme=self.theme,
                env=self.env,
                local_path=self.local_path or self._default_local_profile(),
            ),
            logger=None,
            install_id=transaction_id,
            lock_path=None,
        )
        with _FileLock(self.deploy_lock_path):
            result = engine.apply(plan)
        return (
            list(result.changed),
            int(result.unchanged),
            str(result.backup_dir or ""),
        )

    def _recover_helper_transaction(
        self, transaction: Mapping[str, Any], progress: Progress
    ) -> bool:
        entries_raw = transaction.get("snapshot", [])
        if not isinstance(entries_raw, list):
            raise UpdateRollbackError(
                "interrupted update snapshot is malformed",
                recovery=f"snapshot transaction retained at {self.transaction_path}",
            )
        try:
            if entries_raw:
                _restore_snapshot(entries_raw)
                progress("Restored user files from interrupted update snapshot")
        except BaseException as exc:
            if isinstance(exc, UpdateRollbackError):
                raise
            raise UpdateRollbackError(
                f"cannot recover interrupted user files: {exc}",
                recovery=f"snapshot transaction retained at {self.transaction_path}",
            ) from exc
        try:
            helper_result = self._helper_call("recover", on_progress=progress)
        except PrivilegedError as exc:
            raise UpdateRollbackError(
                f"cannot recover interrupted system transaction: {exc.message}",
                recovery=exc.recovery or f"transaction retained at {self.transaction_path}",
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise UpdateRollbackError(
                f"cannot recover interrupted system transaction: {exc}",
                recovery=f"transaction retained at {self.transaction_path}",
            ) from exc

        state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        transaction_id = str(transaction.get("id", "") or "")
        history = state.get("history", []) if isinstance(state.get("history", []), list) else []
        if transaction_id:
            history = [
                item
                for item in history
                if not (isinstance(item, dict) and item.get("id") == transaction_id)
            ]
        previous_revision = str(transaction.get("previous_revision", "") or "")
        transaction_channel = str(transaction.get("repo_ref", "") or self.remote_ref)
        revisions = self._revisions_with(state, transaction_channel, previous_revision)
        recovered_updates: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "phase": "idle",
            "last_result": "recovered_interrupted",
            "last_failure": "previous update was interrupted; original files restored",
            "recovered_at": _now(),
            "installed_revisions": revisions,
            "history": history[-HISTORY_LIMIT:],
        }
        if transaction.get("previous_revision") is not None:
            if transaction_channel == self.remote_ref:
                recovered_updates["installed_revision"] = previous_revision
                recovered_updates["available_revision"] = previous_revision
        if transaction.get("previous_last_successful_update") is not None:
            recovered_updates["last_successful_update"] = str(
                transaction.get("previous_last_successful_update") or ""
            )
        state.update(recovered_updates)
        self._save_state(state)
        self.transaction_path.unlink(missing_ok=True)
        if isinstance(helper_result, Mapping) and helper_result.get("notes"):
            notes = "; ".join(str(item) for item in helper_result.get("notes", [])[:3])
            if notes:
                progress(notes)
        progress("Recovered interrupted update")
        return True

    def _apply_via_helper(
        self,
        *,
        intended: str,
        previous_revision: str,
        state: Mapping[str, Any],
        previous_last_successful_update: str,
        progress: Progress,
    ) -> UpdateResult:
        with _checkout(self.repo_url, self.remote_ref, intended) as checkout:
            progress("Building incremental deployment plan…")
            plan, tokens = self._plan(checkout)
            fatal = self._fatal_lines(plan)
            if plan.conflicts:
                raise UpdateConflict(
                    "deployment conflicts; no files were changed",
                    hint="; ".join(fatal[:5]),
                    recovery="Resolve conflicts explicitly, preserving user-owned files and overrides; then check again.",
                )
            if plan.missing_sources or plan.override_errors:
                raise UpdateError(
                    "unsafe deployment plan; no files were changed",
                    hint="; ".join(fatal[:5]),
                    recovery="Repair source/override problems, then run check again.",
                )

            material = _material_changes(plan)
            generated = [op for op in plan.operations if op.action is Action.GENERATE]
            changed_components = _component_names(plan.operations)

            progress("Requesting authorization and pre-update snapshot…")
            try:
                snapshot_payload = self._helper_call(
                    "snapshot",
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )
            except PrivilegedError as exc:
                self._raise_privileged(exc)

            transaction_id = str(snapshot_payload.get("transaction_id", "") or "")
            if not transaction_id:
                raise UpdateError(
                    "privileged update helper returned no transaction id",
                    recovery="No user files were changed. Run recover and try again.",
                )
            target_revision = str(snapshot_payload.get("target_revision", intended) or intended).lower()
            if target_revision != intended:
                try:
                    self._helper_call("recover", on_progress=progress)
                except Exception:  # noqa: BLE001
                    pass
                raise UpdateError(
                    "privileged update helper verified an unexpected target revision",
                    recovery="No user files were changed. Check the channel and retry.",
                )
            helper_previous = str(snapshot_payload.get("previous_revision", "") or "").lower()
            if _SHA_RE.fullmatch(helper_previous):
                previous_revision = helper_previous
            snapshot_info = snapshot_payload.get("snapshot", {})
            if not isinstance(snapshot_info, Mapping):
                snapshot_info = {}
            helper_snapshot_name = (
                str(snapshot_info.get("name", "") or "")
                if snapshot_info.get("kind") == "btrfs"
                else ""
            )

            snapshot_dir = self.backup_root / "update-transactions" / transaction_id
            marker_payload: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "id": transaction_id,
                "helper_transaction": True,
                "phase": "applying",
                "started_at": _now(),
                "previous_revision": previous_revision,
                "target_revision": intended,
                "repo_url": self.repo_url,
                "repo_ref": self.remote_ref,
                "snapshot": [],
                "snapshot_dir": str(snapshot_dir),
                "helper_snapshot": helper_snapshot_name,
                "previous_last_successful_update": previous_last_successful_update,
            }
            snapshot_entries: list[SnapshotEntry] = []
            marker_written = False
            applied_changed: list[str] = []
            unchanged = 0
            validation_checks: list[str] = []
            system_warnings: list[str] = []
            backup_dir = str(snapshot_dir)
            runtime_summary: Any = {}
            services_summary: Any = {}
            package_summary: dict[str, Any] = {}
            try:
                _atomic_write_json(self.transaction_path, marker_payload)
                marker_written = True

                progress("Updating declared Debian packages…")
                package_payload = self._helper_call(
                    "packages",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )
                package_result = package_payload.get("packages", {})
                if isinstance(package_result, Mapping):
                    raw_package_summary = package_result.get("changes", {})
                    if isinstance(raw_package_summary, Mapping):
                        package_summary = dict(raw_package_summary)
                progress(
                    "Packages: "
                    f"{int(package_summary.get('total', 0) or 0)} changed "
                    f"({int(package_summary.get('installed', 0) or 0)} new, "
                    f"{int(package_summary.get('upgraded', 0) or 0)} upgraded)"
                )

                progress("Applying system layer…")
                system_payload = self._helper_call(
                    "system",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )
                system_result = system_payload.get("system", {})
                if not isinstance(system_result, Mapping):
                    system_result = {}
                applied_changed.extend(str(item) for item in system_result.get("changed", []) or [])
                unchanged += int(system_result.get("unchanged", 0) or 0)
                system_warnings.extend(str(item) for item in system_result.get("warnings", []) or [])
                progress(
                    f"System files: {len(applied_changed)} changed, "
                    f"{int(system_result.get('unchanged', 0) or 0)} unchanged"
                )

                # Snapshot user-owned inputs before mutating runtime or config.
                user_paths: list[Path] = [operation.live for operation in material]
                if generated:
                    user_paths.append(generated[0].live)
                user_paths.append(self.deploy_state_path)
                user_paths.extend(self._runtime_snapshot_roots(checkout))
                snapshot_entries = _snapshot_paths(user_paths, snapshot_dir)
                marker_payload.update(
                    {
                        "phase": "runtime",
                        "snapshot": [item.to_dict() for item in snapshot_entries],
                        "snapshot_dir": str(snapshot_dir),
                    }
                )
                _atomic_write_json(self.transaction_path, marker_payload)

                self._helper_call(
                    "begin_phase",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    phase="runtime",
                    on_progress=progress,
                )
                progress("Updating user runtime artifacts…")
                runtime_summary = self._run_runtime_phase(checkout, progress)
                self._helper_call(
                    "complete_phase",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    phase="runtime",
                    on_progress=progress,
                )

                self._helper_call(
                    "begin_phase",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    phase="user",
                    on_progress=progress,
                )
                progress(f"Applying {len(material)} changed item(s)…")
                user_changed, user_unchanged, user_backup = self._apply_user_plan(
                    checkout, plan, tokens, transaction_id, progress
                )
                applied_changed.extend(user_changed)
                unchanged += user_unchanged
                progress(
                    f"User files: {len(user_changed)} changed, {user_unchanged} unchanged"
                )
                if user_backup:
                    backup_dir = user_backup
                self._helper_call(
                    "complete_phase",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    phase="user",
                    on_progress=progress,
                )

                marker_payload["phase"] = "migrations"
                _atomic_write_json(self.transaction_path, marker_payload)
                progress("Running versioned migrations…")
                self._helper_call(
                    "migrate",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )

                marker_payload["phase"] = "validation"
                _atomic_write_json(self.transaction_path, marker_payload)
                progress("Validating deployment…")
                helper_validation = self._helper_call(
                    "validate",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )
                validation_result = helper_validation.get("validation", {})
                if isinstance(validation_result, Mapping):
                    validation_checks.extend(
                        str(item) for item in validation_result.get("checks", []) or []
                    )
                validation_checks.extend(self._validate(checkout, plan, tokens))

                marker_payload["phase"] = "services"
                _atomic_write_json(self.transaction_path, marker_payload)
                progress("Restarting affected services…")
                services_payload = self._helper_call(
                    "services",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )
                services_summary = services_payload.get("services", {})
                if isinstance(services_summary, Mapping):
                    progress(
                        f"Services: {len(services_summary.get('restarted', []) or [])} restarted"
                    )

                marker_payload["phase"] = "finalize"
                _atomic_write_json(self.transaction_path, marker_payload)
                final_payload = self._helper_call(
                    "finalize",
                    transaction_id=transaction_id,
                    channel=self.remote_ref,
                    revision=intended,
                    on_progress=progress,
                )
                finalized_revision = str(
                    final_payload.get("installed_revision", intended) or intended
                ).lower()
                if finalized_revision != intended:
                    raise UpdateError(
                        "privileged update helper finalized an unexpected revision",
                        recovery="Inspect /var/lib/znertia/install.json and run recover before retrying.",
                    )

                timestamp = _now()
                packages_updated = int(package_summary.get("total", 0) or 0)
                runtime_installed = (
                    len(runtime_summary.get("installed", []) or [])
                    if isinstance(runtime_summary, Mapping)
                    else 0
                )
                did_change = bool(
                    intended != previous_revision
                    or packages_updated
                    or applied_changed
                    or runtime_installed
                )
                final_status = "updated" if did_change else "up_to_date"
                if intended != previous_revision:
                    result_message = f"Updated ZNERTIA to {_short(intended)}."
                    if packages_updated:
                        result_message += f" {packages_updated} Debian package(s) also updated."
                elif packages_updated:
                    result_message = f"System updated. {packages_updated} Debian package(s) changed."
                elif did_change:
                    result_message = "System updated. ZNERTIA runtime or configuration changed."
                else:
                    result_message = "Everything is up to date. ZNERTIA and Debian packages are current."
                latest_state = (
                    self._load_state()
                    if self.state_path.is_file()
                    else dict(state)
                )
                history = (
                    latest_state.get("history", [])
                    if isinstance(latest_state.get("history", []), list)
                    else []
                )
                if did_change:
                    history.append({
                        "id": transaction_id,
                        "timestamp": timestamp,
                        "status": final_status,
                        "channel": self.remote_ref,
                        "revision": intended,
                        "previous_revision": previous_revision,
                        "changed": applied_changed,
                        "unchanged": unchanged,
                        "changed_components": changed_components,
                        "backup_dir": backup_dir,
                        "snapshot": [item.to_dict() for item in snapshot_entries],
                        "snapshot_dir": str(snapshot_dir),
                        "previous_last_successful_update": previous_last_successful_update,
                        "validation": validation_checks,
                        "helper_snapshot": helper_snapshot_name,
                        "snapshot_info": dict(snapshot_info),
                        "runtime": runtime_summary,
                        "services": services_summary,
                        "packages": package_summary,
                    })
                latest_state.update(
                    {
                        "schema_version": SCHEMA_VERSION,
                        "installed_revision": intended,
                        "installed_revisions": self._revisions_with(
                            latest_state, self.remote_ref, intended
                        ),
                        "available_revision": intended,
                        "last_checked_at": timestamp,
                        "last_successful_update": (
                            timestamp
                            if did_change
                            else previous_last_successful_update
                        ),
                        "last_result": final_status,
                        "phase": "idle",
                        "history": history[-HISTORY_LIMIT:],
                        "last_failure": "",
                    }
                )
                latest_state.pop("pending_rollback", None)
                self._save_state(latest_state)
                self.transaction_path.unlink(missing_ok=True)
                progress("Update complete" if did_change else "Everything is up to date")
                warnings = list(plan.warnings) + system_warnings
                return UpdateResult(
                    ok=True,
                    status=final_status,
                    previous_revision=previous_revision,
                    installed_revision=intended,
                    target_revision=intended,
                    changed=applied_changed,
                    unchanged=unchanged,
                    changed_components=changed_components,
                    backup_dir=backup_dir,
                    validation=validation_checks,
                    warnings=warnings,
                    message=result_message,
                    recovery=(
                        f"Rollback snapshot: {helper_snapshot_name}"
                        if helper_snapshot_name
                        else f"Update snapshot: {snapshot_dir}"
                    ),
                    timestamp=timestamp,
                    packages_updated=packages_updated,
                    package_changes=package_summary,
                    snapshot_name=helper_snapshot_name,
                )
            except BaseException as exc:
                failure_message = (
                    getattr(exc, "message", "") or str(exc) or exc.__class__.__name__
                )
                local_restore_error: BaseException | None = None
                helper_recovery: dict[str, Any] = {}
                helper_recovery_error: BaseException | None = None
                if snapshot_entries:
                    try:
                        _restore_snapshot(snapshot_entries)
                        progress("Restored user files from pre-update snapshot")
                    except BaseException as restore_exc:  # noqa: BLE001
                        local_restore_error = restore_exc
                try:
                    helper_recovery = self._helper_call("recover", on_progress=progress)
                except BaseException as recover_exc:  # noqa: BLE001
                    helper_recovery_error = recover_exc
                recovery_error = local_restore_error or helper_recovery_error
                packages_reconcile = bool(
                    isinstance(helper_recovery, Mapping)
                    and helper_recovery.get("requires_boot_rollback_for_packages")
                )
                snapshot_hint = ""
                if helper_snapshot_name:
                    snapshot_hint = f" Btrfs snapshot retained: {helper_snapshot_name}."
                if recovery_error is None:
                    if marker_written:
                        self.transaction_path.unlink(missing_ok=True)
                # Record the failure without claiming the update succeeded or
                # pretending APT changes were rolled back in-process.
                try:
                    failed_state = (
                        self._load_state()
                        if self.state_path.is_file()
                        else dict(state)
                    )
                    history = (
                        failed_state.get("history", [])
                        if isinstance(failed_state.get("history", []), list)
                        else []
                    )
                    history.append(
                        {
                            "id": transaction_id,
                            "timestamp": _now(),
                            "status": "failed",
                            "channel": self.remote_ref,
                            "revision": intended,
                            "previous_revision": previous_revision,
                            "message": failure_message[:500],
                            "recovered": recovery_error is None,
                            "requires_boot_rollback_for_packages": packages_reconcile,
                        }
                    )
                    failed_state.update(
                        {
                            "schema_version": SCHEMA_VERSION,
                            "installed_revision": previous_revision,
                            "installed_revisions": self._revisions_with(
                                failed_state, self.remote_ref, previous_revision
                            ),
                            "phase": "idle" if recovery_error is None else "recovery-needed",
                            "last_result": "failed",
                            "last_failure": failure_message[:500],
                            "history": history[-HISTORY_LIMIT:],
                        }
                    )
                    self._save_state(failed_state)
                except BaseException:  # noqa: BLE001 - preserve original failure
                    pass
                if recovery_error is not None:
                    raise UpdateRollbackError(
                        f"update failed ({failure_message}); recovery failed ({recovery_error}); "
                        f"transaction snapshot retained at {self.transaction_path}",
                        recovery=(
                            "Run recover before retrying. If package/system state is inconsistent, "
                            "use the Btrfs boot rollback snapshot."
                        ),
                    ) from exc
                recovery_text = ""
                if packages_reconcile:
                    recovery_text = (
                        "Original configuration/system files were restored and interrupted package "
                        "operations reconciled, but Debian package changes are not rolled back "
                        "in-process; use the Btrfs boot rollback snapshot for a full package rollback."
                        + snapshot_hint
                    )
                else:
                    recovery_text = (
                        "Original files were restored; no update was recorded." + snapshot_hint
                    )
                if isinstance(exc, PrivilegedError):
                    code = str(getattr(exc, "code", "") or "")
                    if code == "conflict":
                        conflicts = getattr(exc, "conflicts", [])
                        detail = failure_message
                        if isinstance(conflicts, list) and conflicts:
                            detail = failure_message + ": " + "; ".join(
                                str(item.get("live", "")) if isinstance(item, Mapping) else str(item)
                                for item in conflicts
                            )
                        raise UpdateConflict(
                            detail,
                            hint=recovery_text,
                            recovery=recovery_text,
                        ) from exc
                    raise UpdateError(
                        f"update failed; {recovery_text}",
                        recovery=str(getattr(exc, "recovery", "") or recovery_text),
                    ) from exc
                if isinstance(exc, KeyboardInterrupt):
                    raise UpdateError(
                        f"update interrupted; {recovery_text}",
                        recovery="Run CHECK FOR UPDATES, then apply again when ready.",
                    ) from exc
                raise UpdateError(
                    f"update failed; {recovery_text}: {failure_message}",
                    recovery=recovery_text,
                ) from exc

    def _verify_pending_rollback(
        self, progress: Progress
    ) -> tuple[bool, dict[str, Any]]:
        state = self._load_state()
        pending = state.get("pending_rollback")
        if not isinstance(pending, Mapping):
            return True, {}
        progress("Verifying scheduled rollback boot…")
        try:
            result = self._helper_call("verify_boot")
        except PrivilegedError as exc:
            return False, {
                "error": str(getattr(exc, "message", "") or str(exc)),
                "recovery": str(getattr(exc, "recovery", "") or "")
                or "Boot the scheduled rollback entry, then verify again; rollback remains pending.",
            }
        except Exception as exc:  # noqa: BLE001
            return False, {
                "error": str(exc),
                "recovery": "Rollback remains pending until boot verification succeeds.",
            }
        if not result.get("verified"):
            return False, {
                "error": str(result.get("message", "") or "rollback is not verified yet"),
                "recovery": "Reboot into the ZNERTIA rollback entry; rollback is not successful until boot verification passes.",
            }
        channel = str(pending.get("channel", self.remote_ref) or self.remote_ref)
        snapshot_revision = str(pending.get("snapshot_revision", "") or "").lower()
        from_revision = str(pending.get("from_revision", "") or "")
        timestamp = _now()
        state = self._load_state()
        history = state.get("history", []) if isinstance(state.get("history", []), list) else []
        history.append(
            {
                "id": str(pending.get("request_id", "") or uuid.uuid4().hex[:12]),
                "timestamp": timestamp,
                "status": "rolled_back",
                "channel": channel,
                "revision": snapshot_revision,
                "previous_revision": from_revision,
                "verified": True,
                "verification": dict(result),
            }
        )
        revisions = self._revisions_with(state, channel, snapshot_revision)
        state.update(
            {
                "schema_version": SCHEMA_VERSION,
                "installed_revision": snapshot_revision,
                "installed_revisions": revisions,
                "available_revision": snapshot_revision,
                "last_result": "rolled_back",
                "phase": "idle",
                "last_successful_update": str(
                    pending.get("previous_last_successful_update", "") or ""
                ),
                "history": history[-HISTORY_LIMIT:],
                "last_failure": "",
            }
        )
        state.pop("pending_rollback", None)
        self._save_state(state)
        progress("Rollback boot verified")
        return True, {"verified": True, "warnings": ["Rollback boot verified."], **result}

    def recover_interrupted(
        self,
        *,
        on_progress: Progress | None = None,
        include_helper: bool | None = None,
    ) -> bool:
        """Restore a snapshot left by a killed or interrupted apply."""

        progress = on_progress or _NOOP_PROGRESS
        if include_helper is None:
            include_helper = self.use_helper
        if not self.transaction_path.is_file():
            if self.use_helper and include_helper:
                progress("Checking for an interrupted privileged transaction…")
                try:
                    result = self._helper_call("recover", on_progress=progress)
                except PrivilegedError as exc:
                    raise UpdateRollbackError(
                        f"cannot recover interrupted update: {exc.message}",
                        recovery=exc.recovery,
                    ) from exc
                except Exception as exc:  # noqa: BLE001
                    raise UpdateRollbackError(
                        f"cannot recover interrupted update: {exc}",
                        recovery="Inspect /var/lib/znertia/update-transaction.json before retrying.",
                    ) from exc
                return bool(result.get("recovered"))
            return False
        progress("Recovering interrupted update…")
        try:
            transaction = _read_json(self.transaction_path)
            if transaction.get("schema_version") != SCHEMA_VERSION:
                raise UpdateRollbackError("unsupported interrupted update transaction")
            if transaction.get("helper_transaction"):
                return self._recover_helper_transaction(transaction, progress)
            entries_raw = transaction.get("snapshot", [])
            if not isinstance(entries_raw, list):
                raise UpdateRollbackError("interrupted update snapshot is malformed")
            _restore_snapshot(entries_raw)
            progress("Restored interrupted update; verifying original files…")
        except BaseException as exc:
            if isinstance(exc, UpdateRollbackError):
                raise
            raise UpdateRollbackError(
                f"cannot recover interrupted update: {exc}",
                recovery=f"snapshot transaction retained at {self.transaction_path}",
            ) from exc

        # Restore deployment ownership; leave a concise failure marker in the
        # update journal rather than claiming an interrupted update succeeded.
        state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        transaction_id = str(transaction.get("id", "") or "")
        history = state.get("history", []) if isinstance(state.get("history", []), list) else []
        if transaction_id:
            history = [
                item
                for item in history
                if not (isinstance(item, dict) and item.get("id") == transaction_id)
            ]
        previous_revision = str(transaction.get("previous_revision", "") or "")
        transaction_channel = str(transaction.get("repo_ref", "") or self.remote_ref)
        revisions = self._revisions_with(state, transaction_channel, previous_revision)
        recovered_updates: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "phase": "idle",
            "last_result": "recovered_interrupted",
            "last_failure": "previous update was interrupted; original files restored",
            "recovered_at": _now(),
            "installed_revisions": revisions,
            "history": history[-HISTORY_LIMIT:],
        }
        if transaction.get("previous_revision") is not None:
            if transaction_channel == self.remote_ref:
                recovered_updates["installed_revision"] = previous_revision
                recovered_updates["available_revision"] = previous_revision
        if transaction.get("previous_last_successful_update") is not None:
            recovered_updates["last_successful_update"] = str(
                transaction.get("previous_last_successful_update") or ""
            )
        state.update(recovered_updates)
        self._save_state(state)
        self.transaction_path.unlink(missing_ok=True)
        progress("Recovered interrupted update")
        return True

    def _rollback_last_helper(self, progress: Progress) -> UpdateResult:
        state = self._load_state()
        if isinstance(state.get("pending_rollback"), Mapping):
            raise UpdateError(
                "a rollback is already scheduled and awaiting reboot verification",
                recovery="Reboot into the scheduled rollback entry and verify it before scheduling another rollback.",
            )
        history = state.get("history", [])
        if not isinstance(history, list):
            raise UpdateError("update history is malformed")
        candidates = [
            item
            for item in history
            if isinstance(item, dict)
            and item.get("status") in {"updated", "revision-only"}
            and item.get("helper_snapshot")
            and item.get("channel", self.remote_ref) == self.remote_ref
        ]
        if not candidates:
            # Branch explicitly on the installed filesystem/profile: non-Btrfs,
            # LUKS, and RAID roots never support the GRUB boot-rollback entry,
            # and the user should hear *why* rollback does not exist here
            # rather than a generic "nothing recorded" message.
            marker = self._install_marker()
            installed_fs = str(marker.get("filesystem", "") or "").strip().lower()
            if installed_fs and installed_fs != "btrfs":
                raise UpdateError(
                    f"boot rollback is not available on a {installed_fs} root filesystem",
                    recovery=(
                        "Snapshot rollback requires a Btrfs root. Configuration "
                        "files from an interrupted update can still be restored "
                        "with 'recover'."
                    ),
                )
            encryption = str(marker.get("encryption", "") or "").strip().lower()
            if encryption not in {"", "none"}:
                raise UpdateError(
                    f"boot rollback is not available on {encryption}-encrypted roots",
                    recovery=(
                        "Use 'recover' for file-level restoration of configuration changes; "
                        "LUKS boot entries are not generated for rollback."
                    ),
                )
            raid = str(marker.get("raid_level", "") or "").strip().lower()
            if raid not in {"", "none"}:
                raise UpdateError(
                    f"boot rollback is not available on {raid} RAID roots",
                    recovery=(
                        "Use 'recover' for file-level restoration of configuration changes; "
                        "RAID boot entries are not generated for rollback."
                    ),
                )
            raise UpdateError(
                "no boot-rollback snapshot is recorded for a successful update on this channel",
                recovery="A boot-verified rollback requires a Btrfs snapshot from a successful update.",
            )
        last = candidates[-1]
        snapshot = str(last.get("helper_snapshot", "") or "")
        previous_revision = str(last.get("previous_revision", "") or "")
        entry_channel = str(last.get("channel", self.remote_ref) or self.remote_ref)
        currently_installed = self._installed_revision()
        progress(f"Scheduling boot-integrated rollback from {snapshot}…")
        try:
            scheduled = self._helper_call(
                "rollback", snapshot=snapshot, on_progress=progress
            )
        except PrivilegedError as exc:
            self._raise_privileged(exc, context="rollback")
        if not scheduled.get("reboot_required") or scheduled.get("verified"):
            raise UpdateError(
                "privileged update helper returned an unexpected rollback state",
                recovery="Rollback was not scheduled; inspect /var/lib/znertia/rollback-request.json.",
            )
        request_id = str(scheduled.get("id", "") or "")
        timestamp = _now()
        state = self._load_state()
        history = state.get("history", []) if isinstance(state.get("history", []), list) else []
        pending = {
            "snapshot": snapshot,
            "snapshot_revision": previous_revision,
            "channel": entry_channel,
            "from_revision": currently_installed,
            "request_id": request_id,
            "requested_at": timestamp,
            "request": dict(scheduled),
            "previous_last_successful_update": str(
                last.get("previous_last_successful_update", "") or ""
            ),
        }
        history.append(
            {
                "id": request_id or uuid.uuid4().hex[:12],
                "timestamp": timestamp,
                "status": "rollback-pending-reboot",
                "channel": entry_channel,
                "revision": previous_revision,
                "previous_revision": currently_installed,
                "snapshot": snapshot,
            }
        )
        state.update(
            {
                "schema_version": SCHEMA_VERSION,
                "pending_rollback": pending,
                "phase": "rollback-pending-reboot",
                "last_result": "rollback_pending_reboot",
                "history": history[-HISTORY_LIMIT:],
            }
        )
        self._save_state(state)
        try:
            entries = last.get("snapshot", [])
            if isinstance(entries, list) and entries:
                _restore_snapshot(entries)
                progress("Restored user files from pre-update snapshot")
        except BaseException as exc:  # noqa: BLE001
            raise UpdateRollbackError(
                f"rollback scheduled but restoring user files failed: {exc}",
                recovery="Reboot into the rollback entry to restore the system, then recover user files or schedule rollback again.",
            ) from exc
        return UpdateResult(
            ok=False,
            status="rollback-pending-reboot",
            previous_revision=currently_installed,
            installed_revision=currently_installed,
            target_revision=previous_revision,
            backup_dir=str(last.get("backup_dir", "") or ""),
            message=(
                "Rollback scheduled; reboot required. Success is not reported until the "
                "restored system boots and passes verification."
            ),
            recovery=(
                "Reboot into the ZNERTIA rollback GRUB entry, then run CHECK FOR UPDATES "
                "to verify the restored system."
            ),
            timestamp=timestamp,
        )

    def rollback_last(self, *, on_progress: Progress | None = None) -> UpdateResult:
        """Restore the snapshot recorded for the most recent successful update."""

        progress = on_progress or _NOOP_PROGRESS
        self.recover_interrupted(on_progress=progress)
        if self.use_helper:
            return self._rollback_last_helper(progress)
        state = self._load_state()
        history = state.get("history", [])
        if not isinstance(history, list):
            raise UpdateError("update history is malformed")
        candidates = [
            item
            for item in history
            if isinstance(item, dict)
            and item.get("status") in {"updated", "revision-only"}
            and item.get("snapshot")
            and item.get("channel", self.remote_ref) == self.remote_ref
        ]
        if not candidates:
            raise UpdateError("no rollback snapshot is recorded for a successful update on this channel")
        last = candidates[-1]
        previous_revision = str(last.get("previous_revision", "") or "")
        entry_channel = str(last.get("channel", self.remote_ref) or self.remote_ref)
        currently_installed = str(state.get("installed_revision", "") or "")
        progress("Restoring backup…")
        try:
            _restore_snapshot(last.get("snapshot", []))
        except BaseException as exc:
            raise UpdateRollbackError(f"rollback failed: {exc}") from exc
        progress("Validating restored originals…")
        # Deployment's snapshot includes the exact original ownership file.
        state = self._load_state() if self.state_path.is_file() else state
        state["installed_revisions"] = self._revisions_with(
            state, entry_channel, previous_revision
        )
        if entry_channel == self.remote_ref:
            state["installed_revision"] = previous_revision
        state["phase"] = "idle"
        state["last_result"] = "rolled_back"
        state["last_successful_update"] = str(last.get("previous_last_successful_update", "") or "")
        history = state.get("history", []) if isinstance(state.get("history", []), list) else []
        history.append(
            {
                "id": uuid.uuid4().hex,
                "timestamp": _now(),
                "status": "rolled_back",
                "channel": entry_channel,
                "revision": previous_revision,
                "previous_revision": currently_installed,
                "restored_snapshot_id": last.get("id", ""),
            }
        )
        state["history"] = history[-HISTORY_LIMIT:]
        self._save_state(state)
        return UpdateResult(
            ok=True,
            status="rolled_back",
            previous_revision=currently_installed,
            installed_revision=previous_revision,
            target_revision=previous_revision,
            message="Restored original files and installed revision.",
            recovery="Run CHECK FOR UPDATES to see remaining changes.",
        )

    def check(self, *, on_progress: Progress | None = None) -> UpdateCheck:
        progress = on_progress or _NOOP_PROGRESS
        checked_at = _now()
        state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        rollback_warning = ""
        if self.use_helper and isinstance(state.get("pending_rollback"), Mapping):
            verified, info = self._verify_pending_rollback(progress)
            if not verified:
                installed = self._installed_revision()
                last_success = self._last_successful_update()
                result = UpdateCheck(
                    installed_revision=installed,
                    available_revision="",
                    status="rollback_pending",
                    checked_at=checked_at,
                    last_successful_update=last_success,
                    channel=self.remote_ref,
                    repo_url=REPO_URL if not self.allow_local_remote else self.repo_url,
                )
                result.error = str(info.get("error", "") or "rollback is awaiting reboot verification")
                result.recovery = str(
                    info.get("recovery", "")
                    or "Reboot into the ZNERTIA rollback entry, then check again."
                )
                state.update(
                    {
                        "last_checked_at": checked_at,
                        "last_result": "rollback_pending",
                    }
                )
                self._save_state(state)
                return result
            rollback_warning = "Rollback boot verified."
            state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        installed = self._installed_revision()
        last_success = self._last_successful_update()

        def base(status: str) -> UpdateCheck:
            return UpdateCheck(
                installed_revision=installed,
                available_revision="",
                status=status,
                checked_at=checked_at,
                last_successful_update=last_success,
                channel=self.remote_ref,
                repo_url=REPO_URL if not self.allow_local_remote else self.repo_url,
            )

        if self.recover_interrupted(on_progress=progress, include_helper=False):
            installed = self._installed_revision()
            last_success = self._last_successful_update()
            state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        progress(f"Checking remote {self.remote_ref}…")
        try:
            available = _remote_revision(self.repo_url, self.remote_ref)
        except UpdateError as exc:
            result = base("remote_unavailable")
            result.error = exc.message
            result.recovery = exc.recovery
            result.available_revision = ""
            if rollback_warning:
                result.warnings.append(rollback_warning)
            state.update({"last_checked_at": checked_at, "last_result": result.status})
            self._save_state(state)
            return result

        result = base("update_available" if available != installed else "up_to_date")
        result.available_revision = available
        if rollback_warning:
            result.warnings.append(rollback_warning)
        if available == installed:
            progress("Already up to date")
            state.update(
                {
                    "last_checked_at": checked_at,
                    "available_revision": available,
                    "last_result": result.status,
                }
            )
            self._save_state(state)
            return result

        progress("Comparing managed files…")
        try:
            with _checkout(self.repo_url, self.remote_ref, available) as checkout:
                plan, _tokens = self._plan(checkout)
                material = _material_changes(plan)
                result.changelog = _condense(_changelog(checkout, available), 10)
                generated = [op for op in plan.operations if op.action is Action.GENERATE]
                if material:
                    result.changed_files = _condense(
                        [_relative_display(op.live, self.home) for op in material], 30
                    )
                    result.changed_files.extend(
                        _relative_display(op.live, self.home) + " (regenerate)" for op in generated[:5]
                    )
                    result.changed_components = _component_names(material + generated)
                else:
                    # Remote changed but no managed deployment output changes.
                    result.changed_files = []
                    result.changed_components = []
                result.unchanged_count = len(plan.unchanged())
                result.warnings = _condense(list(plan.warnings), 12)
                if rollback_warning and rollback_warning not in result.warnings:
                    result.warnings.append(rollback_warning)
                conflicts = self._fatal_lines(plan)
                result.conflicts = _condense(conflicts, 20)
                if conflicts:
                    result.status = "conflict"
                    result.error = conflicts[0]
                    result.recovery = (
                        "Move user-owned files aside explicitly or add supported overrides; "
                        "nothing was changed. No force mode is used."
                    )
        except UpdateError as exc:
            result.status = "failed"
            result.error = exc.message
            result.recovery = exc.recovery
            result.available_revision = available
        except Exception as exc:  # noqa: BLE001 - present concise TUI error
            result.status = "failed"
            result.error = f"cannot build safe update plan: {exc}"
            result.recovery = "No files were changed. Check deployment state and run R to check again."

        state.update(
            {
                "last_checked_at": checked_at,
                "available_revision": available,
                "last_result": result.status,
            }
        )
        self._save_state(state)
        return result

    def _validate(self, checkout: Path, plan: Plan, tokens: Mapping[str, str]) -> list[str]:
        if self.validator is not None:
            validation_result = self.validator(
                repo_root=checkout,
                checkout=checkout,
                home=self.home,
                state_dir=self.state_dir,
                session_id=self.session_id,
                theme=self.theme,
                plan=plan,
                tokens=tokens,
                env=self.env,
                local_path=self.local_path or self._default_local_profile(),
            )
            if validation_result is False:
                raise DeployError("validator returned failure")
            checks = getattr(validation_result, "checks", None)
            if checks:
                return [str(item) for item in checks]
            if isinstance(validation_result, list):
                return [str(item) for item in validation_result]
            return ["update validator passed"]

        from installer.lib.log import Logger
        from installer.lib.runner import Runner
        from installer.stages.validate import run_validation

        logger = Logger(quiet=True)
        try:
            report = run_validation(
                repo_root=checkout,
                home=self.home,
                state_dir=self.state_dir,
                runner=Runner(logger=None, env=dict(self.env)),
                logger=logger,
                session_id=self.session_id,
                env=self.env,
                local_path=self.local_path or self._default_local_profile(),
            )
        finally:
            logger.close()
        return list(report.checks)

    def apply(
        self,
        *,
        target_revision: str | None = None,
        confirmed: bool = True,
        on_progress: Progress | None = None,
    ) -> UpdateResult:
        """Apply one verified revision. ``confirmed`` must reflect user consent."""

        progress = on_progress or _NOOP_PROGRESS
        if not confirmed:
            raise UpdateError("update not applied; confirmation is required")
        recovered = self.recover_interrupted(on_progress=progress)
        if recovered:
            progress("Recovery complete; checking remote again…")

        previous_revision = self._installed_revision()
        state = self._load_state() if self.state_path.is_file() else {"schema_version": SCHEMA_VERSION}
        previous_last_successful_update = str(state.get("last_successful_update", "") or "")

        progress(f"Fetching verified remote {self.remote_ref} revision…")
        remote_revision = _remote_revision(self.repo_url, self.remote_ref)
        intended = (target_revision or remote_revision).lower()
        if not _SHA_RE.fullmatch(intended):
            raise UpdateError(f"invalid intended revision {target_revision!r}; expected a full commit SHA")
        if intended != remote_revision.lower():
            raise UpdateError(
                "remote channel moved or target revision mismatch; no update was applied",
                hint=f"remote is now {remote_revision}; run CHECK FOR UPDATES and confirm again",
            )
        if previous_revision == intended and not self.use_helper:
            progress("Already up to date")
            return UpdateResult(
                ok=True,
                status="up_to_date",
                previous_revision=previous_revision,
                installed_revision=previous_revision,
                target_revision=intended,
                message=f"Installed revision already matches remote {self.remote_ref}.",
            )

        if self.use_helper:
            return self._apply_via_helper(
                intended=intended,
                previous_revision=previous_revision,
                state=state,
                previous_last_successful_update=previous_last_successful_update,
                progress=progress,
            )

        transaction_id = uuid.uuid4().hex
        snapshot_dir = self.backup_root / "update-transactions" / transaction_id
        previous_deploy_state = self.deploy_state_path
        # `_checkout` verifies repository identity and the exact revision.
        with _checkout(self.repo_url, self.remote_ref, intended) as checkout:
            progress("Building incremental deployment plan…")
            plan, tokens = self._plan(checkout)
            fatal = self._fatal_lines(plan)
            if plan.conflicts:
                raise UpdateConflict(
                    "deployment conflicts; no files were changed",
                    hint="; ".join(fatal[:5]),
                    recovery="Resolve conflicts explicitly, preserving user-owned files and overrides; then check again.",
                )
            if plan.missing_sources or plan.override_errors:
                raise UpdateError(
                    "unsafe deployment plan; no files were changed",
                    hint="; ".join(fatal[:5]),
                    recovery="Repair source/override problems, then run check again.",
                )

            material = _material_changes(plan)
            generated = [op for op in plan.operations if op.action is Action.GENERATE]
            changed_components = _component_names(plan.operations)
            if not material:
                # Remote documentation/test/runtime-only revisions do not touch
                # managed output. Advance only the revision + history.
                timestamp = _now()
                snapshot = _snapshot_paths([self.deploy_state_path], snapshot_dir)
                entry = {
                    "id": transaction_id,
                    "timestamp": timestamp,
                    "status": "revision-only",
                    "channel": self.remote_ref,
                    "revision": intended,
                    "previous_revision": previous_revision,
                    "changed": [],
                    "unchanged": len(plan.unchanged()),
                    "backup_dir": str(snapshot_dir),
                    "snapshot": [item.to_dict() for item in snapshot],
                    "previous_last_successful_update": previous_last_successful_update,
                }
                history = state.get("history", []) if isinstance(state.get("history", []), list) else []
                history.append(entry)
                state.update(
                    {
                        "schema_version": SCHEMA_VERSION,
                        "installed_revision": intended,
                        "installed_revisions": self._revisions_with(
                            state, self.remote_ref, intended
                        ),
                        "available_revision": intended,
                        "last_checked_at": timestamp,
                        "last_successful_update": timestamp,
                        "last_result": "revision-only",
                        "phase": "idle",
                        "history": history[-HISTORY_LIMIT:],
                    }
                )
                progress("No managed files changed; recording verified revision…")
                self._save_state(state)
                return UpdateResult(
                    ok=True,
                    status="revision-only",
                    previous_revision=previous_revision,
                    installed_revision=intended,
                    target_revision=intended,
                    changed=[],
                    unchanged=len(plan.unchanged()),
                    changed_components=[],
                    backup_dir=str(snapshot_dir),
                    message="Verified remote revision; no managed files or generated output changed.",
                )

            # Preserve originals for both in-process and kill/interruption
            # recovery. `DeployEngine` separately creates per-file backups.
            snapshot_paths = [operation.live for operation in material]
            if generated:
                snapshot_paths.append(generated[0].live)
            snapshot_paths.append(previous_deploy_state)
            snapshot = _snapshot_paths(snapshot_paths, snapshot_dir)

            transaction = {
                "schema_version": SCHEMA_VERSION,
                "id": transaction_id,
                "phase": "applying",
                "started_at": _now(),
                "previous_revision": previous_revision,
                "previous_last_successful_update": previous_last_successful_update,
                "target_revision": intended,
                "repo_url": self.repo_url,
                "repo_ref": self.remote_ref,
                "snapshot": [item.to_dict() for item in snapshot],
                "snapshot_dir": str(snapshot_dir),
            }
            _atomic_write_json(self.transaction_path, transaction)

            current_state = self._load_state() if self.state_path.is_file() else state
            current_state.update(
                {
                    "schema_version": SCHEMA_VERSION,
                    "phase": "applying",
                    "target_revision": intended,
                    "previous_revision": previous_revision,
                    "started_at": transaction["started_at"],
                }
            )
            self._save_state(current_state)

            progress(f"Applying {len(material)} changed item(s)…")
            engine = DeployEngine(
                repo_root=checkout,
                home=self.home,
                state_path=self.deploy_state_path,
                backup_root=self.backup_root,
                generator=self.generator
                or _default_generator(
                    checkout=checkout,
                    home=self.home,
                    state_dir=self.state_dir,
                    tokens=tokens,
                    session_id=self.session_id,
                    theme=self.theme,
                    env=self.env,
                    local_path=self.local_path or self._default_local_profile(),
                ),
                logger=None,
                install_id=transaction_id,
                lock_path=None,  # UpdateEngine holds the update lock; DeployEngine is called in-process.
            )

            applied: list[str] = []
            unchanged = 0
            backup_dir = str(snapshot_dir)
            try:
                # Hold the canonical deployment lock in addition to this
                # update-level lock, matching normal Stage D serialization.
                with _FileLock(self.deploy_lock_path):
                    deploy_result = engine.apply(plan)
                applied = list(deploy_result.changed)
                unchanged = int(deploy_result.unchanged)
                backup_dir = str(deploy_result.backup_dir or snapshot_dir)

                progress("Validating deployment…")
                validation_checks = self._validate(checkout, plan, tokens)

                timestamp = _now()
                latest_state = self._load_state() if self.state_path.is_file() else current_state
                history = latest_state.get("history", []) if isinstance(latest_state.get("history", []), list) else []
                history.append(
                    {
                        "id": transaction_id,
                        "timestamp": timestamp,
                        "status": "updated",
                        "channel": self.remote_ref,
                        "revision": intended,
                        "previous_revision": previous_revision,
                        "changed": applied,
                        "unchanged": unchanged,
                        "changed_components": changed_components,
                        "backup_dir": backup_dir,
                        "snapshot": [item.to_dict() for item in snapshot],
                        "snapshot_dir": str(snapshot_dir),
                        "previous_last_successful_update": previous_last_successful_update,
                        "validation": validation_checks,
                    }
                )
                latest_state.update(
                    {
                        "schema_version": SCHEMA_VERSION,
                        "installed_revision": intended,
                        "installed_revisions": self._revisions_with(
                            latest_state, self.remote_ref, intended
                        ),
                        "available_revision": intended,
                        "last_checked_at": timestamp,
                        "last_successful_update": timestamp,
                        "last_result": "updated",
                        "phase": "idle",
                        "history": history[-HISTORY_LIMIT:],
                        "last_failure": "",
                    }
                )
                self._save_state(latest_state)
                self.transaction_path.unlink(missing_ok=True)
                progress("Update complete")
                return UpdateResult(
                    ok=True,
                    status="updated",
                    previous_revision=previous_revision,
                    installed_revision=intended,
                    target_revision=intended,
                    changed=applied,
                    unchanged=unchanged,
                    changed_components=changed_components,
                    backup_dir=backup_dir,
                    validation=validation_checks,
                    warnings=list(plan.warnings),
                    message=f"Validated update {_short(intended)}; {len(applied)} file(s) changed.",
                    recovery=f"Rollback snapshot: {snapshot_dir}",
                    timestamp=timestamp,
                )
            except BaseException as exc:
                rollback_error: BaseException | None = None
                try:
                    _restore_snapshot(snapshot)
                    progress("Rolled back failed update")
                except BaseException as restore_exc:  # noqa: BLE001
                    rollback_error = restore_exc
                # DeployEngine normally restores too; outer snapshot restoration
                # is intentionally idempotent and protects validation failures.
                failure_message = str(exc) or exc.__class__.__name__
                try:
                    failed_state = self._load_state() if self.state_path.is_file() else current_state
                    history = failed_state.get("history", []) if isinstance(failed_state.get("history", []), list) else []
                    history.append(
                        {
                            "id": transaction_id,
                            "timestamp": _now(),
                            "status": "failed",
                            "channel": self.remote_ref,
                            "revision": intended,
                            "previous_revision": previous_revision,
                            "message": failure_message[:500],
                            "recovered": rollback_error is None,
                        }
                    )
                    failed_state.update(
                        {
                            "schema_version": SCHEMA_VERSION,
                            "installed_revision": previous_revision,
                            "installed_revisions": self._revisions_with(
                                failed_state, self.remote_ref, previous_revision
                            ),
                            "phase": "idle" if rollback_error is None else "recovery-needed",
                            "last_result": "failed",
                            "last_failure": failure_message[:500],
                            "history": history[-HISTORY_LIMIT:],
                        }
                    )
                    self._save_state(failed_state)
                except BaseException:
                    pass
                if rollback_error is None:
                    self.transaction_path.unlink(missing_ok=True)
                if rollback_error is not None:
                    raise UpdateRollbackError(
                        f"update failed ({failure_message}); rollback failed ({rollback_error})",
                        recovery=f"interrupted snapshot retained at {self.transaction_path}; run recover_interrupted()",
                    ) from exc
                if isinstance(exc, KeyboardInterrupt):
                    raise UpdateError(
                        "update interrupted; original files restored",
                        recovery="Run CHECK FOR UPDATES, then apply again when ready.",
                    ) from exc
                if isinstance(exc, UpdateError):
                    exc.message = f"{exc.message}; original files restored"
                    exc.recovery = "Run CHECK FOR UPDATES; conflicts/errors must be resolved before retrying."
                    raise
                if isinstance(exc, DeployRollbackError):
                    raise UpdateRollbackError(
                        f"update failed and inner rollback reported an error; outer snapshot restored: {exc}",
                        recovery="Run recover_interrupted if needed, then inspect backups.",
                    ) from exc
                if isinstance(exc, DeployError):
                    raise UpdateError(
                        f"deployment failed; original files restored: {exc}",
                        recovery="Inspect conflicts and run CHECK FOR UPDATES before retrying.",
                    ) from exc
                raise UpdateError(
                    f"update failed; original files restored: {failure_message}",
                    recovery="Run CHECK FOR UPDATES for a concise recovery path.",
                ) from exc


def _default_generator(
    *,
    checkout: Path,
    home: Path,
    state_dir: Path,
    tokens: Mapping[str, str],
    session_id: str,
    theme: str,
    env: Mapping[str, str],
    local_path: Path,
):
    from installer.lib.log import Logger
    from installer.stages.deploy import ThemeEngineGenerator
    from installer.lib.runner import Runner

    logger = Logger(quiet=True)
    return ThemeEngineGenerator(
        runner=Runner(logger=None, env=dict(env)),
        repo_root=checkout,
        home=home,
        tokens=dict(tokens),
        theme=theme,
        logger=logger,
    )


# Serializes recover/check/apply within one process; `_FileLock` serializes
# deployment writes across processes.
_PROCESS_LOCK = threading.RLock()


def with_process_lock(fn):  # noqa: ANN001,ANN202 - tiny wrapper for callers
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with _PROCESS_LOCK:
            return fn(*args, **kwargs)

    return wrapped


__all__ = [
    "CHANNELS",
    "DEFAULT_CHANNEL",
    "REPO_NAME",
    "REPO_REF",
    "REPO_URL",
    "SCHEMA_VERSION",
    "UpdateCheck",
    "UpdateConflict",
    "UpdateEngine",
    "UpdateError",
    "UpdateResult",
    "UpdateRollbackError",
    "SnapshotEntry",
]
