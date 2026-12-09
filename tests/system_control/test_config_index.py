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
MENU_MAP = (
    REPO_ROOT
    / "src"
    / "theme-system"
    / "icons"
    / "adapters"
    / "walker"
    / "menu-map.toml"
)
WALKER_CONFIG = REPO_ROOT / "src" / "walker" / "config.toml"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
CONFIG_TOOL = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-config"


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


def make_fixture_tree(root: Path, document: dict) -> Path:
    config_home = root / ".config"
    for category in document["categories"]:
        for item in category["files"]:
            target = config_home / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"# fixture: {item['id']}\n", encoding="utf-8")
    index = config_home / "znertia" / "config" / "index.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return config_home


class IndexValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tool = load_config_tool()
        self.document = index_document()

    def test_repository_index_validates_and_preserves_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), self.document)
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            expected_categories = [item["id"] for item in self.document["categories"]]
            self.assertEqual([item.id for item in index.categories], expected_categories)
            expected_files = [
                item["id"]
                for category in self.document["categories"]
                for item in category["files"]
            ]
            self.assertEqual(list(index.files_by_id), expected_files)

    def test_resolve_returns_the_exact_indexed_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), self.document)
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            config_file = self.tool.resolve_file(index, "hyprland-input")
            self.assertEqual(
                config_file.live_path,
                config_home / "znertia" / "config" / "hyprland" / "input.conf",
            )

    def test_unknown_and_malformed_ids_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), self.document)
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            for file_id in ("missing-file", "../etc/passwd", "Hyprland-Input", ""):
                with self.subTest(file_id=file_id):
                    with self.assertRaises(self.tool.ConfigError):
                        self.tool.resolve_file(index, file_id)

    def test_unsafe_paths_are_rejected(self) -> None:
        unsafe = (
            "/etc/passwd",
            "../outside.conf",
            "a/../../outside.conf",
            "~/.config/hyprland.conf",
            "back\\slash.conf",
            ".hidden/file.conf",
            "a//b.conf",
        )
        for path in unsafe:
            with self.subTest(path=path):
                document = index_document()
                document["categories"][0]["files"][0]["path"] = path
                with tempfile.TemporaryDirectory() as tmp:
                    config_home = make_fixture_tree(Path(tmp), index_document())
                    with self.assertRaises(self.tool.ConfigError):
                        self.tool.validate_index(document, config_home)

    def test_generated_and_state_paths_are_rejected(self) -> None:
        for path in (
            "theme-system/generated/hyprland/colors.conf",
            "theme-system/state/current-theme",
            "znertia/backups/snapshot.conf",
        ):
            with self.subTest(path=path):
                document = index_document()
                document["categories"][0]["files"][0]["path"] = path
                with tempfile.TemporaryDirectory() as tmp:
                    config_home = make_fixture_tree(Path(tmp), index_document())
                    target = config_home / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text("derived\n", encoding="utf-8")
                    with self.assertRaises(self.tool.ConfigError):
                        self.tool.validate_index(document, config_home)

    def test_symlink_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = make_fixture_tree(root, self.document)
            outside = root / "outside.conf"
            outside.write_text("do not open\n", encoding="utf-8")
            link = config_home / "walker" / "escaped.toml"
            link.symlink_to(outside)
            document = index_document()
            document["categories"][2]["files"][0]["path"] = "walker/escaped.toml"
            with self.assertRaises(self.tool.ConfigError):
                self.tool.validate_index(document, config_home)

    def test_missing_indexed_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), self.document)
            (config_home / "walker" / "config.toml").unlink()
            with self.assertRaises(self.tool.ConfigError):
                self.tool.load_index(
                    config_home / "znertia" / "config" / "index.json", config_home
                )

    def test_duplicate_ids_are_rejected(self) -> None:
        document = index_document()
        document["categories"][1]["files"][0]["id"] = document["categories"][0][
            "files"
        ][0]["id"]
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), index_document())
            with self.assertRaises(self.tool.ConfigError):
                self.tool.validate_index(document, config_home)

    def test_duplicate_file_paths_are_rejected(self) -> None:
        document = index_document()
        document["categories"][1]["files"][0]["path"] = document["categories"][0][
            "files"
        ][0]["path"]
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), index_document())
            with self.assertRaises(self.tool.ConfigError):
                self.tool.validate_index(document, config_home)


class SetupMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tool = load_config_tool()
        cls.document = index_document()

    def test_main_menu_has_exactly_one_setup_entry(self) -> None:
        menu = load_toml(MENUS_ROOT / "control-center.toml")
        setup_entries = [
            entry for entry in menu["entries"] if entry.get("text") == "Setup"
        ]
        self.assertEqual(len(setup_entries), 1)
        self.assertEqual(setup_entries[0]["submenu"], "control-setup")
        self.assertEqual(setup_entries[0]["value"], "control-setup")
        for entry in menu["entries"]:
            with self.subTest(entry=entry.get("text")):
                self.assertFalse(str(entry.get("value", "")).startswith("config-file:"))
                self.assertFalse(str(entry.get("value", "")).startswith("config:"))

    def test_committed_menus_match_the_index_generator(self) -> None:
        document = index_document()
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_fixture_tree(Path(tmp), document)
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            generated = self.tool.render_menus(index, "{{HOME}}")
            self.assertIn(Path("control-setup.toml"), generated)
            for name, expected in generated.items():
                with self.subTest(menu=str(name)):
                    committed = (MENUS_ROOT / name).read_text(encoding="utf-8")
                    self.assertEqual(committed, expected)

    def test_setup_categories_and_files_follow_index_order(self) -> None:
        setup = load_toml(MENUS_ROOT / "control-setup.toml")
        self.assertEqual(
            [entry["text"] for entry in setup["entries"]],
            [category["label"] for category in self.document["categories"]],
        )
        for entry, category in zip(setup["entries"], self.document["categories"]):
            with self.subTest(category=category["id"]):
                if len(category["files"]) == 1:
                    config_file = category["files"][0]
                    self.assertNotIn("submenu", entry)
                    self.assertEqual(entry["value"], "config-file:" + config_file["id"])
                    self.assertIn("%VALUE%", entry["actions"]["menus:default"])
                    self.assertFalse(
                        (MENUS_ROOT / f"control-setup-{category['id']}.toml").exists()
                    )
                    continue
                self.assertEqual(
                    entry["submenu"], "control-setup-" + category["id"]
                )
                menu = load_toml(
                    MENUS_ROOT / f"control-setup-{category['id']}.toml"
                )
                self.assertEqual(menu["parent"], "control-setup")
                self.assertEqual(
                    [item["text"] for item in menu["entries"]],
                    [item["label"] for item in category["files"]],
                )
                self.assertEqual(
                    [item["value"] for item in menu["entries"]],
                    ["config-file:" + item["id"] for item in category["files"]],
                )
                self.assertIn("%VALUE%", menu["action"])
                self.assertNotIn("config-file:", menu["action"])

    def test_menu_values_never_contain_file_paths(self) -> None:
        for path in MENUS_ROOT.glob("control-setup*.toml"):
            menu = load_toml(path)
            for entry in menu.get("entries", []):
                value = str(entry.get("value", ""))
                with self.subTest(menu=path.name, entry=entry.get("text")):
                    self.assertTrue(
                        value.startswith("config-file:")
                        or value.startswith("control-setup"),
                        value,
                    )
                    self.assertNotIn(".conf", value)
                    self.assertNotIn(".toml", value)

    def test_control_menus_render_only_main_text(self) -> None:
        for path in MENUS_ROOT.glob("control-*.toml"):
            menu = load_toml(path)
            for entry in menu.get("entries", []):
                with self.subTest(menu=path.name, entry=entry.get("text")):
                    self.assertNotIn("subtext", entry)

    def test_stale_generated_menus_are_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = make_fixture_tree(root, self.document)
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            output = root / "menus"
            output.mkdir()
            stale = output / "control-setup-removed.toml"
            stale.write_text("stale\n", encoding="utf-8")
            self.assertTrue(self.tool.write_menus(index, output, "{{HOME}}", check=True))
            self.tool.write_menus(index, output, "{{HOME}}")
            self.assertFalse(stale.exists())
            self.assertEqual(
                self.tool.write_menus(index, output, "{{HOME}}", check=True), []
            )

    def test_menu_map_covers_generated_menus_and_entries(self) -> None:
        mapping = load_toml(MENU_MAP)
        by_file = {menu["file"]: menu for menu in mapping["menus"]}
        for path in MENUS_ROOT.glob("control-setup*.toml"):
            menu = load_toml(path)
            spec = by_file.get(path.name)
            with self.subTest(menu=path.name):
                self.assertIsNotNone(spec)
                mapped = {entry["text"] for entry in spec.get("entries", [])}
                texts = {entry["text"] for entry in menu.get("entries", [])}
                self.assertEqual(texts, mapped)

    def test_walker_has_escape_back_bindings_for_multi_file_setup_menus(self) -> None:
        walker = load_toml(WALKER_CONFIG)
        actions = walker["providers"]["actions"]
        for category in self.document["categories"]:
            if len(category["files"]) == 1:
                self.assertNotIn(
                    "menus:control-setup-" + category["id"], actions
                )
                continue
            menu_name = "menus:control-setup-" + category["id"]
            with self.subTest(menu=menu_name):
                binding = actions[menu_name][0]
                self.assertEqual(binding["action"], "menus:parent")
                self.assertEqual(binding["bind"], "Escape")


class ConfigActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tool_script = CONFIG_TOOL
        if not os.access(self.tool_script, os.X_OK):
            self.skipTest(f"{self.tool_script} is not executable")

    def _prepare_home(self, root: Path) -> Path:
        home = root / "home"
        config_home = home / ".config"
        document = index_document()
        for category in document["categories"]:
            for item in category["files"]:
                target = config_home / item["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"# live: {item['id']}\n", encoding="utf-8")
        index = config_home / "znertia" / "config" / "index.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

        # Restore the executable helpers after the fixture files were written;
        # the index itself also contains the System Control scripts.
        bin_dir = config_home / "system-control" / "bin"
        for name in (
            "control-center-action",
            "system-control-lib",
            "znertia-config",
            "znertia_config_core.py",
        ):
            source = CONFIG_TOOL.parent / name
            shutil.copy2(source, bin_dir / name)
        return home

    def _run_action(self, home: Path, action: str) -> subprocess.CompletedProcess:
        fake_bin = home / "fake-bin"
        fake_bin.mkdir(exist_ok=True)
        foot = fake_bin / "foot"
        foot.write_text(
            '#!/bin/sh\nprintf "%s\\n" "$@" >"$HOME/foot-args"\n', encoding="utf-8"
        )
        foot.chmod(0o755)
        env = {
            "HOME": str(home),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "EDITOR": "test-editor",
            "LANG": "C.UTF-8",
        }
        return subprocess.run(
            [
                str(home / ".config" / "system-control" / "bin" / "control-center-action"),
                action,
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_action_opens_the_override_for_overridable_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            result = self._run_action(home, "config-file:hyprland-input")
            self.assertEqual(result.returncode, 0, result.stderr)
            override = (
                home / ".config" / "znertia" / "overrides" / "hyprland" / "input.conf"
            )
            arguments = (home / "foot-args").read_text(encoding="utf-8").splitlines()
            self.assertEqual(arguments, ["-e", "test-editor", str(override)])
            self.assertTrue(override.is_file())
            self.assertIn("user override", override.read_text(encoding="utf-8"))
            # The managed live default is untouched.
            self.assertEqual(
                (home / ".config" / "znertia" / "config" / "hyprland" / "input.conf")
                .read_text(encoding="utf-8"),
                "# live: hyprland-input\n",
            )

    def test_action_opens_managed_files_at_their_live_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            result = self._run_action(home, "config-file:system-control-action")
            self.assertEqual(result.returncode, 0, result.stderr)
            arguments = (home / "foot-args").read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                arguments,
                [
                    "-e",
                    "test-editor",
                    str(
                        home
                        / ".config"
                        / "system-control"
                        / "bin"
                        / "control-center-action"
                    ),
                ],
            )
            self.assertFalse((home / ".config" / "znertia" / "overrides").exists())

    def test_opening_again_preserves_user_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            self._run_action(home, "config-file:hyprland-input")
            override = (
                home / ".config" / "znertia" / "overrides" / "hyprland" / "input.conf"
            )
            override.write_text("input {\n    kb_layout = de\n}\n", encoding="utf-8")
            result = self._run_action(home, "config-file:hyprland-input")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                override.read_text(encoding="utf-8"),
                "input {\n    kb_layout = de\n}\n",
            )

    def test_unknown_file_id_launches_nothing_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = self._prepare_home(Path(tmp))
            result = self._run_action(home, "config-file:not-indexed")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / "foot-args").exists())
            log = (home / ".local" / "state" / "system-control" / "actions.log")
            self.assertIn("configuration file unavailable: not-indexed", log.read_text())


class OverrideSeedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tool = load_config_tool()
        self.document = index_document()

    def _load(self, tmp: Path):
        config_home = make_fixture_tree(tmp, self.document)
        index = self.tool.load_index(
            config_home / "znertia" / "config" / "index.json", config_home
        )
        return config_home, index

    def test_seed_is_created_once_and_never_overwrites_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home, index = self._load(Path(tmp))
            config_file = self.tool.resolve_file(index, "hyprland-input")
            overrides = config_home / "znertia" / "overrides"
            path = self.tool.ensure_override(
                config_file, config_home, overrides
            )
            self.assertTrue(path.is_file())
            self.assertIn("user override", path.read_text(encoding="utf-8"))
            path.write_text("input {\n    kb_layout = de\n}\n", encoding="utf-8")
            again = self.tool.ensure_override(config_file, config_home, overrides)
            self.assertEqual(again, path)
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                "input {\n    kb_layout = de\n}\n",
            )

    def test_replacement_seed_copies_the_effective_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home, index = self._load(Path(tmp))
            config_file = self.tool.resolve_file(index, "walker-config")
            path = self.tool.ensure_override(
                config_file,
                config_home,
                config_home / "znertia" / "overrides",
            )
            self.assertEqual(path.read_bytes(), config_file.live_path.read_bytes())

    def test_symlinked_override_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home, index = self._load(Path(tmp))
            config_file = self.tool.resolve_file(index, "hyprland-input")
            overrides = config_home / "znertia" / "overrides"
            overrides.parent.mkdir(parents=True, exist_ok=True)
            overrides.symlink_to(Path(tmp) / "outside")
            with self.assertRaises(self.tool.ConfigError):
                self.tool.ensure_override(config_file, config_home, overrides)

    def test_symlinked_component_inside_overrides_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home, index = self._load(Path(tmp))
            config_file = self.tool.resolve_file(index, "hyprland-input")
            overrides = config_home / "znertia" / "overrides"
            (overrides / "hyprland").parent.mkdir(parents=True, exist_ok=True)
            (overrides / "hyprland").symlink_to(Path(tmp) / "outside")
            with self.assertRaises(self.tool.ConfigError):
                self.tool.ensure_override(config_file, config_home, overrides)


class SetupManifestTests(unittest.TestCase):
    def test_manifest_declares_canonical_config_and_entrypoint_shim(self) -> None:
        manifest = load_toml(MANIFEST)
        entries = {entry["live"]: entry for entry in manifest["paths"]}
        shim = entries["~/.config/hypr/hyprland.conf"]
        self.assertEqual(shim["class"], "source")
        self.assertEqual(shim["strategy"], "render-copy")
        self.assertEqual(shim["repo"], "src/hypr/hyprland.conf.template")
        self.assertIn("~/.config/znertia/config/index.json", entries)
        self.assertIn("~/.config/znertia/config/hyprland/*.conf", entries)


if __name__ == "__main__":
    unittest.main()
