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
                "Back": "action.cancel",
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
                "Back": "action.cancel",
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


if __name__ == "__main__":
    unittest.main()
