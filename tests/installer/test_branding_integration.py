from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from installer.lib.config import load_profile
from installer.lib.log import Logger
from installer.lib.privileges import Privileges
from installer.orchestrator import Context, run_install
from installer.stages.deploy import DeployReport
from installer.stages.login import LoginReport
from installer.stages.preflight import PreflightReport
from installer.stages.runtime import RuntimeReport
from installer.stages.system import SystemReport
from installer.stages.validate import ValidationReport
from installer.lib.plymouth import PlymouthReport
from deploy.plan import Plan

REPO_ROOT = Path(__file__).resolve().parents[2]


def make_ctx(state_dir: Path, *, json_output: bool, out: io.StringIO, err: io.StringIO) -> Context:
    logger = Logger(stdout=out, stderr=err, quiet=False)
    return Context(
        repo_root=REPO_ROOT,
        profile=load_profile(),
        channel="stable",
        logger=logger,
        runner=mock.Mock(),
        privileges=Privileges(
            euid=1000, is_root=False, target_user="fixture", target_uid=1000,
            target_home=Path("/home/fixture"), can_sudo=True, passwordless_sudo=True,
        ),
        state_dir=state_dir,
        json_output=json_output,
    )


def patches(stack):
    defs = [
        ("installer.orchestrator.run_preflight", PreflightReport()),
        ("installer.orchestrator.run_system", SystemReport(packages=(), already_installed=())),
        ("installer.orchestrator.run_runtime", RuntimeReport()),
        ("installer.orchestrator.run_deploy", DeployReport(plan=Plan())),
        ("installer.orchestrator.run_login", LoginReport()),
        ("installer.orchestrator.run_validation", ValidationReport(checks=["ok"])),
    ]
    for name, value in defs:
        p = mock.patch(name, side_effect=lambda _v=value, **kwargs: _v)
        stack.append(p)
        p.start()


class TerminalBrandingIntegrationTests(unittest.TestCase):
    def test_wordmark_stage_and_progress_on_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            ctx = make_ctx(Path(tmp), json_output=False, out=out, err=err)
            stack: list = []
            patches(stack)
            ply = mock.patch(
                "installer.orchestrator.apply_znertia_plymouth",
                return_value=PlymouthReport(applied=True),
            )
            ply_mock = ply.start()
            stack.append(ply)
            try:
                code = run_install(ctx, dry_run=False, prober=lambda *a: True)
            finally:
                for p in stack:
                    p.stop()

            self.assertEqual(code, 0)
            text = out.getvalue()
            # large wordmark at start
            self.assertIn("███████╗███╗   ██╗███████╗██████╗ ████████╗██╗ █████╗", text)
            self.assertIn("╚══════╝╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝   ╚═╝   ╚═╝╚═╝  ╚═╝", text)
            # current installation stage
            for title in (
                "Stage A - Preflight", "Stage B - System preparation", "Stage C - Runtime installation",
                "Stage D - ZNERTIA deployment", "Stage E - First-login preparation", "Stage F - Validation and completion",
            ):
                self.assertIn(title, text)
            # progress/status
            self.assertIn("[ OK ]", text)
            # plymouth called within system stage, dry_run propagated False
            ply_mock.assert_called()
            kwargs = ply_mock.call_args.kwargs
            self.assertFalse(kwargs["dry_run"])

    def test_json_mode_keeps_stdout_clean(self) -> None:
        import contextlib

        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            # In JSON mode the logger routes human output to stderr (as the CLI
            # does); machine-readable JSON goes to real stdout.
            out = io.StringIO()  # logger stdout intentionally discarded
            real_stdout = io.StringIO()
            ctx = make_ctx(Path(tmp), json_output=True, out=err, err=err)
            del out
            stack: list = []
            patches(stack)
            ply = mock.patch(
                "installer.orchestrator.apply_znertia_plymouth",
                return_value=PlymouthReport(applied=True),
            )
            ply.start()
            stack.append(ply)
            try:
                with contextlib.redirect_stdout(real_stdout):
                    code = run_install(ctx, dry_run=False, prober=lambda *a: True)
            finally:
                for p in stack:
                    p.stop()

            self.assertEqual(code, 0)
            machine = real_stdout.getvalue()
            # stdout has exactly one JSON document; wordmark not on stdout
            payload = json.loads(machine)
            self.assertEqual(payload["result"], "complete")
            self.assertNotIn("███████╗", machine)
            self.assertNotIn("Stage B - System preparation", machine)
            # wordmark not emitted at all in JSON mode
            self.assertNotIn("███████╗", err.getvalue())

    def test_redirected_noninteractive_output_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()  # non-TTY sink
            err = io.StringIO()
            ctx = make_ctx(Path(tmp), json_output=False, out=out, err=err)
            stack: list = []
            patches(stack)
            ply = mock.patch(
                "installer.orchestrator.apply_znertia_plymouth",
                return_value=PlymouthReport(applied=True),
            )
            ply.start()
            stack.append(ply)
            try:
                code = run_install(ctx, dry_run=False, prober=lambda *a: True)
            finally:
                for p in stack:
                    p.stop()
            self.assertEqual(code, 0)
            self.assertIn("███████╗", out.getvalue())

    def test_plymouth_failure_does_not_break_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            ctx = make_ctx(Path(tmp), json_output=False, out=out, err=err)
            stack: list = []
            patches(stack)
            ply = mock.patch(
                "installer.orchestrator.apply_znertia_plymouth",
                side_effect=RuntimeError("boom"),
            )
            ply.start()
            stack.append(ply)
            try:
                code = run_install(ctx, dry_run=False, prober=lambda *a: True)
            finally:
                for p in stack:
                    p.stop()
            self.assertEqual(code, 0)  # install still completes


if __name__ == "__main__":
    unittest.main()
