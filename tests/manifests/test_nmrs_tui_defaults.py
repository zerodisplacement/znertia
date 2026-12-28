from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = REPO_ROOT / "src" / "nmrs-tui" / "config.ron"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"


class NmrsTuiDefaultsTests(unittest.TestCase):
    def test_default_config_removes_taskbar_like_header_panel(self) -> None:
        text = CONFIG.read_text(encoding="utf-8")
        self.assertIn("kind: KnownNetworks", text)
        self.assertIn("kind: AvailableNetworks", text)
        self.assertIn("kind: Devices", text)
        self.assertIn("kind: Help", text)
        self.assertNotIn("kind: Header", text)

    def test_manifest_seeds_nmrs_tui_config_as_default(self) -> None:
        with MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        by_live = {entry["live"]: entry for entry in manifest["paths"]}
        source = by_live["~/.local/share/znertia/defaults/nmrs-tui/config.ron"]
        self.assertEqual(source["repo"], "src/nmrs-tui/config.ron")
        self.assertEqual(source["class"], "source")
        config = by_live["~/.config/nmrs-tui/config.ron"]
        self.assertEqual(config["repo"], "src/nmrs-tui/config.ron")
        self.assertEqual(config["class"], "default")
        self.assertEqual(config["strategy"], "render-copy")


if __name__ == "__main__":
    unittest.main()
