from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from deploy.engine import DeployEngine
from deploy.helper import HelperPaths, UpdateHelper
from deploy.privileged import PrivilegedError
from deploy.transaction import Journal
from deploy.update import (
    SCHEMA_VERSION,
    UpdateConflict,
    UpdateEngine,
    UpdateError,
    UpdateRollbackError,
    _atomic_write_json,
    _checkout,
    _snapshot_paths,
)
from tests.deploy.helpers import MANIFEST_HEADER

REPO_ROOT = Path(__file__).resolve().parents[1]

MANAGED_PATHS = r"""
[[paths]]
component = "test"
live = "~/.config/znertia-update-test/app.txt"
repo = "src/app.txt"
class = "source"
strategy = "copy"

[[paths]]
component = "test"
live = "~/.config/znertia-update-test/other.txt"
repo = "src/other.txt"
class = "source"
strategy = "copy"
"""

UPSTREAM = """\
schema_version = 1
manifest_version = "test"
project = "znertia"

[policy]
require_checksums = true

[apt]
runtime = []

[apt.optional]
packages = []

[commands]
required = []

[commands.optional]
names = []

[warnings]
items = []

[[runtime]]
name = "tool"
kind = "single-binary"
version = "1.0.0"
install_root = "~/.local/share/walker-runtime"
current_link = "~/.local/share/walker-runtime/current"
command = "tool"
binary = "tool"
source = "upstream-release"
license = "MIT"
url = "https://example.invalid/tool.tar.gz"
checksum = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
committed = false
"""


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        text=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "ZNERTIA Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "ZNERTIA Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    )
    return result.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").lower()


def _successful_validation(**_kwargs: Any) -> list[str]:
    return ["validation ok"]


