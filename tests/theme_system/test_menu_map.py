from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MENU_MAP = (
    REPO_ROOT
    / "src"
    / "theme-system"
    / "icons"
    / "adapters"
    / "walker"
    / "menu-map.toml"
)


def load_menu_map() -> dict:
    with MENU_MAP.open("rb") as handle:
        return tomllib.load(handle)


def menu_by_file(menu_map: dict, filename: str) -> dict:
    menus = menu_map.get("menus", [])
    return next(menu for menu in menus if menu.get("file") == filename)


def entry_by_text(menu: dict, text: str) -> dict:
    return next(entry for entry in menu.get("entries", []) if entry.get("text") == text)


class ControlCenterMenuMapTests(unittest.TestCase):
    def test_packages_entry_maps_to_action_package_icon(self) -> None:
        menu_map = load_menu_map()
        menus = menu_map.get("menus", [])
        control_center = next(
            menu for menu in menus if menu.get("file") == "control-center.toml"
        )
        entries = control_center.get("entries", [])
        packages = next(entry for entry in entries if entry.get("text") == "Packages")

        self.assertEqual(packages["icon"], "action.package")

    def test_control_center_root_icon_is_unchanged(self) -> None:
        menu_map = load_menu_map()
        menus = menu_map.get("menus", [])
        control_center = next(
            menu for menu in menus if menu.get("file") == "control-center.toml"
        )

        self.assertEqual(control_center["icon"], "menu.system")

    def test_updates_entry_maps_to_menu_update_icon(self) -> None:
        control_center = menu_by_file(load_menu_map(), "control-center.toml")
        self.assertEqual(entry_by_text(control_center, "Updates")["icon"], "menu.update")


class ControlTriggerMenuMapTests(unittest.TestCase):
    def test_trigger_menu_maps_night_light_and_screenshot(self) -> None:
        menu = menu_by_file(load_menu_map(), "control-trigger.toml")
        self.assertEqual(menu["icon"], "menu.trigger")
        self.assertEqual(
            {entry["text"]: entry["icon"] for entry in menu.get("entries", [])},
            {
                "Night Light": "action.night-light",
                "Screenshot": "action.screenshot",
                "Wi-Fi": "action.wifi",
                "Bluetooth": "action.bluetooth",
                "Audio": "action.audio",
            },
        )

    def test_screenshot_submenu_maps_all_capture_modes(self) -> None:
        menu = menu_by_file(load_menu_map(), "control-screenshot.toml")
        self.assertEqual(menu["icon"], "action.screenshot")
        self.assertEqual(
            {entry["text"]: entry["icon"] for entry in menu.get("entries", [])},
            {
                "Full Screen": "action.screenshot",
                "Select Region": "action.screenshot",
            },
        )


class ControlSystemMenuMapTests(unittest.TestCase):
    def test_lock_entry_maps_to_action_lock_icon(self) -> None:
        control_system = menu_by_file(load_menu_map(), "control-system.toml")
        self.assertEqual(entry_by_text(control_system, "Lock")["icon"], "action.lock")

    def test_sleep_entry_maps_to_action_suspend_icon(self) -> None:
        control_system = menu_by_file(load_menu_map(), "control-system.toml")
        self.assertEqual(
            entry_by_text(control_system, "Sleep")["icon"], "action.suspend"
        )

    def test_existing_control_system_aliases_are_preserved(self) -> None:
        control_system = menu_by_file(load_menu_map(), "control-system.toml")
        self.assertEqual(
            entry_by_text(control_system, "Lock screen")["icon"], "action.lock"
        )
        self.assertEqual(
            entry_by_text(control_system, "Suspend")["icon"], "action.suspend"
        )
        self.assertEqual(control_system["icon"], "menu.system.power")


class AllMenuMappingsTests(unittest.TestCase):
    def test_every_static_menu_entry_has_an_icon_mapping(self) -> None:
        menu_map = load_menu_map()
        by_file = {menu["file"]: menu for menu in menu_map.get("menus", [])}
        menus = sorted((REPO_ROOT / "src" / "elephant" / "menus").glob("*.toml"))
        self.assertTrue(menus)
        for path in menus:
            if path.name == "control-power-profiles.toml":
                # Power profiles intentionally show names only (no icons).
                continue
            with path.open("rb") as handle:
                document = tomllib.load(handle)
            entries = [
                entry
                for entry in document.get("entries", [])
                if isinstance(entry, dict) and entry.get("text")
            ]
            if not entries:
                continue
            with self.subTest(menu=path.name):
                self.assertIn(path.name, by_file, f"menu missing from map: {path.name}")
                mapped = {
                    entry["text"]: entry.get("icon")
                    for entry in by_file[path.name].get("entries", [])
                    if isinstance(entry, dict) and entry.get("text")
                }
                for entry in entries:
                    text = str(entry["text"])
                    with self.subTest(menu=path.name, entry=text):
                        self.assertIn(text, mapped)
                        self.assertTrue(mapped[text])


if __name__ == "__main__":
    unittest.main()
