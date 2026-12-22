"""Phase-aware update transaction journal with explicit recovery states.

The journal is deliberately small and crash-safe: every phase transition is
written atomically and fsynced before the phase's work starts. A killed process
therefore leaves a record of the last phase that was entered, which is enough
to decide what must be reconciled (packages, system files, user snapshot,
Btrfs rollback) instead of guessing.

APT is *not* treated as atomic. Recovery for an interrupted package phase is an
explicit ``reconcile-packages`` action (``dpkg --configure -a`` and fix-ups),
not a pretend rollback of installed Debian packages. Restoring package state
requires the boot-verified Btrfs root rollback path.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

SCHEMA_VERSION = 1

# Canonical order of update phases. Snapshot precedes every mutating phase, and
# validation precedes service restarts and history finalisation.
PHASES = (
    "preflight",
    "confirmation",
    "authorization",
    "snapshot",
    "packages",
    "system",
    "runtime",
    "user",
    "migrations",
    "validation",
    "services",
    "finalize",
)

# Phases that can change the system or user environment. Failure/recovery only
# needs to undo phases that were actually entered.
MUTATING_PHASES = (
    "snapshot",
    "packages",
    "system",
    "runtime",
    "user",
    "migrations",
    "validation",
    "services",
)

PHASE_INDEX = {name: index for index, name in enumerate(PHASES)}


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class TransactionError(RuntimeError):
    """Malformed or impossible transaction journal state."""


def atomic_write_json(path: Path, payload: Mapping[str, Any], *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp = Path(temporary)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            json.dump(payload, handle, indent=2, sort_keys=True, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        try:
            directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        except OSError:
            directory = -1
        if directory >= 0:
            try:
                os.fsync(directory)
            except OSError:
                pass
            finally:
                os.close(directory)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        temp.unlink(missing_ok=True)
        raise


@dataclass
class Journal:
    path: Path
    id: str
    kind: str = "update"
    channel: str = ""
    previous_revision: str = ""
    target_revision: str = ""
    started_at: str = ""
    updated_at: str = ""
    phase: str = "preflight"
    status: str = "running"  # running | succeeded | failed | recovered | aborted
    started_phases: list[str] = field(default_factory=list)
    completed_phases: list[str] = field(default_factory=list)
    failed_phase: str = ""
    error: str = ""
    recovery_state: str = "none"  # none | required | reconciling | completed
    results: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    # -- persistence -------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": self.id,
            "kind": self.kind,
            "channel": self.channel,
            "previous_revision": self.previous_revision,
            "target_revision": self.target_revision,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "phase": self.phase,
            "status": self.status,
            "started_phases": list(self.started_phases),
            "completed_phases": list(self.completed_phases),
            "failed_phase": self.failed_phase,
            "error": self.error,
            "recovery_state": self.recovery_state,
            "results": self.results,
            "metadata": self.metadata,
        }

    def save(self) -> None:
        self.updated_at = _now()
        atomic_write_json(self.path, self.to_dict())

    @classmethod
    def load(cls, path: Path) -> "Journal":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise TransactionError(f"no transaction journal at {path}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise TransactionError(f"cannot read transaction journal {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise TransactionError(f"transaction journal {path} is not an object")
        if data.get("schema_version") != SCHEMA_VERSION:
            raise TransactionError(
                f"unsupported transaction journal schema in {path}: {data.get('schema_version')!r}"
            )
        journal_id = str(data.get("id", "") or "")
        if not journal_id:
            raise TransactionError(f"transaction journal {path} has no id")
        phase = str(data.get("phase", "preflight") or "preflight")
        if phase not in PHASE_INDEX:
            raise TransactionError(f"transaction journal has unknown phase {phase!r}")
        started = data.get("started_phases", [])
        completed = data.get("completed_phases", [])
        if not isinstance(started, list) or not isinstance(completed, list):
            raise TransactionError("transaction journal phase lists are malformed")
        return cls(
            path=Path(path),
            id=journal_id,
            kind=str(data.get("kind", "update") or "update"),
            channel=str(data.get("channel", "") or ""),
            previous_revision=str(data.get("previous_revision", "") or ""),
            target_revision=str(data.get("target_revision", "") or ""),
            started_at=str(data.get("started_at", "") or ""),
            updated_at=str(data.get("updated_at", "") or ""),
            phase=phase,
            status=str(data.get("status", "running") or "running"),
            started_phases=[str(item) for item in started],
            completed_phases=[str(item) for item in completed],
            failed_phase=str(data.get("failed_phase", "") or ""),
            error=str(data.get("error", "") or ""),
            recovery_state=str(data.get("recovery_state", "none") or "none"),
            results=dict(data.get("results", {}) or {}),
            metadata=dict(data.get("metadata", {}) or {}),
        )

    # -- lifecycle ---------------------------------------------------------

    @classmethod
    def begin(
        cls,
        path: Path,
        *,
        channel: str,
        previous_revision: str = "",
        target_revision: str = "",
        kind: str = "update",
        metadata: Mapping[str, Any] | None = None,
    ) -> "Journal":
        now = _now()
        journal = cls(
            path=Path(path),
            id=uuid.uuid4().hex,
            kind=kind,
            channel=channel,
            previous_revision=previous_revision,
            target_revision=target_revision,
            started_at=now,
            updated_at=now,
            phase="preflight",
            status="running",
            results={},
            metadata=dict(metadata or {}),
        )
        journal.started_phases.append("preflight")
        journal.save()
        return journal

    def enter(self, phase: str) -> None:
        if phase not in PHASE_INDEX:
            raise TransactionError(f"unknown update phase {phase!r}")
        if self.status != "running":
            raise TransactionError(f"cannot enter phase {phase} on {self.status} transaction")
        if self.phase in self.completed_phases and PHASE_INDEX[phase] < PHASE_INDEX[self.phase]:
            raise TransactionError(f"cannot move backwards from {self.phase} to {phase}")
        self.phase = phase
        if phase not in self.started_phases:
            self.started_phases.append(phase)
        self.save()

    def complete(self, phase: str, result: Any = None) -> None:
        if phase not in PHASE_INDEX:
            raise TransactionError(f"unknown update phase {phase!r}")
        if phase not in self.started_phases:
            raise TransactionError(f"phase {phase} completed before it was started")
        if phase not in self.completed_phases:
            self.completed_phases.append(phase)
        if result is not None:
            self.results[phase] = result
        self.save()

    def fail(self, error: str, *, recovery_required: bool = False) -> None:
        self.status = "failed"
        self.failed_phase = self.phase
        self.error = error[:1000]
        self.recovery_state = "required" if recovery_required else "none"
        self.save()

    def finish(self, status: str = "succeeded") -> None:
        if status not in {"succeeded", "failed", "recovered", "aborted"}:
            raise TransactionError(f"unsupported terminal transaction status {status!r}")
        self.status = status
        if status == "succeeded":
            self.phase = "finalize"
            if "finalize" not in self.completed_phases and "finalize" in self.started_phases:
                self.completed_phases.append("finalize")
            self.recovery_state = "none"
            self.error = ""
        self.save()

    # -- recovery ----------------------------------------------------------

    def entered(self, phase: str) -> bool:
        return phase in self.started_phases

    def finished_phase(self, phase: str) -> bool:
        return phase in self.completed_phases

    def pending_phases(self) -> list[str]:
        """Mutating phases entered but not completed, in canonical order."""

        return [
            phase
            for phase in MUTATING_PHASES
            if phase in self.started_phases and phase not in self.completed_phases
        ]

    def needs_recovery(self) -> bool:
        return self.status == "running" or (
            self.status == "failed" and self.recovery_state == "required"
        )


@dataclass(frozen=True)
class RecoveryPlan:
    """Ordered, explicit recovery actions for an unfinished transaction."""

    transaction_id: str
    phase: str
    actions: tuple[str, ...]
    reconcile_packages: bool
    restore_system_snapshot: bool
    restore_user_snapshot: bool
    cleanup_partial_btrfs_snapshot: bool
    requires_boot_rollback_for_packages: bool
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_id": self.transaction_id,
            "phase": self.phase,
            "actions": list(self.actions),
            "reconcile_packages": self.reconcile_packages,
            "restore_system_snapshot": self.restore_system_snapshot,
            "restore_user_snapshot": self.restore_user_snapshot,
            "cleanup_partial_btrfs_snapshot": self.cleanup_partial_btrfs_snapshot,
            "requires_boot_rollback_for_packages": self.requires_boot_rollback_for_packages,
            "notes": list(self.notes),
        }


def recovery_plan(journal: Journal) -> RecoveryPlan:
    """Compute idempotent recovery actions for an interrupted transaction.

    Rules:
    * A Btrfs snapshot that was started but not completed is incomplete and is
      removed before retrying.
    * Any entered package phase requires dpkg/APT reconciliation, and because
      APT is not atomic, full package rollback requires booting the Btrfs
      snapshot (never silently claim packages were rolled back in-process).
    * Any entered system file phase restores the helper's file snapshot.
    * Any entered user/runtime/migration phase restores the user file snapshot
      and is safe to repeat because migrations are idempotent by marker.
    """

    pending = journal.pending_phases()
    actions: list[str] = []
    cleanup_snap = False
    reconcile_packages = False
    restore_system = False
    restore_user = False
    boot_rollback_packages = False
    notes: list[str] = []

    if journal.entered("snapshot") and not journal.finished_phase("snapshot"):
        cleanup_snap = True
        actions.append("delete-partial-btrfs-snapshot")
        notes.append("The pre-update snapshot was not completed cleanly; it will be removed.")

    if journal.entered("packages") or "packages" in pending:
        reconcile_packages = True
        actions.append("reconcile-packages")
        boot_rollback_packages = True
        notes.append(
            "dpkg/APT will be reconciled (interrupted operations configured); "
            "installed package versions are not rolled back in-process."
        )

    if journal.entered("system") or journal.entered("migrations"):
        restore_system = True
        actions.append("restore-system-snapshot")
        notes.append("System files changed by the transaction will be restored from its snapshot.")
        if journal.entered("migrations"):
            notes.append(
                "Applied migration markers are kept; migrations are idempotent. "
                "Unfinished migrations are retried on the next update."
            )

    if journal.entered("user") or journal.entered("runtime") or journal.entered("validation") or journal.entered("services"):
        restore_user = True
        actions.append("restore-user-snapshot")
        notes.append("User configuration changes will be restored from the update snapshot.")

    if boot_rollback_packages:
        actions.append("offer-boot-rollback")
        notes.append(
            "For a complete rollback of package changes, use the recorded Btrfs snapshot "
            "through the boot-integrated rollback flow."
        )

    actions.append("mark-transaction-recovered")
    return RecoveryPlan(
        transaction_id=journal.id,
        phase=journal.phase,
        actions=tuple(actions),
        reconcile_packages=reconcile_packages,
        restore_system_snapshot=restore_system,
        restore_user_snapshot=restore_user,
        cleanup_partial_btrfs_snapshot=cleanup_snap,
        requires_boot_rollback_for_packages=boot_rollback_packages,
        notes=tuple(notes),
    )


__all__ = [
    "Journal",
    "MUTATING_PHASES",
    "PHASES",
    "PHASE_INDEX",
    "RecoveryPlan",
    "SCHEMA_VERSION",
    "TransactionError",
    "atomic_write_json",
    "recovery_plan",
]
