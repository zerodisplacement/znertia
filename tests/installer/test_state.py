from __future__ import annotations

import json
import stat
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import LockBusyError, ValidationError
from installer.state import InstallLock, Journal


class JournalTests(unittest.TestCase):
    def test_round_trip_and_stage_tracking(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "install-state.json"
            journal = Journal.create(
                path, channel="devs", version="0.1.0-dev", install_id="abc123"
            )
            journal.stage_started("preflight")
            journal.stage_finished("preflight", "complete", "all checks passed")
            journal.add_warning("example warning")
            journal.finish("complete")

            loaded = Journal.load(path)
            self.assertEqual(loaded.install_id, "abc123")
            self.assertEqual(loaded.channel, "devs")
            self.assertEqual(loaded.status, "complete")
            self.assertEqual(loaded.stages["preflight"]["status"], "complete")
            self.assertEqual(loaded.stages["preflight"]["detail"], "all checks passed")
            self.assertEqual(loaded.warnings, ["example warning"])

            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_malformed_journal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "install-state.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValidationError):
                Journal.load(path)

    def test_wrong_schema_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "install-state.json"
            path.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
            with self.assertRaises(ValidationError):
                Journal.load(path)


class LockTests(unittest.TestCase):
    def test_exclusive_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "install.lock"
            with InstallLock(path):
                with self.assertRaises(LockBusyError):
                    with InstallLock(path):
                        self.fail("second lock should not be acquired")

            with InstallLock(path):
                self.assertTrue(path.is_file())

    def test_lock_released_on_exception(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "install.lock"
            with self.assertRaises(RuntimeError):
                with InstallLock(path):
                    raise RuntimeError("boom")

            with InstallLock(path):
                self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()
