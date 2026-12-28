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
    with mock.patch.dict(
        os.environ,
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
        },
    ), mock.patch("pathlib.Path.home", return_value=home):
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
        self.assertEqual(menu.count("[[entries]]"), 2)
        self.assertNotIn('text = "Back"', menu)
        import tomllib
        doc = tomllib.loads(menu)
        states = {
            entry["value"]: entry.get("state") for entry in doc["entries"]
        }
        self.assertEqual(states["font:caskaydia-cove"], ["active"])
        self.assertIsNone(states.get("font:jetbrains-mono"))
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

    def test_waybar_icon_sizes_are_scaled_per_font_to_keep_bar_height(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            cask = render(module, "nord", "caskaydia-cove")["waybar/style.css"]
            jetbrains = render(module, "nord", "jetbrains-mono")["waybar/style.css"]
        self.assertIn("#custom-network {\n  font-size: 25px;\n}", cask)
        self.assertIn("#custom-launcher,\n#cpu {\n  font-size: 23px;\n}", cask)
        self.assertIn("#custom-network {\n  font-size: 22px;\n}", jetbrains)
        self.assertIn("#custom-launcher,\n#cpu {\n  font-size: 20px;\n}", jetbrains)
        self.assertIn("#custom-audio.muted {\n  font-size: 19px;\n", jetbrains)
        self.assertIn("#battery {\n  font-size: 14px;\n}", jetbrains)
        for text in (cask, jetbrains):
            self.assertNotIn("{{", text)

    def test_waybar_scale_validation_rejects_out_of_range_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            registry_path = module.USER_FONT_REGISTRY
            registry_path.parent.mkdir(parents=True, exist_ok=True)
            registry_path.write_text(
                registry_path.read_text(encoding="utf-8") if registry_path.is_file() else
                module.FONT_REGISTRY.read_text(encoding="utf-8").replace(
                    "waybar_scale = 0.88", "waybar_scale = 1.4"
                ),
                encoding="utf-8",
            )
            with self.assertRaises(module.ThemeError):
                module.load_font_registry()

    def test_font_status_has_no_active_text_suffix(self) -> None:
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                module.cmd_font_status("caskaydia-cove")
        self.assertEqual(output.getvalue(), "CaskaydiaCove Nerd Font\n")

    def test_rendering_with_selected_font_marks_that_entry_active(self) -> None:
        import tomllib

        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            menu = render(module, "nord", "jetbrains-mono")["elephant/font-selector.toml"]
        doc = tomllib.loads(menu)
        states = {
            entry["value"]: entry.get("state") for entry in doc["entries"]
        }
        self.assertEqual(states["font:jetbrains-mono"], ["active"])
        self.assertIsNone(states.get("font:caskaydia-cove"))
        self.assertEqual(menu.count('state = ["active"]'), 1)

    def test_switching_to_jetbrains_updates_every_generated_consumer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            for theme in ("nord", "everforest", "darknight"):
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
            ["CaskaydiaCove Nerd Font", "JetBrainsMono Nerd Font"],
        )
        for entry in doc["entries"]:
            self.assertEqual(
                entry["keywords"],
                ["font", "typography", entry["value"].split(":", 1)[1]],
            )
            self.assertTrue(json.dumps(entry["keywords"]))

    def test_generated_selector_menus_have_no_back_entries(self) -> None:
        import tomllib

        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            rendered = render(module, "nord")
            for name in ("elephant/font-selector.toml", "elephant/wallpaper-selector.toml"):
                document = tomllib.loads(rendered[name])
                with self.subTest(menu=name):
                    self.assertNotIn("Back", [entry.get("text") for entry in document.get("entries", [])])
            module.validate_menu(rendered["elephant/font-selector.toml"], "font-selector")
            broken = 'name = "x"\n[[entries]]\ntext = "Bad"\nvalue = "bad"\n'
            with self.assertRaises(module.ThemeError):
                module.validate_menu(broken, "broken")


if __name__ == "__main__":
    unittest.main()
