"""Unit tests for the phase-aware update foundation modules.

These tests use temporary roots, local Git repositories, and injected command
runners; they never touch the host disk layout or require root.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Mapping, Sequence
from unittest import mock

from deploy import fetch, helper, migrations, packages, signing, snapshots, system_layer, transaction
from deploy.fetch import FetchError
from deploy.helper import HelperError, HelperPaths, UpdateHelper
from deploy.migrations import MigrationError
from deploy.packages import CommandResult, PackageError
from deploy.privileged import (
    HelperClient,
    PrivilegedError,
    _default_streaming_executor,
)
from deploy.signing import SignatureError
from deploy.snapshots import SnapshotError, SnapshotManager
from deploy.system_layer import SystemLayerError
from deploy.transaction import Journal, TransactionError, recovery_plan

REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(repo: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    merged = {
        **os.environ,
        "GIT_AUTHOR_NAME": "ZNERTIA Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "ZNERTIA Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }
    if env:
        merged.update(env)
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=True,
        env=merged,
    )
    return result.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").lower()


class FakeRunner:
    """Records command invocations and returns scripted results."""

    def __init__(self, responses: list[tuple[Any, CommandResult]] | None = None) -> None:
        self.calls: list[tuple[list[str], Mapping[str, str] | None]] = []
        self.responses = list(responses or [])
        self.default = CommandResult(argv=(), returncode=0, stdout="", stderr="")

    def __call__(
        self, argv: list[str], env: Mapping[str, str] | None, timeout: float
    ) -> CommandResult:
        self.calls.append((list(argv), dict(env) if env else None))
        for matcher, result in self.responses:
            if callable(matcher) and matcher(argv):
                return CommandResult(tuple(argv), result.returncode, result.stdout, result.stderr)
            if isinstance(matcher, str) and argv and argv[0] == matcher:
                return CommandResult(tuple(argv), result.returncode, result.stdout, result.stderr)
            if isinstance(matcher, (list, tuple)) and all(
                token in argv for token in matcher
            ):
                return CommandResult(tuple(argv), result.returncode, result.stdout, result.stderr)
        return CommandResult(tuple(argv), self.default.returncode, self.default.stdout, self.default.stderr)


class TransactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-txn-")
        self.path = Path(self.temp.name) / "transaction.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_phase_progression_is_persisted_atomically(self) -> None:
        journal = Journal.begin(
            self.path, channel="develop", previous_revision="a" * 40, target_revision="b" * 40
        )
        self.assertEqual(journal.phase, "preflight")
        self.assertTrue(self.path.is_file())
        journal.complete("preflight", {"ok": True})
        journal.enter("confirmation")
        journal.complete("confirmation", {"confirmed": True})
        journal.enter("snapshot")
        journal.complete("snapshot", {"name": "znertia-1"})
        reloaded = Journal.load(self.path)
        self.assertEqual(reloaded.phase, "snapshot")
        self.assertEqual(reloaded.completed_phases, ["preflight", "confirmation", "snapshot"])
        self.assertEqual(reloaded.results["snapshot"], {"name": "znertia-1"})
        self.assertEqual(reloaded.channel, "develop")
        self.assertFalse(reloaded.needs_recovery() is False)  # still running

    def test_cannot_complete_unstarted_phase_or_move_backwards(self) -> None:
        journal = Journal.begin(self.path, channel="main")
        with self.assertRaises(TransactionError):
            journal.complete("packages")
        journal.complete("preflight")
        journal.enter("packages")
        journal.complete("packages")
        with self.assertRaises(TransactionError):
            journal.enter("snapshot")
        journal.finish("succeeded")
        with self.assertRaises(TransactionError):
            journal.enter("validation")

    def test_invalid_schema_and_corrupt_journal_fail_closed(self) -> None:
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(TransactionError):
            Journal.load(self.path)
        self.path.write_text(json.dumps({"schema_version": 99, "id": "x"}), encoding="utf-8")
        with self.assertRaises(TransactionError):
            Journal.load(self.path)
        self.path.write_text(json.dumps({"schema_version": 1, "id": "x", "phase": "bogus"}), encoding="utf-8")
        with self.assertRaises(TransactionError):
            Journal.load(self.path)

    def test_recovery_plan_partial_snapshot_only(self) -> None:
        journal = Journal.begin(self.path, channel="main")
        journal.complete("preflight")
        journal.enter("confirmation")
        journal.complete("confirmation")
        journal.enter("authorization")
        journal.complete("authorization")
        journal.enter("snapshot")
        plan = recovery_plan(journal)
        self.assertTrue(plan.cleanup_partial_btrfs_snapshot)
        self.assertFalse(plan.reconcile_packages)
        self.assertFalse(plan.restore_system_snapshot)
        self.assertFalse(plan.restore_user_snapshot)
        self.assertIn("delete-partial-btrfs-snapshot", plan.actions)

    def test_recovery_plan_packages_is_reconcile_and_boot_rollback(self) -> None:
        journal = Journal.begin(self.path, channel="main")
        journal.complete("preflight")
        journal.enter("confirmation")
        journal.complete("confirmation")
        journal.enter("authorization")
        journal.complete("authorization")
        journal.enter("snapshot")
        journal.complete("snapshot", {"name": "znertia-1"})
        journal.enter("packages")
        plan = recovery_plan(journal)
        self.assertFalse(plan.cleanup_partial_btrfs_snapshot)
        self.assertTrue(plan.reconcile_packages)
        self.assertTrue(plan.requires_boot_rollback_for_packages)
        self.assertIn("reconcile-packages", plan.actions)
        self.assertIn("offer-boot-rollback", plan.actions)
        self.assertNotIn("delete-partial-btrfs-snapshot", plan.actions)

    def test_recovery_plan_system_migration_user_restore(self) -> None:
        journal = Journal.begin(self.path, channel="main")
        journal.complete("preflight")
        journal.enter("confirmation")
        journal.complete("confirmation")
        journal.enter("authorization")
        journal.complete("authorization")
        journal.enter("snapshot")
        journal.complete("snapshot", {"name": "znertia-1"})
        journal.enter("packages")
        journal.complete("packages")
        journal.enter("system")
        journal.complete("system")
        journal.enter("runtime")
        journal.complete("runtime")
        journal.enter("user")
        journal.enter("migrations")
        journal.enter("validation")
        plan = recovery_plan(journal)
        self.assertTrue(plan.reconcile_packages)
        self.assertTrue(plan.restore_system_snapshot)
        self.assertTrue(plan.restore_user_snapshot)
        self.assertIn("restore-system-snapshot", plan.actions)
        self.assertIn("restore-user-snapshot", plan.actions)
        notes = " ".join(plan.notes)
        self.assertIn("idempotent", notes)
        self.assertIn("not rolled back in-process", notes)

    def test_failed_transaction_requires_recovery_only_when_requested(self) -> None:
        journal = Journal.begin(self.path, channel="main")
        journal.fail("boom", recovery_required=True)
        self.assertTrue(journal.needs_recovery())
        self.assertTrue(recovery_plan(journal).restore_user_snapshot is False)
        journal2 = Journal.begin(self.path, channel="main")
        journal2.fail("nothing changed", recovery_required=False)
        self.assertFalse(journal2.needs_recovery())
        journal2.finish("aborted")
        self.assertEqual(journal2.status, "aborted")


class PackagePolicyTests(unittest.TestCase):
    def test_load_declared_from_repository_manifest(self) -> None:
        declared = packages.load_declared(REPO_ROOT)
        self.assertIn("git", declared.runtime)
        self.assertIn("btrfs-progs", declared.runtime)
        self.assertIn("pkexec", declared.runtime)
        self.assertIn("gpgv", declared.runtime)
        self.assertIn("hyprland", declared.backports)
        self.assertEqual(declared.backports_suite, "trixie-backports")
        # optional packages stay separate and are never required
        self.assertTrue(set(declared.optional).isdisjoint(set(declared.required)))

    def test_build_plan_only_missing_declared_never_optional(self) -> None:
        declared = packages.DeclaredPackages(
            runtime=("alpha", "beta", "shared"),
            backports=("backport-a", "shared"),
            optional=("optional-tool",),
            backports_suite="trixie-backports",
        )
        installed = {"alpha": "install ok installed", "shared": "install ok installed"}
        plan = packages.build_plan(declared, installed)
        self.assertEqual(plan.install, ("beta",))
        self.assertEqual(plan.backports_install, ("backport-a",))
        self.assertNotIn("optional-tool", plan.install + plan.backports_install)
        self.assertTrue(plan.refresh)
        self.assertTrue(plan.upgrade)
        self.assertFalse(plan.configure_first)

    def test_commands_never_remove_or_downgrade_and_preserve_conffiles(self) -> None:
        plan = packages.PackagePlan(
            refresh=True,
            configure_first=True,
            install=("alpha",),
            backports_install=("backport-a",),
            upgrade=True,
            backports_suite="trixie-backports",
        )
        commands = packages.package_commands(plan)
        steps = [step for step, _argv in commands]
        self.assertEqual(steps, ["configure", "refresh", "install", "install-backports", "upgrade"])
        for step, argv in commands:
            joined = " ".join(argv)
            self.assertNotIn(" remove", joined)
            self.assertNotIn("autoremove", joined)
            self.assertNotIn("dist-upgrade", joined)
            self.assertNotIn("--allow-downgrades", joined)
            self.assertNotIn(" purge", joined)
            if step in {"install", "install-backports", "upgrade"}:
                self.assertIn("--no-remove", argv)
                self.assertIn("APT::Get::Remove=false", argv)
                self.assertIn("Dpkg::Options::=--force-confold", argv)
                self.assertIn("Dpkg::Options::=--force-confdef", argv)
                self.assertIn("APT::Get::allow-downgrades=false", argv)
            if step == "install-backports":
                index = argv.index("-t")
                self.assertEqual(argv[index + 1], "trixie-backports")

    def test_apply_package_plan_uses_noninteractive_env_and_reports_failures(self) -> None:
        plan = packages.PackagePlan(install=("alpha",), backports_install=(), upgrade=False)
        runner = FakeRunner()
        records = packages.apply_package_plan(plan, run=runner)
        self.assertEqual(len(records), 2)
        self.assertEqual(runner.calls[0][0][:2], ["apt-get", "update"])
        self.assertEqual(runner.calls[1][1]["DEBIAN_FRONTEND"], "noninteractive")
        self.assertIn("--no-remove", runner.calls[1][0])

        failing = FakeRunner(
            [("apt-get", CommandResult((), 100, "", "E: Unable to fetch some archives"))]
        )
        with self.assertRaises(PackageError) as raised:
            packages.apply_package_plan(plan, run=failing)
        self.assertEqual(raised.exception.step, "refresh")
        self.assertIn("Unable to fetch", raised.exception.message)

    def test_dpkg_query_parsing_and_reconcile_interrupted(self) -> None:
        parsed = packages.parse_dpkg_query(
            "alpha\tinstall ok installed\nbeta\tinstall ok half-configured\n"
        )
        self.assertEqual(parsed["alpha"], "install ok installed")
        self.assertIn("half-configured", parsed["beta"])
        runner = FakeRunner(
            [
                (lambda argv: argv == ["dpkg", "--audit"], CommandResult((), 1, "Problems found\n", "")),
                (["dpkg", "--configure"], CommandResult((), 0, "", "")),
                (["apt-get", "-f"], CommandResult((), 0, "", "")),
            ]
        )
        # Reconcile still reports unresolved audit state as an error.
        with self.assertRaises(PackageError):
            packages.reconcile_interrupted(run=runner)
        runner2 = FakeRunner(
            [
                (lambda argv: argv[:2] == ["dpkg", "--audit"], CommandResult((), 0, "", "")),
                (["dpkg", "--configure"], CommandResult((), 0, "", "")),
                (["apt-get", "-f"], CommandResult((), 0, "", "")),
            ]
        )
        result = packages.reconcile_interrupted(run=runner2)
        self.assertTrue(result["reconciled"])
        self.assertEqual(runner2.calls[0][0], ["dpkg", "--configure", "-a"])
        self.assertIn("--no-remove", runner2.calls[1][0])

    def test_installed_package_versions_filter_uninstalled_entries(self) -> None:
        runner = FakeRunner(
            [
                (
                    lambda argv: argv[0:2] == ["dpkg-query", "-W"],
                    CommandResult(
                        (),
                        0,
                        "alpha\t1.2-1\tinstall ok installed\n"
                        "beta\t3.0-2\tdeinstall ok config-files\n"
                        "gamma\t4.1-1\tinstall ok installed\n",
                        "",
                    ),
                )
            ]
        )
        self.assertEqual(
            packages.query_installed_versions(runner),
            {"alpha": "1.2-1", "gamma": "4.1-1"},
        )

    def test_dpkg_audit_pending_true_when_output_present(self) -> None:
        runner = FakeRunner(
            [(lambda argv: argv == ["dpkg", "--audit"], CommandResult((), 0, "Package x is half-installed\n", ""))]
        )
        self.assertTrue(packages.dpkg_audit_pending(run=runner))


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-mig-")
        self.root = Path(self.temp.name) / "root"
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir(parents=True)
        (self.repo / "migrations" / "files").mkdir(parents=True)
        _write(self.repo / "migrations" / "files" / "policy.conf", "policy=1\n")
        _write(
            self.repo / "migrations" / "0001-dirs.toml",
            """