class FakeHelper:
    def __init__(self) -> None:
        self.calls: list[Any] = []
        self.snapshot_error: PrivilegedError | None = None
        self.phase_errors: dict[str, PrivilegedError] = {}
        self.recover_error: BaseException | None = None
        self.recover_payload: dict[str, Any] = {
            "ok": True,
            "recovered": False,
            "actions": ["reconcile-packages", "restore-system-snapshot"],
            "performed": ["reconciled-packages", "restored-system-files"],
            "notes": ["dpkg reconciled"],
            "requires_boot_rollback_for_packages": True,
        }
        self.verify_boot_payload: dict[str, Any] = {
            "ok": True,
            "verified": True,
            "status": "verified",
            "id": "abc123def456",
            "snapshot": "znertia-txn",
            "clone_subvolume": "@snapshots/znertia-rollback-abc123def456",
            "verified_at": "2026-01-01T00:00:00+00:00",
            "boot_id": "boot-1",
        }
        self.verify_boot_error: PrivilegedError | None = None
        self.transaction_id = "a" * 32
        self.snapshot_name = "znertia-txn"
        self.previous_revision = "1" * 40
        self.package_changes = {"installed": 0, "upgraded": 0, "total": 0}
        self.system_changed = ["/usr/libexec/znertia-update-helper"]

    def _record(self, name: str, **kwargs: Any) -> None:
        phase = kwargs.get("phase")
        self.calls.append((name, phase) if phase else name)

    def snapshot(self, *, channel: str, revision: str = "", on_progress: Any = None) -> dict[str, Any]:
        self._record("snapshot", channel=channel, revision=revision)
        if self.snapshot_error is not None:
            raise self.snapshot_error
        return {
            "ok": True,
            "transaction_id": self.transaction_id,
            "channel": channel,
            "target_revision": revision,
            "previous_revision": self.previous_revision,
            "snapshot": {
                "kind": "btrfs",
                "available": True,
                "name": self.snapshot_name,
                "path": f"/.snapshots/{self.snapshot_name}",
            },
        }

    def packages(self, **kwargs: Any) -> dict[str, Any]:
        self._record("packages", **kwargs)
        if "packages" in self.phase_errors:
            raise self.phase_errors["packages"]
        return {
            "ok": True,
            "transaction_id": self.transaction_id,
            "packages": {"plan": {}, "changes": dict(self.package_changes)},
        }

    def system(self, **kwargs: Any) -> dict[str, Any]:
        self._record("system", **kwargs)
        if "system" in self.phase_errors:
            raise self.phase_errors["system"]
        return {
            "ok": True,
            "transaction_id": self.transaction_id,
            "system": {
                "changed": list(self.system_changed),
                "unchanged": 4,
                "services": ["znertia-rollback-verify.service"],
                "warnings": [],
            },
        }

    def begin_phase(self, **kwargs: Any) -> dict[str, Any]:
        self._record("begin_phase", **kwargs)
        return {"ok": True, "transaction_id": self.transaction_id, "phase": kwargs["phase"]}

    def complete_phase(self, **kwargs: Any) -> dict[str, Any]:
        self._record("complete_phase", **kwargs)
        return {"ok": True, "transaction_id": self.transaction_id, "phase": kwargs["phase"]}

    def migrate(self, **kwargs: Any) -> dict[str, Any]:
        self._record("migrate", **kwargs)
        return {"ok": True, "transaction_id": self.transaction_id, "migrations": {}}

    def validate(self, **kwargs: Any) -> dict[str, Any]:
        self._record("validate", **kwargs)
        return {
            "ok": True,
            "transaction_id": self.transaction_id,
            "validation": {"checks": ["system layer matches verified revision"]},
        }

    def services(self, **kwargs: Any) -> dict[str, Any]:
        self._record("services", **kwargs)
        return {"ok": True, "transaction_id": self.transaction_id, "services": {"restarted": []}}

    def finalize(self, **kwargs: Any) -> dict[str, Any]:
        self._record("finalize", **kwargs)
        self.previous_revision = kwargs["revision"]
        return {
            "ok": True,
            "transaction_id": self.transaction_id,
            "installed_revision": kwargs["revision"],
            "channel": kwargs["channel"],
        }

    def recover(self, **kwargs: Any) -> dict[str, Any]:
        self._record("recover", **kwargs)
        if self.recover_error is not None:
            raise self.recover_error
        return dict(self.recover_payload)

    def rollback(self, *, snapshot: str, **kwargs: Any) -> dict[str, Any]:
        self._record("rollback", snapshot=snapshot, **kwargs)
        return {
            "ok": True,
            "id": "abc123def456",
            "snapshot": snapshot,
            "clone": "znertia-rollback-abc123def456",
            "clone_subvolume": "@snapshots/znertia-rollback-abc123def456",
            "status": "pending",
            "reboot_required": True,
            "verified": False,
        }

    def verify_boot(self) -> dict[str, Any]:
        self._record("verify_boot")
        if self.verify_boot_error is not None:
            raise self.verify_boot_error
        return dict(self.verify_boot_payload)


class HelperIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-update-helper-")
        self.root = Path(self.temp.name)
        self.remote = self.root / "remote"
        self.remote.mkdir()
        _git(self.remote, "init", "-b", "develop")
        _git(self.remote, "config", "user.name", "ZNERTIA Test")
        _git(self.remote, "config", "user.email", "test@example.com")
        _write(self.remote / "deploy" / "manifest.toml", MANIFEST_HEADER + MANAGED_PATHS)
        _write(self.remote / "bootstrap" / "upstream.toml", UPSTREAM)
        _write(self.remote / "src" / "app.txt", "original app\n")
        _write(self.remote / "src" / "other.txt", "original other\n")
        self.base_revision = _commit(self.remote, "base")
        _git(self.remote, "branch", "main")

        self.home = self.root / "home"
        self.home.mkdir()
        self.state_dir = self.root / "state"
        self.state_dir.mkdir()
        self.live_root = self.home / ".config" / "znertia-update-test"
        self.app = self.live_root / "app.txt"
        self.other = self.live_root / "other.txt"
        self.runtime_root = self.home / ".local" / "share" / "walker-runtime"
        self.env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_RUNTIME_DIR": str(self.root / "runtime"),
            "USER": "test",
            "LOGNAME": "test",
            "PATH": os.environ.get("PATH", ""),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }
        self.helper = FakeHelper()
        self.runtime_calls: list[dict[str, Any]] = []

    def tearDown(self) -> None:
        self.temp.cleanup()

    def runtime_installer(self, **kwargs: Any) -> dict[str, Any]:
        record = dict(kwargs)
        root = Path(kwargs["repo_root"])
        record["repo_present"] = (root / "deploy" / "manifest.toml").is_file()
        self.runtime_calls.append(record)
        return {"installed": [], "skipped": ["tool"], "planned": [], "unresolved": []}

    def engine(
        self,
        *,
        helper: FakeHelper | None = None,
        validator: Any = _successful_validation,
        runtime_installer: Any = None,
    ) -> UpdateEngine:
        return UpdateEngine(
            repo_root=self.remote,
            home=self.home,
            state_dir=self.state_dir,
            repo_url=str(self.remote),
            remote_ref="develop",
            session_id="znertia",
            env=self.env,
            validator=validator,
            allow_local_remote=True,
            privileged=helper or self.helper,
            use_helper=True,
            runtime_installer=runtime_installer or self.runtime_installer,
        )

    def render_base(self, engine: UpdateEngine) -> None:
        with _checkout(str(self.remote), "develop", self.base_revision) as checkout:
            plan, _tokens = engine._plan(checkout)
            DeployEngine(
                repo_root=checkout,
                home=self.home,
                state_path=self.state_dir / "deploy-state.json",
                backup_root=self.state_dir / "backups",
                logger=None,
                install_id="render-base",
            ).apply(plan)

    def write_installed_revision(self, revision: str) -> None:
        _atomic_write_json(
            self.state_dir / "update-state.json",
            {
                "schema_version": SCHEMA_VERSION,
                "channel": "develop",
                "installed_revision": revision,
                "installed_revisions": {"develop": revision},
            },
        )
        self.helper.previous_revision = revision

    def advance_remote_app(self, text: str = "updated app\n") -> str:
        _write(self.remote / "src" / "app.txt", text)
        return _commit(self.remote, "change app")

    def prepare_update(self) -> tuple[UpdateEngine, str]:
        engine = self.engine()
        self.render_base(engine)
        self.write_installed_revision(self.base_revision)
        target = self.advance_remote_app()
        return engine, target

    # -- tests ---------------------------------------------------------------

    def test_helper_apply_runs_phases_in_order_and_records_snapshot(self) -> None:
        engine, target = self.prepare_update()
        checked = engine.check()
        self.assertEqual(checked.status, "update_available")
        self.assertEqual(checked.available_revision, target)

        result = engine.apply(target_revision=target, confirmed=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.status, "updated")
        self.assertEqual(result.installed_revision, target)
        self.assertEqual(result.previous_revision, self.base_revision)
        self.assertEqual(self.app.read_text(encoding="utf-8"), "updated app\n")
        self.assertEqual(self.other.read_text(encoding="utf-8"), "original other\n")
        self.assertIn("~/.config/znertia-update-test/app.txt", checked.changed_files)
        self.assertEqual(len(self.runtime_calls), 1)
        self.assertTrue(self.runtime_calls[0]["repo_present"])

        expected = [
            "recover",
            "snapshot",
            "packages",
            "system",
            ("begin_phase", "runtime"),
            ("complete_phase", "runtime"),
            ("begin_phase", "user"),
            ("complete_phase", "user"),
            "migrate",
            "validate",
            "services",
            "finalize",
        ]
        self.assertEqual(self.helper.calls, expected)
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revision"], target)
        self.assertEqual(state["last_result"], "updated")
        entry = [item for item in state["history"] if item.get("status") == "updated"][-1]
        self.assertEqual(entry["helper_snapshot"], "znertia-txn")
        self.assertEqual(entry["previous_revision"], self.base_revision)
        self.assertTrue(entry["snapshot"])
        self.assertIn("system layer matches verified revision", entry["validation"])
        self.assertIn("validation ok", entry["validation"])

        self.helper.system_changed = []
        repeated = engine.apply(target_revision=target, confirmed=True)
        self.assertEqual(repeated.status, "up_to_date")
        self.assertEqual(self.helper.calls, expected + ["recover"] + expected[1:])

    def test_one_apply_runs_apt_even_when_github_revision_is_current(self) -> None:
        engine = self.engine()
        self.render_base(engine)
        self.write_installed_revision(self.base_revision)
        self.helper.previous_revision = self.base_revision
        self.helper.system_changed = []

        result = engine.apply(confirmed=True)

        self.assertTrue(result.ok)
        self.assertEqual(result.status, "up_to_date")
        self.assertEqual(
            result.message,
            "Everything is up to date. ZNERTIA and Debian packages are current.",
        )
        self.assertIn("packages", self.helper.calls)
        self.assertIn("finalize", self.helper.calls)
        self.assertEqual(result.packages_updated, 0)

    def test_one_apply_reports_apt_only_updates_when_github_is_current(self) -> None:
        engine = self.engine()
        self.render_base(engine)
        self.write_installed_revision(self.base_revision)
        self.helper.previous_revision = self.base_revision
        self.helper.system_changed = []
        self.helper.package_changes = {"installed": 1, "upgraded": 2, "total": 3}

        result = engine.apply(confirmed=True)

        self.assertTrue(result.ok)
        self.assertEqual(result.status, "updated")
        self.assertEqual(result.packages_updated, 3)
        self.assertEqual(result.message, "System updated. 3 Debian package(s) changed.")

    def test_helper_preflight_conflict_is_reported_without_changes(self) -> None:
        engine, target = self.prepare_update()
        original_app = self.app.read_bytes()
        self.helper.snapshot_error = PrivilegedError(
            "system layer conflicts; no files were changed",
            code="conflict",
            recovery="Review every listed conflict; originals are preserved.",
            conflicts=[
                {
                    "live": "/etc/apt/sources.list",
                    "reason": "locally modified structural file",
                    "backup": "/var/lib/znertia/conflicts/sources.list",
                    "saved_copy": "/var/lib/znertia/conflicts/sources.list",
                }
            ],
        )
        with self.assertRaises(UpdateConflict) as raised:
            engine.apply(target_revision=target, confirmed=True)
        self.assertIn("/etc/apt/sources.list", raised.exception.message)
        self.assertIn("saved copy", raised.exception.message)
        self.assertEqual(self.app.read_bytes(), original_app)
        self.assertEqual(self.helper.calls, ["recover", "snapshot"])
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revision"], self.base_revision)

    def test_runtime_failure_restores_user_snapshot_and_reconciles_helper(self) -> None:
        engine, target = self.prepare_update()
        _write(self.runtime_root / "tool.txt", "original runtime\n")

        def failing_runtime(**kwargs: Any) -> dict[str, Any]:
            _write(self.runtime_root / "tool.txt", "partial new runtime\n")
            _write(self.runtime_root / "new-file.txt", "should disappear\n")
            raise RuntimeError("runtime artifact checksum failed")

        failing_engine = self.engine(runtime_installer=failing_runtime)
        with self.assertRaises(UpdateError) as raised:
            failing_engine.apply(target_revision=target, confirmed=True)
        self.assertIn("runtime artifact checksum failed", raised.exception.message)
        self.assertIn("restored", raised.exception.message.lower())
        self.assertIn("boot rollback", raised.exception.recovery)
        self.assertEqual((self.runtime_root / "tool.txt").read_text(encoding="utf-8"), "original runtime\n")
        self.assertFalse((self.runtime_root / "new-file.txt").exists())
        self.assertEqual(self.app.read_text(encoding="utf-8"), "original app\n")
        verbs = [item if isinstance(item, str) else item[0] for item in self.helper.calls]
        self.assertIn("recover", verbs)
        self.assertNotIn("finalize", verbs)
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revision"], self.base_revision)
        self.assertEqual(state["last_result"], "failed")
        failed = [item for item in state["history"] if item.get("status") == "failed"][-1]
        self.assertTrue(failed["requires_boot_rollback_for_packages"])
        self.assertFalse(any(item.get("status") == "updated" for item in state.get("history", [])))

    def test_validation_failure_restores_user_files_before_finalize(self) -> None:
        engine, target = self.prepare_update()

        def failing_validation(**_kwargs: Any) -> list[str]:
            raise RuntimeError("validator says no")

        failing_engine = self.engine(validator=failing_validation)
        with self.assertRaises(UpdateError) as raised:
            failing_engine.apply(target_revision=target, confirmed=True)
        self.assertIn("validator says no", raised.exception.message)
        self.assertEqual(self.app.read_text(encoding="utf-8"), "original app\n")
        self.assertEqual(self.helper.calls[-1], "recover")
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revision"], self.base_revision)

    def test_recovery_failure_keeps_transaction_for_retry(self) -> None:
        engine, target = self.prepare_update()

        def failing_validation(**_kwargs: Any) -> list[str]:
            self.helper.recover_error = PrivilegedError(
                "package reconciliation failed",
                code="recovery",
                recovery="repair dpkg and run recover again",
            )
            raise RuntimeError("validator says no")

        failing_engine = self.engine(validator=failing_validation)
        with self.assertRaises(UpdateRollbackError) as raised:
            failing_engine.apply(target_revision=target, confirmed=True)
        self.assertIn("recovery failed", raised.exception.message)
        self.assertIn("update-transaction.json", raised.exception.message)
        self.assertTrue((self.state_dir / "update-transaction.json").is_file())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["phase"], "recovery-needed")

    def test_interrupted_helper_transaction_recovers_user_snapshot_and_helper(self) -> None:
        engine = self.engine()
        self.render_base(engine)
        self.write_installed_revision(self.base_revision)
        snapshot_dir = self.state_dir / "backups" / "update-transactions" / ("b" * 32)
        deploy_state = self.state_dir / "deploy-state.json"
        original_deploy_state = deploy_state.read_bytes()
        entries = _snapshot_paths([self.app, deploy_state], snapshot_dir)
        _atomic_write_json(
            self.state_dir / "update-transaction.json",
            {
                "schema_version": SCHEMA_VERSION,
                "id": "b" * 32,
                "helper_transaction": True,
                "phase": "applying",
                "previous_revision": self.base_revision,
                "target_revision": "c" * 40,
                "repo_ref": "develop",
                "snapshot": [item.to_dict() for item in entries],
                "snapshot_dir": str(snapshot_dir),
                "previous_last_successful_update": "",
            },
        )
        self.app.write_text("partially applied\n", encoding="utf-8")
        deploy_state.write_text('{"partial": true}\n', encoding="utf-8")

        recovered = engine.recover_interrupted()
        self.assertTrue(recovered)
        self.assertEqual(self.app.read_text(encoding="utf-8"), "original app\n")
        self.assertEqual(deploy_state.read_bytes(), original_deploy_state)
        self.assertIn("recover", self.helper.calls)
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["last_result"], "recovered_interrupted")
        self.assertEqual(state["installed_revision"], self.base_revision)
        self.assertNotEqual(state["last_result"], "updated")

    def test_recover_without_local_marker_reconciles_helper_journal(self) -> None:
        engine = self.engine()
        self.helper.recover_payload["recovered"] = True
        recovered = engine.recover_interrupted(include_helper=True)
        self.assertTrue(recovered)
        self.assertEqual(self.helper.calls, ["recover"])

    def test_rollback_schedules_boot_rollback_and_requires_verified_boot(self) -> None:
        engine, target = self.prepare_update()
        applied = engine.apply(target_revision=target, confirmed=True)
        self.assertTrue(applied.ok)
        update_entry = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))[
            "history"
        ][-1]
        self.assertEqual(update_entry["status"], "updated")

        scheduled = engine.rollback_last()
        self.assertFalse(scheduled.ok)
        self.assertEqual(scheduled.status, "rollback-pending-reboot")
        self.assertEqual(scheduled.target_revision, self.base_revision)
        self.assertEqual(scheduled.installed_revision, target)
        self.assertIn("not reported until", scheduled.message)
        rollback_calls = [call for call in self.helper.calls if call == "rollback"]
        self.assertEqual(len(rollback_calls), 1)
        self.assertEqual(self.app.read_text(encoding="utf-8"), "original app\n")
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["last_result"], "rollback_pending_reboot")
        self.assertEqual(state["phase"], "rollback-pending-reboot")
        self.assertEqual(state["installed_revision"], target)
        self.assertIn("pending_rollback", state)
        self.assertEqual(state["pending_rollback"]["snapshot"], "znertia-txn")
        self.assertEqual(state["pending_rollback"]["snapshot_revision"], self.base_revision)

        self.helper.verify_boot_error = PrivilegedError(
            "current boot is not the scheduled rollback subvolume",
            code="verify-boot",
            recovery="Boot the rollback entry (or the normal entry) and verify again; rollback remains pending.",
        )
        pending_check = engine.check()
        self.assertEqual(pending_check.status, "rollback_pending")
        self.assertFalse(pending_check.can_apply)
        self.assertIn("not the scheduled rollback", pending_check.error)
        self.assertEqual(self.helper.calls[-1], "verify_boot")

        self.helper.verify_boot_error = None
        verified_check = engine.check()
        self.assertIn("Rollback boot verified.", verified_check.warnings)
        self.assertEqual(verified_check.installed_revision, self.base_revision)
        self.assertEqual(verified_check.available_revision, target)
        self.assertEqual(verified_check.status, "update_available")
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertNotIn("pending_rollback", state)
        self.assertEqual(state["installed_revision"], self.base_revision)
        self.assertEqual(state["last_result"], "update_available")
        rolled = [item for item in state["history"] if item.get("status") == "rolled_back"]
        self.assertEqual(len(rolled), 1)
        self.assertTrue(rolled[0]["verified"])

    def test_helper_phase_verbs_record_runtime_and_user_boundaries(self) -> None:
        root = self.root / "helper-root"
        state_dir = root / "var" / "lib" / "znertia"
        paths = HelperPaths(root=root, state_dir=state_dir, repo_root=root / "usr/share/znertia")
        helper = UpdateHelper(paths)
        journal2 = Journal.begin(
            paths.transaction_path,
            channel="develop",
            previous_revision="1" * 40,
            target_revision="3" * 40,
        )
        journal2.enter("system")
        journal2.complete("system", {"changed": []})
        helper.begin_phase(
            transaction_id=journal2.id, phase="runtime", channel="develop", revision="3" * 40
        )
        helper.complete_phase(
            transaction_id=journal2.id, phase="runtime", channel="develop", revision="3" * 40
        )
        helper.begin_phase(
            transaction_id=journal2.id, phase="user", channel="develop", revision="3" * 40
        )
        helper.complete_phase(
            transaction_id=journal2.id, phase="user", channel="develop", revision="3" * 40
        )
        loaded = Journal.load(paths.transaction_path)
        self.assertEqual(
            [phase for phase in ("runtime", "user") if loaded.finished_phase(phase)],
            ["runtime", "user"],
        )
        with self.assertRaises(Exception):
            helper.begin_phase(
                transaction_id=journal2.id, phase="migrations", channel="develop", revision="3" * 40
            )


if __name__ == "__main__":
    unittest.main()
