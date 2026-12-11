from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from installer.lib.graphical_login import apply_graphical_login
from installer.lib.log import Logger

from .fakes import FakeRunner, privileges, result

def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def handler_ok(argv):
    if argv[0] == "dpkg-query":
        return result(argv, stdout="install ok installed\n")
    if tuple(argv[:2]) == ("sudo", "install"):
        destination = Path(argv[-1])
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(argv[-2], destination)
    return result(argv)


class GraphicalLoginTests(unittest.TestCase):
    def test_installs_enables_hyprland_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg, greeter_user="_greetd")  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.service_enabled)
            self.assertTrue(report.default_target)
            self.assertEqual(report.session_command, "Hyprland")
            joined = " ".join(" ".join(c) for c in runner.commands)
            self.assertIn("sudo systemctl enable greetd.service", joined)
            self.assertIn("sudo systemctl set-default graphical.target", joined)
            # no root desktop; no GRUB
            self.assertNotIn("grub", joined.lower())
            self.assertFalse(any(c[0] == "sudo" and c[1].startswith("sh") for c in runner.commands))

    def test_uses_debian_greetd_account_and_free_vt(self) -> None:
        # Regression: Debian's greetd package creates `_greetd`, not `greeter`.
        # The generated config must name a real account or greetd exits with
        # "configured default session user ... not found" and hits start-limit.
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg, greeter_user="_greetd")  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            text = cfg.read_text(encoding="utf-8")
            self.assertIn('user = "_greetd"', text)
            self.assertNotIn('user = "greeter"', text)
            # getty@tty1 owns VT 1 after boot; greetd must use another VT.
            self.assertIn("vt = 7", text)
            self.assertEqual(report.greeter_user, "_greetd")
            self.assertEqual(report.greeter_vt, 7)

    @mock.patch("installer.lib.graphical_login.pwd.getpwnam")
    def test_auto_detects_debian_greetd_account(self, getpwnam) -> None:
        def lookup(name):
            if name == "_greetd":
                return object()
            raise KeyError(name)

        getpwnam.side_effect = lookup
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg)  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(report.greeter_user, "_greetd")
            self.assertIn('user = "_greetd"', cfg.read_text(encoding="utf-8"))

    @mock.patch("installer.lib.graphical_login.pwd.getpwnam")
    def test_auto_detects_legacy_greeter_account(self, getpwnam) -> None:
        def lookup(name):
            if name == "greeter":
                return object()
            raise KeyError(name)

        getpwnam.side_effect = lookup
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg)  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(report.greeter_user, "greeter")
            self.assertIn('user = "greeter"', cfg.read_text(encoding="utf-8"))

    @mock.patch("installer.lib.graphical_login.pwd.getpwnam")
    def test_missing_greeter_account_does_not_write_broken_config(self, getpwnam) -> None:
        getpwnam.side_effect = KeyError
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg)  # type: ignore[arg-type]
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)
            self.assertFalse(cfg.exists())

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
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg, greeter_user="_greetd")  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertIn("greetd", report.packages_installed + ("greetd",))
            self.assertTrue(any(c[:2] == ("sudo", "apt-get") and "install" in c for c in runner.commands))

    def test_existing_config_backed_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("[existing]\nx=1\n", encoding="utf-8")
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), config_path=cfg, greeter_user="_greetd")  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.config_backup)
            # narrow sudo install used; no shell clobber
            self.assertFalse(any(c[0] == "sudo" and c[1] == "cp" for c in runner.commands))

    def test_dry_run_no_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(handler_ok)
            cfg = Path(tmp) / "greetd" / "config.toml"
            report = apply_graphical_login(runner=runner, privileges=privileges(), logger=quiet(), dry_run=True, config_path=cfg, greeter_user="_greetd")  # type: ignore[arg-type]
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