schema_version = 1

[[migration]]
id = "0001-dirs"
description = "Create state directories and a policy file"
[[migration.actions]]
type = "ensure_dir"
path = "/var/lib/znertia/custom"
mode = "0700"
[[migration.actions]]
type = "write_file"
path = "/etc/znertia/policy.conf"
source = "files/policy.conf"
mode = "0644"
[[migration.actions]]
type = "ensure_symlink"
path = "/etc/znertia/current"
target = "/etc/znertia/policy.conf"
""",
        )
        _write(
            self.repo / "migrations" / "0002-second.toml",
            """
schema_version = 1

[[migration]]
id = "0002-second"
description = "Second migration"
[[migration.actions]]
type = "ensure_dir"
path = "/var/lib/znertia/second"
mode = "0755"
""",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_versioned_migrations_apply_in_order_and_are_idempotent(self) -> None:
        result = migrations.run_migrations(self.repo, root=self.root)
        self.assertEqual(result["applied"], ["0001-dirs", "0002-second"])
        directory = self.root / "var/lib/znertia/custom"
        self.assertTrue(directory.is_dir())
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.assertEqual((self.root / "etc/znertia/policy.conf").read_text(), "policy=1\n")
        link = self.root / "etc/znertia/current"
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), "/etc/znertia/policy.conf")
        marker = json.loads((self.root / "var/lib/znertia/migrations.json").read_text())
        self.assertIn("0001-dirs", marker["applied"])
        self.assertIn("checksum", marker["applied"]["0001-dirs"])
        second = migrations.run_migrations(self.repo, root=self.root)
        self.assertEqual(second["applied"], [])
        self.assertTrue(all(item["status"] == "already-applied" for item in second["results"]))

    def test_interrupted_migration_without_marker_is_retried_idempotently(self) -> None:
        root = self.root
        (root / "var/lib/znertia/custom").mkdir(parents=True)
        os.chmod(root / "var/lib/znertia/custom", 0o755)
        _write(root / "etc/znertia/policy.conf", "partial\n")
        # Simulate a crash after creating the first target but before the marker.
        result = migrations.run_migrations(self.repo, root=root)
        self.assertIn("0001-dirs", result["applied"])
        self.assertEqual((root / "etc/znertia/policy.conf").read_text(), "policy=1\n")
        self.assertEqual(stat.S_IMODE((root / "var/lib/znertia/custom").stat().st_mode), 0o700)
        backup_dir = root / "var/lib/znertia/backups/migrations"
        self.assertTrue(any(backup_dir.iterdir()))
        # Marker now makes a repeat a no-op.
        repeat = migrations.run_migrations(self.repo, root=root)
        self.assertEqual(repeat["applied"], [])

    def test_changed_previously_applied_migration_is_rejected(self) -> None:
        migrations.run_migrations(self.repo, root=self.root)
        _write(
            self.repo / "migrations" / "0001-dirs.toml",
            """
