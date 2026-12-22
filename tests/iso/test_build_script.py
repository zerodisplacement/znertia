from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD = REPO_ROOT / "iso" / "scripts" / "build.sh"
REQUIRED_TOOLS = (
    "lb",
    "debootstrap",
    "xorriso",
    "mksquashfs",
    "unsquashfs",
    "rsvg-convert",
    "dpkg-scanpackages",
    "apt-ftparchive",
    "wget",
    "grub-mkimage",
    "mcopy",
    "mkfs.msdos",
    "sha256sum",
)


class BuildScriptTests(unittest.TestCase):
    def run_build(self, *args: str, env: dict[str, str] | None = None):
        shell = shutil.which("sh") or "/bin/sh"
        return subprocess.run(
            [shell, str(BUILD), *args],
            text=True,
            capture_output=True,
            check=False,
            env=env,
        )

    def test_shell_syntax(self) -> None:
        shell = shutil.which("sh")
        if shell is None:
            self.skipTest("sh is unavailable")
        completed = subprocess.run(
            [shell, "-n", str(BUILD)], text=True, capture_output=True, check=False
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_help_lists_options(self) -> None:
        completed = self.run_build("--help")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for expected in ("--build-dir", "--output-dir", "--cache-dir", "--check", "--clean"):
            self.assertIn(expected, completed.stdout)

    def test_script_uses_isolated_staging_and_verification(self) -> None:
        text = BUILD.read_text(encoding="utf-8")
        for expected in (
            "render-package-lists.py",
            "fetch-runtime-payload.py",
            "verify-iso.py",
            "lb build",
            "SOURCE_DATE_EPOCH",
            "--exclude='__pycache__'",
            "bootstrap/upstream.toml",
            "znertia-iso-output",
        ):
            self.assertIn(expected, text)
        self.assertIn("znertia-amd64.hybrid.iso", text)
        self.assertIn("sha256sum", text)
        self.assertIn(".znertia-channel", text)
        self.assertIn("GITHUB_REF_NAME", text)

    def test_clean_removes_only_managed_external_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = root / "build"
            output = root / "output"
            build.mkdir()
            output.mkdir()
            (build / ".znertia-iso-build").write_text("", encoding="utf-8")
            (build / "nested" / "file").parent.mkdir(parents=True)
            (build / "nested" / "file").write_text("x", encoding="utf-8")
            (output / ".znertia-iso-output").write_text("", encoding="utf-8")
            (output / "old.iso").write_text("x", encoding="utf-8")
            completed = self.run_build(
                "--build-dir",
                str(build),
                "--output-dir",
                str(output),
                "--clean",
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertFalse(build.exists())
            self.assertFalse(output.exists())

    def test_clean_refuses_unrecognized_non_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = root / "build"
            build.mkdir()
            keep = build / "keep.txt"
            keep.write_text("project file\n", encoding="utf-8")
            output = root / "output"
            completed = self.run_build(
                "--build-dir",
                str(build),
                "--output-dir",
                str(output),
                "--clean",
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("refusing to delete", completed.stderr)
            self.assertEqual(keep.read_text(encoding="utf-8"), "project file\n")

    def test_paths_inside_source_tree_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inside = REPO_ROOT / "iso" / ".test-build-dir"
            output = Path(tmp) / "out"
            completed = self.run_build(
                "--build-dir",
                str(inside),
                "--output-dir",
                str(output),
                "--clean",
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("outside the source tree", completed.stderr)
            self.assertFalse(inside.exists())

    def test_check_passes_with_required_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fakebin = Path(tmp) / "bin"
            fakebin.mkdir()
            for tool in REQUIRED_TOOLS:
                path = fakebin / tool
                path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                path.chmod(0o755)
            os.symlink(sys.executable, fakebin / "python3")
            env = {"PATH": str(fakebin)}
            completed = self.run_build("--check", env=env)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("prerequisite check passed", completed.stdout)

    def test_check_reports_missing_tool_and_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fakebin = Path(tmp) / "bin"
            fakebin.mkdir()
            for tool in REQUIRED_TOOLS:
                if tool == "lb":
                    continue
                path = fakebin / tool
                path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                path.chmod(0o755)
            os.symlink(sys.executable, fakebin / "python3")
            env = {"PATH": str(fakebin)}
            completed = self.run_build("--check", env=env)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("lb(live-build)", completed.stderr)
            self.assertIn("apt-get install", completed.stderr)


if __name__ == "__main__":
    unittest.main()
