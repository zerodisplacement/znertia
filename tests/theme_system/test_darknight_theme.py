from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from tests.theme_system.test_foot_dialect import load_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
THEME_ROOT = REPO_ROOT / "src" / "theme-system"
DARKNIGHT = THEME_ROOT / "themes" / "darknight"
PALETTE = DARKNIGHT / "colors.toml"


class DarknightThemeTests(unittest.TestCase):
    def test_palette_uses_vantablack_monochrome_values(self) -> None:
        with PALETTE.open("rb") as handle:
            doc = tomllib.load(handle)
        self.assertEqual(doc["metadata"]["id"], "darknight")
        self.assertEqual(doc["metadata"]["name"], "Darknight")
        self.assertEqual(doc["metadata"]["variant"], "dark")
        self.assertIn("vantablack", doc["metadata"]["source"].lower())
        palette = doc["palette"]
        self.assertEqual(palette["background"]["primary"], "#0D0D0D")
        self.assertEqual(palette["foreground"]["primary"], "#E0E0E0")
        self.assertEqual(palette["accent"]["primary"], "#FFFFFF")
        self.assertEqual(palette["selection"]["background"], "#222222")
        self.assertEqual(palette["selection"]["foreground"], "#FFFFFF")
        self.assertEqual(palette["surface"]["elevated"], "#222222")
        # Vantablack is monochrome: every palette colour is greyscale.
        for group in palette.values():
            for value in group.values():
                self.assertEqual(value[1:3], value[3:5], value)
                self.assertEqual(value[3:5], value[5:7], value)

    def test_darknight_wallpapers_are_bundled_and_listed(self) -> None:
        names = {
            path.name
            for path in (DARKNIGHT / "wallpapers").iterdir()
            if path.is_file()
        }
        self.assertEqual(names, {"The Creation of Adam.jpg", "The Dark Water.jpeg"})
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            self.assertIn("darknight", module.ALLOWED_THEMES)
            self.assertEqual(module.theme_label("darknight"), "Darknight")
            self.assertEqual(sorted(names), module.list_wallpapers("darknight"))
            selections = module.read_wallpaper_selections()
            self.assertEqual(selections["darknight"], "wallpapers/The Dark Water.jpeg")
            menu = module.wallpaper_menu_entries("darknight")
            self.assertIn("The Dark Water", menu)
            self.assertIn("The Creation of Adam", menu)

    def test_darknight_renders_all_theme_templates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            with mock.patch.object(module.shutil, "which", return_value=None):
                rendered = module.render_all("darknight")
        self.assertIn("hyprland/colors.conf", rendered)
        self.assertIn("waybar/style.css", rendered)
        self.assertIn("walker/style.css", rendered)
        self.assertIn("foot/foot.ini", rendered)
        self.assertIn("nvim/theme-system.lua", rendered)
        self.assertIn("0D0D0D", rendered["hyprland/colors.conf"].upper())
        self.assertIn("background=0d0d0d", rendered["foot/foot.ini"].lower())


    def test_waybar_battery_charging_keeps_normal_foreground(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            with mock.patch.object(module.shutil, "which", return_value=None):
                for theme in module.ALLOWED_THEMES:
                    rendered = module.render_all(theme)["waybar/style.css"]
                    block = rendered.split("#battery.charging,", 1)[1].split("}", 1)[0]
                    self.assertNotIn("color:", block, theme)
                    self.assertIn("opacity: 1;", block, theme)


    def test_selector_menus_mark_active_state_instead_of_active_text(self) -> None:
        status = (REPO_ROOT / "src/system-control/bin/control-center-status").read_text(
            encoding="utf-8"
        )
        power = (REPO_ROOT / "src/system-control/bin/power-profile").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("- active", status)
        self.assertNotIn("- active", power)
        css = (REPO_ROOT / "src/theme-system/templates/walker/style.css.template").read_text(
            encoding="utf-8"
        )
        for selector in (
            ".item-box.menus-theme-selector.active",
            ".item-box.menus-font-selector.active",
            ".item-box.menus-theme-system-wallpapers.active",
            ".item-box.menus-control-power-profiles.active",
            ".item-box.menus-control-trigger.active",
        ):
            self.assertIn(selector, css)
        helper = REPO_ROOT / "src/system-control/bin/control-center-menu-state"
        self.assertTrue(helper.is_file())
        with tempfile.TemporaryDirectory() as tmp:
            menus = Path(tmp) / ".config/elephant/menus"
            menus.mkdir(parents=True)
            menu = menus / "theme-selector.toml"
            menu.write_text(
                '[[entries]]\ntext = "Nord"\nvalue = "theme:nord"\n\n'
                '[[entries]]\ntext = "Darknight"\nstate = ["active"]\n'
                'value = "theme:darknight"\n',
                encoding="utf-8",
            )
            import subprocess
            subprocess.run(
                [str(helper), "theme-selector.toml", "theme:nord"],
                env={"HOME": tmp, "XDG_CONFIG_HOME": str(Path(tmp) / ".config"), "PATH": "/usr/bin:/bin"},
                check=True,
            )
            text = menu.read_text(encoding="utf-8")
            self.assertEqual(text.count('state = ["active"]'), 1)
            nord_block = text.split('[[entries]]', 2)[1]
            self.assertIn('state = ["active"]', nord_block)
            dark_block = text.split('[[entries]]', 2)[2]
            self.assertNotIn('state =', dark_block)

    def test_theme_is_registered_in_menus_index_and_update_validation(self) -> None:
        selector = (REPO_ROOT / "src/elephant/menus/theme-selector.toml").read_text(
            encoding="utf-8"
        )
        self.assertIn('text = "Darknight"', selector)
        self.assertIn("theme:darknight", selector)
        wallpaper = (
            REPO_ROOT / "src/elephant/menus/control-wallpaper.toml"
        ).read_text(encoding="utf-8")
        self.assertIn('text = "Darknight wallpaper"', wallpaper)
        setup_menu = (
            REPO_ROOT / "src/elephant/menus/control-setup-theme.toml"
        ).read_text(encoding="utf-8")
        self.assertIn('text = "Darknight palette"', setup_menu)
        index = json.loads(
            (REPO_ROOT / "src/znertia/config/index.json").read_text(encoding="utf-8")
        )
        theme = next(c for c in index["categories"] if c["id"] == "theme")
        paths = {item["path"] for item in theme["files"]}
        self.assertIn("theme-system/themes/darknight/colors.toml", paths)
        update = (REPO_ROOT / "deploy/update.py").read_text(encoding="utf-8")
        self.assertIn('"everforest", "darknight"', update)
        action = (
            REPO_ROOT / "src/system-control/bin/control-center-action"
        ).read_text(encoding="utf-8")
        self.assertIn("theme:darknight", action)
        status = (
            REPO_ROOT / "src/system-control/bin/control-center-status"
        ).read_text(encoding="utf-8")
        self.assertIn("darknight) printf 'Darknight'", status)
        # Wallpaper filenames can contain spaces; menu actions must rejoin
        # arguments Walker split at whitespace.
        self.assertIn('action="$action $*"', action)
        self.assertIn('name="$name $*"', status)


if __name__ == "__main__":
    unittest.main()