schema_version = 1

[[migration]]
id = "0001-dirs"
description = "Changed content"
[[migration.actions]]
type = "ensure_dir"
path = "/var/lib/znertia/changed"
mode = "0700"
""",
        )
        with self.assertRaises(MigrationError) as raised:
            migrations.run_migrations(self.repo, root=self.root)
        self.assertIn("changed", raised.exception.message)

    def test_unsafe_actions_are_rejected_before_any_change(self) -> None:
        _write(
            self.repo / "migrations" / "0003-evil.toml",
            """
schema_version = 1

[[migration]]
id = "0003-evil"
description = "Escape root"
[[migration.actions]]
type = "write_file"
path = "/etc/../../escape"
source = "files/policy.conf"
""",
        )
        with self.assertRaises(MigrationError):
            migrations.discover_migrations(self.repo)
        self.assertFalse(self.root.exists())

        _write(
            self.repo / "migrations" / "0003-evil.toml",
            """
schema_version = 1

[[migration]]
id = "0003-evil"
description = "Unsupported action"
[[migration.actions]]
type = "run_script"
path = "/etc/x"
""",
        )
        with self.assertRaises(MigrationError):
            migrations.discover_migrations(self.repo)

    def test_source_path_traversal_is_rejected(self) -> None:
        _write(self.repo / "migrations" / "0003-evil.toml", """
schema_version = 1

[[migration]]
id = "0003-evil"
description = "Traversal"
[[migration.actions]]
type = "write_file"
path = "/etc/x"
source = "../outside"
""")
        with self.assertRaises(MigrationError):
            migrations.discover_migrations(self.repo)


class SystemLayerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-sys-")
        self.base = Path(self.temp.name)
        self.repo = self.base / "repo"
        self.live_root = self.base / "root"
        self.live_root.mkdir()
        self.write_repo(
            {
                "system/etc/override.conf": "override v1\n",
                "system/etc/structural.conf": "structural v1\n",
                "system/share/file.txt": "tool v1\n",
            }
        )
        self.state_path = self.live_root / "var/lib/znertia/system-state.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_repo(self, files: dict[str, str], *, symlink_target: str = "/etc/override.conf") -> None:
        for relative, content in files.items():
            _write(self.repo / relative, content)
            os.chmod(self.repo / relative, 0o644)
        manifest = f"""
schema_version = 1
manifest_version = "test-1"

[[files]]
component = "test"
live = "/etc/override.conf"
source = "system/etc/override.conf"
strategy = "override"
mode = "0644"
services = ["demo.service"]

[[files]]
component = "test"
live = "/etc/structural.conf"
source = "system/etc/structural.conf"
strategy = "structural"
mode = "0644"

[[files]]
component = "test"
live = "/usr/libexec/test-helper"
source = "system/etc/override.conf"
kind = "symlink"
target = "{symlink_target}"
strategy = "structural"
mode = "0755"
services = ["demo.service"]

