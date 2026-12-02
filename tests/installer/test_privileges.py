from __future__ import annotations

import os
import pwd
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import UsageError
from installer.lib.privileges import detect_privileges
from installer.lib.runner import Runner


def fake_sudo(directory: Path, exit_code: int) -> None:
    script = directory / "sudo"
    script.write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
    script.chmod(0o755)


class PrivilegeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.current = pwd.getpwuid(os.getuid())

    def test_no_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            runner = Runner(env={"PATH": temp_dir})
            privileges = detect_privileges(runner, env={})
            self.assertEqual(privileges.target_user, self.current.pw_name)
            self.assertFalse(privileges.can_sudo)
            self.assertTrue(any("sudo is not installed" in item for item in privileges.warnings))

    def test_passwordless_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_sudo(Path(temp_dir), 0)
            runner = Runner(env={"PATH": temp_dir})
            privileges = detect_privileges(runner, env={})
            self.assertTrue(privileges.can_sudo)
            self.assertTrue(privileges.passwordless_sudo)
            self.assertEqual(privileges.warnings, ())

    def test_sudo_requires_password(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_sudo(Path(temp_dir), 1)
            runner = Runner(env={"PATH": temp_dir})
            privileges = detect_privileges(runner, env={})
            self.assertTrue(privileges.can_sudo)
            self.assertFalse(privileges.passwordless_sudo)
            self.assertTrue(any("passwordless mode" in item for item in privileges.warnings))

    def test_root_without_sudo_user_is_rejected(self) -> None:
        runner = Runner(env={"PATH": ""})
        with self.assertRaises(UsageError):
            detect_privileges(runner, env={}, euid=0)

    def test_root_with_sudo_user_targets_that_user(self) -> None:
        runner = Runner(env={"PATH": ""})
        privileges = detect_privileges(
            runner, env={"SUDO_USER": self.current.pw_name}, euid=0
        )
        self.assertTrue(privileges.is_root)
        self.assertEqual(privileges.target_user, self.current.pw_name)
        self.assertEqual(privileges.target_uid, self.current.pw_uid)

    def test_unknown_uid_is_rejected(self) -> None:
        runner = Runner(env={"PATH": ""})
        with self.assertRaises(UsageError):
            detect_privileges(runner, env={}, euid=2_147_000_000)


if __name__ == "__main__":
    unittest.main()
