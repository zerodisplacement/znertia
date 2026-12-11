from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import PackageError
from installer.lib.log import Logger
from installer.lib.upstream import UpstreamError, load_upstream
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

BACKPORTS_UPSTREAM = UPSTREAM + """
[apt.backports]
suite = "trixie-backports"
packages = ["alpha"]
"""

POLICY_STABLE = """\
alpha:
  Installed: (none)
  Candidate: 1.0-1
  Version table:
     1.0-1 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
beta:
  Installed: (none)
  Candidate: 1.0-1
  Version table:
     1.0-1 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
"""

POLICY_BACKPORTS = """\
alpha:
  Installed: (none)
  Candidate: 1.0-1
  Version table:
     2.0-1~bpo13+1 100
        100 http://deb.debian.org/debian trixie-backports/main amd64 Packages
     1.0-1 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
beta:
  Installed: (none)
  Candidate: 1.0-1
  Version table:
     1.0-1 500
        500 http://deb.debian.org/debian trixie/main amd64 Packages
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
            if argv[0] == "apt-cache":
                return result(argv, stdout=POLICY_STABLE)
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
            self.assertTrue(report.candidates_validated)
            self.assertIsNone(report.target_release)
            self.assertEqual(report.install_order, ("alpha", "beta"))
            self.assertFalse(any(cmd[0] == "sudo" for cmd in runner.commands))

    def test_install_uses_narrow_sudo_and_verifies(self) -> None:
        state = {"installed": False}

        def handler(argv):
            if argv[0] == "dpkg-query":
                status = "install ok installed\n" if state["installed"] else ""
                return result(argv, returncode=0 if state["installed"] else 1, stdout=status)
            if argv[0] == "apt-cache":
                return result(argv, stdout=POLICY_STABLE)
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
            self.assertTrue(report.candidates_validated)
            sudo_commands = [cmd for cmd in runner.commands if cmd[0] == "sudo"]
            self.assertTrue(all(cmd[1] == "apt-get" for cmd in sudo_commands))
            self.assertFalse(any("sh" in cmd[0] for cmd in sudo_commands))

    def test_failed_simulation_is_a_package_failure(self) -> None:
        def handler(argv):
            if argv[0] == "dpkg-query":
                return result(argv, returncode=1)
            if argv[0] == "apt-cache":
                return result(argv, stdout=POLICY_STABLE)
            if argv[0] == "sudo" and "update" in argv:
                return result(argv)
            if argv[:2] == ("apt-get", "-s"):
                return result(
                    argv,
                    returncode=100,
                    stderr=(
                        "E: Unable to correct problems, you have held broken packages.\n"
                        "E: The following information from --solver 3.0 may provide "
                        "additional context:\n"
                        "   Unable to satisfy dependencies.\n"
                    ),
                )
            raise AssertionError(f"unexpected command {argv}")

        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(Path(tmp))
            with self.assertRaises(PackageError) as raised:
                run_system(
                    repo_root=repo,
                    runner=FakeRunner(handler),  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=quiet(),
                )
            error = raised.exception
            self.assertIn("simulation", error.message)
            self.assertIn("Unable to correct problems", error.message)
            self.assertIn("no packages were changed", error.hint or "")

    def test_failed_simulation_logs_solver_context(self) -> None:
        def handler(argv):
            if argv[0] == "dpkg-query":
                return result(argv, returncode=1)
            if argv[0] == "apt-cache":
                return result(argv, stdout=POLICY_STABLE)
            if argv[0] == "sudo" and "update" in argv:
                return result(argv)
            if argv[:2] == ("apt-get", "-s"):
                return result(
                    argv,
                    returncode=100,
                    stdout=(
                        "The following packages have unmet dependencies:\n"
                        " alpha : Depends: beta (>= 2.0) but 1.0-1 is to be installed\n"
                    ),
                    stderr=(
                        "E: Unable to correct problems, you have held broken packages.\n"
                    ),
                )
            raise AssertionError(f"unexpected command {argv}")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            log_file = root / "install.log"
            logger = Logger(quiet=True, log_file=log_file, stdout=io.StringIO())
            with self.assertRaises(PackageError):
                run_system(
                    repo_root=repo,
                    runner=FakeRunner(handler),  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=logger,
                )
            logger.close()
            log = log_file.read_text(encoding="utf-8")
            self.assertIn("alpha : Depends: beta (>= 2.0)", log)
            self.assertIn("Unable to correct problems", log)
            self.assertIn("apt-cache policy at failure", log)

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


class BackportsStageTests(unittest.TestCase):
    def repo(self, root: Path) -> Path:
        (root / "bootstrap").mkdir(parents=True)
        (root / "bootstrap" / "upstream.toml").write_text(
            BACKPORTS_UPSTREAM, encoding="utf-8"
        )
        return root

    def handler(
        self,
        *,
        state: dict[str, bool],
        policy: str = POLICY_BACKPORTS,
        simulation_failure: bool = False,
    ):
        def handle(argv):
            if argv[0] == "dpkg-query":
                if state["installed"]:
                    return result(argv, stdout="install ok installed\n")
                return result(argv, returncode=1)  # nothing installed
            if argv[0] == "apt-cache":
                return result(argv, stdout=policy)
            if argv[:2] == ("apt-get", "-s"):
                if simulation_failure:
                    return result(
                        argv,
                        returncode=100,
                        stderr=(
                            "E: Unable to correct problems, you have held broken packages.\n"
                        ),
                    )
                return result(argv, stdout="simulated\n")
            if argv[0] == "sudo" and "update" in argv:
                return result(argv)
            if argv[0] == "sudo" and "install" in argv:
                if "apt-get" in argv:
                    state["installed"] = True
                return result(argv)
            raise AssertionError(f"unexpected command {argv}")

        return handle

    def test_backports_source_installed_and_index_updated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            state = {"installed": False}
            runner = FakeRunner(self.handler(state=state))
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

    def test_backports_install_targets_suite_for_simulation_and_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            state = {"installed": False}
            runner = FakeRunner(self.handler(state=state))
            apt_list = root / "znertia-backports.list"
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                backports_path=apt_list,
            )
            self.assertEqual(report.target_release, "trixie-backports")
            self.assertTrue(report.simulated)
            self.assertTrue(report.candidates_validated)

            simulation = next(c for c in runner.commands if c[:2] == ("apt-get", "-s"))
            install = next(
                c for c in runner.commands
                if c[0] == "sudo" and c[1] == "apt-get" and "install" in c
            )
            self.assertIn("-t", simulation)
            self.assertIn("trixie-backports", simulation)
            self.assertIn("-t", install)
            self.assertIn("trixie-backports", install)

            # Simulation and real installation must be the same plan apart from
            # the leading sudo and the -s flag.
            self.assertEqual(
                tuple(item for item in simulation if item != "-s"),
                tuple(install[1:]),
            )

    def test_missing_backports_candidate_is_rejected_before_simulation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            state = {"installed": False}
            runner = FakeRunner(
                self.handler(state=state, policy=POLICY_STABLE)
            )
            apt_list = root / "znertia-backports.list"
            with self.assertRaises(PackageError) as raised:
                run_system(
                    repo_root=repo,
                    runner=runner,  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=quiet(),
                    backports_path=apt_list,
                )
            self.assertIn("trixie-backports", raised.exception.message)
            self.assertIn("no candidate", raised.exception.message)
            self.assertFalse(any(c[:2] == ("apt-get", "-s") for c in runner.commands))
            self.assertFalse(any(c[0] == "sudo" and "install" in c and "apt-get" in c for c in runner.commands))

    def test_missing_candidate_is_rejected_before_simulation(self) -> None:
        policy = """\
