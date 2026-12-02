from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALL_SCRIPT = REPO_ROOT / "install.sh"


class InstallScriptTests(unittest.TestCase):
    def test_script_exists_and_is_executable(self) -> None:
        self.assertTrue(INSTALL_SCRIPT.is_file())
        self.assertTrue(os.access(INSTALL_SCRIPT, os.X_OK))

    def test_posix_shell_syntax(self) -> None:
        shell = shutil.which("sh")
        if shell is None:
            self.skipTest("sh is unavailable")
        result = subprocess.run(
            [shell, "-n", str(INSTALL_SCRIPT)],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help(self) -> None:
        shell = shutil.which("sh")
        if shell is None:
            self.skipTest("sh is unavailable")
        result = subprocess.run(
            [shell, str(INSTALL_SCRIPT), "--help"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("--preflight-only", result.stdout)

    def test_bad_channel_is_refused(self) -> None:
        shell = shutil.which("sh")
        if shell is None:
            self.skipTest("sh is unavailable")
        result = subprocess.run(
            [shell, str(INSTALL_SCRIPT), "--channel", "beta"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("unsupported channel", result.stderr)


if __name__ == "__main__":
    unittest.main()
