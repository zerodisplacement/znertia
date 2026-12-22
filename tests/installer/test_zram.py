from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from pathlib import Path

from installer.lib.log import Logger
from installer.lib.runner import CommandResult
from installer.lib.zram import apply_zram_config, render_zram_config

from .fakes import FakeRunner, privileges, result


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


class ZramConfigTests(unittest.TestCase):
    def test_render_uses_twice_ram_zstd(self) -> None:
        text = render_zram_config()
        self.assertIn("[zram0]", text)
        self.assertIn("zram-size = ram * 2", text)
        self.assertIn("compression-algorithm = zstd", text)
        self.assertIn("swap-priority = 100", text)

    def test_apply_writes_config_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "etc/systemd/zram-generator.conf.d/10-znertia.conf"

            def handler(command):
                if command[:2] == ("sudo", "mkdir"):
                    Path(command[-1]).mkdir(parents=True, exist_ok=True)
                elif command[:2] == ("sudo", "install"):
                    source, destination = Path(command[-2]), Path(command[-1])
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, destination)
                return result(command)

            runner = FakeRunner(handler)
            first = apply_zram_config(
                runner=runner,
                privileges=privileges(),
                logger=quiet(),
                path=path,
            )
            self.assertTrue(first.applied)
            self.assertFalse(first.already_configured)
            self.assertEqual(path.read_text(encoding="utf-8"), render_zram_config())
            self.assertTrue(any("install" in command for command in runner.commands))

            second = apply_zram_config(
                runner=runner,
                privileges=privileges(),
                logger=quiet(),
                path=path,
            )
            self.assertTrue(second.already_configured)
            self.assertEqual(len(runner.commands), 2)

    def test_dry_run_and_missing_sudo_do_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "etc/systemd/zram-generator.conf.d/10-znertia.conf"
            runner = FakeRunner(result)
            dry = apply_zram_config(
                runner=runner,
                privileges=privileges(),
                logger=quiet(),
                path=path,
                dry_run=True,
            )
            self.assertTrue(dry.dry_run)
            self.assertFalse(dry.applied)
            self.assertEqual(runner.commands, [])

            no_sudo = apply_zram_config(
                runner=runner,
                privileges=privileges(can_sudo=False),
                logger=quiet(),
                path=path,
            )
            self.assertFalse(no_sudo.applied)
            self.assertTrue(no_sudo.warnings)
            self.assertEqual(runner.commands, [])


if __name__ == "__main__":
    unittest.main()
