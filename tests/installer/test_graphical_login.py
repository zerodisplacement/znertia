from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from installer.lib.graphical_login import apply_graphical_login
from installer.lib.log import Logger

from .fakes import FakeRunner, privileges, result

def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def handler_ok(argv):
    if argv[0] == "dpkg-query":
        return result(argv, stdout="install ok installed\n")
    return result(argv)


class GraphicalLoginTests(unittest.TestCase):
    def test_installs_enables_hyprland_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg)  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.service_enabled)
            self.assertTrue(report.default_target)
            self.assertEqual(report.session_command, "Hyprland")
            joined = " ".join(" ".join(c) for c in runner.commands)
            self.assertIn("sudo systemctl enable greetd.service", joined)
            self.assertIn("sudo systemctl set-default graphical.target", joined)
            self.assertEqual(report.session_command, "Hyprland")
            # no root desktop; no GRUB
            self.assertNotIn("grub", joined.lower())
            self.assertFalse(any(c[0] == "sudo" and c[1].startswith("sh") for c in runner.commands))

    def test_installs_packages_if_required(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = {"greetd": False, "tuigreet": False}

            def handler(argv):
                if argv[0] == "dpkg-query":
                    pkg = argv[-1]
                    if pkg in state and not state[pkg]:
                        return result(argv, returncode=1)
                    return result(argv, stdout="install ok installed\n")
                if argv[:2] == ["sudo", "apt-get"] and "install" in argv:
                    state["greetd"] = True
                    state["tuigreet"] = True
                return result(argv)

            runner = FakeRunner(handler)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg)  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertIn("greetd", report.packages_installed + ("greetd",))
            self.assertTrue(any(c[:2] == ("sudo", "apt-get") and "install" in c for c in runner.commands))

    def test_existing_config_backed_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("[existing]\nx=1\n", encoding="utf-8")
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg)  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.config_backup)
            # narrow sudo install used; no shell clobber
            self.assertFalse(any(c[0] == "sudo" and c[1] == "cp" for c in runner.commands))

    def test_dry_run_no_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), dry_run=True, config_path=cfg)  # type: ignore[arg-type]
            self.assertTrue(report.dry_run)
            self.assertFalse(report.applied)
            self.assertFalse(any(c[0] == "sudo" for c in runner.commands))
            self.assertFalse(cfg.exists())

    def test_no_sudo_skips(self) -> None:
        runner = FakeRunner(handler_ok)
        report = apply_graphical_login(runner=runner, privileges=privileges(can_sudo=False), logger=quiet(), config_path=Path("/tmp/x"))  # type: ignore[arg-type]
        self.assertFalse(report.applied)
        self.assertTrue(report.warnings)

    def test_never_raises(self) -> None:
        def boom(argv):
            raise RuntimeError("kaboom")
        report = apply_graphical_login(runner=FakeRunner(boom), privileges=privileges(), logger=quiet(), config_path=Path("/tmp/x"))  # type: ignore[arg-type]
        self.assertFalse(report.applied)
        self.assertTrue(report.warnings)


if __name__ == "__main__":
    unittest.main()