[[trees]]
component = "test"
live = "/usr/share/tool"
source = "system/share"
strategy = "package"
exclude = ["*.pyc", "__pycache__"]
"""
        _write(self.repo / "deploy/system-manifest.toml", manifest)

    def install_baseline(self) -> None:
        # Install matching files into the temporary live root, then seed state.
        for live, source in (
            ("/etc/override.conf", "system/etc/override.conf"),
            ("/etc/structural.conf", "system/etc/structural.conf"),
        ):
            target = self.live_root / live.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.repo / source, target)
        target = self.live_root / "usr/libexec/test-helper"
        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink("/etc/override.conf", target)
        tree_live = self.live_root / "usr/share/tool"
        shutil.copytree(self.repo / "system/share", tree_live)
        system_layer.seed_system_state(
            self.repo, live_root=self.live_root, state_path=self.state_path, timestamp="t0"
        )

    def test_clean_update_and_unchanged(self) -> None:
        self.install_baseline()
        clean = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertFalse(clean.conflicts)
        self.assertEqual(clean.material, [])
        self.assertEqual(len(clean.unchanged), 4)
        _write(self.repo / "system/etc/override.conf", "override v2\n")
        plan = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertFalse(plan.conflicts)
        self.assertEqual([c.live for c in plan.material], ["/etc/override.conf"])
        self.assertEqual(plan.material[0].action, "update")
        self.assertEqual(plan.material[0].override_path, "")
        result = system_layer.apply_system(
            plan, live_root=self.live_root, state_path=self.state_path, timestamp="t1"
        )
        self.assertEqual(result["changed"], ["/etc/override.conf"])
        self.assertEqual((self.live_root / "etc/override.conf").read_text(), "override v2\n")
        self.assertEqual(result["services"], ["demo.service"])
        again = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertEqual(again.material, [])

    def test_direct_edit_of_override_file_is_preserved_as_override(self) -> None:
        self.install_baseline()
        live = self.live_root / "etc/override.conf"
        live.write_text("user customized\n", encoding="utf-8")
        _write(self.repo / "system/etc/override.conf", "override v2\n")
        plan = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertFalse(plan.conflicts)
        change = next(c for c in plan.material if c.live == "/etc/override.conf")
        self.assertTrue(change.override_path.endswith("var/lib/znertia/overrides/etc/override.conf"))
        self.assertTrue(any("preserved as override" in item for item in plan.warnings))
        result = system_layer.apply_system(
            plan, live_root=self.live_root, state_path=self.state_path, timestamp="t1"
        )
        self.assertEqual(result["overrides"], ["/etc/override.conf"])
        self.assertEqual(
            Path(change.override_path).read_text(encoding="utf-8"), "user customized\n"
        )
        self.assertEqual(live.read_text(encoding="utf-8"), "override v2\n")

    def test_direct_edit_of_structural_file_stops_with_saved_copy(self) -> None:
        self.install_baseline()
        structural = self.live_root / "etc/structural.conf"
        structural.write_text("user edit\n", encoding="utf-8")
        _write(self.repo / "system/etc/structural.conf", "structural v2\n")
        _write(self.repo / "system/etc/override.conf", "override v2\n")
        plan = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertEqual([c.live for c in plan.conflicts], ["/etc/structural.conf"])
        self.assertTrue(any("conflict at /etc/structural.conf" in w for w in plan.warnings))
        recorded = system_layer.record_conflicts(
            plan,
            live_root=self.live_root,
            conflict_root=self.live_root / "var/lib/znertia/conflicts",
            timestamp="conflict1",
        )
        self.assertEqual(recorded[0]["live"], "/etc/structural.conf")
        self.assertTrue(Path(recorded[0]["backup"]).is_file())
        self.assertEqual(Path(recorded[0]["backup"]).read_text(), "user edit\n")
        with self.assertRaises(SystemLayerError) as raised:
            system_layer.apply_system(
                plan, live_root=self.live_root, state_path=self.state_path
            )
        self.assertEqual([c.live for c in raised.exception.conflicts], ["/etc/structural.conf"])
        # No managed file was touched, including the clean override update.
        self.assertEqual(structural.read_text(), "user edit\n")
        self.assertEqual((self.live_root / "etc/override.conf").read_text(), "override v1\n")

    def test_package_tree_drift_is_updated_with_backup(self) -> None:
        self.install_baseline()
        tool_file = self.live_root / "usr/share/tool/file.txt"
        tool_file.write_text("locally altered\n", encoding="utf-8")
        _write(self.repo / "system/share/file.txt", "tool v2\n")
        plan = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertFalse(plan.conflicts)
        change = next(c for c in plan.material if c.live == "/usr/share/tool/file.txt")
        self.assertIn("backups/system", change.backup_path)
        result = system_layer.apply_system(
            plan, live_root=self.live_root, state_path=self.state_path, timestamp="t1"
        )
        self.assertEqual(tool_file.read_text(), "tool v2\n")
        self.assertEqual(result["backups"], ["/usr/share/tool/file.txt"])
        self.assertEqual(Path(change.backup_path).read_text(), "locally altered\n")

    def test_missing_files_are_created_and_seed_baseline(self) -> None:
        plan = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        self.assertFalse(plan.conflicts)
        self.assertTrue(all(c.action == "create" for c in plan.material))
        system_layer.apply_system(plan, live_root=self.live_root, state_path=self.state_path)
        self.assertTrue((self.live_root / "etc/override.conf").is_file())
        link = self.live_root / "usr/libexec/test-helper"
        self.assertTrue(link.is_symlink())
        state = system_layer.load_state(self.state_path)
        self.assertIn("/etc/override.conf", state["files"])
        seeded = system_layer.seed_system_state(
            self.repo, live_root=self.live_root, state_path=self.state_path, timestamp="seed"
        )
        self.assertEqual(set(seeded["files"]), set(state["files"]))

    def test_snapshot_and_restore_live_files_round_trip(self) -> None:
        self.install_baseline()
        _write(self.repo / "system/etc/override.conf", "override v2\n")
        plan = system_layer.plan_system(
            self.repo, live_root=self.live_root, state_path=self.state_path
        )
        snap_dir = self.base / "snapshot"
        entries = system_layer.snapshot_live_files(
            plan,
            live_root=self.live_root,
            snapshot_dir=snap_dir,
            state_path=self.state_path,
        )
        system_layer.apply_system(plan, live_root=self.live_root, state_path=self.state_path)
        self.assertEqual((self.live_root / "etc/override.conf").read_text(), "override v2\n")
        system_layer.restore_live_files(
            entries, live_root=self.live_root, state_path=self.state_path
        )
        self.assertEqual((self.live_root / "etc/override.conf").read_text(), "override v1\n")
        restored_state = system_layer.load_state(self.state_path)
        self.assertIn("/etc/override.conf", restored_state["files"])


class SigningTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("gpg") is None or shutil.which("gpgv") is None or shutil.which("git") is None:
            self.skipTest("gpg, gpgv, and git are required")
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-sign-")
        self.base = Path(self.temp.name)
        self.gnupghome = self.base / "gnupg"
        self.gnupghome.mkdir(mode=0o700)
        self.env = {"GNUPGHOME": str(self.gnupghome)}
        self._gpg(
            "--batch",
            "--pinentry-mode",
            "loopback",
            "--passphrase",
            "",
            "--quick-generate-key",
            "ZNERTIA Test Signer <signer@example.invalid>",
            "ed25519",
            "sign",
            "never",
        )
        listing = self._gpg("--batch", "--list-keys", "--with-colons")
        self.fingerprint = next(
            line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:")
        )
        self.pinned_key = self.base / "pinned.asc"
        self.pinned_key.write_text(
            self._gpg("--batch", "--armor", "--export", self.fingerprint), encoding="utf-8"
        )
        self.repo = self.base / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-b", "main")
        _write(self.repo / "file.txt", "base\n")
        self.commit = _commit(self.repo, "base")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _gpg(self, *args: str) -> str:
        result = subprocess.run(
            ["gpg", *args],
            text=True,
            capture_output=True,
            check=True,
            env={**os.environ, **self.env},
        )
        return result.stdout

    def sign_tag(self, name: str, target: str | None = None) -> None:
        env = {
            **self.env,
            "GIT_AUTHOR_NAME": "ZNERTIA Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "ZNERTIA Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        _git(
            self.repo,
            "-c",
            f"user.signingkey={self.fingerprint}",
            "-c",
            "gpg.program=gpg",
            "tag",
            "-s",
            name,
            target or self.commit,
            "-m",
            f"Release {name}",
            env=env,
        )

    def test_signed_release_tag_verifies_against_pinned_key(self) -> None:
        self.sign_tag("v0.1.0")
        signature = signing.verify_release_tag(
            self.repo, self.commit, key_path=self.pinned_key
        )
        self.assertEqual(signature.tag, "v0.1.0")
        self.assertEqual(signature.commit, self.commit)
        self.assertEqual(signature.fingerprint.upper(), self.fingerprint.upper())
        channel_result = signing.verify_channel_revision(
            self.repo, self.commit, channel="main", key_path=self.pinned_key
        )
        self.assertIsNotNone(channel_result)
        self.assertIsNone(
            signing.verify_channel_revision(self.repo, self.commit, channel="develop")
        )

    def test_unsigned_or_missing_tag_fails_closed(self) -> None:
        with self.assertRaises(SignatureError):
            signing.verify_release_tag(self.repo, self.commit, key_path=self.pinned_key)
        _git(self.repo, "tag", "v0.1.0", self.commit)
        with self.assertRaises(SignatureError):
            signing.verify_release_tag(self.repo, self.commit, key_path=self.pinned_key)

    def test_wrong_pinned_key_fails_verification(self) -> None:
        self.sign_tag("v0.1.0")
        other_home = self.base / "other-gnupg"
        other_home.mkdir(mode=0o700)
        subprocess.run(
            [
                "gpg",
                "--batch",
                "--pinentry-mode",
                "loopback",
                "--passphrase",
                "",
                "--quick-generate-key",
                "Other Signer <other@example.invalid>",
                "ed25519",
                "sign",
                "never",
            ],
            check=True,
            capture_output=True,
            env={**os.environ, "GNUPGHOME": str(other_home)},
        )
        other_list = subprocess.run(
            ["gpg", "--batch", "--list-keys", "--with-colons"],
            check=True,
            text=True,
            capture_output=True,
            env={**os.environ, "GNUPGHOME": str(other_home)},
        ).stdout
        other_fpr = next(
            line.split(":")[9] for line in other_list.splitlines() if line.startswith("fpr:")
        )
        wrong_key = self.base / "wrong.asc"
        wrong_key.write_text(
            subprocess.run(
                ["gpg", "--batch", "--armor", "--export", other_fpr],
                check=True,
                text=True,
                capture_output=True,
                env={**os.environ, "GNUPGHOME": str(other_home)},
            ).stdout,
            encoding="utf-8",
        )
        with self.assertRaises(SignatureError):
            signing.verify_release_tag(self.repo, self.commit, key_path=wrong_key)

    def test_missing_or_private_key_is_rejected(self) -> None:
        with self.assertRaises(SignatureError):
            signing.verify_release_tag(
                self.repo, self.commit, key_path=self.base / "missing.asc"
            )
        private = self.base / "private.asc"
        private.write_text(
            "-----BEGIN PGP PRIVATE KEY BLOCK-----\nprivate\n-----END PGP PRIVATE KEY BLOCK-----\n",
            encoding="utf-8",
        )
        with self.assertRaises(SignatureError):
            signing.load_pinned_key(private)

    def test_repository_pins_a_public_release_key_only(self) -> None:
        key = signing.load_pinned_key(signing.DEFAULT_KEY_PATH)
        self.assertIn(b"-----BEGIN PGP PUBLIC KEY BLOCK-----", key)
        self.assertNotIn(b"PRIVATE KEY", key)
        self.assertEqual(
            signing.DEFAULT_KEY_PATH,
            REPO_ROOT / "deploy" / "keys" / "release-signing-key.asc",
        )


class SnapshotRollbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-snap-")
        self.root = Path(self.temp.name) / "root"
        self.root.mkdir()
        _write(self.root / "etc/fstab", "UUID=ROOT-UUID / btrfs subvol=@,noatime 0 1\n")
        _write(
            self.root / "var/lib/znertia/install.json",
            '{"filesystem": "btrfs"}\n',
        )
        _write(self.root / "boot/vmlinuz-6.12.0-test", "kernel\n")
        _write(self.root / "boot/initrd.img-6.12.0-test", "initrd\n")
        _write(
            self.root / "etc/systemd/system/znertia-rollback-verify.service",
            "[Unit]\nDescription=verify\n",
        )
        _write(
            self.root / "etc/systemd/system/znertia-rollback-verify.timer",
            "[Timer]\nOnBootSec=45s\n",
        )
        self.commands: list[list[str]] = []

    def tearDown(self) -> None:
        self.temp.cleanup()

    def fake_run(self, argv: list[str], env: Any, timeout: float) -> CommandResult:
        self.commands.append(list(argv))
        if argv[:2] == ["btrfs", "--version"]:
            return CommandResult(tuple(argv), 0, "btrfs-progs v6\n", "")
        if argv[:3] == ["btrfs", "subvolume", "snapshot"]:
            positional = [item for item in argv[3:] if not item.startswith("-")]
            source = Path(positional[0])
            destination = Path(positional[1])
            destination.mkdir(parents=True, exist_ok=False)
            for item in source.rglob("*"):
                relative = item.relative_to(source)
                if ".snapshots" in relative.parts:
                    continue
                target = destination / relative
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                elif item.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, target)
                elif item.is_symlink():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(os.readlink(item), target)
            return CommandResult(tuple(argv), 0, "", "")
        if argv[:3] == ["btrfs", "subvolume", "delete"]:
            shutil.rmtree(Path(argv[3]), ignore_errors=True)
            return CommandResult(tuple(argv), 0, "", "")
        if argv[:1] == ["update-grub"]:
            return CommandResult(tuple(argv), 0, "", "")
        if argv[:1] == ["systemctl"] and "is-system-running" in argv:
            return CommandResult(tuple(argv), 0, "running\n", "")
        return CommandResult(tuple(argv), 0, "", "")

    def manager(self) -> SnapshotManager:
        return SnapshotManager(root=self.root, state_dir=self.root / "var/lib/znertia", run=self.fake_run)

    def test_available_branches_on_recorded_filesystem(self) -> None:
        # ext4 root: btrfs binary exists (fake_run answers --version) but
        # snapshots must report unavailable so the updater degrades to
        # file-level recovery instead of aborting updates.
        _write(
            self.root / "var/lib/znertia/install.json",
            '{"filesystem": "ext4"}\n',
        )
        manager = self.manager()
        self.assertEqual(manager.root_filesystem(), "ext4")
        self.assertFalse(manager.available())
        _write(
            self.root / "var/lib/znertia/install.json",
            '{"filesystem": "btrfs"}\n',
        )
        self.assertTrue(manager.available())

    def test_create_list_partial_cleanup_and_rollback_schedule(self) -> None:
        manager = self.manager()
        self.assertTrue(manager.available())
        info = manager.create("znertia-txn1", transaction_id="txn1")
        self.assertTrue(Path(info.path).is_dir())
        self.assertEqual([item.name for item in manager.list()], ["znertia-txn1"])
        self.assertIn(
            ["btrfs", "subvolume", "snapshot", "-r", str(self.root), str(self.root / ".snapshots/znertia-txn1")],
            self.commands,
        )
        # In-progress snapshot is cleaned up by recovery.
        metadata = manager._metadata()
        metadata["snapshots"]["znertia-partial"] = {
            "name": "znertia-partial",
            "status": "creating",
            "transaction_id": "txn2",
        }
        manager._save_metadata(metadata)
        (root_snapshots := self.root / ".snapshots").mkdir(exist_ok=True)
        (root_snapshots / "znertia-partial").mkdir()
        self.assertTrue(manager.remove_partial("znertia-partial"))
        self.assertFalse((root_snapshots / "znertia-partial").exists())

        request = manager.schedule_rollback("znertia-txn1", rollback_id="abc123def456")
        self.assertEqual(request.status, "pending")
        self.assertEqual(request.clone_subvolume, "@snapshots/znertia-rollback-abc123def456")
        self.assertTrue((root_snapshots / request.clone / "etc/fstab").is_file())
        # Clone fstab points at its own subvolume.
        clone_fstab = (root_snapshots / request.clone / "etc/fstab").read_text()
        self.assertIn("subvol=@snapshots/znertia-rollback-abc123def456", clone_fstab)
        grub_script = self.root / "etc/grub.d/09_znertia_rollback"
        self.assertTrue(grub_script.is_file())
        self.assertTrue(os.access(grub_script, os.X_OK))
        self.assertIn("rootflags=subvol=@snapshots/znertia-rollback-abc123def456", grub_script.read_text())
        defaults = (self.root / "etc/default/grub.d/zz-znertia-rollback.cfg").read_text()
        self.assertIn('GRUB_DEFAULT="ZNERTIA rollback abc123def456"', defaults)
        timer_link = (
            self.root / "etc/systemd/system/timers.target.wants/znertia-rollback-verify.timer"
        )
        self.assertTrue(timer_link.is_symlink())
        self.assertFalse(
            (self.root / "etc/systemd/system/graphical.target.wants/znertia-rollback-verify.service").exists()
        )
        pending = manager.rollback_status()
        self.assertEqual(pending["status"], "pending")
        self.assertFalse(pending["verified"])

    def test_rollback_is_not_successful_until_boot_verification(self) -> None:
        manager = self.manager()
        manager.create("znertia-txn1", transaction_id="txn1")
        request = manager.schedule_rollback("znertia-txn1", rollback_id="abc123def456")
        expected_cmdline = (
            f"BOOT_IMAGE=/boot/vmlinuz root=UUID=ROOT-UUID ro rootflags=subvol={request.clone_subvolume}"
        )
        # Wrong boot (old root) must fail and leave request pending.
        with self.assertRaises(SnapshotError) as raised:
            manager.verify_boot(cmdline="root=UUID=ROOT ro rootflags=subvol=@", system_state="running")
        self.assertIn("NOT verified", raised.exception.message)
        self.assertEqual(manager.rollback_status()["status"], "pending")
        # Simulate booting into the clone: running root fstab comes from clone.
        clone_fstab = (self.root / ".snapshots" / request.clone / "etc/fstab").read_text()
        (self.root / "etc/fstab").write_text(clone_fstab, encoding="utf-8")
        # Degraded system must not verify.
        with self.assertRaises(SnapshotError):
            manager.verify_boot(cmdline=expected_cmdline, system_state="degraded")
        verified = manager.verify_boot(
            cmdline=expected_cmdline, system_state="running", boot_id="boot-1"
        )
        self.assertTrue(verified["verified"])
        self.assertEqual(verified["status"], "verified")
        status = manager.rollback_status()
        self.assertTrue(status["verified"])
        self.assertEqual(status["boot_id"], "boot-1")
        history = json.loads(
            (self.root / "var/lib/znertia/rollback-history.json").read_text(encoding="utf-8")
        )
        self.assertEqual(history["history"][0]["id"], request.id)
        self.assertFalse(
            (self.root / "etc/systemd/system/timers.target.wants/znertia-rollback-verify.timer").exists()
        )

    def test_schedule_requires_ready_snapshot_and_single_pending(self) -> None:
        manager = self.manager()
        with self.assertRaises(SnapshotError):
            manager.schedule_rollback("missing")
        manager.create("znertia-txn1", transaction_id="txn1")
        manager.schedule_rollback("znertia-txn1", rollback_id="abc123def456")
        with self.assertRaises(SnapshotError) as raised:
            manager.schedule_rollback("znertia-txn1", rollback_id="abc123def457")
        self.assertIn("already scheduled", raised.exception.message)

    def test_rollback_refused_for_luks_and_raid_roots(self) -> None:
        manager = self.manager()
        manager.create("znertia-txn1", transaction_id="txn1")
        for marker, needle in (
            ('{"filesystem": "btrfs", "encryption": "luks"}', "encrypted"),
            ('{"filesystem": "btrfs", "raid_level": "raid1"}', "RAID"),
        ):
            with self.subTest(marker=marker):
                _write(self.root / "var/lib/znertia/install.json", marker + "\n")
                manager = self.manager()
                self.assertFalse(manager.available())
                self.assertIn(needle, manager.rollback_unavailable_reason())
                with self.assertRaises(SnapshotError) as raised:
                    manager.schedule_rollback("znertia-txn1", rollback_id="abc123def456")
                self.assertIn("unavailable", raised.exception.message)
        # No GRUB rollback artifacts were written by the refused calls.
        self.assertFalse((self.root / "etc/default/grub.d/zz-znertia-rollback.cfg").exists())
        self.assertFalse((self.root / "etc/grub.d/40_znertia_rollback").exists())

    def test_verify_boot_records_snapshot_revision_in_install_marker(self) -> None:
        manager = self.manager()
        revision = "2" * 40
        manager.create(
            "znertia-txn1",
            transaction_id="txn1",
            revision=revision,
            channel="develop",
        )
        request = manager.schedule_rollback("znertia-txn1", rollback_id="abc123def456")
        _write(
            self.root / "proc/cmdline",
            f"BOOT_IMAGE=/boot/vmlinuz root=UUID=ROOT-UUID ro rootflags=subvol={request.clone_subvolume}\n",
        )
        clone_fstab = (self.root / ".snapshots" / request.clone / "etc/fstab").read_text()
        _write(self.root / "etc/fstab", clone_fstab)
        _write(self.root / "proc/sys/kernel/random/boot_id", "boot-1\n")
        helper_obj = UpdateHelper(
            HelperPaths(root=self.root, state_dir=self.root / "var/lib/znertia"),
            snapshot_manager=manager,
        )
        result = helper_obj.verify_boot()
        self.assertTrue(result["verified"])
        marker = json.loads(
            (self.root / "var/lib/znertia/install.json").read_text(encoding="utf-8")
        )
        self.assertEqual(marker["installed_revision"], revision)
        self.assertEqual(marker["channel"], "develop")
        self.assertEqual(marker["filesystem"], "btrfs")


class StreamingProgressTests(unittest.TestCase):
    def test_default_streaming_executor_forwards_progress_before_exit(self) -> None:
        script = (
            "import json, sys, time\n"
            "print('PROGRESS|phase one', file=sys.stderr, flush=True)\n"
            "time.sleep(0.5)\n"
            "print(json.dumps({'ok': True}))\n"
            "print('PROGRESS|phase two', file=sys.stderr, flush=True)\n"
        )
        progress: list[str] = []
        result_box: list[tuple[int, str, str]] = []

        def run() -> None:
            result_box.append(
                _default_streaming_executor(
                    [sys.executable, "-u", "-c", script], 5.0, progress.append
                )
            )

        worker = threading.Thread(target=run)
        worker.start()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not progress:
            time.sleep(0.01)
        # The first line has been delivered while the child is still sleeping.
        self.assertEqual(progress, ["phase one"])
        self.assertTrue(worker.is_alive())
        worker.join(timeout=5.0)
        self.assertFalse(worker.is_alive())
        rc, stdout, stderr = result_box[0]
        self.assertEqual(rc, 0)
        self.assertEqual(progress, ["phase one", "phase two"])
        self.assertEqual(json.loads(stdout.strip()), {"ok": True})
        self.assertNotIn("PROGRESS|", stderr)

    def test_package_streaming_runner_emits_lines_and_keeps_full_output(self) -> None:
        lines: list[str] = []
        script = (
            "import sys\n"
            "sys.stdout.write('first line\\n'); sys.stdout.flush()\n"
            "print('second line')\n"
        )
        result = packages._stream_command(
            [sys.executable, "-u", "-c", script], None, 5.0, lines.append
        )
        self.assertTrue(result.ok)
        self.assertEqual(lines, ["first line", "second line"])
        self.assertIn("first line", result.stdout)
        self.assertIn("second line", result.stdout)


class HelperMigrationSnapshotTests(unittest.TestCase):
    def test_pending_ensure_dir_migration_does_not_snapshot_directory_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="znertia-helper-migrations-") as tmp:
            root = Path(tmp) / "root"
            repo = Path(tmp) / "repo"
            state_dir = root / "var/lib/znertia"
            state_dir.mkdir(parents=True)
            _write(
                repo / "migrations" / "0001-dirs.toml",
                """
