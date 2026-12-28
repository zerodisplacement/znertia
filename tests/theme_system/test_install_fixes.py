from __future__ import annotations

import importlib.util
import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
THEME_ROOT = REPO_ROOT / "src" / "theme-system"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
UPSTREAM = REPO_ROOT / "bootstrap" / "upstream.toml"


def load_engine(home: Path):
    root = home / ".local" / "share" / "znertia" / "theme-system"
    shutil.copytree(
        THEME_ROOT,
        root,
        ignore=shutil.ignore_patterns("__pycache__", "generated", "state", "backups"),
    )
    engine = root / "bin" / "theme-engine.py"
    with mock.patch.dict(
        os.environ,
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
        },
    ), mock.patch("pathlib.Path.home", return_value=home):
        spec = importlib.util.spec_from_file_location("theme_engine_install_fixes_test", engine)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class DesktopFixTests(unittest.TestCase):
    def test_gtk4_settings_ini_is_linked_and_manifested(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            module = load_engine(home)
            self.assertEqual(
                module.LIVE_SYMLINKS[home / ".config/gtk-4.0/settings.ini"],
                module.GENERATED_ROOT / "gtk/settings.ini",
            )
        with MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        paths = {entry.get("live"): entry for entry in manifest["paths"]}
        entry = paths["~/.config/gtk-4.0/settings.ini"]
        self.assertEqual(entry["class"], "link")
        self.assertEqual(entry["target"], "~/.local/share/znertia/theme-system/generated/gtk/settings.ini")

    def test_rsvg_loader_and_thumbnailer_are_declared_runtime_packages(self) -> None:
        with UPSTREAM.open("rb") as handle:
            upstream = tomllib.load(handle)
        packages = set(upstream["apt"]["runtime"])
        self.assertIn("librsvg2-common", packages)
        self.assertIn("libgdk-pixbuf2.0-bin", packages)
        self.assertIn("wpasupplicant", packages)
        self.assertNotIn("gnome-software", packages)
        self.assertNotIn("gnome-software", set(upstream["commands"]["required"]))


if __name__ == "__main__":
    unittest.main()
