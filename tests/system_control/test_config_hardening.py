from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_DIR = REPO_ROOT / "src" / "system-control" / "bin"
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import znertia_config_core as core  # noqa: E402


class XdgConfigHomeTests(unittest.TestCase):
    def test_unset_and_empty_select_home_dot_config(self) -> None:
        home = Path("/home/example")
        self.assertEqual(core.config_home_dir({}, home=home), home / ".config")
        self.assertEqual(core.config_home_dir({"XDG_CONFIG_HOME": ""}, home=home), home / ".config")

    def test_explicit_absolute_xdg_is_used_exactly(self) -> None:
        custom = Path("/tmp/znertia-custom-config")
        self.assertEqual(
            core.config_home_dir({"XDG_CONFIG_HOME": str(custom)}, home=Path("/home/example")),
            custom,
        )

    def test_relative_or_malformed_xdg_is_rejected(self) -> None:
        for value in ("relative/path", "~/config", "bad\x00path"):
            with self.subTest(value=value):
                with self.assertRaises(core.ConfigError):
                    core.config_home_dir({"XDG_CONFIG_HOME": value}, home=Path("/home/example"))


class IndexValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        loader = importlib.machinery.SourceFileLoader("znertia_config", str(TOOL_DIR / "znertia-config"))
        spec = importlib.util.spec_from_loader("znertia_config", loader)
        self.tool = importlib.util.module_from_spec(spec)
        loader.exec_module(self.tool)

    def _document(self) -> dict:
        return {
            "schema": 1,
            "categories": [
                {
                    "id": "demo",
                    "label": "Demo",
                    "description": "Demo",
                    "icon": "action.config",
                    "keywords": [],
                    "files": [
                        {
                            "id": "demo-file",
                            "label": "File",
                            "path": "hypr/input.conf",
                            "icon": "action.config",
                            "keywords": [],
                        }
                    ],
                }
            ],
        }

    def test_valid_index_requires_seeded_user_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / ".config"
            (config_home / "hypr").mkdir(parents=True)
            (config_home / "hypr" / "input.conf").write_text("input {}\n", encoding="utf-8")
            index = self.tool.validate_index(self._document(), config_home)
            self.assertEqual(index.files_by_id["demo-file"].live_path, config_home / "hypr" / "input.conf")
            (config_home / "hypr" / "input.conf").unlink()
            with self.assertRaises(core.ConfigError):
                self.tool.validate_index(self._document(), config_home)

    def test_unsafe_paths_are_rejected_without_checking_files(self) -> None:
        for path in ("/etc/passwd", "../escape", "~/.config/x", ".hidden/x", "a//b", "back\\slash"):
            with self.subTest(path=path):
                doc = self._document()
                doc["categories"][0]["files"][0]["path"] = path
                with tempfile.TemporaryDirectory() as tmp:
                    with self.assertRaises(core.ConfigError):
                        self.tool.validate_index(doc, Path(tmp) / ".config", check_files=False)

    def test_generated_and_state_paths_are_rejected(self) -> None:
        for path in ("theme-system/generated/a.css", "theme-system/state/x", "znertia/backups/x"):
            with self.subTest(path=path):
                doc = self._document()
                doc["categories"][0]["files"][0]["path"] = path
                with self.assertRaises(core.ConfigError):
                    self.tool.validate_index(doc, Path("/tmp/config"), check_files=False)

    def test_core_home_and_environment_resolution(self) -> None:
        home = Path("/home/example")
        self.assertEqual(
            self.tool.core_home_dir(env={}, home=home),
            home / ".local" / "share" / "znertia",
        )
        self.assertEqual(
            self.tool.core_home_dir(env={"XDG_DATA_HOME": "/tmp/data"}, home=home),
            Path("/tmp/data/znertia"),
        )


class UserConfigOwnershipTests(unittest.TestCase):
    def test_deploy_never_overwrites_existing_user_config(self) -> None:
        from deploy.manifest import load_manifest
        from deploy.plan import Action, Planner
        from deploy.render import build_tokens

        manifest = load_manifest(REPO_ROOT / "deploy" / "manifest.toml")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            live = home / ".config" / "hypr" / "input.conf"
            live.parent.mkdir(parents=True)
            live.write_text("# my own config\n", encoding="utf-8")
            tokens = build_tokens(
                home,
                env={"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
                     "XDG_DATA_HOME": str(home / ".local" / "share"), "LANG": "C.UTF-8"},
                root=home,
            )
            plan = Planner(manifest, repo_root=REPO_ROOT, home=home, tokens=tokens).plan()
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.SKIP)
            self.assertIn("preserved", operation.reason)
            self.assertFalse(plan.fatal)


if __name__ == "__main__":
    unittest.main()
