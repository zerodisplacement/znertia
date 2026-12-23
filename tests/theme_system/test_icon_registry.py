from __future__ import annotations

import importlib.util
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ICON_ROOT = REPO_ROOT / "src" / "theme-system" / "icons"
REGISTRY = ICON_ROOT / "registry" / "icons.toml"
MENU_MAP = ICON_ROOT / "adapters" / "walker" / "menu-map.toml"
MENUS_ROOT = REPO_ROOT / "src" / "elephant" / "menus"
INDEX = REPO_ROOT / "src" / "znertia" / "config" / "index.json"


def load_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


class SetupIconRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = load_toml(REGISTRY)
        self.icons = self.registry["icons"]

    def test_setup_uses_gear_and_hyprland_brand_logo(self) -> None:
        self.assertEqual(self.icons["menu.setup"]["asset"], "menus/settings.svg")
        self.assertEqual(self.icons["menu.hyprland"]["family"], "brand")
        self.assertEqual(self.icons["menu.hyprland"]["asset"], "hyprland.svg")
        self.assertTrue((ICON_ROOT / "assets" / "brand" / "hyprland.svg").is_file())
        self.assertTrue((ICON_ROOT / "LICENSES" / "hyprland-logo-NOTICE.txt").is_file())

    def test_setup_entries_have_meaningful_icon_ids(self) -> None:
        expected = {
            "menu.waybar": "menus/panel-top.svg",
            "menu.walker": "menus/search.svg",
            "menu.elephant": "menus/layers.svg",
            "setup.entrypoint": "actions/file-cog.svg",
            "setup.monitors": "menus/monitor.svg",
            "setup.autostart": "actions/rocket.svg",
            "setup.environment": "actions/variable.svg",
            "setup.appearance": "actions/paintbrush.svg",
            "setup.animations": "actions/sparkles.svg",
            "setup.layouts": "menus/layout-dashboard.svg",
            "setup.misc": "menus/ellipsis.svg",
            "setup.input": "menus/mouse.svg",
            "setup.windowrules": "actions/app-window.svg",
            "setup.waybar-config": "actions/sliders-horizontal.svg",
        }
        for icon_id, asset in expected.items():
            with self.subTest(icon_id=icon_id):
                self.assertEqual(self.icons[icon_id]["asset"], asset)
                self.assertTrue((ICON_ROOT / "assets" / "lucide" / asset).is_file())

    def test_index_and_menus_only_reference_registered_icons(self) -> None:
        import json

        index = json.loads(INDEX.read_text(encoding="utf-8"))
        self.assertEqual(
            {category["id"]: category["icon"] for category in index["categories"]},
            {
                "hyprland": "menu.hyprland",
                "waybar": "menu.waybar",
                "walker": "menu.walker",
                "elephant": "menu.elephant",
                "theme": "menu.theme",
            },
        )
        referenced = set()
        for category in index["categories"]:
            referenced.add(category["icon"])
            for config_file in category["files"]:
                referenced.add(config_file["icon"])
        for path in sorted(MENUS_ROOT.glob("*.toml")):
            document = load_toml(path)
            icon = document.get("icon", "")
            if icon.endswith(".png"):
                referenced.add(Path(icon).stem)
            for entry in document.get("entries", []):
                icon = entry.get("icon", "")
                if icon.endswith(".png"):
                    referenced.add(Path(icon).stem)
        self.assertEqual(sorted(referenced - set(self.icons)), [])

    def test_menu_map_matches_generated_setup_menus(self) -> None:
        mapping = {
            spec["file"]: spec for spec in load_toml(MENU_MAP)["menus"]
        }
        expected = {
            "control-setup.toml": {
                "Hyprland": "menu.hyprland",
                "Waybar": "menu.waybar",
                "Walker": "menu.walker",
                "Elephant": "menu.elephant",
                "Theme": "menu.theme",
            },
            "control-setup-hyprland.toml": {
                "Entrypoint": "setup.entrypoint",
                "Monitors": "setup.monitors",
                "Programs": "action.terminal",
                "Autostart": "setup.autostart",
                "Environment": "setup.environment",
                "Appearance": "setup.appearance",
                "Animations": "setup.animations",
                "Layouts": "setup.layouts",
                "Miscellaneous": "setup.misc",
                "Input": "setup.input",
                "Window rules": "setup.windowrules",
                "Keybindings": "action.keyboard",
            },
            "control-setup-waybar.toml": {
                "Waybar configuration": "setup.waybar-config",
                "Network status script": "action.wifi",
            },
            "control-setup-elephant.toml": {
                "System Control menu": "menu.system",
                "Theme selector menu": "menu.theme",
            },
        }
        headers = {
            "control-setup.toml": "menu.setup",
            "control-setup-hyprland.toml": "menu.hyprland",
            "control-setup-waybar.toml": "menu.waybar",
            "control-setup-elephant.toml": "menu.elephant",
        }
        for filename, entries in expected.items():
            with self.subTest(menu=filename):
                spec = mapping[filename]
                self.assertEqual(spec["icon"], headers[filename])
                self.assertEqual(
                    {entry["text"]: entry["icon"] for entry in spec["entries"]},
                    entries,
                )

    def test_icon_renderer_validates_registry_and_brand_asset(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "znertia_icon_renderer_test", ICON_ROOT / "bin" / "icon_renderer.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.REGISTRY_FILE = REGISTRY
        module.MENU_MAP_FILE = MENU_MAP
        module.ASSET_ROOT = ICON_ROOT / "assets" / "lucide"
        module.BRAND_ASSET_ROOT = ICON_ROOT / "assets" / "brand"
        with tempfile.TemporaryDirectory(prefix="znertia-icons-") as tmp:
            menus = Path(tmp) / "menus"
            shutil.copytree(MENUS_ROOT, menus)
            (menus / "theme-system-wallpapers.toml").write_text(
                'name = "theme-system-wallpapers"\n', encoding="utf-8"
            )
            module.ELEPHANT_MENUS = menus
            registry = module.validate_registry()
        self.assertIn("menu.hyprland", registry["icons"])
        self.assertEqual(registry["icons"]["menu.hyprland"]["family"], "brand")


if __name__ == "__main__":
    unittest.main()
