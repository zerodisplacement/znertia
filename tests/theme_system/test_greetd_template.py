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

            for theme in ("nord", "everforest", "darknight"):
                with self.subTest(theme=theme):
                    rendered = render(module, theme)
                    self.assertIn("greetd/gtkgreet.css", rendered)
                    css = rendered["greetd/gtkgreet.css"]
                    self.assertNotIn("{{", css)
                    self.assertNotIn("}}", css)
                    self.assertIn("#input-field", css)
                    self.assertIn("#clock", css)
                    self.assertIn("#entry-placeholder", css)
                    self.assertNotIn("#command-selector", css)
                    self.assertIn("file:///etc/greetd/znertia-greeter-wallpaper", css)
                    self.assertIn('"CaskaydiaCove Nerd Font Mono", "Noto Mono", monospace', css)
                    # The login design is monochrome by intent; it does not
                    # follow the theme palette.
                    self.assertIn("#000000", css)
                    self.assertIn("#D8D8D8", css)

    def test_stylesheet_is_the_znertia_login_panel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            css = render(module, "everforest")["greetd/gtkgreet.css"]
            self.assertIn("rgba(216, 216, 216, 0.55)", css)
            self.assertIn("min-width: 470px", css)
            self.assertIn("min-height: 56px", css)
            self.assertIn("min-width: 454px", css)
            self.assertIn("border-radius: 0", css)
            self.assertNotIn("border-radius: 5px", css)
            self.assertIn("background-size: cover", css)
            self.assertIn("#entry-placeholder", css)
            # The panel lives on the centered body box; the full-width
            # gtkgreet "window" box must stay transparent.
            body = css.split("#body {", 1)[1].split("}", 1)[0]
            self.assertIn("transparent", body)
            self.assertIn("border: none", body)
            window_box = css.split("#window {", 1)[1].split("}", 1)[0]
            self.assertIn("transparent", window_box)
            self.assertIn("border: none", window_box)
            # The clock is repurposed as the brand lockup: hidden text with the
            # wordmark painted as its background.
            clock = css.split("#clock {", 1)[1].split("}", 1)[0]
            self.assertIn("color: transparent", clock)
            self.assertIn("znertia-greeter-wordmark.png", clock)
            self.assertIn("background-size: contain", clock)
            # The login button carries the arrow asset, and the monochrome
            # override strips the theme's suggested-action accent.
            button = css.split("#body button {", 1)[1].split("}", 1)[0]
            self.assertIn("znertia-greeter-arrow.svg", button)
            suggested = css.split("#body button.suggested-action {", 1)[1].split("}", 1)[0]
            self.assertIn("background-color: transparent", suggested)


if __name__ == "__main__":
    unittest.main()
