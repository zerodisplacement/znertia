from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from installer.lib.config import load_profile
from installer.lib.errors import IntegrityError, LockBusyError
from installer.lib.log import Logger
from installer.lib.privileges import Privileges
from installer.orchestrator import Context, run_install
from installer.stages.deploy import DeployReport
from installer.stages.login import LoginReport
from installer.stages.preflight import PreflightReport
from installer.stages.runtime import RuntimeReport
from installer.stages.system import SystemReport
from installer.stages.validate import ValidationReport
from installer.state import InstallLock, Journal
from deploy.plan import Plan


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def context(state_dir: Path) -> Context:
    return Context(
        repo_root=Path("/nonexistent-repo"),
        profile=load_profile(),
        channel="stable",
        logger=quiet(),
        runner=mock.Mock(),
        privileges=Privileges(
            euid=1000,
            is_root=False,
            target_user="fixture",
            target_uid=1000,
            target_home=Path("/home/fixture"),
            can_sudo=True,
            passwordless_sudo=True,
        ),
        state_dir=state_dir,
    )


class OrchestratorTests(unittest.TestCase):
    def patches(self, *, fail=None):
        calls: list[str] = []

        def tracked(name, value):
            calls.append(name)
            if fail == name:
                raise IntegrityError(f"{name} failed")
            return value

        stack = [
            mock.patch(
                "installer.orchestrator.run_preflight",
                side_effect=lambda **kwargs: tracked(
                    "preflight", PreflightReport()
                ),
            ),
            mock.patch(
                "installer.orchestrator.run_system",
                side_effect=lambda **kwargs: tracked(
                    "system", SystemReport(packages=(), already_installed=())
                ),
            ),
            mock.patch(
                "installer.orchestrator.run_runtime",
                side_effect=lambda **kwargs: tracked("runtime", RuntimeReport()),
            ),
            mock.patch(
                "installer.orchestrator.run_deploy",
                side_effect=lambda **kwargs: tracked(
                    "deploy", DeployReport(plan=Plan())
                ),
            ),
            mock.patch(
                "installer.orchestrator.run_login",
                side_effect=lambda **kwargs: tracked("login", LoginReport()),
            ),
            mock.patch(
                "installer.orchestrator.run_validation",
                side_effect=lambda **kwargs: tracked(
                    "validate", ValidationReport(checks=["ok"])
                ),
            ),
        ]
        return stack, calls

    def test_full_run_journals_each_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            ctx = context(state_dir)
            stack, calls = self.patches()
            for patcher in stack:
                patcher.start()
                self.addCleanup(patcher.stop)

            code = run_install(ctx, dry_run=False)
            self.assertEqual(code, 0)
            self.assertEqual(
                calls, ["preflight", "system", "runtime", "deploy", "login", "validate"]
            )
            journal = Journal.load(state_dir / "install-state.json")
            self.assertEqual(journal.status, "complete")
            for stage in ("preflight", "system", "runtime", "deploy", "login", "validate"):
                self.assertEqual(journal.stages[stage]["status"], "complete")

    def test_dry_run_plans_and_skips_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            ctx = context(state_dir)
            stack, calls = self.patches()
            for patcher in stack:
                patcher.start()
                self.addCleanup(patcher.stop)

            code = run_install(ctx, dry_run=True)
            self.assertEqual(code, 0)
            self.assertNotIn("validate", calls)
            journal = Journal.load(state_dir / "install-state.json")
            self.assertEqual(journal.status, "planned")
            self.assertEqual(journal.stages["system"]["status"], "planned")
            self.assertEqual(journal.stages["validate"]["status"], "skipped")

    def test_stage_failure_marks_journal_failed_and_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            ctx = context(state_dir)
            stack, calls = self.patches(fail="runtime")
            for patcher in stack:
                patcher.start()
                self.addCleanup(patcher.stop)

            with self.assertRaises(IntegrityError):
                run_install(ctx, dry_run=False)
            self.assertEqual(calls, ["preflight", "system", "runtime"])
            journal = Journal.load(state_dir / "install-state.json")
            self.assertEqual(journal.status, "failed")
            self.assertEqual(journal.stages["runtime"]["status"], "failed")
            self.assertNotIn("deploy", journal.stages)

    def test_fatal_preflight_stops_before_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            ctx = context(state_dir)
            calls: list[str] = []

            report = PreflightReport()
            from installer.stages.preflight import Check, CheckStatus

            report.checks.append(
                Check("os", "OS", CheckStatus.FAIL, "unsupported")
            )

            with mock.patch(
                "installer.orchestrator.run_preflight", return_value=report
            ), mock.patch(
                "installer.orchestrator.run_system",
                side_effect=lambda **kwargs: calls.append("system"),
            ):
                from installer.lib.errors import PreflightError

                with self.assertRaises(PreflightError):
                    run_install(ctx, dry_run=False)
            self.assertEqual(calls, [])
            journal = Journal.load(state_dir / "install-state.json")
            self.assertEqual(journal.status, "failed")
            self.assertEqual(journal.stages["preflight"]["status"], "failed")

    def test_lock_busy_prevents_journal_creation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            ctx = context(state_dir)
            with InstallLock(state_dir / "install.lock"):
                with self.assertRaises(LockBusyError):
                    run_install(ctx, dry_run=True)
            self.assertFalse((state_dir / "install-state.json").exists())


if __name__ == "__main__":
    unittest.main()
