from __future__ import annotations

import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
THEME_ROOT = REPO_ROOT / "src" / "theme-system"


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
        spec = importlib.util.spec_from_file_location("theme_engine_nautilus_test", engine)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class NautilusStyleContractTests(unittest.TestCase):
    def test_nautilus_css_is_borderless_with_single_hover_and_selection_surface(self) -> None:
        for theme in ("nord", "everforest", "darknight"):
            with self.subTest(theme=theme), tempfile.TemporaryDirectory() as tmp:
                module = load_engine(Path(tmp))
                with mock.patch.object(module.shutil, "which", return_value=None):
                    rendered = module.render_all(theme)
                css = rendered["gtk/gtk-4.css"]
                self.assertNotIn("{{", css)
                # One coherent soft radius scale: crisp, lightly rounded.
                self.assertIn("--radius-xs: 4px;", css)
                self.assertIn("--radius: 6px;", css)
                self.assertIn("--radius-lg: 8px;", css)
                # No hard divider/grid lines in Nautilus chrome.
                self.assertIn("window.nautilus-window headerbar,", css)
                self.assertIn("border: none;", css)
                self.assertIn("window.nautilus-window separator", css)
                # Path bar has no permanent outer box; current crumb uses accent text.
                self.assertIn("#NautilusPathBar {", css)
                self.assertIn("background-color: transparent;", css)
                self.assertIn("#NautilusPathButton.current-dir", css)
                # Grid: hover is the inner cell surface; selection is the single
                # outer child surface; the inner cell goes transparent when selected.
                self.assertIn(
                    "window.nautilus-window .nautilus-grid-view #NautilusViewCell:hover",
                    css,
                )
                self.assertIn(
                    "window.nautilus-window .nautilus-grid-view gridview > child:selected {",
                    css,
                )
                self.assertIn(
                    "gridview > child:selected #NautilusViewCell",
                    css,
                )
                # Sidebar headerbar matches the 48px content toolbar height so
                # the "Files" row and breadcrumb/search row align on one line.
                self.assertIn("window.nautilus-window .sidebar-pane headerbar {", css)
                self.assertIn("min-height: 48px;", css)
                # Palette-derived neutral fills remain the only colour source.
                self.assertIn("--hover-bg:", css)
                self.assertIn("--selected-bg:", css)
                self.assertIn("color-mix(in srgb,", css)
                self.assertNotIn("--hairline", css)


if __name__ == "__main__":
    unittest.main()
