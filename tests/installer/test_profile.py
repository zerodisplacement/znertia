from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from installer.lib.config import DEFAULT_PROFILE, load_profile
from installer.lib.errors import UsageError


class ProfileTests(unittest.TestCase):
    def test_default_profile_loads(self) -> None:
        profile = load_profile()
        self.assertEqual(profile.schema_version, 1)
        self.assertEqual(profile.release.default_channel, "stable")
        self.assertEqual(profile.release.channels, ("stable", "devs"))
        self.assertEqual(profile.system.supported_debian_versions, ("13",))
        self.assertEqual(profile.system.supported_architectures, ("amd64",))
        self.assertEqual(profile.desktop.session_id, "znertia")
        self.assertTrue(DEFAULT_PROFILE.is_file())

    def test_missing_section_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "profile.toml"
            path.write_text("schema_version = 1\n", encoding="utf-8")
            with self.assertRaises(UsageError):
                load_profile(path)

    def test_invalid_default_channel_is_rejected(self) -> None:
        text = DEFAULT_PROFILE.read_text(encoding="utf-8")
        text = text.replace('default_channel = "stable"', 'default_channel = "beta"')
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "profile.toml"
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(UsageError):
                load_profile(path)

    def test_wrong_schema_is_rejected(self) -> None:
        text = DEFAULT_PROFILE.read_text(encoding="utf-8").replace(
            "schema_version = 1", "schema_version = 99"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "profile.toml"
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(UsageError):
                load_profile(path)


if __name__ == "__main__":
    unittest.main()
