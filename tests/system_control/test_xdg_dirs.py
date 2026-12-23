from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-xdg-dirs"
WRAPPER = REPO_ROOT / "src" / "bin" / "localsend.template"


def load_module():
    name = "znertia_xdg_dirs_test"
    loader = importlib.machinery.SourceFileLoader(name, str(SCRIPT))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class XdgUserDirsTests(unittest.TestCase):
    def test_initializes_config_and_creates_standard_directories(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config = root / "config"
            home.mkdir()
            fake_bin = root / "bin"
            fake_bin.mkdir()
            calls = root / "calls"
            updater = fake_bin / "xdg-user-dirs-update"
            updater.write_text(
                "#!/bin/sh\nprintf 'xdg-user-dirs-update\\n' >>\"$XDG_CALLS\"\n",
                encoding="utf-8",
            )
            updater.chmod(0o755)
            env = {
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(config),
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "XDG_CALLS": str(calls),
            }
            directories = module.ensure_user_dirs(env=env)
            config_text = (config / "user-dirs.dirs").read_text(encoding="utf-8")
            self.assertIn('XDG_DOWNLOAD_DIR="$HOME/Downloads"', config_text)
            self.assertIn('XDG_PICTURES_DIR="$HOME/Pictures"', config_text)
            self.assertEqual(directories["XDG_DOWNLOAD_DIR"], home / "Downloads")
            for name in ("Downloads", "Pictures", "Documents", "Music", "Videos", "Desktop"):
                self.assertTrue((home / name).is_dir(), name)
            self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), ["xdg-user-dirs-update"])
            # A second run repairs missing directories and is idempotent.
            (home / "Downloads").rmdir()
            before = config_text
            module.ensure_user_dirs(env=env)
            self.assertTrue((home / "Downloads").is_dir())
            self.assertEqual((config / "user-dirs.dirs").read_text(encoding="utf-8"), before)
            self.assertEqual(calls.read_text(encoding="utf-8").splitlines(), ["xdg-user-dirs-update"])

    def test_existing_custom_config_is_preserved_and_directories_created(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config = root / "config"
            home.mkdir()
            config.mkdir()
            custom = config / "user-dirs.dirs"
            custom.write_text(
                '# keep my download folder\nXDG_DOWNLOAD_DIR="$HOME/Incoming-files"\n',
                encoding="utf-8",
            )
            env = {"HOME": str(home), "XDG_CONFIG_HOME": str(config), "PATH": "/usr/bin:/bin"}
            directories = module.ensure_user_dirs(env=env)
            self.assertEqual(custom.read_text(encoding="utf-8"), '# keep my download folder\nXDG_DOWNLOAD_DIR="$HOME/Incoming-files"\n')
            self.assertEqual(directories["XDG_DOWNLOAD_DIR"], home / "Incoming-files")
            self.assertTrue((home / "Incoming-files").is_dir())
            self.assertTrue((home / "Pictures").is_dir())

    def test_localsend_wrapper_initializes_user_dirs_before_launch(self) -> None:
        wrapper = WRAPPER.read_text(encoding="utf-8")
        helper = wrapper.index("znertia-xdg-dirs")
        fallback = wrapper.index("user-dirs.dirs")
        launch = wrapper.index("exec \"{{HOME}}/.local/share/localsend/current/localsend_app\"")
        self.assertLess(helper, fallback)
        self.assertLess(fallback, launch)
        self.assertIn("mkdir -p \"{{HOME}}/Downloads\"", wrapper)


if __name__ == "__main__":
    unittest.main()
