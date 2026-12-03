from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import ServiceError
from installer.lib.log import Logger
from installer.stages.login import run_login

from .fakes import FakeRunner, result

UNIT = """\
[Unit]
Description=Fixture

[Service]
ExecStart=/bin/true

[Install]
WantedBy=default.target
"""

NO_INSTALL_UNIT = """\
[Unit]
Description=Fixture

[Service]
ExecStart=/bin/true
"""


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def make_units(home: Path, *bodies: tuple[str, str]) -> None:
    directory = home / ".config/systemd/user"
    directory.mkdir(parents=True)
    for name, body in bodies:
        (directory / name).write_text(body, encoding="utf-8")


class LoginStageTests(unittest.TestCase):
    def test_dry_run_plans_without_systemctl_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_units(home, ("one.service", UNIT))
            runner = FakeRunner(lambda argv: result(argv))
            report = run_login(
                home=home,
                runner=runner,  # type: ignore[arg-type]
                logger=quiet(),
                dry_run=True,
            )
            self.assertEqual(report.planned, ["one.service"])
            self.assertEqual(report.enabled, [])

    def test_enables_units_with_install_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_units(
                home,
                ("one.service", UNIT),
                ("two.service", NO_INSTALL_UNIT),
            )
            runner = FakeRunner(
                lambda argv: result(
                    argv, stdout="enabled\n" if "is-enabled" in argv else ""
                )
            )
            report = run_login(
                home=home,
                runner=runner,  # type: ignore[arg-type]
                logger=quiet(),
            )
            self.assertEqual(report.enabled, ["one.service"])
            self.assertTrue(
                any("daemon-reload" in cmd for cmd in runner.commands)
            )
            self.assertFalse(
                any("two.service" == cmd[-1] for cmd in runner.commands)
            )

    def test_enable_failure_is_a_service_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_units(home, ("one.service", UNIT))

            def handler(argv):
                if "enable" in argv:
                    return result(argv, returncode=1, stderr="denied")
                return result(argv)

            with self.assertRaises(ServiceError):
                run_login(
                    home=home,
                    runner=FakeRunner(handler),  # type: ignore[arg-type]
                    logger=quiet(),
                )

    def test_daemon_reload_failure_is_a_service_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_units(home, ("one.service", UNIT))
            with self.assertRaises(ServiceError):
                run_login(
                    home=home,
                    runner=FakeRunner(  # type: ignore[arg-type]
                        lambda argv: result(argv, returncode=1, stderr="no bus")
                    ),
                    logger=quiet(),
                )

    def test_no_units_is_not_a_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(lambda argv: result(argv))
            report = run_login(
                home=Path(tmp),
                runner=runner,  # type: ignore[arg-type]
                logger=quiet(),
            )
            self.assertEqual(report.enabled, [])
            self.assertEqual(runner.commands, [])


if __name__ == "__main__":
    unittest.main()
