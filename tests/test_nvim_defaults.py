from __future__ import annotations

import json
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
NVIM_ROOT = REPO_ROOT / "src" / "nvim"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"


class DefaultNvimConfigurationTests(unittest.TestCase):
    def test_lazyvim_starter_is_the_default_tree(self) -> None:
        init = (NVIM_ROOT / "init.lua").read_text(encoding="utf-8")
        self.assertIn('require("config.lazy")', init)
        lazy = (NVIM_ROOT / "lua" / "config" / "lazy.lua").read_text(
            encoding="utf-8"
        )
        self.assertIn("lazypath", lazy)
        self.assertIn('{ "LazyVim/LazyVim", import = "lazyvim.plugins" }', lazy)
        self.assertIn('{ import = "plugins" }', lazy)
        for relative in (
            "lua/config/options.lua",
            "lua/config/keymaps.lua",
            "lua/config/autocmds.lua",
            "lazyvim.json",
            "lazy-lock.json",
        ):
            with self.subTest(relative=relative):
                self.assertTrue((NVIM_ROOT / relative).is_file())
        metadata = json.loads(
            (NVIM_ROOT / "lazyvim.json").read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["version"], 8)
        lock = json.loads((NVIM_ROOT / "lazy-lock.json").read_text(encoding="utf-8"))
        self.assertIn("LazyVim", lock)
        self.assertIn("lazy.nvim", lock)

    def test_theme_sync_matches_the_desktop_theme_system(self) -> None:
        plugin = (
            NVIM_ROOT / "lua" / "plugins" / "theme-system.lua"
        ).read_text(encoding="utf-8")
        self.assertIn('colors/theme-system.lua', plugin)
        self.assertIn('colorscheme = "theme-system"', plugin)
        self.assertIn("znertia_theme_sync_timer", plugin)
        self.assertIn("timer:start(1000, 1000", plugin)
        self.assertIn('vim.cmd.colorscheme', plugin)
        self.assertIn('"LazyVim/LazyVim"', plugin)

    def test_manifest_seeds_lazyvim_defaults_and_preserves_user_config(self) -> None:
        with MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        by_component = {}
        for entry in manifest["paths"]:
            by_component.setdefault(entry["component"], []).append(entry)
        defaults = by_component["defaults-nvim"][0]
        self.assertEqual(defaults["live"], "~/.local/share/znertia/defaults/nvim/")
        self.assertEqual(defaults["repo"], "src/nvim/")
        self.assertEqual(defaults["class"], "source")
        self.assertEqual(defaults["strategy"], "copy-tree")
        config = by_component["config-nvim"][0]
        self.assertEqual(config["live"], "~/.config/nvim/")
        self.assertEqual(config["repo"], "src/nvim/")
        self.assertEqual(config["class"], "default")
        self.assertEqual(config["strategy"], "copy-tree")


if __name__ == "__main__":
    unittest.main()
