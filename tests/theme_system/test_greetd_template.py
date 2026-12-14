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
    root = home / ".config" / "theme-system"
    shutil.copytree(
        THEME_ROOT,
        root,
        ignore=shutil.ignore_patterns("__pycache__", "generated", "state", "backups"),
    )
    engine = root / "bin" / "theme-engine.py"
    with mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch(
        "pathlib.Path.home", return_value=home
    ):
        spec = importlib.util.spec_from_file_location("theme_engine_greetd_test", engine)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def render(module, theme: str) -> dict[str, str]:
    # Keep the renderer deterministic and free of host tool probing.
    with mock.patch.object(module.shutil, "which", return_value=None):
        return module.render_all(theme)


class GreetdTemplateTests(unittest.TestCase):
    def test_greetd_stylesheet_renders_for_each_theme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))

            for theme in ("nord", "everforest"):
                with self.subTest(theme=theme):
                    rendered = render(module, theme)
                    self.assertIn("greetd/gtkgreet.css", rendered)
                    css = rendered["greetd/gtkgreet.css"]
                    self.assertNotIn("{{", css)
                    self.assertNotIn("}}", css)
                    self.assertIn("#input-field", css)
                    self.assertIn("#clock", css)
                    self.assertIn("#command-selector", css)
                    self.assertIn("file:///etc/greetd/znertia-greeter-wallpaper", css)
                    self.assertIn("CaskaydiaCove Nerd Font Mono", css)
                    palette = module.load_palette(theme)["palette"]
                    self.assertIn(palette["background"]["primary"], css)
                    self.assertIn(palette["accent"]["primary"], css)
                    self.assertIn(palette["foreground"]["primary"], css)

    def test_stylesheet_keeps_hyprlock_geometry_and_colors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            css = render(module, "everforest")["greetd/gtkgreet.css"]
            self.assertIn("#2D353B", css)
            self.assertIn("rgba(71, 82, 88, 0.40)", css)
            self.assertIn("rgba(127, 187, 179, 0.80)", css)
            self.assertIn("rgba(52, 63, 68, 0.75)", css)
            self.assertIn("min-width: 380px", css)
            self.assertIn("min-height: 52px", css)
            self.assertIn("border-bottom: 2px solid", css)
            self.assertIn("border-radius: 0", css)
            self.assertIn("opacity: 0", css)
            self.assertIn("background-size: cover", css)
            # The Hyprlock-like panel must live on the centered body box; the
            # full-width gtkgreet "window" box must stay transparent.
            body = css.split("#body {", 1)[1].split("}", 1)[0]
            self.assertIn("background-color", body)
            self.assertIn("border: 1px solid", body)
            self.assertIn("border-bottom: 2px solid", body)
            window_box = css.split("#window {", 1)[1].split("}", 1)[0]
            self.assertIn("transparent", window_box)
            self.assertIn("border: none", window_box)


if __name__ == "__main__":
    unittest.main()
