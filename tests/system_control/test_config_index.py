from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
INDEX_PATH = REPO_ROOT / "src" / "znertia" / "config" / "index.json"
MENUS_ROOT = REPO_ROOT / "src" / "elephant" / "menus"
WALKER_CONFIG = REPO_ROOT / "src" / "walker" / "config.toml"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
CONFIG_TOOL = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-config"
SYSTEM_CONTROL_SOURCE = REPO_ROOT / "src" / "system-control" / "bin"


def load_config_tool():
    loader = importlib.machinery.SourceFileLoader("znertia_config", str(CONFIG_TOOL))
    spec = importlib.util.spec_from_loader("znertia_config", loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules["znertia_config"] = module
    loader.exec_module(module)
    return module


def load_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def index_document() -> dict:
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def make_fixture(root: Path, document: dict) -> tuple[Path, Path, Path]:
    home = root / "home"
    config_home = home / ".config"
    core_home = home / ".local" / "share" / "znertia"
    for category in document["categories"]:
        for item in category["files"]:
            for base in (config_home, core_home / "defaults", core_home / "theme-system"):
                target = base / item["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"# fixture: {item['id']}\n", encoding="utf-8")
    index = core_home / "config" / "index.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return home, config_home, core_home


class IndexValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tool = load_config_tool()
        self.document = index_document()

    def test_index_validates_and_resolves_real_config_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, config_home, core_home = make_fixture(Path(tmp), self.document)
            index = self.tool.load_index(core_home / "config" / "index.json", config_home)
            self.assertEqual(
                [c.id for c in index.categories],
                ["hyprland", "waybar", "walker", "elephant", "theme"],
            )
            item = self.tool.resolve_file(index, "hyprland-input")
            self.assertEqual(item.live_path, config_home / "hypr" / "input.conf")

    def test_unknown_and_unsafe_ids_and_paths_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, config_home, core_home = make_fixture(Path(tmp), self.document)
            index = self.tool.load_index(core_home / "config" / "index.json", config_home)
            for file_id in ("missing-file", "../etc/passwd", "Hyprland-Input", ""):
                with self.assertRaises(self.tool.ConfigError):
                    self.tool.resolve_file(index, file_id)
        for path in (
            "/etc/passwd", "../outside.conf", "~/.config/x.conf", "back\\slash.conf",
            ".hidden/x.conf", "a//b.conf", "theme-system/generated/x.css",
            "theme-system/state/current-theme", "znertia/backups/x",
        ):
            with self.subTest(path=path):
                document = index_document()
                document["categories"][0]["files"][0]["path"] = path
                with tempfile.TemporaryDirectory() as tmp:
                    _, config_home, _ = make_fixture(Path(tmp), index_document())
                    with self.assertRaises(self.tool.ConfigError):
                        self.tool.validate_index(document, config_home)

    def test_symlink_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, config_home, core_home = make_fixture(root, self.document)
            outside = root / "outside.conf"
            outside.write_text("do not open\n", encoding="utf-8")
            (config_home / "walker" / "escaped.toml").symlink_to(outside)
            document = index_document()
            document["categories"][2]["files"][0]["path"] = "walker/escaped.toml"
            with self.assertRaises(self.tool.ConfigError):
                self.tool.validate_index(document, config_home)

    def test_duplicate_ids_and_paths_are_rejected(self) -> None:
        for mutate in ("id", "path"):
            with self.subTest(mutate=mutate):
                document = index_document()
                if mutate == "id":
                    document["categories"][1]["files"][0]["id"] = document["categories"][0]["files"][0]["id"]
                else:
                    document["categories"][1]["files"][0]["path"] = document["categories"][0]["files"][0]["path"]
                with tempfile.TemporaryDirectory() as tmp:
                    _, config_home, _ = make_fixture(Path(tmp), index_document())
                    with self.assertRaises(self.tool.ConfigError):
                        self.tool.validate_index(document, config_home)


class SetupMenuTests(unittest.TestCase):
    def test_committed_setup_menus_match_index_generator(self) -> None:
        tool = load_config_tool()
        index = tool.load_index(INDEX_PATH, Path("/tmp/unused"), check_files=False)
        problems = tool.write_menus(index, MENUS_ROOT, "{{CORE_HOME}}", check=True)
        self.assertEqual(problems, [])

    def test_setup_menus_have_no_back_entries_and_escape_closes_walker(self) -> None:
        menu = load_toml(MENUS_ROOT / "control-center.toml")
        setup_entries = [entry for entry in menu["entries"] if entry.get("text") == "Setup"]
        self.assertEqual(len(setup_entries), 1)
        self.assertEqual(setup_entries[0]["submenu"], "control-setup")
        setup = load_toml(MENUS_ROOT / "control-setup.toml")
        self.assertNotIn("Back", [entry.get("text") for entry in setup["entries"]])
        walker = load_toml(WALKER_CONFIG)
        self.assertIn("Escape", walker["keybinds"]["close"])
        actions = walker["providers"]["actions"]
        self.assertFalse(
            any(
                binding.get("action") == "menus:parent" or binding.get("bind") == "Escape"
                for bindings in actions.values()
                for binding in bindings
                if binding.get("unset") is not True
            )
        )
        self.assertIn(
            {"action": "menus:parent", "unset": True},
            actions["fallback"],
        )
        for category in index_document()["categories"]:
            if len(category["files"]) == 1:
                continue
            generated = load_toml(MENUS_ROOT / ("control-setup-" + category["id"] + ".toml"))
            self.assertNotIn("Back", [entry.get("text") for entry in generated["entries"]])


class ConfigActionTests(unittest.TestCase):
    def _prepare_home(self, root: Path) -> Path:
        home, config_home, core_home = make_fixture(root, index_document())
        bin_dir = core_home / "system-control" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "control-center-action",
            "system-control-lib",
            "znertia-config",
            "znertia_config_core.py",
        ):
            shutil.copy2(SYSTEM_CONTROL_SOURCE / name, bin_dir / name)
        (config_home / "hypr" / "input.conf").write_text("# user input\n", encoding="utf-8")
        return home

    def _run_action(self, home: Path, action: str) -> subprocess.CompletedProcess:
        core_bin = home / ".local" / "share" / "znertia" / "system-control" / "bin"
        fake_bin = home / "fake-bin"
        fake_bin.mkdir(exist_ok=True)
        foot = fake_bin / "foot"
        foot.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >"$HOME/foot-args"\n', encoding="utf-8")
        foot.chmod(0o755)
        env = {
            "HOME": str(home),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "EDITOR": "test-editor",
            "LANG": "C.UTF-8",
        }
        return subprocess.run(
            [str(core_bin / "control-center-action"), action],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_action_opens_the_user_config_file_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            result = self._run_action(home, "config-file:hyprland-input")
            self.assertEqual(result.returncode, 0, result.stderr)
            live = home / ".config" / "hypr" / "input.conf"
            arguments = (home / "foot-args").read_text(encoding="utf-8").splitlines()
            self.assertEqual(arguments, ["-e", "test-editor", str(live)])
            self.assertEqual(live.read_text(encoding="utf-8"), "# user input\n")
            self.assertFalse((home / ".config" / "znertia" / "overrides").exists())

    def test_editing_preserves_user_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            live = home / ".config" / "hypr" / "input.conf"
            live.write_text("input {\n    kb_layout = de\n}\n", encoding="utf-8")
            result = self._run_action(home, "config-file:hyprland-input")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(live.read_text(encoding="utf-8"), "input {\n    kb_layout = de\n}\n")

    def test_unknown_file_id_logs_and_launches_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            result = self._run_action(home, "config-file:not-indexed")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / "foot-args").exists())
            log = home / ".local" / "state" / "system-control" / "actions.log"
            self.assertIn("configuration file unavailable: not-indexed", log.read_text())


