"""User documentation shipped with ZNERTIA."""

from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

from deploy.system_layer import _excluded

REPO_ROOT = Path(__file__).resolve().parents[2]
LEARN_MENU = REPO_ROOT / "src/elephant/menus/control-learn.toml"
ACTION = REPO_ROOT / "src/system-control/bin/control-center-action"
DEPLOY_MANIFEST = REPO_ROOT / "deploy/manifest.toml"
SYSTEM_MANIFEST = REPO_ROOT / "deploy/system-manifest.toml"


class ShippedDocsTests(unittest.TestCase):
    def test_only_the_two_user_guides_remain_in_src(self) -> None:
        shipped = sorted(
            path.relative_to(REPO_ROOT).as_posix()
            for path in (REPO_ROOT / "src").rglob("*")
            if path.is_file()
            and path.name.lower().startswith("readme")
            and ".pytest_cache" not in path.parts
        )
        self.assertEqual(
            shipped,
            ["src/system-control/README.md", "src/theme-system/README.md"],
        )

    def test_learn_menu_points_to_both_local_guides(self) -> None:
        menu = tomllib.loads(LEARN_MENU.read_text(encoding="utf-8"))
        values = {entry["text"]: entry["value"] for entry in menu["entries"]}
        self.assertEqual(values["Theme system guide"], "doc:theme-system")
        self.assertEqual(values["System Control guide"], "doc:system-control")
        self.assertNotIn("Migration notes", values)
        action = ACTION.read_text(encoding="utf-8")
        self.assertIn("doc:theme-system)", action)
        self.assertIn("doc:system-control|doc:migration)", action)
        self.assertIn("$THEME_SYSTEM_ROOT/README.md", action)
        self.assertIn("$SYSTEM_CONTROL_ROOT/README.md", action)

    def test_deploy_manifest_ships_theme_guide_to_user_core(self) -> None:
        manifest = tomllib.loads(DEPLOY_MANIFEST.read_text(encoding="utf-8"))
        entries = [
            entry
            for entry in manifest["paths"]
            if entry.get("repo") == "src/theme-system/README.md"
        ]
        self.assertEqual(len(entries), 1)
        self.assertEqual(
            entries[0]["live"], "~/.local/share/znertia/theme-system/README.md"
        )

    def test_system_tree_does_not_ship_repository_readmes(self) -> None:
        manifest = tomllib.loads(SYSTEM_MANIFEST.read_text(encoding="utf-8"))
        tree = next(item for item in manifest["trees"] if item["live"] == "/usr/share/znertia")
        excludes = tree["exclude"]
        self.assertTrue(_excluded("README.md", excludes))
        self.assertTrue(_excluded("third_party/licenses/README.md", excludes))
        self.assertTrue(_excluded("docs/engineering/README.md", excludes))
        self.assertFalse(_excluded("src/theme-system/README.md", excludes))
        self.assertFalse(_excluded("src/system-control/README.md", excludes))


if __name__ == "__main__":
    unittest.main()
