from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from pathlib import Path

from installer.lib.log import Logger
from installer.lib.plymouth import (
    PLYMOUTH_THEME_NAME,
    THEME_FILES,
    THEME_SOURCE_RELPATH,
    apply_znertia_plymouth,
)

from .fakes import FakeRunner, privileges, result

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_SOURCE = REPO_ROOT / THEME_SOURCE_RELPATH


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def make_repo(root: Path) -> Path:
    target = root / THEME_SOURCE_RELPATH
    target.mkdir(parents=True)
    for name in THEME_FILES:
        shutil.copy2(REAL_SOURCE / name, target / name)
    return root


def all_commands(runner: FakeRunner) -> list[str]:
    return [" ".join(cmd) for cmd in runner.commands]


class PlymouthThemeTests(unittest.TestCase):
    def test_applies_theme_deploys_selects_rebuilds_no_grub(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            state = {"selected": "spinner"}

            def handler(argv):
                cmd = list(argv)
                if cmd[0] == "dpkg-query":
                    return result(argv, stdout="install ok installed\n")
                if cmd == ["plymouth-set-default-theme"]:
                    return result(argv, stdout=state["selected"] + "\n")
                if cmd[:2] == ["sudo", "plymouth-set-default-theme"]:
                    if len(cmd) >= 3:
                        state["selected"] = cmd[2]
                    return result(argv)
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_plymouth(
                repo_root=repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                themes_dir=Path(tmp) / "themes",
            )

            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.theme_deployed)
            self.assertTrue(report.theme_selected)
            self.assertTrue(report.initramfs_rebuilt)
            self.assertEqual(report.theme, PLYMOUTH_THEME_NAME)
            self.assertEqual(report.previous_theme, "spinner")
            self.assertEqual(state["selected"], PLYMOUTH_THEME_NAME)
            self.assertTrue(report.grub_untouched)

            joined = " ".join(all_commands(runner)).lower()
            self.assertIn("sudo install", joined)
            self.assertIn("sudo plymouth-set-default-theme znertia", joined)
            self.assertIn("sudo update-initramfs -u", joined)
            # theme deployed to correct system directory
            self.assertIn(str((Path(tmp) / "themes" / "znertia")), joined)
            # NO GRUB manipulation whatsoever
            self.assertNotIn("grub", joined)
            # no shell
            self.assertFalse(any("sh -c" in c for c in all_commands(runner)))
            # no full-file clobbering
            self.assertNotIn("cp -f", joined)

    def test_theme_files_staged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            runner = FakeRunner(lambda argv: result(argv, stdout="install ok installed\n"))
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertTrue(report.theme_deployed)
            installed = [c for c in runner.commands if c[0] == "sudo" and c[1] == "install"]
            names = sorted(Path(c[-1]).name for c in installed)
            self.assertEqual(names, sorted(THEME_FILES))

    def test_installs_plymouth_if_required(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            state = {"plymouth": False, "selected": "spinner"}

            def handler(argv):
                cmd = list(argv)
                if cmd[0] == "dpkg-query":
                    pkg = cmd[-1]
                    if pkg == "plymouth" and not state["plymouth"]:
                        return result(argv, returncode=1)
                    return result(argv, stdout="install ok installed\n")
                if cmd[:2] == ["sudo", "apt-get"] and "install" in cmd:
                    state["plymouth"] = True
                    return result(argv)
                if cmd == ["plymouth-set-default-theme"]:
                    return result(argv, stdout=state["selected"] + "\n")
                if cmd[:2] == ["sudo", "plymouth-set-default-theme"] and len(cmd) >= 3:
                    state["selected"] = cmd[2]
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertTrue(report.applied, report.warnings)
            self.assertIn("plymouth", report.plymouth_packages_installed)
            apt_installs = [c for c in runner.commands if c[:2] == ("sudo", "apt-get") and "install" in c]
            self.assertTrue(any("plymouth" in c for c in apt_installs), runner.commands)
            # apt update attempted before installing missing package
            self.assertTrue(any(c[:2] == ("sudo", "apt-get") and "update" in c for c in runner.commands))

    def test_dry_run_makes_no_writes_or_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            runner = FakeRunner(lambda argv: result(argv, stdout="install ok installed\n"))
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), dry_run=True, themes_dir=Path(tmp) / "themes",
            )
            self.assertTrue(report.dry_run)
            self.assertFalse(report.applied)
            self.assertFalse(report.initramfs_rebuilt)
            self.assertFalse(any(cmd[0] == "sudo" for cmd in runner.commands), runner.commands)
            self.assertFalse((Path(tmp) / "themes" / "znertia").exists())

    def test_no_sudo_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            runner = FakeRunner(lambda argv: result(argv))
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(can_sudo=False), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)
            self.assertFalse(any(cmd[0] == "sudo" for cmd in runner.commands))

    def test_missing_source_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = FakeRunner(lambda argv: result(argv, stdout="install ok installed\n"))
            report = apply_znertia_plymouth(
                repo_root=Path(tmp), runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)
            self.assertFalse(any(cmd[0] == "sudo" for cmd in runner.commands))

    def test_initramfs_failure_restores_previous_theme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            state = {"selected": "spinner"}

            def handler(argv):
                cmd = list(argv)
                if cmd[0] == "dpkg-query":
                    return result(argv, stdout="install ok installed\n")
                if cmd == ["plymouth-set-default-theme"]:
                    return result(argv, stdout=state["selected"] + "\n")
                if cmd[:2] == ["sudo", "plymouth-set-default-theme"] and len(cmd) >= 3:
                    state["selected"] = cmd[2]
                    return result(argv)
                if cmd[:2] == ["sudo", "update-initramfs"]:
                    return result(argv, returncode=1, stderr="initramfs error")
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertFalse(report.applied)
            self.assertFalse(report.initramfs_rebuilt)
            self.assertTrue(any("initramfs" in w for w in report.warnings), report.warnings)
            # restored previous theme
            self.assertTrue(
                any(c[:3] == ("sudo", "plymouth-set-default-theme", "spinner") for c in runner.commands),
                runner.commands,
            )
            self.assertEqual(state["selected"], "spinner")
            # never touches GRUB
            self.assertFalse(any("grub" in c.lower() for c in all_commands(runner)))

    def test_selection_failure_restores_and_does_not_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            state = {"selected": "spinner"}

            def handler(argv):
                cmd = list(argv)
                if cmd[0] == "dpkg-query":
                    return result(argv, stdout="install ok installed\n")
                if cmd == ["plymouth-set-default-theme"]:
                    return result(argv, stdout=state["selected"] + "\n")
                if cmd[:2] == ["sudo", "plymouth-set-default-theme"]:
                    if len(cmd) >= 3 and cmd[2] == PLYMOUTH_THEME_NAME:
                        return result(argv, returncode=1, stderr="unknown theme")
                    if len(cmd) >= 3:
                        state["selected"] = cmd[2]
                    return result(argv)
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertFalse(report.applied)
            self.assertFalse(report.theme_selected)
            self.assertFalse(report.initramfs_rebuilt)
            self.assertFalse(any(c[:2] == ("sudo", "update-initramfs") for c in runner.commands))

    def test_plymouth_install_failure_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")

            def handler(argv):
                cmd = list(argv)
                if cmd[0] == "dpkg-query":
                    return result(argv, returncode=1)  # nothing installed
                if cmd[:2] == ["sudo", "apt-get"] and "install" in cmd:
                    return result(argv, returncode=100, stderr="E: unable to locate package plymouth")
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)
            self.assertFalse(any(c[:2] == ("sudo", "update-initramfs") for c in runner.commands))

    def test_never_raises_on_unexpected_error(self) -> None:
        def boom(argv):
            raise RuntimeError("kaboom")

        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            report = apply_znertia_plymouth(
                repo_root=repo, runner=FakeRunner(boom),  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)


