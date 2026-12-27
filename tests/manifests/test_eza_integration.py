from __future__ import annotations

import subprocess
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = REPO_ROOT / "bootstrap" / "upstream.toml"
SYSTEM_MANIFEST = REPO_ROOT / "deploy" / "system-manifest.toml"
WRAPPER = REPO_ROOT / "system" / "ls-wrapper"


class EzaIntegrationTests(unittest.TestCase):
    def test_eza_is_pinned_package_and_required_command(self) -> None:
        with UPSTREAM.open("rb") as handle:
            upstream = tomllib.load(handle)
        self.assertIn("eza", upstream["apt"]["runtime"])
        self.assertIn("eza", upstream["commands"]["required"])

    def test_system_manifest_installs_ls_wrapper_before_usr_bin(self) -> None:
        with SYSTEM_MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        entry = next(
            (item for item in manifest["files"] if item["live"] == "/usr/local/bin/ls"),
            None,
        )
        self.assertIsNotNone(entry)
        self.assertEqual(entry["source"], "system/ls-wrapper")
        self.assertEqual(entry["mode"], "0755")
        self.assertTrue((REPO_ROOT / "system" / "ls-wrapper").is_file())

    def test_ls_wrapper_uses_eza_only_for_interactive_terminal(self) -> None:
        text = WRAPPER.read_text(encoding="utf-8")
        self.assertIn("[ -t 1 ]", text)
        self.assertIn("--oneline", text)
        self.assertIn("--group-directories-first", text)
        self.assertIn("--icons=auto", text)
        self.assertIn("exec /usr/bin/ls", text)
        completed = subprocess.run(
            ["sh", "-n", str(WRAPPER)],
            check=False,
            text=True,
            capture_output=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