class SeedTests(unittest.TestCase):
    def test_missing_user_config_is_seeded_from_core_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, config_home, core_home = make_fixture(root, index_document())
            (config_home / "hypr" / "input.conf").unlink()
            env = {
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(config_home),
                "XDG_DATA_HOME": str(home / ".local" / "share"),
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            }
            result = subprocess.run(
                [str(CONFIG_TOOL), "open-edit", "hyprland-input"],
                env=env, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path(result.stdout.strip()), config_home / "hypr" / "input.conf")
            self.assertIn("# fixture: hyprland-input", (config_home / "hypr" / "input.conf").read_text())
            # Existing user edits are never overwritten.
            (config_home / "hypr" / "input.conf").write_text("# mine\n", encoding="utf-8")
            second = subprocess.run(
                [str(CONFIG_TOOL), "open-edit", "hyprland-input"],
                env=env, text=True, capture_output=True, check=False,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual((config_home / "hypr" / "input.conf").read_text(), "# mine\n")


class SetupManifestTests(unittest.TestCase):
    def test_manifest_separates_core_defs_and_user_config(self) -> None:
        manifest = load_toml(MANIFEST)
        entries = {entry["live"]: entry for entry in manifest["paths"]}
        self.assertEqual(entries["~/.config/hypr/*.conf"]["class"], "default")
        self.assertEqual(entries["~/.local/share/znertia/defaults/hypr/*.conf"]["class"], "source")
        self.assertEqual(entries["~/.local/share/znertia/config/index.json"]["repo"], "src/znertia/config/index.json")
        self.assertEqual(entries["~/.local/share/znertia/system-control/"]["class"], "source")
        self.assertEqual(entries["~/.config/waybar/style.css"]["class"], "link")
        self.assertTrue(entries["~/.config/waybar/style.css"]["target"].startswith("~/.local/share/znertia/"))


if __name__ == "__main__":
    unittest.main()