class PlymouthThemeSourceTests(unittest.TestCase):
    def test_theme_source_files_present(self) -> None:
        for name in THEME_FILES:
            self.assertTrue((REAL_SOURCE / name).is_file(), name)

    def test_plymouth_descriptor(self) -> None:
        text = (REAL_SOURCE / "znertia.plymouth").read_text(encoding="utf-8")
        self.assertIn("[Plymouth Theme]", text)
        self.assertIn("Name=znertia", text)
        self.assertIn("ModuleName=script", text)
        self.assertIn("ImageDir=/usr/share/plymouth/themes/znertia", text)
        self.assertIn("ScriptFile=/usr/share/plymouth/themes/znertia/znertia.script", text)
        self.assertIn("theme", text.lower())

    def test_script_minimal_black_centered(self) -> None:
        text = (REAL_SOURCE / "znertia.script").read_text(encoding="utf-8")
        self.assertIn("Window.SetBackgroundTopColor(0.0, 0.0, 0.0);", text)
        self.assertIn("Window.SetBackgroundBottomColor(0.0, 0.0, 0.0);", text)
        self.assertIn("znertia-wordmark.png", text)
        self.assertIn("Plymouth.SetBootProgressFunction", text)
        self.assertIn("Plymouth.SetQuitFunction", text)
        # centered
        self.assertIn("screen_width", text)
        self.assertIn("screen_height", text)
        # no GRUB
        self.assertNotIn("grub", text.lower())


