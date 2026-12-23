from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from deploy.update import UpdateCheck, UpdateError, UpdateResult

REPO_ROOT = Path(__file__).resolve().parents[1]
LIVE = REPO_ROOT / "src" / "system-control" / "bin" / "znertia_update_live.py"


def load_live():
    name = "znertia_update_live_test"
    loader = importlib.machinery.SourceFileLoader(name, str(LIVE))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class FakeTheme:
    def role_hexes(self) -> dict[str, str]:
        return {
            "fg": "#ECEFF4",
            "muted": "#8A93A5",
            "accent": "#88C0D0",
            "accent_bright": "#8FBCBB",
            "info": "#81A1C1",
            "success": "#A3BE8C",
            "warn": "#EBCB8B",
            "error": "#BF616A",
            "border": "#4C566A",
            "subtle": "#5E81AC",
            "soft": "#D8DEE9",
        }


class LiveTerminalTests(unittest.TestCase):
    def test_phase_detection_matches_engine_and_package_messages(self) -> None:
        live = load_live()
        self.assertEqual(live.phase_for_message("Packages: 3 changed"), "packages")
        self.assertEqual(live.phase_for_message("Package phase: refresh"), "packages")
        self.assertEqual(live.phase_for_message("Package phase: upgrade"), "packages")
        self.assertEqual(live.phase_for_message("Applying system layer…"), "system")
        self.assertEqual(live.phase_for_message("Migrations: 1 pending"), "migrations")
        self.assertEqual(live.phase_for_message("Validating deployment…"), "validation")
        self.assertEqual(live.phase_for_message("Update complete"), "finalize")

    def test_colours_only_come_from_theme_roles(self) -> None:
        live = load_live()
        output = io.StringIO()
        console = live.LiveConsole(
            stream=output,
            theme=FakeTheme(),
            use_color=True,
            log_path=None,
        )
        console.plain("alpha", role="accent", bold=True)
        console.close()
        rendered = output.getvalue()
        self.assertIn("\x1b[38;2;136;192;208m", rendered)  # #88C0D0 from theme
        self.assertIn("\x1b[1m", rendered)
        self.assertIn("alpha", rendered)

    def test_live_update_streams_phases_stats_and_writes_log(self) -> None:
        live = load_live()
        with tempfile.TemporaryDirectory(prefix="znertia-live-") as tmp:
            log_path = Path(tmp) / "update.log"
            out = io.StringIO()
            calls: list[dict[str, Any]] = []

            class FakeEngine:
                remote_ref = "develop"

                def installed_revision(self) -> str:
                    return "a" * 40

                def check(self, on_progress: Any = None) -> Any:
                    if on_progress:
                        on_progress("Checking remote develop…")
                    return live_check(live)

                def apply(self, **kwargs: Any) -> Any:
                    calls.append(kwargs)
                    progress = kwargs["on_progress"]
                    for line in (
                        "Requesting authorization and pre-update snapshot…",
                        "Creating read-only Btrfs snapshot znertia-test…",
                        "Updating declared Debian packages…",
                        "Package phase: upgrade",
                        "upgrade: Unpacking curl (8.14.1)",
                        "upgrade: Setting up curl (8.14.1)",
                        "Packages: 2 changed (0 new, 2 upgraded)",
                        "Applying system layer…",
                        "System layer: 3 file(s) to update, 10 unchanged",
                        "Update complete",
                    ):
                        progress(line)
                    return live_result(live)

            code = live.run_live(
                FakeEngine(),
                stream=out,
                input_stream=io.StringIO("y\n"),
                theme=FakeTheme(),
                use_color=False,
                log_path=log_path,
            )
            rendered = out.getvalue()
            self.assertEqual(code, 0)
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0]["confirmed"])
            self.assertEqual(calls[0]["target_revision"], "b" * 40)
            self.assertIn("RECONNAISSANCE", rendered)
            self.assertIn("Unpacking curl", rendered)
            self.assertIn("✔", rendered)
            self.assertIn("TRANSACTION SUMMARY", rendered)
            self.assertIn("PACKAGES", rendered)
            self.assertIn("2 changed", rendered)
            self.assertIn("SNAPSHOT", rendered)
            self.assertIn("znertia-test", rendered)
            self.assertIn("update.log", rendered)
            log = log_path.read_text(encoding="utf-8")
            self.assertIn("Unpacking curl (8.14.1)", log)
            self.assertIn("TRANSACTION SUMMARY", log)

    def test_cancelled_confirmation_does_not_apply(self) -> None:
        live = load_live()
        out = io.StringIO()

        class CancelledEngine:
            remote_ref = "develop"

            def installed_revision(self) -> str:
                return "a" * 40

            def check(self, on_progress: Any = None) -> Any:
                return live_check(live)

            def apply(self, **_kwargs: Any) -> Any:
                raise AssertionError("apply must not run after cancel")

        code = live.run_live(
            CancelledEngine(),
            stream=out,
            input_stream=io.StringIO("n\n"),
            theme=None,
            use_color=False,
            log_path=Path("/tmp/opencode-znertia-live-test.log"),
        )
        self.assertEqual(code, 0)
        self.assertIn("Cancelled. Nothing was changed.", out.getvalue())
        try:
            Path("/tmp/opencode-znertia-live-test.log").unlink()
        except OSError:
            pass

    def test_failed_check_prints_fault_and_returns_nonzero(self) -> None:
        live = load_live()
        out = io.StringIO()

        class BrokenEngine:
            remote_ref = "develop"

            def installed_revision(self) -> str:
                return "a" * 40

            def check(self, on_progress: Any = None) -> Any:
                raise UpdateError("network down", recovery="Retry later")

        code = live.run_live(
            BrokenEngine(),
            stream=out,
            input_stream=io.StringIO(""),
            theme=None,
            use_color=False,
            log_path=Path("/tmp/opencode-znertia-live-fail.log"),
        )
        self.assertEqual(code, 1)
        self.assertIn("SYSTEM FAULT", out.getvalue())
        self.assertIn("network down", out.getvalue())
        self.assertIn("Retry later", out.getvalue())
        try:
            Path("/tmp/opencode-znertia-live-fail.log").unlink()
        except OSError:
            pass


def live_check(live: Any) -> Any:
    return UpdateCheck(
        installed_revision="a" * 40,
        available_revision="b" * 40,
        status="update_available",
        checked_at="now",
        last_successful_update="earlier",
        channel="develop",
        changelog=["Fix network and update streaming"],
        changed_files=["~/.config/znertia/app.txt"],
        changed_components=["system-control"],
        unchanged_count=12,
    )


def live_result(live: Any) -> Any:
    return UpdateResult(
        ok=True,
        status="updated",
        previous_revision="a" * 40,
        installed_revision="b" * 40,
        target_revision="b" * 40,
        changed=["~/.config/znertia/app.txt"],
        changed_components=["system-control"],
        validation=["ok"],
        message="Updated ZNERTIA to bbbbbbbbbbbb.",
        packages_updated=2,
        package_changes={"installed": 0, "upgraded": 2, "total": 2, "packages": ["curl", "git"]},
        snapshot_name="znertia-test",
    )


if __name__ == "__main__":
    unittest.main()
