"""Privileged ZNERTIA update helper.

Fixed verbs only; invoked as root through ``pkexec`` (Polkit) or terminal
``sudo`` fallback. Every root-side phase independently resolves and verifies
the target revision into root-owned staging before acting. The helper never
trusts a user checkout or accepts arbitrary command/paths from the caller.

Verbs:
  status
  snapshot     --channel CH [--revision SHA]
  packages     --transaction ID --channel CH --revision SHA
  system       --transaction ID --channel CH --revision SHA
  begin-phase  --transaction ID --channel CH --revision SHA --phase runtime|user
  complete-phase --transaction ID --channel CH --revision SHA --phase runtime|user
  migrate      --transaction ID --channel CH --revision SHA
  validate     --transaction ID --channel CH --revision SHA
  services     --transaction ID --channel CH --revision SHA
  finalize     --transaction ID --channel CH --revision SHA
  rollback     --snapshot NAME
  recover
  verify-boot

Recovery is phase-aware (see deploy.transaction.recovery_plan). APT is not
atomic: package reconciliation configures interrupted operations and leaves
installed versions in place; full package rollback requires the boot-verified
Btrfs snapshot rollback flow.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import stat
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from . import fetch, migrations, packages, signing, snapshots, system_layer, transaction
from .packages import CommandRunner, PackageError
from .signing import SignatureError, ToolRunner
from .snapshots import SnapshotError, SnapshotManager
from .system_layer import SystemLayerError
from .transaction import Journal, TransactionError, recovery_plan

HELPER_SCHEMA_VERSION = 1
_TXN_RE = re.compile(r"^[a-f0-9]{8,64}$")


class HelperError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "error",
        recovery: str = "",
        conflicts: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.recovery = recovery or "No unsafe changes were kept; inspect state and retry."
        self.conflicts = list(conflicts or [])


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


@dataclass
class HelperPaths:
    root: Path = Path("/")
    state_dir: Path | None = None
    repo_root: Path | None = None
    staging_dir: Path | None = None
    key_path: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        if self.state_dir is None:
            self.state_dir = self.root / "var" / "lib" / "znertia"
        self.state_dir = Path(self.state_dir)
        if self.repo_root is None:
            self.repo_root = self.root / "usr" / "share" / "znertia"
        self.repo_root = Path(self.repo_root)
        if self.staging_dir is None:
            self.staging_dir = self.state_dir / "staging"
        self.staging_dir = Path(self.staging_dir)
        if self.key_path is None:
            self.key_path = self.repo_root / "deploy" / "keys" / "release-signing-key.asc"
        self.key_path = Path(self.key_path)

    @property
    def transaction_path(self) -> Path:
        return self.state_dir / "update-transaction.json"

    @property
    def transactions_dir(self) -> Path:
        return self.state_dir / "transactions"

    @property
    def install_path(self) -> Path:
        return self.state_dir / "install.json"

    @property
    def system_state_path(self) -> Path:
        return self.state_dir / "system-state.json"

    @property
    def overrides_dir(self) -> Path:
        return self.state_dir / "overrides"

    @property
    def backups_dir(self) -> Path:
        return self.state_dir / "backups" / "system"

    @property
    def conflicts_dir(self) -> Path:
        return self.state_dir / "conflicts"

    @property
    def migrations_marker(self) -> Path:
        return self.state_dir / "migrations.json"

    @property
    def resolve_path(self) -> Path:
        return self.state_dir / "rollback-request.json"


class UpdateHelper:
    def __init__(
        self,
        paths: HelperPaths | None = None,
        *,
        repo_url: str = fetch.REPO_URL,
        key_path: Path | None = None,
        run: CommandRunner | None = None,
        git_run: ToolRunner | None = None,
        snapshot_manager: SnapshotManager | None = None,
        allow_local_remote: bool = False,
        require_signature: bool | None = None,
        progress: Callable[[str], None] | None = None,
        now: Callable[[], str] | None = None,
    ) -> None:
        self.paths = paths or HelperPaths()
        self.paths.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.paths.state_dir, 0o700)
        except OSError:
            pass
        self.repo_url = repo_url
        self.key_path = Path(key_path) if key_path is not None else self.paths.key_path
        self.run = run or packages._default_runner
        self._stream_packages = run is None
        self.git_run = git_run
        self.allow_local_remote = allow_local_remote
        self.require_signature = require_signature
        self.progress = progress or (lambda _message: None)
        self._now = now or _now
        self.snapshots = snapshot_manager or SnapshotManager(
            root=self.paths.root,
            state_dir=self.paths.state_dir,
            run=self.run,
        )

    # -- state helpers -----------------------------------------------------

    def _read_json(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _installed(self) -> dict[str, Any]:
        return self._read_json(self.paths.install_path)

    def _load_journal(self) -> Journal | None:
        path = self.paths.transaction_path
        if not path.is_file():
            return None
        try:
            return Journal.load(path)
        except TransactionError as exc:
            raise HelperError(
                str(exc),
                code="state",
                recovery=f"Inspect {self.paths.transaction_path}; do not delete an unknown journal blindly.",
            ) from exc

    def _require_journal(
        self, transaction_id: str, *, channel: str | None = None, revision: str | None = None
    ) -> Journal:
        if not _TXN_RE.fullmatch(transaction_id or ""):
            raise HelperError("invalid transaction id", code="validation")
        journal = self._load_journal()
        if journal is None or journal.id != transaction_id:
            raise HelperError(
                "no matching update transaction",
                code="state",
                recovery="Start the update again from the snapshot phase.",
            )
        if journal.status != "running":
            raise HelperError(
                f"update transaction is {journal.status}, not running",
                code="state",
            )
        if channel is not None and journal.channel != fetch.normalize_channel(channel):
            raise HelperError("transaction channel mismatch", code="validation")
        if revision is not None and journal.target_revision != fetch.normalize_revision(revision):
            raise HelperError("transaction revision mismatch", code="validation")
        return journal

    def _archive_journal(self, journal: Journal) -> None:
        self.paths.transactions_dir.mkdir(parents=True, exist_ok=True)
        _atomic_json(self.paths.transactions_dir / f"{journal.id}.json", journal.to_dict())
        self.paths.transaction_path.unlink(missing_ok=True)

    def _delete_owned_snapshot(self, journal: Journal, name: str) -> bool:
        if not name or not snapshots.SNAPSHOT_NAME_RE.fullmatch(name):
            return False
        metadata = self.snapshots._metadata()  # noqa: SLF001 - trusted manager state
        entry = metadata.get("snapshots", {}).get(name)
        if not isinstance(entry, dict) or str(entry.get("transaction_id", "")) != journal.id:
            return False
        try:
            self.snapshots.delete(name)
            return True
        except SnapshotError:
            return False

    def _stage(self, channel: str, revision: str = "") -> tuple[Path, str]:
        ref = fetch.normalize_channel(channel)
        remote = fetch.remote_branch_revision(self.repo_url, ref, run=self.git_run)
        if revision:
            intended = fetch.normalize_revision(revision)
            if intended != remote:
                raise HelperError(
                    "remote channel moved or target revision mismatch; nothing was changed",
                    code="revision-mismatch",
                    recovery=f"Remote {ref} is now {remote}. Re-check and confirm again.",
                )
            target = intended
        else:
            target = remote
        require_sig = (
            self.require_signature if self.require_signature is not None else (ref == "main")
        )
        try:
            staged = fetch.fetch_verified_checkout(
                self.repo_url,
                ref,
                target,
                self.paths.staging_dir / target,
                channel=ref,
                require_signature=require_sig,
                key_path=self.key_path,
                allow_local_remote=self.allow_local_remote,
                run=self.git_run,
            )
        except (fetch.FetchError, SignatureError) as exc:
            message = getattr(exc, "message", str(exc))
            raise HelperError(
                message,
                code="verification",
                recovery="Check network access, the selected channel, and signed release availability.",
            ) from exc
        return staged, target

    def _staged_for_journal(self, journal: Journal) -> tuple[Path, str]:
        """Return the already verified root-owned checkout for this transaction.

        Later helper verbs must never re-resolve the remote branch or download
        the revision again: a developer push mid-update would move the branch
        head and fail an otherwise healthy transaction, and transient network
        loss should not break package/system/validate phases. Reuse the
        snapshot-phase checkout only after verifying its path is inside the
        root-owned staging directory and still matches the exact commit.
        """

        target = fetch.normalize_revision(journal.target_revision)
        raw = str(
            journal.metadata.get("staged_path", "")
            or (self.paths.staging_dir / target)
        )
        staging_root = self.paths.staging_dir.resolve()
        if raw:
            try:
                resolved = Path(raw).resolve(strict=True)
            except OSError:
                resolved = None
            if resolved is not None and (
                resolved == staging_root or staging_root in resolved.parents
            ) and resolved.name == target:
                if fetch.staging_ready(
                    resolved,
                    self.repo_url,
                    target,
                    run=self.git_run,
                ):
                    if journal.metadata.get("staged_path") != str(resolved):
                        journal.metadata["staged_path"] = str(resolved)
                        journal.save()
                    return resolved, target
        try:
            staged, fetched_target = self._stage(journal.channel, target)
        except HelperError:
            raise
        if fetched_target != target:
            raise HelperError(
                "staged revision no longer matches the transaction target",
                code="revision-mismatch",
                recovery="Run recover, then start a new update from CHECK FOR UPDATES.",
            )
        journal.metadata["staged_path"] = str(staged)
        journal.save()
        return staged, target

    def _checkpoint(self, journal: Journal, phase: str, result: Any) -> None:
        journal.complete(phase, result)
        self.progress(f"{phase} complete")

    # -- verbs -------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        journal = self._load_journal()
        installed = self._installed()
        btrfs = self.snapshots.available()
        snapshots_list: list[dict[str, Any]] = []
        if btrfs:
            try:
                snapshots_list = [item.to_dict() for item in self.snapshots.list()]
            except SnapshotError:
                snapshots_list = []
        journal_info = None
        if journal is not None:
            journal_info = {
                "id": journal.id,
                "channel": journal.channel,
                "previous_revision": journal.previous_revision,
                "target_revision": journal.target_revision,
                "phase": journal.phase,
                "status": journal.status,
                "recovery_state": journal.recovery_state,
                "needs_recovery": journal.needs_recovery(),
            }
        return {
            "ok": True,
            "schema_version": HELPER_SCHEMA_VERSION,
            "installed": installed,
            "btrfs": btrfs,
            "filesystem": str(
                installed.get("filesystem", "")
                or self.snapshots.root_filesystem()
                or "unknown"
            ),
            "rollback_available": btrfs,
            "rollback_unavailable_reason": self.snapshots.rollback_unavailable_reason(),
            "snapshots": snapshots_list,
            "rollback": self.snapshots.rollback_status(),
            "journal": journal_info,
            "overrides_dir": str(self.paths.overrides_dir),
            "state_dir": str(self.paths.state_dir),
        }

    def snapshot(self, *, channel: str = "", revision: str = "") -> dict[str, Any]:
        existing = self._load_journal()
        if existing is not None and existing.needs_recovery():
            raise HelperError(
                f"an unfinished update transaction ({existing.id}, phase {existing.phase}) exists",
                code="recovery-required",
                recovery="Run recover before starting a new update.",
            )
        installed = self._installed()
        ref = fetch.normalize_channel(channel or str(installed.get("channel", "main") or "main"))
        self.progress("Verifying target revision into root-owned staging…")
        staged, target = self._stage(ref, revision)
        previous = str(installed.get("installed_revision", "") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{40}", previous):
            previous = ""
        try:
            journal = Journal.begin(
                self.paths.transaction_path,
                channel=ref,
                previous_revision=previous,
                target_revision=target,
                metadata={"staged_revision": target, "staged_path": str(staged)},
            )
        except TransactionError as exc:
            raise HelperError(str(exc), code="state") from exc

        # Preflight: compute the full system-layer plan before creating a
        # snapshot or touching packages. Structural/override conflicts stop the
        # transaction here with no managed file changed.
        try:
            preflight = system_layer.plan_system(
                staged,
                live_root=self.paths.root,
                state_path=self.paths.system_state_path,
                overrides_dir=self.paths.overrides_dir,
                backups_dir=self.paths.backups_dir,
                timestamp=self._now(),
            )
        except SystemLayerError as exc:
            journal.fail(exc.message, recovery_required=False)
            self._archive_journal(journal)
            raise HelperError(exc.message, code="preflight") from exc
        if preflight.conflicts:
            recorded = system_layer.record_conflicts(
                preflight,
                live_root=self.paths.root,
                conflict_root=self.paths.conflicts_dir,
                timestamp=self._now().replace(":", "").replace("-", ""),
            )
            conflicts = [
                {
                    "live": change.live,
                    "reason": change.reason,
                    "backup": change.backup_path,
                    "saved_copy": next(
                        (
                            item.get("backup", "")
                            for item in recorded
                            if item.get("live") == change.live
                        ),
                        "",
                    ),
                }
                for change in preflight.conflicts
            ]
            message = "system layer conflicts: " + ", ".join(
                change.live for change in preflight.conflicts[:8]
            )
            journal.metadata["system_conflicts"] = conflicts
            journal.fail(message, recovery_required=False)
            self._archive_journal(journal)
            raise HelperError(
                "system layer conflicts; no files were changed",
                code="conflict",
                recovery=(
                    "Review every listed conflict; originals are preserved and "
                    "copies saved under /var/lib/znertia/conflicts."
                ),
                conflicts=conflicts,
            )
        journal.metadata["preflight"] = {
            "system_changes": len(preflight.material),
            "system_unchanged": len(preflight.unchanged),
        }
        try:
            self._checkpoint(journal, "preflight", {"staged_revision": target})
            journal.enter("confirmation")
            self._checkpoint(journal, "confirmation", {"confirmed": True})
            journal.enter("authorization")
            self._checkpoint(journal, "authorization", {"method": "privileged-helper"})
            journal.enter("snapshot")
        except TransactionError as exc:
            raise HelperError(str(exc), code="state") from exc

        snapshot_info: dict[str, Any]
        if self.snapshots.available():
            name = f"znertia-{journal.id[:16]}"
            journal.metadata["snapshot_name"] = name
            journal.save()
            self.progress(f"Creating read-only Btrfs snapshot {name}…")
            try:
                info = self.snapshots.create(
                    name,
                    transaction_id=journal.id,
                    revision=previous,
                    channel=ref,
                )
            except SnapshotError as exc:
                raise HelperError(
                    exc.message,
                    code="snapshot",
                    recovery="The pre-update snapshot could not be created; no system files were changed. Run recover, then retry.",
                ) from exc
            snapshot_info = {"kind": "btrfs", "available": True, **info.to_dict()}
        else:
            reason = self.snapshots.rollback_unavailable_reason()
            snapshot_info = {
                "kind": "none",
                "available": False,
                "reason": (
                    f"Boot rollback is unavailable ({reason}); config-level snapshots still apply."
                    if reason
                    else "Btrfs snapshotting is unavailable on this installation; config-level snapshots still apply."
                ),
            }
        self._checkpoint(journal, "snapshot", snapshot_info)
        return {
            "ok": True,
            "transaction_id": journal.id,
            "channel": ref,
            "target_revision": target,
            "previous_revision": previous,
            "snapshot": snapshot_info,
        }

    def packages(
        self, *, transaction_id: str, channel: str = "", revision: str = ""
    ) -> dict[str, Any]:
        journal = self._require_journal(transaction_id, channel=channel or None, revision=revision or None)
        staged, target = self._staged_for_journal(journal)
        journal.enter("packages")
        self.progress("Packages: reading installed package state…")
        try:
            declared = packages.load_declared(staged)
            installed = packages.query_installed(self.run)
            versions_before = packages.query_installed_versions(self.run)
            pending = packages.dpkg_audit_pending(self.run)
            plan = packages.build_plan(declared, installed, dpkg_audit_pending=pending)
            self.progress(
                "Packages: "
                f"{len(plan.install)} install, {len(plan.backports_install)} backport, "
                f"upgrade={'yes' if plan.upgrade else 'no'}"
            )
            records = packages.apply_package_plan(
                plan,
                run=self.run,
                on_progress=self.progress,
                stream=self._stream_packages,
            )
            versions_after = packages.query_installed_versions(self.run)
        except PackageError as exc:
            raise HelperError(
                exc.message,
                code="packages",
                recovery="APT/dpkg are not atomic; run recover to reconcile interrupted package operations, or use the Btrfs snapshot rollback.",
            ) from exc
        newly_installed = sorted(set(versions_after) - set(versions_before))
        upgraded = sorted(
            name
            for name in set(versions_after) & set(versions_before)
            if versions_after[name] != versions_before[name]
        )
        package_changes = {
            "installed": len(newly_installed),
            "upgraded": len(upgraded),
            "total": len(newly_installed) + len(upgraded),
            "packages": newly_installed + upgraded,
        }
        self.progress(
            f"Packages: {package_changes['total']} changed "
            f"({package_changes['installed']} new, {package_changes['upgraded']} upgraded)"
        )
        result = {
            "plan": plan.to_dict(),
            "records": records,
            "declared": declared.to_dict(),
            "audit_pending_before": pending,
            "changes": package_changes,
        }
        self._checkpoint(journal, "packages", result)
        return {"ok": True, "transaction_id": journal.id, "packages": result}

    def system(
        self, *, transaction_id: str, channel: str = "", revision: str = ""
    ) -> dict[str, Any]:
        journal = self._require_journal(transaction_id, channel=channel or None, revision=revision or None)
        staged, target = self._staged_for_journal(journal)
        journal.enter("system")
        try:
            plan = system_layer.plan_system(
                staged,
                live_root=self.paths.root,
                state_path=self.paths.system_state_path,
                overrides_dir=self.paths.overrides_dir,
                backups_dir=self.paths.backups_dir,
                timestamp=self._now(),
            )
        except SystemLayerError as exc:
            raise HelperError(exc.message, code="system") from exc
        if plan.conflicts:
            recorded = system_layer.record_conflicts(
                plan,
                live_root=self.paths.root,
                conflict_root=self.paths.conflicts_dir,
                timestamp=self._now().replace(":", "").replace("-", ""),
            )
            conflicts = [
                {
                    "live": change.live,
                    "reason": change.reason,
                    "backup": change.backup_path,
                    "saved_copy": next(
                        (item.get("backup", "") for item in recorded if item.get("live") == change.live),
                        "",
                    ),
                }
                for change in plan.conflicts
            ]
            journal.metadata["system_conflicts"] = conflicts
            journal.fail(
                "system layer conflicts: " + ", ".join(change.live for change in plan.conflicts[:8]),
                recovery_required=True,
            )
            raise HelperError(
                "system layer conflicts; no managed files were overwritten",
                code="conflict",
                recovery="Review every listed conflict; originals are preserved and copies saved under /var/lib/znertia/conflicts.",
                conflicts=conflicts,
            )
        try:
            snapshot_entries = system_layer.snapshot_live_files(
                plan,
                live_root=self.paths.root,
                snapshot_dir=self.paths.transactions_dir / journal.id / "system",
                state_path=self.paths.system_state_path,
            )
        except (OSError, SystemLayerError) as exc:
            raise HelperError(
                f"cannot snapshot system files before update: {exc}",
                code="snapshot",
                recovery="No system files were changed. Run recover to clear the transaction.",
            ) from exc
        self.progress(
            f"System layer: {len(plan.material)} file(s) to update, "
            f"{len(plan.unchanged)} unchanged"
        )
        journal.metadata["system_snapshot"] = snapshot_entries
        journal.save()
        try:
            result = system_layer.apply_system(
                plan,
                live_root=self.paths.root,
                state_path=self.paths.system_state_path,
                timestamp=self._now(),
            )
        except (OSError, SystemLayerError) as exc:
            raise HelperError(
                f"system layer apply failed: {exc}",
                code="system",
                recovery="Run recover to restore system files from the transaction snapshot.",
            ) from exc
        self._checkpoint(journal, "system", result)
        return {"ok": True, "transaction_id": journal.id, "system": result}

    def begin_phase(
        self,
        *,
        transaction_id: str,
        phase: str,
        channel: str = "",
        revision: str = "",
    ) -> dict[str, Any]:
        """Enter a user-side phase (runtime/user) in the root journal.

        The root helper does not write home-directory files. The user update
        manager performs those phases in the user's own session; this verb
        only records the phase boundary so an interrupted transaction can be
        recovered correctly. Phase names are strictly whitelisted and no
        caller-supplied paths are accepted.
        """

        if phase not in {"runtime", "user"}:
            raise HelperError(
                f"phase {phase!r} is not user-side; expected runtime or user",
                code="validation",
            )
        journal = self._require_journal(
            transaction_id, channel=channel or None, revision=revision or None
        )
        try:
            journal.enter(phase)
        except TransactionError as exc:
            raise HelperError(str(exc), code="state") from exc
        return {
            "ok": True,
            "transaction_id": journal.id,
            "phase": phase,
            "status": journal.status,
        }

    def complete_phase(
        self,
        *,
        transaction_id: str,
        phase: str,
        channel: str = "",
        revision: str = "",
    ) -> dict[str, Any]:
        if phase not in {"runtime", "user"}:
            raise HelperError(
                f"phase {phase!r} is not user-side; expected runtime or user",
                code="validation",
            )
        journal = self._require_journal(
            transaction_id, channel=channel or None, revision=revision or None
        )
        if journal.phase != phase:
            raise HelperError(
                f"transaction is in phase {journal.phase!r}, not {phase!r}",
                code="state",
            )
        try:
            self._checkpoint(journal, phase, {"completed_at": self._now()})
        except TransactionError as exc:
            raise HelperError(str(exc), code="state") from exc
        return {
            "ok": True,
            "transaction_id": journal.id,
            "phase": phase,
            "status": journal.status,
        }

    def migrate(
        self, *, transaction_id: str, channel: str = "", revision: str = ""
    ) -> dict[str, Any]:
        journal = self._require_journal(transaction_id, channel=channel or None, revision=revision or None)
        staged, _target = self._staged_for_journal(journal)
        journal.enter("migrations")
        try:
            pending = [
                item
                for item in migrations.discover_migrations(staged)
                if item.id not in migrations.load_marker(self.paths.migrations_marker).get("applied", {})
            ]
        except migrations.MigrationError as exc:
            raise HelperError(exc.message, code="migrations") from exc
        paths_to_snapshot: list[str] = [str(self.paths.migrations_marker)]
        for migration in pending:
            for action in migration.actions:
                # Directory creation is idempotent and cannot be snapshotted as
                # a file; only file/symlink targets need restore backups.
                if action.get("type") == "ensure_dir":
                    continue
                path = str(action.get("path", ""))
                if path and path not in paths_to_snapshot:
                    paths_to_snapshot.append(path)
        try:
            entries = _snapshot_abs_paths(
                paths_to_snapshot,
                root=self.paths.root,
                snapshot_dir=self.paths.transactions_dir / journal.id / "migrations",
            )
        except OSError as exc:
            raise HelperError(
                f"cannot snapshot migration targets: {exc}",
                code="snapshot",
            ) from exc
        self.progress(f"Migrations: {len(pending)} pending")
        journal.metadata["migration_snapshot"] = entries
        journal.save()
        try:
            result = migrations.run_migrations(
                staged,
                root=self.paths.root,
                marker_path=self.paths.migrations_marker,
                on_progress=self.progress,
            )
        except migrations.MigrationError as exc:
            raise HelperError(
                exc.message,
                code="migrations",
                recovery="Migrations are idempotent; run recover to restore snapshot targets, then retry.",
            ) from exc
        self.progress(f"Migrations: {len(result.get('applied', []))} applied")
        self._checkpoint(journal, "migrations", result)
        return {"ok": True, "transaction_id": journal.id, "migrations": result}

    def validate(
        self, *, transaction_id: str, channel: str = "", revision: str = ""
    ) -> dict[str, Any]:
        journal = self._require_journal(transaction_id, channel=channel or None, revision=revision or None)
        staged, _target = self._staged_for_journal(journal)
        journal.enter("validation")
        checks: list[str] = []
        problems: list[str] = []
        policy = self.paths.root / "usr/share/polkit-1/actions/org.znertia.update.policy"
        if not policy.is_file():
            problems.append(f"missing polkit policy: {policy}")
        else:
            checks.append("polkit policy present")
        unit = self.paths.root / "etc/systemd/system/znertia-rollback-verify.service"
        if not unit.is_file():
            problems.append(f"missing rollback verification unit: {unit}")
        else:
            checks.append("rollback verification unit present")
        timer = self.paths.root / "etc/systemd/system/znertia-rollback-verify.timer"
        if not timer.is_file():
            problems.append(f"missing rollback verification timer: {timer}")
        else:
            checks.append("rollback verification timer present")
        helper_link = self.paths.root / "usr/libexec/znertia-update-helper"
        if not (helper_link.exists() or helper_link.is_symlink()):
            problems.append(f"missing helper entrypoint: {helper_link}")
        else:
            checks.append("update helper entrypoint present")
        plan = system_layer.plan_system(
            staged,
            live_root=self.paths.root,
            state_path=self.paths.system_state_path,
            overrides_dir=self.paths.overrides_dir,
            backups_dir=self.paths.backups_dir,
        )
        if plan.conflicts:
            problems.extend(f"system conflict: {change.live}" for change in plan.conflicts)
        elif plan.material:
            problems.extend(f"system layer not applied: {change.live}" for change in plan.material[:10])
        else:
            checks.append("system layer matches verified revision")
        if problems:
            raise HelperError(
                "system validation failed: " + "; ".join(problems[:4]),
                code="validation",
                recovery="Run recover to restore the pre-update snapshot, then inspect the applied revision.",
            )
        result = {"checks": checks, "system_unchanged": len(plan.unchanged), "problems": []}
        self.progress(f"Validation: {len(checks)} system check(s) passed")
        self._checkpoint(journal, "validation", result)
        return {"ok": True, "transaction_id": journal.id, "validation": result}

    def services(
        self, *, transaction_id: str, channel: str = "", revision: str = ""
    ) -> dict[str, Any]:
        journal = self._require_journal(transaction_id, channel=channel or None, revision=revision or None)
        journal.enter("services")
        system_result = journal.results.get("system", {})
        affected = system_result.get("services", []) if isinstance(system_result, Mapping) else []
        if not isinstance(affected, list):
            affected = []
        restarted: list[str] = []
        skipped: list[dict[str, str]] = []
        if affected:
            self.progress(f"Services: checking {len(affected)} affected unit(s)")
        for service in affected:
            name = str(service)
            if not re.fullmatch(r"[A-Za-z0-9_.@-]+\.(service|socket|timer|target)", name):
                raise HelperError(f"invalid unit name {name!r}", code="services")
            active = self.run(
                ["systemctl", "is-active", "--quiet", name], None, 20.0
            )
            if not active.ok:
                skipped.append({"service": name, "reason": "not active; will start on next boot if enabled"})
                continue
            result = self.run(["systemctl", "try-restart", name], None, 120.0)
            if not result.ok:
                detail = (result.stderr.strip() or result.stdout.strip()).splitlines()
                raise HelperError(
                    f"restarting {name} failed: {detail[-1] if detail else result.returncode}",
                    code="services",
                    recovery="Run recover to restore the pre-update snapshot, then inspect the unit.",
                )
            restarted.append(name)
        data = {"restarted": restarted, "skipped": skipped}
        if affected:
            self.progress(
                f"Services: {len(restarted)} restarted, {len(skipped)} skipped"
            )
        self._checkpoint(journal, "services", data)
        return {"ok": True, "transaction_id": journal.id, "services": data}

    def finalize(
        self, *, transaction_id: str, channel: str = "", revision: str = ""
    ) -> dict[str, Any]:
        journal = self._require_journal(transaction_id, channel=channel or None, revision=revision or None)
        journal.enter("finalize")
        installed = self._installed()
        installed.update(
            {
                "schema_version": installed.get("schema_version", 1),
                "channel": journal.channel,
                "installed_revision": journal.target_revision,
                "updated_at": self._now(),
            }
        )
        # Persist the installed revision before marking the journal succeeded:
        # a failed metadata write must leave an unfinished transaction that
        # recover can reconcile instead of an archived success with stale state.
        try:
            _atomic_json(self.paths.install_path, installed)
        except OSError as exc:
            raise HelperError(
                f"cannot record installed revision: {exc}",
                code="finalize",
                recovery="System files and packages were applied, but install metadata was not updated; run recover to reconcile and then retry.",
            ) from exc
        journal.complete("finalize", {"finished_at": self._now()})
        journal.finish("succeeded")
        result = journal.to_dict()
        self._archive_journal(journal)
        return {
            "ok": True,
            "transaction_id": journal.id,
            "installed_revision": journal.target_revision,
            "channel": journal.channel,
            "journal": result,
        }

    def recover(self) -> dict[str, Any]:
        journal = self._load_journal()
        if journal is None:
            return {"ok": True, "recovered": False, "message": "No interrupted update transaction."}
        plan = recovery_plan(journal)
        journal.recovery_state = "reconciling"
        journal.save()
        performed: list[str] = []

        if plan.cleanup_partial_btrfs_snapshot:
            name = str(journal.metadata.get("snapshot_name", "") or "")
            if not name:
                snap = journal.results.get("snapshot", {})
                if isinstance(snap, Mapping):
                    name = str(snap.get("name", "") or "")
            if name and self._delete_owned_snapshot(journal, name):
                performed.append(f"deleted-partial-snapshot:{name}")
            else:
                performed.append("no-partial-snapshot-to-delete")

        if plan.reconcile_packages:
            try:
                reconciled = packages.reconcile_interrupted(
                    run=self.run, on_progress=self.progress
                )
                performed.append("reconciled-packages")
            except PackageError as exc:
                journal.fail(f"package reconciliation failed: {exc.message}", recovery_required=True)
                raise HelperError(
                    f"package reconciliation failed: {exc.message}",
                    code="recovery",
                    recovery="dpkg/APT are still inconsistent; boot the Btrfs snapshot rollback or repair dpkg manually, then run recover again.",
                ) from exc
            journal.metadata["package_reconciliation"] = reconciled
            journal.save()

        try:
            migration_snapshot = journal.metadata.get("migration_snapshot", [])
            if plan.restore_system_snapshot and isinstance(migration_snapshot, list) and migration_snapshot:
                system_layer.restore_live_files(
                    migration_snapshot, live_root=self.paths.root
                )
                performed.append("restored-migration-targets")
            system_snapshot = journal.metadata.get("system_snapshot", [])
            if plan.restore_system_snapshot and isinstance(system_snapshot, list) and system_snapshot:
                system_layer.restore_live_files(
                    system_snapshot,
                    live_root=self.paths.root,
                    state_path=self.paths.system_state_path,
                )
                performed.append("restored-system-files")
        except (OSError, SystemLayerError) as exc:
            journal.fail(f"system recovery failed: {exc}", recovery_required=True)
            raise HelperError(
                f"system recovery failed: {exc}",
                code="recovery",
                recovery="System files may be partially restored; use the Btrfs snapshot rollback.",
            ) from exc

        journal.metadata["recovery"] = {
            "recovered_at": self._now(),
            "actions": list(plan.actions),
            "performed": performed,
            "notes": list(plan.notes),
            "requires_boot_rollback_for_packages": plan.requires_boot_rollback_for_packages,
            "original_error": journal.error,
        }
        journal.error = ""
        journal.finish("recovered")
        self._archive_journal(journal)
        return {
            "ok": True,
            "recovered": True,
            "transaction_id": journal.id,
            "actions": list(plan.actions),
            "performed": performed,
            "notes": list(plan.notes),
            "requires_boot_rollback_for_packages": plan.requires_boot_rollback_for_packages,
            "requires_user_recovery": plan.restore_user_snapshot,
        }

    def rollback(self, *, snapshot: str) -> dict[str, Any]:
        # Bootable rollback is a Btrfs-only feature. On ext2/ext3/ext4/xfs/
        # f2fs roots there is simply nothing to roll back to; fail with a
        # clear, actionable message instead of a cryptic tool error. The
        # file-level recover path (config snapshots) remains available.
        if not self.snapshots.available():
            reason = self.snapshots.rollback_unavailable_reason()
            if not reason:
                filesystem = self.snapshots.root_filesystem() or "unknown"
                reason = f"snapshot rollback is not available on a {filesystem} root filesystem"
            raise HelperError(
                reason,
                code="unsupported-filesystem",
                recovery=(
                    "Filesystem-level rollback requires an unencrypted non-RAID "
                    "Btrfs root. On this installation use 'recover' to restore "
                    "configuration files changed by an interrupted update, or reinstall."
                ),
            )
        journal = self._load_journal()
        if journal is not None and journal.needs_recovery():
            raise HelperError(
                "an unfinished update transaction exists; recover it before scheduling a rollback",
                code="recovery-required",
            )
        try:
            request = self.snapshots.schedule_rollback(snapshot)
        except SnapshotError as exc:
            raise HelperError(exc.message, code="rollback", recovery=exc.recovery) from exc
        return {
            "ok": True,
            **request.to_dict(),
            "reboot_required": True,
            "verified": False,
            "message": "Rollback scheduled; reboot required. Success is only reported after boot verification.",
        }

    def verify_boot(self) -> dict[str, Any]:
        try:
            result = self.snapshots.verify_boot()
        except SnapshotError as exc:
            raise HelperError(exc.message, code="verify-boot", recovery=exc.recovery) from exc
        if result.get("verified"):
            snapshot_name = str(result.get("snapshot", "") or "")
            revision = ""
            channel = ""
            try:
                metadata = self.snapshots._metadata()  # noqa: SLF001 - trusted manager state
                entry = metadata.get("snapshots", {}).get(snapshot_name)
                if isinstance(entry, Mapping):
                    revision = str(entry.get("revision", "") or "").lower()
                    channel = fetch.normalize_channel(
                        str(entry.get("channel", "") or "") or "main"
                    )
            except (SnapshotError, fetch.FetchError):
                revision = ""
                channel = ""
            if revision and re.fullmatch(r"[0-9a-f]{40}", revision):
                installed = self._installed()
                installed.update(
                    {
                        "channel": channel or installed.get("channel", "main"),
                        "installed_revision": revision,
                        "updated_at": self._now(),
                    }
                )
                try:
                    _atomic_json(self.paths.install_path, installed)
                except OSError as exc:
                    raise HelperError(
                        f"rollback boot verified but installed revision could not be recorded: {exc}",
                        code="verify-boot",
                        recovery="Record /var/lib/znertia/install.json manually or run recover.",
                    ) from exc
        return {"ok": True, **result}


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    import tempfile

    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp = Path(temporary)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        temp.unlink(missing_ok=True)
        raise


def _snapshot_abs_paths(
    paths: list[str], *, root: Path, snapshot_dir: Path
) -> list[dict[str, Any]]:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    for index, absolute in enumerate(paths):
        if not absolute.startswith("/") or ".." in Path(absolute).parts:
            raise OSError(f"unsafe snapshot path: {absolute}")
        target = Path(root) / absolute.lstrip("/")
        entry: dict[str, Any] = {"path": absolute, "kind": "missing", "mode": 0}
        if target.is_symlink():
            entry["kind"] = "symlink"
            entry["target"] = os.readlink(target)
        elif target.is_file():
            backup = snapshot_dir / f"file-{index:04d}"
            backup.write_bytes(target.read_bytes())
            os.chmod(backup, 0o600)
            entry.update(
                {
                    "kind": "file",
                    "backup": str(backup),
                    "mode": stat.S_IMODE(target.stat().st_mode),
                }
            )
        elif target.is_dir():
            raise OSError(f"directory at migration file path: {absolute}")
        entries.append(entry)
    return entries


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="znertia-update-helper",
        description="Privileged ZNERTIA update helper (fixed verbs only).",
    )
    sub = parser.add_subparsers(dest="verb", required=True)
    sub.add_parser("status")
    snap = sub.add_parser("snapshot")
    snap.add_argument("--channel", default="main")
    snap.add_argument("--revision", default="")
    for verb in ("packages", "system", "migrate", "validate", "services", "finalize"):
        item = sub.add_parser(verb)
        item.add_argument("--transaction", required=True)
        item.add_argument("--channel", default="main")
        item.add_argument("--revision", required=True)
    for verb in ("begin-phase", "complete-phase"):
        item = sub.add_parser(verb)
        item.add_argument("--transaction", required=True)
        item.add_argument("--channel", default="main")
        item.add_argument("--revision", required=True)
        item.add_argument("--phase", required=True, choices=("runtime", "user"))
    rollback = sub.add_parser("rollback")
    rollback.add_argument("--snapshot", required=True)
    sub.add_parser("recover")
    sub.add_parser("verify-boot")
    return parser


def _dispatch(helper: UpdateHelper, args: argparse.Namespace) -> dict[str, Any]:
    if args.verb == "status":
        return helper.status()
    if args.verb == "snapshot":
        return helper.snapshot(channel=args.channel, revision=args.revision)
    if args.verb == "rollback":
        return helper.rollback(snapshot=args.snapshot)
    if args.verb == "recover":
        return helper.recover()
    if args.verb == "verify-boot":
        return helper.verify_boot()
    if args.verb == "packages":
        return helper.packages(
            transaction_id=args.transaction, channel=args.channel, revision=args.revision
        )
    if args.verb == "system":
        return helper.system(
            transaction_id=args.transaction, channel=args.channel, revision=args.revision
        )
    if args.verb == "begin-phase":
        return helper.begin_phase(
            transaction_id=args.transaction,
            phase=args.phase,
            channel=args.channel,
            revision=args.revision,
        )
    if args.verb == "complete-phase":
        return helper.complete_phase(
            transaction_id=args.transaction,
            phase=args.phase,
            channel=args.channel,
            revision=args.revision,
        )
    if args.verb == "migrate":
        return helper.migrate(
            transaction_id=args.transaction, channel=args.channel, revision=args.revision
        )
    if args.verb == "validate":
        return helper.validate(
            transaction_id=args.transaction, channel=args.channel, revision=args.revision
        )
    if args.verb == "services":
        return helper.services(
            transaction_id=args.transaction, channel=args.channel, revision=args.revision
        )
    if args.verb == "finalize":
        return helper.finalize(
            transaction_id=args.transaction, channel=args.channel, revision=args.revision
        )
    raise HelperError(f"unknown helper verb {args.verb!r}", code="usage")


def main(
    argv: list[str] | None = None,
    *,
    helper_factory: Callable[[], UpdateHelper] | None = None,
    require_root: bool = True,
) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 2)
    if require_root and os.geteuid() != 0:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "znertia-update-helper must run as root via pkexec or sudo",
                    "code": "permission",
                    "recovery": "Invoke through the update manager (Polkit) or terminal sudo fallback.",
                },
                sort_keys=True,
            )
        )
        return 77

    def progress(message: str) -> None:
        print(f"PROGRESS|{message}", file=sys.stderr, flush=True)

    try:
        if helper_factory is None:
            helper = UpdateHelper(progress=progress)
        else:
            helper = helper_factory()
        payload = _dispatch(helper, args)
    except HelperError as exc:
        payload = {
            "ok": False,
            "error": exc.message,
            "code": exc.code,
            "recovery": exc.recovery,
            "conflicts": exc.conflicts,
        }
        print(json.dumps(payload, sort_keys=True))
        return 1
    except (
        SystemLayerError,
        SnapshotError,
        PackageError,
        migrations.MigrationError,
        fetch.FetchError,
        SignatureError,
    ) as exc:
        message = getattr(exc, "message", str(exc))
        payload = {
            "ok": False,
            "error": message,
            "code": "error",
            "recovery": getattr(exc, "recovery", "") or "Run recover, then inspect the transaction state.",
            "conflicts": [],
        }
        print(json.dumps(payload, sort_keys=True))
        return 1
    except Exception as exc:  # noqa: BLE001 - never leak a traceback to the TUI parser
        payload = {
            "ok": False,
            "error": f"{exc.__class__.__name__}: {exc}"[:800],
            "code": "internal",
            "recovery": "Run recover; if the problem persists inspect /var/lib/znertia/update-transaction.json.",
            "conflicts": [],
        }
        print(json.dumps(payload, sort_keys=True))
        return 1
    print(json.dumps(payload, sort_keys=True))
    return 0



__all__ = [
    "HELPER_SCHEMA_VERSION",
    "HelperError",
    "HelperPaths",
    "UpdateHelper",
    "main",
]
