from __future__ import annotations

import json
import stat
import tempfile
import unittest
from pathlib import Path

from installer.lib.fs import atomic_write_json, atomic_write_text, read_json


class AtomicWriteTests(unittest.TestCase):
    def test_text_write_and_replace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "nested" / "file.txt"
            atomic_write_text(path, "first")
            self.assertEqual(path.read_text(encoding="utf-8"), "first")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

            atomic_write_text(path, "second")
            self.assertEqual(path.read_text(encoding="utf-8"), "second")

    def test_json_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            atomic_write_json(path, {"b": 2, "a": [1, 2]})
            self.assertEqual(read_json(path), {"a": [1, 2], "b": 2})
            self.assertIn("\n", path.read_text(encoding="utf-8"))

    def test_no_temporary_files_left(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "file.txt"
            atomic_write_text(path, "value")
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["file.txt"])

    def test_invalid_json_is_visible(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "bad.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                read_json(path)


if __name__ == "__main__":
    unittest.main()
