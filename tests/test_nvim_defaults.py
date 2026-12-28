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
        self.assertIn("local lazypath = vim.fn.stdpath(\"data\") .. \"/lazy/lazy.nvim\"", lazy)
        self.assertIn("vim.opt.rtp:prepend(lazypath)", lazy)
        self.assertIn('{ "LazyVim/LazyVim", import = "lazyvim.plugins" }', lazy)
        self.assertIn('{ import = "plugins" }', lazy)
        # A partial clone (directory exists, lazy module missing) must be
        # treated as broken and repaired instead of poisoning every launch.
        self.assertIn("/lua/lazy/init.lua", lazy)
        self.assertIn("local staging = lazypath .. \".tmp-\"", lazy)
        self.assertIn('vim.fn.delete(lazypath, "rf")', lazy)
        self.assertIn("uv.fs_rename, staging, lazypath", lazy)
        self.assertIn("if not lazy_installed(lazypath) then", lazy)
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
        self.assertIn("_G.znertia_theme_sync_timer = timer", plugin)
        self.assertNotIn("vim.g.znertia_theme_sync_timer", plugin)
        self.assertIn("timer:start(1000, 1000", plugin)
        self.assertIn('vim.cmd.colorscheme', plugin)
        self.assertIn('"LazyVim/LazyVim"', plugin)

    def test_options_set_leader_before_lazyvim(self) -> None:
        options = (NVIM_ROOT / "lua" / "config" / "options.lua").read_text(
            encoding="utf-8"
        )
        self.assertIn('vim.g.mapleader = " "', options)
        self.assertIn('vim.g.maplocalleader = "\\\\"', options)

    def test_line_numbers_are_absolute_and_sequential(self) -> None:
        options = (NVIM_ROOT / "lua" / "config" / "options.lua").read_text(
            encoding="utf-8"
        )
        self.assertIn("vim.opt.number = true", options)
        self.assertIn("vim.opt.relativenumber = false", options)
        self.assertIn("vim.wo.number = true", options)
        self.assertIn("vim.wo.relativenumber = false", options)
        self.assertIn('"WinEnter", "BufWinEnter", "FileType"', options)

    def test_neovim_runtime_is_pinned_for_lazyvim_compatibility(self) -> None:
        with (REPO_ROOT / "bootstrap" / "upstream.toml").open("rb") as handle:
            upstream = tomllib.load(handle)
        runtimes = {entry["name"]: entry for entry in upstream["runtime"]}
        self.assertIn("neovim", runtimes)
        entry = runtimes["neovim"]
        self.assertEqual(entry["kind"], "binary-release")
        self.assertEqual(entry["version"], "0.13.0")
        self.assertEqual(entry["command"], "nvim")
        self.assertEqual(entry["strip_components"], 1)
        self.assertEqual(
            entry["sha256"],
            "c5729f72f4e1928b5a986237f6b9e0751471724734389c3d6110dab857a805a0",
        )
        self.assertEqual(entry["checksum"], entry["sha256"])
        self.assertFalse(entry["committed"])
        with MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        by_live = {item["live"]: item for item in manifest["paths"]}
        self.assertEqual(by_live["~/.local/share/nvim-runtime/"]["class"], "runtime")
        self.assertEqual(
            by_live["~/.local/bin/nvim"]["target"],
            "~/.local/share/znertia/bin/nvim",
        )
        wrapper = (REPO_ROOT / "src" / "bin" / "nvim.template").read_text(
            encoding="utf-8"
        )
        self.assertIn("{{HOME}}/.local/share/nvim-runtime/current/bin/nvim", wrapper)

    def test_lazyvim_c_compiler_toolchain_and_walker_desktop_entry(self) -> None:
        with (REPO_ROOT / "bootstrap" / "upstream.toml").open("rb") as handle:
            upstream = tomllib.load(handle)
        for package in ("gcc", "libc6-dev", "make"):
            self.assertIn(package, upstream["apt"]["runtime"])
        desktop = REPO_ROOT / "src" / "applications" / "nvim.desktop"
        text = desktop.read_text(encoding="utf-8")
        self.assertIn("Name=Neovim", text)
        self.assertIn("Exec=nvim %F", text)
        self.assertIn("Terminal=true", text)
        self.assertIn("TryExec=nvim", text)
        with MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        by_live = {item["live"]: item for item in manifest["paths"]}
        source = by_live["~/.local/share/znertia/applications/nvim.desktop"]
        self.assertEqual(source["repo"], "src/applications/nvim.desktop")
        self.assertEqual(source["class"], "source")
        link = by_live["~/.local/share/applications/nvim.desktop"]
        self.assertEqual(link["class"], "link")
        self.assertEqual(
            link["target"], "~/.local/share/znertia/applications/nvim.desktop"
        )

    def test_debian_neovim_is_not_installed_and_path_prefers_managed_wrapper(self) -> None:
        with (REPO_ROOT / "bootstrap" / "upstream.toml").open("rb") as handle:
            upstream = tomllib.load(handle)
        self.assertNotIn("neovim", upstream["apt"]["runtime"])
        env_conf = (
            REPO_ROOT
            / "src"
            / "znertia"
            / "config"
            / "hyprland"
            / "environment.conf"
        ).read_text(encoding="utf-8")
        path_line = next(
            line for line in env_conf.splitlines() if line.startswith("env = PATH,")
        )
        self.assertLess(
            path_line.index("{{HOME}}/.local/bin"),
            path_line.index("/usr/bin"),
        )
        self.assertNotIn("nvim-linux-x86_64", path_line)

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
