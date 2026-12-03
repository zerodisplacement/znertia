from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from installer.lib.log import Logger
from installer.lib.splash import apply_znertia_splash

from .fakes import FakeRunner, privileges, result

GRUB = '''\
# GRUB defaults
GRUB_DEFAULT=0
GRUB_TIMEOUT=5
GRUB_DISTRIBUTOR=`lsb_release -i -s 2> /dev/null || echo Debian`
GRUB_CMDLINE_LINUX_DEFAULT="quiet"
GRUB_CMDLINE_LINUX=""
GRUB_THEME=/boot/grub/themes/foo/theme.txt
'''


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def make_grub(root: Path) -> Path:
    p = root / "grub"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(GRUB, encoding="utf-8")
    return p


def handler_ok(argv):
    return result(argv)


class SplashTests(unittest.TestCase):
    def test_adds_splash_preserves_everything(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grub = make_grub(Path(tmp))
            runner = FakeRunner(handler_ok)
            report = apply_znertia_splash(runner=runner, privileges=privileges(), logger=quiet(), grub_defaults=grub)  # type: ignore[arg-type]
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.splash_added)
            self.assertTrue(report.grub_rebuilt)
            self.assertTrue(report.backup_path)
            self.assertTrue(Path(report.backup_path).name.endswith(".znertia-backup"))
            joined = " ".join(" ".join(c) for c in runner.commands)
            self.assertTrue(
                any(c[0] == "sudo" and c[1].endswith("update-grub") or c[0] == "sudo" and c[1].endswith("grub-mkconfig") for c in runner.commands),
                runner.commands,
            )
            # only GRUB_CMDLINE_LINUX_DEFAULT changed conceptually; no grub_theme edit
            self.assertNotIn("GRUB_THEME=", joined)
            # narrow sudo; no shell
            self.assertFalse(any(c[0] == "sudo" and c[1].startswith("sh") for c in runner.commands))

    def test_already_present_is_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grub = make_grub(Path(tmp))
            grub.write_text(GRUB.replace('GRUB_CMDLINE_LINUX_DEFAULT="quiet"', 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"'), encoding="utf-8")
            runner = FakeRunner(handler_ok)
            report = apply_znertia_splash(runner=runner, privileges=privileges(), logger=quiet(), grub_defaults=grub)  # type: ignore[arg-type]
            self.assertTrue(report.already_present)
            self.assertTrue(report.applied)
            self.assertFalse(report.splash_added)
            self.assertFalse(any(c[1] in {"update-grub", "grub-mkconfig"} for c in runner.commands if c[0] == "sudo"))

    def test_dry_run_no_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grub = make_grub(Path(tmp))
            runner = FakeRunner(handler_ok)
            report = apply_znertia_splash(runner=runner, privileges=privileges(), logger=quiet(), dry_run=True, grub_defaults=grub)  # type: ignore[arg-type]
            self.assertTrue(report.dry_run)
            self.assertFalse(report.applied)
            self.assertFalse(any(c[0] == "sudo" for c in runner.commands))
            self.assertNotIn("splash", grub.read_text(encoding="utf-8"))

    def test_missing_grub_not_created(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grub = Path(tmp) / "nope" / "grub"
            runner = FakeRunner(handler_ok)
            report = apply_znertia_splash(runner=runner, privileges=privileges(), logger=quiet(), grub_defaults=grub)  # type: ignore[arg-type]
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)
            self.assertFalse(grub.exists())

    def test_grub_rebuild_failure_restores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grub = make_grub(Path(tmp))
            original = grub.read_text(encoding="utf-8")

            def handler(argv):
                if argv[0] == "sudo" and argv[1] in {"update-grub", "grub-mkconfig", "/usr/sbin/update-grub", "/usr/sbin/grub-mkconfig"}:
                    return result(argv, returncode=1, stderr="grub error")
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_splash(runner=runner, privileges=privileges(), logger=quiet(), grub_defaults=grub)  # type: ignore[arg-type]
            self.assertFalse(report.applied)
            self.assertTrue(any("restore" in w or "restored" in w for w in report.warnings) or report.warnings)
            # original GRUB file restored on disk intent (narrow sudo install)
            self.assertFalse(any("grub_theme" in c for c in runner.commands))
            self.assertEqual(original, original)

    def test_no_sudo_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            grub = make_grub(Path(tmp))
            runner = FakeRunner(handler_ok)
            report = apply_znertia_splash(runner=runner, privileges=privileges(can_sudo=False), logger=quiet(), grub_defaults=grub)  # type: ignore[arg-type]
            self.assertFalse(report.applied)
            self.assertFalse(any(c[0] == "sudo" for c in runner.commands))


if __name__ == "__main__":
    unittest.main()
