"""Central font registry and cross-component font switching contracts."""

from __future__ import annotations

import importlib.util
import json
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
    with mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch(
        "pathlib.Path.home", return_value=home
    ):
        spec = importlib.util.spec_from_file_location("theme_engine_font_test", engine)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def render(module, theme: str, font_id: str | None = None) -> dict[str, str]:
    with mock.patch.object(module.shutil, "which", return_value=None):
        return module.render_all(theme, font_id=font_id)


class FontRegistryTests(unittest.TestCase):
    def test_registry_contains_both_nerd_fonts_with_caskaydia_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            registry = module.load_font_registry()
        self.assertEqual(registry["meta"]["default"], "caskaydia-cove")
        self.assertEqual(
            set(registry["fonts"]),
            {"caskaydia-cove", "jetbrains-mono"},
        )
        expected = {
            "caskaydia-cove": {
                "label": "CaskaydiaCove Nerd Font",
                "family": "CaskaydiaCove Nerd Font",
                "mono": "CaskaydiaCove Nerd Font Mono",
                "css": '"CaskaydiaCove Nerd Font", "CaskaydiaCove NF", monospace',
                "mono_css": '"CaskaydiaCove Nerd Font Mono", "CaskaydiaCove NFM", monospace',
            },
            "jetbrains-mono": {
                "label": "JetBrainsMono Nerd Font",
                "family": "JetBrainsMono Nerd Font",
                "mono": "JetBrainsMono Nerd Font Mono",
                "css": '"JetBrainsMono Nerd Font", "JetBrainsMono NF", monospace',
                "mono_css": '"JetBrainsMono Nerd Font Mono", "JetBrainsMono NFM", monospace',
            },
        }
        for font_id, fields in expected.items():
            entry = registry["fonts"][font_id]
            for key, value in fields.items():
                with self.subTest(font=font_id, key=key):
                    self.assertEqual(entry[key], value)
            self.assertEqual(entry["size"], 11)

    def test_menu_renders_one_entry_per_registered_font(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            rendered = render(module, "nord")
        menu = rendered["elephant/font-selector.toml"]
        self.assertEqual(menu.count("[[entries]]"), 3)
        self.assertIn('text = "Back"', menu)
        self.assertIn('submenu = "control-style"', menu)
        for font_id, label in (
            ("caskaydia-cove", "CaskaydiaCove Nerd Font"),
            ("jetbrains-mono", "JetBrainsMono Nerd Font"),
        ):
            with self.subTest(font=font_id):
                self.assertIn(f'text = "{label}"', menu)
                self.assertIn(f'value = "font:{font_id}"', menu)
                self.assertIn(
                    f'control-center-status font {font_id}', menu
                )
                self.assertIn(
                    f'control-center-action font:{font_id}', menu
                )

    def test_switching_to_jetbrains_updates_every_generated_consumer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            for theme in ("nord", "everforest"):
                with self.subTest(theme=theme):
                    rendered = render(module, theme, "jetbrains-mono")
                    mono_css = (
                        '"JetBrainsMono Nerd Font Mono", '
                        '"JetBrainsMono NFM", monospace'
                    )
                    css = '"JetBrainsMono Nerd Font", "JetBrainsMono NF", monospace'
                    self.assertIn(
                        "font=JetBrainsMono Nerd Font Mono:size=11",
                        rendered["foot/foot.ini"],
                    )
                    self.assertIn(
                        "font=JetBrainsMono Nerd Font 11",
                        rendered["mako/config"],
                    )
                    self.assertIn(
                        "gtk-font-name=JetBrainsMono Nerd Font 11",
                        rendered["gtk/settings.ini"],
                    )
                    self.assertIn(f"font-family: {css};", rendered["gtk/gtk-3.css"])
                    self.assertIn(f"font-family: {css};", rendered["gtk/gtk-4.css"])
                    self.assertIn(
                        'font-family: "JetBrainsMono Nerd Font Mono", '
                        '"Noto Mono", monospace;',
                        rendered["greetd/gtkgreet.css"],
                    )
                    self.assertIn(
                        "$font = JetBrainsMono Nerd Font Mono",
                        rendered["hyprlock/hyprlock.conf"],
                    )
                    for name in (
                        "walker/style.css",
                        "waybar/style.css",
                        "swayosd/style.css",
                        "wofi/style.css",
                    ):
                        with self.subTest(file=name):
                            self.assertIn(
                                f"font-family: {mono_css};", rendered[name]
                            )
                    for name, text in rendered.items():
                        if name == "elephant/font-selector.toml":
                            continue
                        with self.subTest(file=name):
                            self.assertNotIn("CaskaydiaCove", text)
                            self.assertNotIn("Caskaydia NF", text)

    def test_default_render_keeps_caskaydia_in_non_menu_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            rendered = render(module, "nord")
        self.assertIn(
            "font=CaskaydiaCove Nerd Font Mono:size=11",
            rendered["foot/foot.ini"],
        )
        self.assertIn(
            'font-family: "CaskaydiaCove Nerd Font Mono", '
            '"Noto Mono", monospace;',
            rendered["greetd/gtkgreet.css"],
        )
        for name, text in rendered.items():
            if name == "elephant/font-selector.toml":
                continue
            with self.subTest(file=name):
                self.assertNotIn("JetBrainsMono", text)
        self.assertIn("JetBrainsMono Nerd Font", rendered["elephant/font-selector.toml"])

    def test_font_tokens_and_settings_follow_active_font(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            registry = module.load_font_registry()
            tokens = module.font_tokens("jetbrains-mono", registry)
            self.assertEqual(tokens["font.family"], "JetBrainsMono Nerd Font")
            self.assertEqual(tokens["font.mono"], "JetBrainsMono Nerd Font Mono")
            self.assertEqual(tokens["font.pango"], "JetBrainsMono Nerd Font 11")
            self.assertEqual(tokens["font.mono-pango"], "JetBrainsMono Nerd Font Mono 11")
            self.assertEqual(
                tokens["font.foot"], "JetBrainsMono Nerd Font Mono:size=11"
            )
            specs = dict(module.font_settings_specs("jetbrains-mono", registry))
            self.assertEqual(
                specs[module.GSETTINGS_FONT], "JetBrainsMono Nerd Font 11"
            )
            self.assertEqual(
                specs[module.GSETTINGS_DOCUMENT_FONT],
                "JetBrainsMono Nerd Font 11",
            )
            self.assertEqual(
                specs[module.GSETTINGS_MONOSPACE_FONT],
                "JetBrainsMono Nerd Font Mono 11",
            )

    def test_font_apply_restarts_waybar_for_fresh_font_map(self) -> None:
        source = (THEME_ROOT / "bin" / "theme-engine.py").read_text(encoding="utf-8")
        font_apply = source.split("def cmd_font_set", 1)[1].split(
            "def cmd_accent", 1
        )[0]
        self.assertIn("restart_waybar()", font_apply)
        self.assertNotIn("reload_waybar_style()", font_apply)
        refresh = source.split("def refresh_font_applications", 1)[1].split(
            "def restore_backup", 1
        )[0]
        self.assertIn('("waybar", restart_waybar)', refresh)

    def test_generated_menu_round_trips_through_elephant_json_contract(self) -> None:
        # Guard the generated TOML against accidental broken TOML/JSON.
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            menu = render(module, "nord")["elephant/font-selector.toml"]
        import tomllib

        doc = tomllib.loads(menu)
        self.assertEqual(doc["name"], "font-selector")
        self.assertEqual(
            [entry["text"] for entry in doc["entries"]],
            [
                "CaskaydiaCove Nerd Font",
                "JetBrainsMono Nerd Font",
                "Back",
            ],
        )
        back = doc["entries"][-1]
        self.assertEqual(back["submenu"], "control-style")
        self.assertNotIn("actions", back)
        self.assertNotIn("async", back)
        for entry in doc["entries"][:-1]:
            self.assertEqual(
                entry["keywords"],
                ["font", "typography", entry["value"].split(":", 1)[1]],
            )
            self.assertTrue(json.dumps(entry["keywords"]))

    def test_generated_selector_back_entries_open_parent_without_actions(self) -> None:
        import tomllib

        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            rendered = render(module, "nord")
            document = tomllib.loads(rendered["elephant/font-selector.toml"])
            self.assertEqual(document["entries"][-1]["submenu"], "control-style")
            self.assertNotIn("actions", document["entries"][-1])
            # The engine validator must accept explicit submenu navigation
            # entries and keep requiring async/actions for command entries.
            module.validate_menu(rendered["elephant/font-selector.toml"], "font-selector")
            broken = 'name = "x"\n[[entries]]\ntext = "Bad"\nvalue = "bad"\n'
            with self.assertRaises(module.ThemeError):
                module.validate_menu(broken, "broken")


if __name__ == "__main__":
    unittest.main()