alpha:
  Installed: (none)
  Candidate: (none)
  Version table:
beta:
  Installed: (none)
  Candidate: (none)
  Version table:
"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            state = {"installed": False}
            runner = FakeRunner(self.handler(state=state, policy=policy))
            apt_list = root / "znertia-backports.list"
            with self.assertRaises(PackageError) as raised:
                run_system(
                    repo_root=repo,
                    runner=runner,  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=quiet(),
                    backports_path=apt_list,
                )
            self.assertIn("no APT install candidate", raised.exception.message)
            self.assertFalse(any("apt-cache" in c[0] for c in runner.commands if c[0] == "apt-get"))

    def test_backports_simulation_failure_mentions_target_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            state = {"installed": False}
            runner = FakeRunner(
                self.handler(state=state, simulation_failure=True)
            )
            apt_list = root / "znertia-backports.list"
            with self.assertRaises(PackageError) as raised:
                run_system(
                    repo_root=repo,
                    runner=runner,  # type: ignore[arg-type]
                    privileges=privileges(),
                    logger=quiet(),
                    backports_path=apt_list,
                )
            self.assertIn("trixie-backports", raised.exception.hint or "")

    def test_existing_backports_file_not_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = self.repo(root)
            state = {"installed": False}
            runner = FakeRunner(self.handler(state=state))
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
            state = {"installed": False}
            runner = FakeRunner(self.handler(state=state))
            apt_list = root / "znertia-backports.list"
            report = run_system(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                dry_run=True,
                backports_path=apt_list,
            )
            self.assertEqual(report.target_release, "trixie-backports")
            self.assertTrue(report.simulated)
            self.assertFalse(any(c[:2] == ("sudo", "install") for c in runner.commands))
            self.assertFalse(apt_list.exists())


class BackportsManifestValidationTests(unittest.TestCase):
    def test_backports_packages_must_be_runtime_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "upstream.toml"
            path.write_text(
                UPSTREAM + """
[apt.backports]
suite = "trixie-backports"
packages = ["alpha", "not-runtime"]
""",
                encoding="utf-8",
            )
            with self.assertRaises(UpstreamError) as raised:
                load_upstream(path)
            self.assertIn("not-runtime", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