class ToolResolutionTests(unittest.TestCase):
    def test_plymouth_tool_name(self) -> None:
        from installer.lib.plymouth import PLYMOUTH_TOOL, _plymouth_tool

        runner = FakeRunner(lambda argv: result(argv))
        self.assertEqual(_plymouth_tool(runner), PLYMOUTH_TOOL)  # type: ignore[arg-type]

    def test_update_initramfs_tool_name(self) -> None:
        from installer.lib.plymouth import UPDATE_INITRAMFS_TOOL, _update_initramfs_tool

        runner = FakeRunner(lambda argv: result(argv))
        self.assertEqual(_update_initramfs_tool(runner), UPDATE_INITRAMFS_TOOL)  # type: ignore[arg-type]

    def test_sbin_fallback_when_not_on_path(self) -> None:
        from unittest import mock

        from installer.lib import plymouth as plymouth_mod

        runner = FakeRunner(lambda argv: result(argv))
        runner.which_map["plymouth-set-default-theme"] = None
        runner.which_map["update-initramfs"] = None
        with mock.patch.object(plymouth_mod.shutil, "which", return_value=None):
            with mock.patch.object(plymouth_mod.os.path, "isfile", return_value=True):
                self.assertEqual(
                    plymouth_mod._plymouth_tool(runner),  # type: ignore[arg-type]
                    plymouth_mod.PLYMOUTH_TOOL_SBIN,
                )
                self.assertEqual(
                    plymouth_mod._update_initramfs_tool(runner),  # type: ignore[arg-type]
                    plymouth_mod.UPDATE_INITRAMFS_TOOL_SBIN,
                )

    def test_uses_resolved_tool_under_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp) / "repo")
            state = {"sel": "spinner"}

            def handler(argv):
                cmd = list(argv)
                if cmd[0] == "dpkg-query":
                    return result(argv, stdout="install ok installed\n")
                if cmd == ["plymouth-set-default-theme"]:
                    return result(argv, stdout=state["sel"] + "\n")
                if cmd[:2] == ["sudo", "plymouth-set-default-theme"] and len(cmd) >= 3:
                    state["sel"] = cmd[2]
                return result(argv)

            runner = FakeRunner(handler)
            report = apply_znertia_plymouth(
                repo_root=repo, runner=runner,  # type: ignore[arg-type]
                privileges=privileges(), logger=quiet(), themes_dir=Path(tmp) / "themes",
            )
            self.assertTrue(report.applied, report.warnings)
            # no GRUB; narrow sudo; no shell
            joined = " ".join(" ".join(c) for c in runner.commands).lower()
            self.assertNotIn("grub", joined)
            self.assertFalse(any(c[0] == "sudo" and c[1].startswith("sh") for c in runner.commands))


if __name__ == "__main__":
    unittest.main()