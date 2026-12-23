"""Deterministic deployment planning.

Planning is read-only. It resolves manifest entries into concrete operations,
detects conflicts with unowned files, and proves that every source exists before
the engine is allowed to write anything.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Iterable, Mapping

from ._system_control_core import ConfigError, _absolute_lexical, config_home_dir
from .manifest import Manifest, PathEntry, expand_path
from .render import TokenError, render_bytes

EXCLUDED_PARTS = {
    ".git",
    "__pycache__",
    "generated",
    "state",
    "backups",
    ".backups",
    "backup",
    "test-results",
    "node_modules",
    ".pytest_cache",
}
EXCLUDED_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".log",
    ".bak",
    ".orig",
    ".rej",
    ".swp",
    ".swo",
    ".tmp",
    ".znertia-new",
)


class Action(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"
    CONFLICT = "conflict"
    GENERATE = "generate"
    RUNTIME = "runtime"
    SERVICE = "service"
    SKIP = "skip"


CHANGE_ACTIONS = frozenset({Action.CREATE, Action.UPDATE, Action.GENERATE})


class PlanConflict(Exception):
    """One or more unowned paths would be overwritten."""

    def __init__(self, conflicts: Iterable["Operation"]) -> None:
        self.conflicts = list(conflicts)
        detail = ", ".join(str(item.live) for item in self.conflicts[:5])
        if len(self.conflicts) > 5:
            detail += f", and {len(self.conflicts) - 5} more"
        super().__init__(f"deployment conflicts: {detail}")


@dataclass
class Operation:
    action: Action
    live: Path
    entry: PathEntry
    source: Path | None = None
    content: bytes | None = None
    mode: int = 0o644
    target: Path | None = None
    reason: str = ""

    @property
    def sha256(self) -> str | None:
        if self.content is None:
            return None
        return hashlib.sha256(self.content).hexdigest()

    def to_dict(self) -> dict[str, object]:
        return {
            "action": self.action.value,
            "live": str(self.live),
            "component": self.entry.component,
            "class": self.entry.cls,
            "strategy": self.entry.strategy,
            "source": None if self.source is None else str(self.source),
            "target": None if self.target is None else str(self.target),
            "mode": f"{self.mode:04o}",
            "reason": self.reason,
        }


@dataclass
class Plan:
    operations: list[Operation] = field(default_factory=list)
    conflicts: list[Operation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_sources: list[str] = field(default_factory=list)
    override_errors: list[str] = field(default_factory=list)
    manifest_version: str = ""

    @property
    def fatal(self) -> bool:
        return bool(self.conflicts or self.missing_sources or self.override_errors)

    def changes(self) -> list[Operation]:
        return [op for op in self.operations if op.action in CHANGE_ACTIONS]

    def unchanged(self) -> list[Operation]:
        return [op for op in self.operations if op.action is Action.UNCHANGED]

    def to_dict(self) -> dict[str, object]:
        return {
            "result": "conflict" if self.fatal else "ok",
            "changes": [op.to_dict() for op in self.changes()],
            "conflicts": [op.to_dict() for op in self.conflicts],
            "unchanged": len(self.unchanged()),
            "warnings": list(self.warnings),
            "missing_sources": list(self.missing_sources),
            "override_errors": list(self.override_errors),
        }


def _excluded(path: Path) -> bool:
    if any(part in EXCLUDED_PARTS for part in path.parts):
        return True
    return path.name.endswith(EXCLUDED_SUFFIXES)


def _mode_for(data: bytes, live: Path) -> int:
    if data.startswith(b"#!"):
        return 0o755
    if live.suffix == ".sh" or live.parent.name == "bin":
        return 0o755
    return 0o644


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_link(live: Path, target: Path) -> bool:
    try:
        if not live.is_symlink():
            return False
        return os.path.realpath(live) == os.path.realpath(target)
    except OSError:
        return False


class Planner:
    """Resolve a manifest into operations for one home directory."""

    def __init__(
        self,
        manifest: Manifest,
        *,
        repo_root: Path,
        home: Path,
        tokens: Mapping[str, str],
        owned_files: Mapping[str, str] | None = None,
        owned_links: Mapping[str, str] | None = None,
        force: bool = False,
        root: Path = Path("/"),
    ) -> None:
        self.manifest = manifest
        self.repo_root = repo_root
        self.home = home
        self.tokens = dict(tokens)
        self.owned_files = dict(owned_files or {})
        self.owned_links = dict(owned_links or {})
        self.force = force
        self.root = root
        self.planned_paths: set[str] = set()

        tokens_config_home = tokens.get("CONFIG_HOME")
        try:
            if tokens_config_home:
                candidate = Path(os.fspath(tokens_config_home))
                if not candidate.is_absolute():
                    raise ConfigError(
                        f"CONFIG_HOME must be an absolute path, got {tokens_config_home!r}"
                    )
                self.config_home = _absolute_lexical(
                    candidate, where="CONFIG_HOME"
                )
            else:
                self.config_home = config_home_dir(os.environ, home=home)
        except (ConfigError, OSError, TypeError, ValueError) as exc:
            raise TokenError(str(exc)) from exc

    # -- public API ---------------------------------------------------------

    def plan(self) -> Plan:
        plan = Plan(manifest_version=self.manifest.manifest_version)
        for entry in self.manifest.paths:
            try:
                self._plan_entry(entry, plan)
            except TokenError as exc:
                plan.missing_sources.append(f"{entry.live}: {exc}")
        return plan

    # -- entry dispatch -----------------------------------------------------

    def _plan_entry(self, entry: PathEntry, plan: Plan) -> None:
        if entry.cls in {"state", "local", "ignore"}:
            return
        if entry.strategy == "systemctl-enable":
            live = expand_path(entry.live, self.home, self.config_home)
            plan.operations.append(
                Operation(
                    action=Action.SERVICE,
                    live=live,
                    entry=entry,
                    reason="service enablement is performed by Stage E",
                )
            )
            return
        if entry.cls == "generated":
            live = expand_path(entry.live, self.home, self.config_home)
            self.planned_paths.add(str(live))
            plan.operations.append(
                Operation(
                    action=Action.GENERATE,
                    live=live,
                    entry=entry,
                    reason=entry.generated_by or "generated by the owning generator",
                )
            )
            return
        if entry.cls == "runtime":
            live = expand_path(entry.live, self.home, self.config_home)
            if "*" in live.name:
                matches = sorted(live.parent.glob(live.name))
                if not matches:
                    plan.warnings.append(
                        f"runtime artifact is not installed yet: {live} "
                        "(Stage C must provide it)"
                    )
                for match in matches:
                    plan.operations.append(
                        Operation(
                            action=Action.UNCHANGED,
                            live=match,
                            entry=entry,
                            reason="runtime artifact; deploy never fetches it",
                        )
                    )
                return
            exists = live.exists()
            if not exists:
                plan.warnings.append(
                    f"runtime artifact is not installed yet: {live} "
                    "(Stage C must provide it)"
                )
            plan.operations.append(
                Operation(
                    action=Action.RUNTIME if not exists else Action.UNCHANGED,
                    live=live,
                    entry=entry,
                    reason="runtime artifact; deploy never fetches it",
                )
            )
            return
        if entry.cls == "link":
            self._plan_link(entry, plan)
            return
        if entry.cls == "source":
            self._plan_source(entry, plan)
            return
        if entry.cls == "default":
            self._plan_default(entry, plan)
            return
        plan.warnings.append(
            f"no planner for {entry.live} (class={entry.cls}, strategy={entry.strategy})"
        )

    # -- source -------------------------------------------------------------

    def _source_pairs(self, entry: PathEntry, plan: Plan) -> list[tuple[Path, Path]]:
        repo_path = self.repo_root / str(entry.repo)
        expanded = expand_path(entry.live, self.home, self.config_home)
        pairs: list[tuple[Path, Path]] = []

        if entry.strategy in {"copy-tree", "render-copy-tree"}:
            if not repo_path.is_dir():
                plan.missing_sources.append(f"{entry.live}: missing source tree {repo_path}")
                return []
            for source in sorted(repo_path.rglob("*")):
                if not source.is_file() or source.is_symlink():
                    continue
                relative = source.relative_to(repo_path)
                if _excluded(relative):
                    continue
                pairs.append((source, expanded / relative))
            return pairs

        if "*" in entry.live:
            if not repo_path.is_dir():
                plan.missing_sources.append(f"{entry.live}: missing source tree {repo_path}")
                return []
            pattern = expanded.name
            for source in sorted(repo_path.iterdir()):
                if not source.is_file() or _excluded(source):
                    continue
                if fnmatch.fnmatch(source.name, pattern):
                    pairs.append((source, expanded.parent / source.name))
            return pairs

        if not repo_path.is_file():
            plan.missing_sources.append(f"{entry.live}: missing source file {repo_path}")
            return []
        pairs.append((repo_path, expanded))
        return pairs

    def _plan_source(self, entry: PathEntry, plan: Plan) -> None:
        for source, live in self._source_pairs(entry, plan):
            data = source.read_bytes()
            if entry.strategy in {"render-copy", "render", "render-copy-tree"}:
                data = render_bytes(
                    data, self.tokens, origin=f"{source} -> {live}"
                )
            self._warn_about_local_edit(live, data, plan)
            mode = _mode_for(data, live)
            action, reason = self._compare_file(live, data)
            operation = Operation(
                action=action,
                live=live,
                entry=entry,
                source=source,
                content=data,
                mode=mode,
                reason=reason,
            )
            plan.operations.append(operation)
            self.planned_paths.add(str(live))
            if action is Action.CONFLICT:
                plan.conflicts.append(operation)

    def _plan_default(self, entry: PathEntry, plan: Plan) -> None:
        """Seed missing user config files; only refresh pristine defaults.

        A file that still has the exact hash ZNERTIA seeded is not a user edit:
        when the shipped default changes (for example a menu Escape fix), it is
        safe to update so future update-manager fixes reach existing systems.
        Any modified, missing-record, symlinked or directory path remains
        user-owned and is preserved untouched.
        """
        for source, live in self._source_pairs(entry, plan):
            data = source.read_bytes()
            if entry.strategy in {"render-copy", "render-copy-tree"}:
                data = render_bytes(
                    data, self.tokens, origin=f"{source} -> {live}"
                )
            data_sha = hashlib.sha256(data).hexdigest()
            mode = _mode_for(data, live)
            if live.exists() or live.is_symlink():
                record = self.owned_files.get(str(live))
                expected = (
                    record.get("sha256")
                    if isinstance(record, Mapping)
                    else None
                )
                current_sha = ""
                if live.is_file() and not live.is_symlink():
                    try:
                        current_sha = hashlib.sha256(live.read_bytes()).hexdigest()
                    except OSError:
                        current_sha = ""
                if expected and current_sha == expected:
                    action = (
                        Action.UNCHANGED
                        if current_sha == data_sha
                        else Action.UPDATE
                    )
                    reason = (
                        "seeded default already matches current shipped default"
                        if action is Action.UNCHANGED
                        else "refresh unmodified seeded default from ZNERTIA source"
                    )
                    plan.operations.append(
                        Operation(
                            action=action,
                            live=live,
                            entry=entry,
                            source=source,
                            content=data,
                            mode=mode,
                            reason=reason,
                        )
                    )
                    self.planned_paths.add(str(live))
                    continue
                plan.operations.append(
                    Operation(
                        action=Action.SKIP,
                        live=live,
                        entry=entry,
                        source=source,
                        reason="user-owned configuration preserved",
                    )
                )
                continue
            plan.operations.append(
                Operation(
                    action=Action.CREATE,
                    live=live,
                    entry=entry,
                    source=source,
                    content=data,
                    mode=mode,
                    reason="seed missing user configuration from ZNERTIA defaults",
                )
            )
            self.planned_paths.add(str(live))

    def _warn_about_local_edit(
        self, live: Path, data: bytes, plan: Plan
    ) -> None:
        """Warn when a managed live file was edited outside the override layer.

        The deploy contract makes ZNERTIA the owner of these paths; a later
        deployment replaces the edit. Surfacing the drift is the difference
        between a silent surprise and a chance to move the customisation into
        the user-owned override file.
        """

        if live.is_symlink() or not live.is_file():
            return
        record = self.owned_files.get(str(live))
        expected = record.get("sha256") if isinstance(record, Mapping) else None
        if not expected:
            return
        try:
            current = live.read_bytes()
        except OSError:
            return
        if current == data or hashlib.sha256(current).hexdigest() == expected:
            return
        plan.warnings.append(
            f"{live}: managed ZNERTIA file was edited directly; "
            "the edit will be replaced by the deployed core version"
        )

    def _compare_file(self, live: Path, data: bytes) -> tuple[Action, str]:
        if not live.exists() and not live.is_symlink():
            return Action.CREATE, "new managed file"
        if live.is_symlink():
            if str(live) in self.owned_files:
                return Action.UPDATE, "replace owned symlink with managed file"
            return Action.CONFLICT, "unowned symlink at a managed file path"
        if live.is_dir():
            return Action.CONFLICT, "directory at a managed file path"
        try:
            current = live.read_bytes()
        except OSError as exc:
            return Action.CONFLICT, f"cannot read existing file: {exc}"
        if current == data:
            return Action.UNCHANGED, "content already matches"
        if str(live) in self.owned_files:
            return Action.UPDATE, "managed file changed in source"
        if self.force:
            return Action.UPDATE, "forced overwrite of unowned file"
        return Action.CONFLICT, "unowned file differs from managed source"

    # -- links --------------------------------------------------------------

    def _under_config_home(self, path: Path) -> bool:
        try:
            path.relative_to(self.config_home)
            return True
        except ValueError:
            return False

    def _plan_link(self, entry: PathEntry, plan: Plan) -> None:
        live = expand_path(entry.live, self.home, self.config_home)
        if entry.target == "active theme wallpaper":
            plan.operations.append(
                Operation(
                    action=Action.SKIP,
                    live=live,
                    entry=entry,
                    reason="owned by theme-engine, not by the deploy engine",
                )
            )
            return

        target = expand_path(str(entry.target), self.home, self.config_home)
        generated_root = expand_path(
            self.manifest.policy.generated_root, self.home, self.config_home
        )
        target_exists = target.exists() or target.is_symlink()
        deferred = not target_exists and (
            _is_relative_to(target, generated_root)
            or str(target) in self.planned_paths
        )

        if not target_exists and not deferred:
            operation = Operation(
                action=Action.CONFLICT,
                live=live,
                entry=entry,
                target=target,
                reason="symlink target does not exist",
            )
            plan.operations.append(operation)
            plan.conflicts.append(operation)
            return

        if not live.exists() and not live.is_symlink():
            operation = Operation(
                action=Action.CREATE,
                live=live,
                entry=entry,
                target=target,
                reason=(
                    "target is generated before links are applied"
                    if deferred
                    else "new managed symlink"
                ),
            )
        elif live.is_symlink() and _same_link(live, target):
            operation = Operation(
                action=Action.UNCHANGED,
                live=live,
                entry=entry,
                target=target,
                reason="symlink already points at the managed target",
            )
        elif live.is_symlink():
            if str(live) in self.owned_links or self.force:
                operation = Operation(
                    action=Action.UPDATE,
                    live=live,
                    entry=entry,
                    target=target,
                    reason="repair managed symlink",
                )
            elif self._under_config_home(live):
                operation = Operation(
                    action=Action.SKIP,
                    live=live,
                    entry=entry,
                    target=target,
                    reason="user-owned symlink preserved",
                )
                plan.warnings.append(
                    f"{live}: user-owned symlink preserved; managed link target is {target}"
                )
            else:
                operation = Operation(
                    action=Action.CONFLICT,
                    live=live,
                    entry=entry,
                    target=target,
                    reason="unowned symlink points somewhere else",
                )
        else:
            if live.is_dir():
                if self._under_config_home(live):
                    operation = Operation(
                        action=Action.SKIP,
                        live=live,
                        entry=entry,
                        target=target,
                        reason="user-owned directory preserved",
                    )
                    plan.warnings.append(
                        f"{live}: user-owned directory preserved; managed link target is {target}"
                    )
                else:
                    operation = Operation(
                        action=Action.CONFLICT,
                        live=live,
                        entry=entry,
                        target=target,
                        reason="directory at a managed symlink path; refusing to replace it",
                    )
            elif (
                str(live) in self.owned_links
                or str(live) in self.owned_files
                or self.force
            ):
                operation = Operation(
                    action=Action.UPDATE,
                    live=live,
                    entry=entry,
                    target=target,
                    reason="replace owned path with managed symlink",
                )
            elif self._under_config_home(live):
                operation = Operation(
                    action=Action.SKIP,
                    live=live,
                    entry=entry,
                    target=target,
                    reason="user-owned file preserved",
                )
                plan.warnings.append(
                    f"{live}: user-owned file preserved; managed link target is {target}"
                )
            else:
                operation = Operation(
                    action=Action.CONFLICT,
                    live=live,
                    entry=entry,
                    target=target,
                    reason="unowned file at a managed symlink path",
                )

        plan.operations.append(operation)
        if operation.action is Action.CONFLICT:
            plan.conflicts.append(operation)


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False