schema_version = 1

[[migration]]
id = "0001-dirs"
description = "Create restricted update state directories"
[[migration.actions]]
type = "ensure_dir"
path = "/var/lib/znertia"
mode = "0700"
""",
            )
            paths = HelperPaths(root=root, state_dir=state_dir, repo_root=repo)
            helper_obj = UpdateHelper(paths)
            target = "3" * 40
            journal = Journal.begin(
                paths.transaction_path,
                channel="develop",
                previous_revision="1" * 40,
                target_revision=target,
            )
            with mock.patch.object(
                helper_obj, "_staged_for_journal", return_value=(repo, target)
            ):
                result = helper_obj.migrate(
                    transaction_id=journal.id,
                    channel="develop",
                    revision=target,
                )
            self.assertTrue(result["ok"])
            self.assertEqual(result["migrations"]["applied"], ["0001-dirs"])
            self.assertTrue((state_dir / "migrations.json").is_file())
            loaded = Journal.load(paths.transaction_path)
            snapshot_paths = [
                entry.get("path")
                for entry in loaded.metadata.get("migration_snapshot", [])
            ]
            self.assertIn(str(state_dir / "migrations.json"), snapshot_paths)
            self.assertNotIn("/var/lib/znertia", snapshot_paths)


class HelperFinalizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-finalize-")
        self.root = Path(self.temp.name) / "root"
        self.root.mkdir()
        self.paths = HelperPaths(
            root=self.root,
            state_dir=self.root / "var/lib/znertia",
            repo_root=self.root / "usr/share/znertia",
        )
        self.helper = UpdateHelper(self.paths, require_signature=False)
        self.journal = Journal.begin(
            self.paths.transaction_path,
            channel="develop",
            previous_revision="1" * 40,
            target_revision="3" * 40,
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_finalize_failure_leaves_transaction_unfinished(self) -> None:
        with mock.patch.object(helper, "_atomic_json", side_effect=OSError("disk full")):
            with self.assertRaises(HelperError) as raised:
                self.helper.finalize(
                    transaction_id=self.journal.id,
                    channel="develop",
                    revision="3" * 40,
                )
        self.assertEqual(raised.exception.code, "finalize")
        loaded = Journal.load(self.paths.transaction_path)
        self.assertEqual(loaded.status, "running")
        self.assertEqual(loaded.phase, "finalize")
        self.assertFalse((self.paths.transactions_dir / f"{self.journal.id}.json").exists())
        self.assertFalse(self.paths.install_path.exists())
        # Retry persists the revision before archiving the journal.
        result = self.helper.finalize(
            transaction_id=self.journal.id,
            channel="develop",
            revision="3" * 40,
        )
        self.assertTrue(result["ok"])
        self.assertFalse(self.paths.transaction_path.exists())
        marker = json.loads(self.paths.install_path.read_text(encoding="utf-8"))
        self.assertEqual(marker["installed_revision"], "3" * 40)
        self.assertEqual(marker["channel"], "develop")


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-fetch-")
        self.base = Path(self.temp.name)
        self.remote = self.base / "remote"
        self.remote.mkdir()
        _git(self.remote, "init", "-b", "develop")
        _write(self.remote / "src/app.txt", "v1\n")
        self.first = _commit(self.remote, "first")
        self.staging = self.base / "staging"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_fetch_exact_revision_into_staging_and_reuse(self) -> None:
        destination = self.staging / self.first
        path = fetch.fetch_verified_checkout(
            str(self.remote),
            "develop",
            self.first,
            destination,
            allow_local_remote=True,
            require_signature=False,
        )
        self.assertEqual(path, destination)
        self.assertEqual((destination / "src/app.txt").read_text(), "v1\n")
        # A dirty staged checkout is never accepted as ready.
        (destination / "src/app.txt").write_text("tampered\n")
        self.assertFalse(fetch.staging_ready(destination, str(self.remote), self.first))
        with self.assertRaises(FetchError):
            fetch.remote_branch_revision(str(self.remote), "nightly")

    def test_revision_must_match_remote_head_when_checked_by_helper(self) -> None:
        # Directly exercise the helper check via a minimal helper instance.
        root = self.base / "root"
        root.mkdir()
        helper_obj = UpdateHelper(
            HelperPaths(root=root, key_path=self.base / "key.asc"),
            repo_url=str(self.remote),
            allow_local_remote=True,
            require_signature=False,
        )
        staged, target = helper_obj._stage("develop", self.first)
        self.assertEqual(target, self.first)
        self.assertTrue(staged.is_dir())
        _write(self.remote / "src/app.txt", "v2\n")
        second = _commit(self.remote, "second")
        with self.assertRaises(HelperError) as raised:
            helper_obj._stage("develop", self.first)
        self.assertEqual(raised.exception.code, "revision-mismatch")
        self.assertNotEqual(second, self.first)

    def test_staged_for_journal_reuses_verified_checkout_without_remote(self) -> None:
        root = self.base / "root-reuse"
        root.mkdir()
        helper_obj = UpdateHelper(
            HelperPaths(root=root, key_path=self.base / "key.asc"),
            repo_url=str(self.remote),
            allow_local_remote=True,
            require_signature=False,
        )
        staged, target = helper_obj._stage("develop", self.first)
        self.assertEqual(target, self.first)
        journal = Journal.begin(
            helper_obj.paths.transaction_path,
            channel="develop",
            previous_revision="",
            target_revision=self.first,
            metadata={"staged_path": str(staged)},
        )
        # Move the remote away: later phases must reuse the root-owned staged
        # checkout instead of re-resolving the branch or re-cloning.
        moved = self.base / "remote-moved"
        self.remote.rename(moved)
        calls: list[list[str]] = []
        real_runner = fetch._default_tool_runner

        def recording(argv: Sequence[str], env: Mapping[str, str] | None, timeout: float) -> Any:
            calls.append(list(argv))
            return real_runner(argv, env, timeout)

        helper_obj.git_run = recording
        reused, reused_target = helper_obj._staged_for_journal(journal)
        self.assertEqual(reused, staged)
        self.assertEqual(reused_target, self.first)
        self.assertTrue(calls)
        self.assertFalse(any("ls-remote" in call for call in calls))
        # A tampered staging checkout is never trusted; fallback re-resolution
        # then fails cleanly because the remote is gone.
        (staged / "src/app.txt").write_text("tampered\n", encoding="utf-8")
        with self.assertRaises(FetchError):
            helper_obj._staged_for_journal(journal)

    def test_staged_for_journal_falls_back_to_expected_staging_path(self) -> None:
        root = self.base / "root-fallback"
        root.mkdir()
        helper_obj = UpdateHelper(
            HelperPaths(root=root, key_path=self.base / "key.asc"),
            repo_url=str(self.remote),
            allow_local_remote=True,
            require_signature=False,
        )
        staged, target = helper_obj._stage("develop", self.first)
        journal = Journal.begin(
            helper_obj.paths.transaction_path,
            channel="develop",
            previous_revision="",
            target_revision=self.first,
            metadata={},
        )
        moved = self.base / "remote-gone"
        self.remote.rename(moved)
        reused, reused_target = helper_obj._staged_for_journal(journal)
        self.assertEqual(reused, staged)
        self.assertEqual(reused_target, target)
        loaded = Journal.load(helper_obj.paths.transaction_path)
        self.assertEqual(loaded.metadata.get("staged_path"), str(staged))


class PrivilegedClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.helper = "/usr/libexec/znertia-update-helper"

    def test_pkexec_success_and_progress(self) -> None:
        calls: list[list[str]] = []

        def executor(argv, timeout, *, interactive=False):
            calls.append(list(argv))
            return 0, json.dumps({"ok": True, "installed": {"channel": "main"}}), "PROGRESS|hello\n"

        client = HelperClient(
            helper_path=Path(self.helper), executor=executor, pkexec="/usr/bin/pkexec", sudo="/usr/bin/sudo"
        )
        progress: list[str] = []
        payload = client._call("status", on_progress=progress.append)
        self.assertTrue(payload["ok"])
        self.assertEqual(calls[0][0], "/usr/bin/pkexec")
        self.assertEqual(calls[0][1], self.helper)
        self.assertEqual(calls[0][2], "status")
        self.assertEqual(progress, ["hello"])

    def test_pkexec_helper_json_error_is_not_retried_with_sudo(self) -> None:
        calls: list[list[str]] = []

        def executor(argv, timeout, *, interactive=False):
            calls.append(list(argv))
            return 1, json.dumps({"ok": False, "error": "conflict", "code": "conflict", "recovery": "r"}), ""

        client = HelperClient(
            helper_path=Path(self.helper), executor=executor, pkexec="/usr/bin/pkexec", sudo="/usr/bin/sudo"
        )
        with self.assertRaises(PrivilegedError) as raised:
            client._call("system", ["--transaction", "abc"], on_progress=None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(raised.exception.message, "conflict")

    def test_no_polkit_agent_falls_back_to_noninteractive_then_terminal_sudo(self) -> None:
        calls: list[tuple[list[str], bool]] = []

        authenticated = False

        def executor(argv, timeout, *, interactive=False):
            nonlocal authenticated
            calls.append((list(argv), interactive))
            if argv[0] == "/usr/bin/pkexec":
                return 127, "", "Error executing command as another user: Not authorized"
            if argv == ["/usr/bin/sudo", "-v"]:
                authenticated = True
                return 0, "", ""
            if argv[:2] == ["/usr/bin/sudo", "-n"] and not authenticated:
                return 1, "", "sudo: a password is required"
            return 0, json.dumps({"ok": True, "recovered": False}), ""

        hooks: list[str] = []
        client = HelperClient(
            helper_path=Path(self.helper), executor=executor, pkexec="/usr/bin/pkexec", sudo="/usr/bin/sudo"
        )
        client.interactive_hooks = (
            lambda: hooks.append("enter"),
            lambda: hooks.append("exit"),
        )
        payload = client.recover()
        self.assertTrue(payload["ok"])
        self.assertEqual(calls[0][0][0], "/usr/bin/pkexec")
        self.assertEqual(calls[1][0][:3], ["/usr/bin/sudo", "-n", self.helper])
        self.assertEqual(calls[2][0], ["/usr/bin/sudo", "-v"])
        self.assertTrue(calls[2][1])
        self.assertEqual(calls[3][0][:3], ["/usr/bin/sudo", "-n", self.helper])
        self.assertFalse(calls[3][1])
        self.assertEqual(hooks, ["enter", "exit"])

    def test_terminal_sudo_cancel_stops_without_running_helper(self) -> None:
        calls: list[list[str]] = []

        def executor(argv, timeout, *, interactive=False):
            calls.append(list(argv))
            if argv[0] == "/usr/bin/pkexec":
                return 127, "", "Not authorized"
            if argv[:2] == ["/usr/bin/sudo", "-n"]:
                return 1, "", "sudo: a password is required"
            if argv == ["/usr/bin/sudo", "-v"]:
                return 1, "", ""
            raise AssertionError("helper should not run after cancelled sudo auth")

        client = HelperClient(
            helper_path=Path(self.helper), executor=executor, pkexec="/usr/bin/pkexec", sudo="/usr/bin/sudo"
        )
        with self.assertRaises(PrivilegedError):
            client.recover()
        self.assertEqual(calls[-1], ["/usr/bin/sudo", "-v"])

    def test_invalid_json_from_helper_is_rejected(self) -> None:
        client = HelperClient(
            helper_path=Path(self.helper),
            executor=lambda argv, timeout, *, interactive=False: (0, "not json", ""),
            pkexec="/usr/bin/pkexec",
            sudo=None,
        )
        with self.assertRaises(PrivilegedError):
            client.status()


if __name__ == "__main__":
    unittest.main()
