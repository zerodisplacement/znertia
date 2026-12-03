from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import PackageError
from installer.lib.log import Logger
from installer.stages.system import run_system

from .fakes import FakeRunner, privileges, result

UPSTREAM = """\
schema_version = 1
manifest_version = "test"
project = "znertia"

[policy]
require_checksums = true

[apt]
runtime = ["alpha", "beta"]

[apt.optional]
packages = []

[commands]
required = []

[commands.optional]
names = []

[warnings]
items = []
"""


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


class SystemStageTests(unittest.TestCase):
    def repo(self, root: Path) -> Path:
        (root / "bootstrap").mkdir(parents=True)
        (root / "bootstrap" / "upstream.toml").write_text(UPSTREAM, encoding="utf-8")
        return root

    def test_all_packages_present_skips_apt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            runner = FakeRunner(
                lambda argv: result(argv, stdout="install ok installed\n")
            )
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
            )
            self.assertEqual(report.install_order, ())
            self.assertFalse(any("apt-get" in " ".join(cmd) for cmd in runner.commands))

    def test_dry_run_simulates_without_sudo(self) -> None:
        def handler(argv):
            if argv[0] == "dpkg-query":
                return result(argv, returncode=1)
            if argv[:2] == ("apt-get", "-s"):
                return result(argv, stdout="simulated\n")
            raise AssertionError(f"unexpected command {argv}")

        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            runner = FakeRunner(handler)
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                dry_run=True,
            )
            self.assertTrue(report.simulated)
            self.assertEqual(report.install_order, ("alpha", "beta"))
            self.assertFalse(any(cmd[0] == "sudo" for cmd in runner.commands))

    def test_install_uses_narrow_sudo_and_verifies(self) -> None:
        state = {"installed": False}

        def handler(argv):
            if argv[0] == "dpkg-query":
                status = "install ok installed\n" if state["installed"] else ""
                return result(argv, returncode=0 if state["installed"] else 1, stdout=status)
            if argv[:2] == ("apt-get", "-s"):
                return result(argv)
            if argv[0] == "sudo" and "update" in argv:
                return result(argv)
            if argv[0] == "sudo" and "install" in argv:
                state["installed"] = True
                return result(argv)
            raise AssertionError(f"unexpected command {argv}")

        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            runner = FakeRunner(handler)
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
            )
            self.assertEqual(report.install_order, ("alpha", "beta"))
            self.assertTrue(report.updated)
            sudo_commands = [cmd for cmd in runner.commands if cmd[0] == "sudo"]
            self.assertTrue(all(cmd[1] == "apt-get" for cmd in sudo_commands))
            self.assertFalse(any("sh" in cmd[0] for cmd in sudo_commands))

    def test_failed_simulation_is_a_package_failure(self) -> None:
        def handler(argv):
            if argv[0] == "dpkg-query":
                return result(argv, returncode=1)
            if argv[0] == "sudo" and "update" in argv:
                return result(argv)
            return result(argv, returncode=100, stderr="E: broken mirror")

        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            with self.assertRaises(PackageError) as raised:
                run_system(
                    repo_root=repo,
                    runner=FakeRunner(handler),  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=quiet(),
                )
            self.assertIn("simulation", str(raised.exception))

    def test_missing_sudo_is_rejected_before_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            runner = FakeRunner(lambda argv: result(argv))
            with self.assertRaises(PackageError):
                run_system(
                    repo_root=repo,
                    runner=runner,  # type: ignore[arg-type]
                    privileges=privileges(can_sudo=False),
                    logger=quiet(),
                )
            self.assertEqual(runner.commands, [])

    def test_missing_apt_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            runner = FakeRunner(lambda argv: result(argv))
            runner.which_map["apt-get"] = None
            with self.assertRaises(PackageError):
                run_system(
                    repo_root=repo,
                    runner=runner,  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=quiet(),
                )


if __name__ == "__main__":
    unittest.main()

BACKPORTS_UPSTREAM = UPSTREAM + """
[apt.backports]
suite = "trixie-backports"
packages = ["alpha"]
"""


class BackportsStageTests(unittest.TestCase):
    def repo(self, root: Path) -> Path:
        (root / "bootstrap").mkdir(parents=True)
        (root / "bootstrap" / "upstream.toml").write_text(
            BACKPORTS_UPSTREAM, encoding="utf-8"
        )
        return root

    def test_backports_source_installed_and_index_updated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)

            state = {"installed": False}

            def handler(argv):
                if argv[0] == "dpkg-query":
                    if state["installed"]:
                        return result(argv, stdout="install ok installed\n")
                    return result(argv, returncode=1)  # nothing installed
                if "apt-get" in argv and "install" in argv:
                    state["installed"] = True
                return result(argv)

            runner = FakeRunner(handler)
            apt_list = root / "znertia-backports.list"
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                backports_path=apt_list,
                backports_uri="http://deb.debian.org/debian",
            )
            self.assertTrue(report.backports_enabled)
            installs = [c for c in runner.commands if "install" in c and "-m" in c]
            self.assertTrue(installs, runner.commands)
            self.assertIn("sudo", installs[0])
            self.assertIn(str(apt_list), installs[0])
            updates = [c for c in runner.commands if c[:2] == ("sudo", "apt-get") and "update" in c]
            self.assertTrue(updates, runner.commands)

    def test_existing_backports_file_not_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)

            state = {"installed": False}

            def handler(argv):
                if argv[0] == "dpkg-query":
                    if state["installed"]:
                        return result(argv, stdout="install ok installed\n")
                    return result(argv, returncode=1)
                if "apt-get" in argv and "install" in argv:
                    state["installed"] = True
                return result(argv)

            runner = FakeRunner(handler)
            apt_list = root / "znertia-backports.list"
            apt_list.write_text("deb http://deb.debian.org/debian trixie-backports main\n", encoding="utf-8")
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                backports_path=apt_list,
            )
            self.assertFalse(report.backports_enabled)
            self.assertFalse(any(c[:2] == ("sudo", "install") for c in runner.commands))

    def test_backports_dry_run_does_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)

            def handler(argv):
                if argv[0] == "dpkg-query":
                    return result(argv, returncode=1)
                return result(argv)

            runner = FakeRunner(handler)
            apt_list = root / "znertia-backports.list"
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                dry_run=True,
                backports_path=apt_list,
            )
            self.assertFalse(any(c[:2] == ("sudo", "install") for c in runner.commands))
            self.assertFalse(apt_list.exists())
