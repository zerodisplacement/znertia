from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from deploy.overlay import (
    MergeStrategy,
    Overlay,
    OverlayError,
    STRATEGIES,
    compose_bytes,
    compose_hyprland,
    compose_json,
    compose_text,
    compose_toml,
    load_strategy_map,
    override_relative,
    parse_strategy,
    validate_overrides,
)
from deploy.plan import Action

from .helpers import REPO_ROOT, make_fixture, plan_fixture, read_state
from .test_engine import make_engine

from installer.stages.deploy import build_overlay

INDEX_PATH = REPO_ROOT / "src" / "znertia" / "config" / "index.json"


def repo_index_strategies() -> dict[str, str]:
    document = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    return {
        item["id"]: item.get("merge")
        for category in document["categories"]
        for item in category["files"]
    }


def fixture_overlay(
    home: Path,
    strategies: dict[str, str],
) -> Overlay:
    return Overlay(
        config_home=home / ".config",
        overrides_root=home / ".config" / "znertia" / "overrides",
        strategies={PurePosixPath(key): MergeStrategy(value) for key, value in strategies.items()},
    )


class IndexPolicyTests(unittest.TestCase):
    def test_every_indexed_file_declares_a_known_strategy(self) -> None:
        strategies = repo_index_strategies()
        self.assertTrue(strategies)
        for file_id, strategy in strategies.items():
            with self.subTest(file_id=file_id):
                self.assertIn(strategy, STRATEGIES)

    def test_hyprland_modules_append_and_scripts_stay_managed(self) -> None:
        document = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        by_id = {
            item["id"]: item
            for category in document["categories"]
            for item in category["files"]
        }
        for file_id, item in by_id.items():
            with self.subTest(file_id=file_id):
                if file_id.startswith("hyprland-"):
                    self.assertEqual(item["merge"], "hyprland-append")
                if file_id.startswith("system-control-"):
                    self.assertEqual(item["merge"], "none")
                if file_id == "walker-config":
                    self.assertEqual(item["merge"], "toml-replace")
                if file_id.startswith("waybar-"):
                    # Waybar configuration is JSONC (comments), so a
                    # structural JSON merge would reject valid input.
                    self.assertEqual(item["merge"], "text-replace")

    def test_strategy_map_uses_the_index_and_drops_managed_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "index.json"
            index.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "categories": [
                            {
                                "id": "demo",
                                "label": "Demo",
                                "description": "Canonical parser fixture",
                                "icon": "action.config",
                                "files": [
                                    {
                                        "id": "a",
                                        "label": "A",
                                        "path": "a.conf",
                                        "icon": "action.config",
                                        "merge": "text-replace",
                                    },
                                    {
                                        "id": "b",
                                        "label": "B",
                                        "path": "b.conf",
                                        "icon": "action.config",
                                    },
                                    {
                                        "id": "c",
                                        "label": "C",
                                        "path": "c.conf",
                                        "icon": "action.config",
                                        "merge": "none",
                                    },
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            strategies = load_strategy_map(index)
            self.assertEqual(
                strategies,
                {PurePosixPath("a.conf"): MergeStrategy.TEXT_REPLACE},
            )

    def test_unknown_strategy_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "index.json"
            index.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "categories": [
                            {
                                "id": "demo",
                                "files": [
                                    {"id": "a", "path": "a.conf", "merge": "magic"}
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(OverlayError):
                load_strategy_map(index)

    def test_malformed_or_missing_index_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(OverlayError):
                load_strategy_map(Path(tmp) / "missing.json")
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(OverlayError):
                load_strategy_map(bad)

    def test_parse_strategy_rejects_non_strings(self) -> None:
        for value in (None, 1, ["text-replace"]):
            with self.subTest(value=value):
                with self.assertRaises(OverlayError):
                    parse_strategy(value, origin="test")

    def test_build_overlay_uses_the_deployed_config_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            overlay = build_overlay(
                repo_root=REPO_ROOT, home=home, env={"HOME": str(home)}
            )
            self.assertEqual(
                overlay.overrides_root,
                home / ".config" / "znertia" / "overrides",
            )
            self.assertEqual(
                overlay.strategies[PurePosixPath("znertia/config/hyprland/input.conf")],
                MergeStrategy.HYPRLAND_APPEND,
            )


class OverridePathTests(unittest.TestCase):
    def test_managed_tree_prefix_is_stripped(self) -> None:
        self.assertEqual(
            override_relative("znertia/config/hyprland/input.conf"),
            PurePosixPath("hyprland/input.conf"),
        )
        self.assertEqual(
            override_relative("walker/config.toml"),
            PurePosixPath("walker/config.toml"),
        )

    def test_unsafe_paths_are_rejected(self) -> None:
        for value in ("../escape.conf", "/etc/passwd", "a/../../escape.conf"):
            with self.subTest(value=value):
                with self.assertRaises(OverlayError):
                    override_relative(value)


class HyprlandCompositionTests(unittest.TestCase):
    DEFAULT = b"general {\n    gaps_in = 5\n}\n"

    def test_override_is_appended_after_default_with_markers(self) -> None:
        composed = compose_hyprland(
            self.DEFAULT,
            b"general {\n    gaps_in = 20\n}\n",
            origin="hyprland/general.conf",
        ).decode("utf-8")
        self.assertTrue(composed.startswith(self.DEFAULT.decode("utf-8")))
        self.assertLess(composed.index("gaps_in = 5"), composed.index("gaps_in = 20"))
        self.assertIn("# --- ZNERTIA user overrides begin ---", composed)
        self.assertIn("# --- ZNERTIA user overrides end ---", composed)

    def test_empty_or_comment_only_override_is_a_noop(self) -> None:
        for override in (b"", b"   \n", b"# nothing here\n"):
            with self.subTest(override=override):
                self.assertEqual(
                    compose_hyprland(self.DEFAULT, override, origin="x"),
                    self.DEFAULT,
                )

    def test_unbalanced_braces_are_rejected(self) -> None:
        with self.assertRaises(OverlayError):
            compose_hyprland(self.DEFAULT, b"general {\n", origin="x")
        with self.assertRaises(OverlayError):
            compose_hyprland(self.DEFAULT, b"}\n", origin="x")

    def test_unterminated_string_is_rejected(self) -> None:
        with self.assertRaises(OverlayError):
            compose_hyprland(self.DEFAULT, b'exec = "foot\n', origin="x")

    def test_braces_in_comments_and_strings_are_ignored(self) -> None:
        compose_hyprland(
            self.DEFAULT,
            b'# comment with { and }\nexec = "echo {ok}"\n',
            origin="x",
        )

    def test_invalid_utf8_and_nul_are_rejected(self) -> None:
        with self.assertRaises(OverlayError):
            compose_hyprland(self.DEFAULT, b"\xff\n", origin="x")
        with self.assertRaises(OverlayError):
            compose_hyprland(self.DEFAULT, b"a\x00b\n", origin="x")


class JsonCompositionTests(unittest.TestCase):
    def test_objects_merge_recursively_and_arrays_replace(self) -> None:
        default = b'{"a": 1, "nested": {"x": 1, "y": 2}, "list": [1, 2]}'
        override = b'{"nested": {"y": 3}, "list": [9], "new": true}'
        merged = json.loads(compose_json(default, override, origin="test").decode())
        self.assertEqual(
            merged,
            {"a": 1, "nested": {"x": 1, "y": 3}, "list": [9], "new": True},
        )

    def test_invalid_or_non_object_json_is_rejected(self) -> None:
        with self.assertRaises(OverlayError):
            compose_json(b"{}", b"{nope", origin="test")
        with self.assertRaises(OverlayError):
            compose_json(b"{}", b"[1, 2]", origin="test")
        with self.assertRaises(OverlayError):
            compose_json(b"[]", b"{}", origin="test")


class TomlAndTextCompositionTests(unittest.TestCase):
    def test_toml_override_replaces_the_whole_document(self) -> None:
        composed = compose_toml(
            b"[a]\nx = 1\n", b"[b]\ny = 2\n", origin="test"
        )
        self.assertEqual(composed, b"[b]\ny = 2\n")

    def test_toml_rejects_invalid_or_empty_override(self) -> None:
        with self.assertRaises(OverlayError):
            compose_toml(b"[a]\nx = 1\n", b"[b\n", origin="test")
        with self.assertRaises(OverlayError):
            compose_toml(b"[a]\nx = 1\n", b"  \n", origin="test")

    def test_text_override_replaces_and_preserves_final_newline(self) -> None:
        self.assertEqual(
            compose_text(b"default\n", b"custom", origin="test"), b"custom\n"
        )

    def test_text_rejects_empty_nul_and_invalid_utf8(self) -> None:
        for data in (b"", b"\n \n", b"a\x00", b"\xff"):
            with self.subTest(data=data):
                with self.assertRaises(OverlayError):
                    compose_text(b"default\n", data, origin="test")

    def test_none_strategy_returns_the_default(self) -> None:
        self.assertEqual(
            compose_bytes(MergeStrategy.NONE, b"default\n", b"override\n", origin="x"),
            b"default\n",
        )


class OverlayComposeTests(unittest.TestCase):
    def test_missing_override_keeps_the_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            live = home / ".config" / "app" / "plain.txt"
            self.assertEqual(overlay.compose(live, b"default\n"), b"default\n")

    def test_managed_and_unindexed_files_are_not_composed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            overlay = fixture_overlay(home, {"app/plain.txt": "none"})
            (home / ".config/znertia/overrides/app").mkdir(parents=True)
            (home / ".config/znertia/overrides/app/plain.txt").write_text(
                "override\n", encoding="utf-8"
            )
            live = home / ".config" / "app" / "plain.txt"
            self.assertEqual(overlay.compose(live, b"default\n"), b"default\n")

    def test_unknown_overrides_are_preserved_with_a_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            unknown = home / ".config/znertia/overrides/typo/nope.conf"
            unknown.parent.mkdir(parents=True)
            unknown.write_text("user data\n", encoding="utf-8")
            records = overlay.discover()
            self.assertEqual(records, [])
            self.assertTrue(unknown.exists())
            self.assertTrue(
                any("preserved" in warning for warning in overlay.warnings)
            )

    def test_symlinked_override_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            override = home / ".config/znertia/overrides/app/plain.txt"
            override.parent.mkdir(parents=True)
            outside = home / "outside.txt"
            outside.write_text("outside\n", encoding="utf-8")
            override.symlink_to(outside)
            live = home / ".config" / "app" / "plain.txt"
            with self.assertRaises(OverlayError):
                overlay.compose(live, b"default\n")
            with self.assertRaises(OverlayError):
                overlay.discover()

    def test_symlinked_override_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            overlay.overrides_root.parent.mkdir(parents=True)
            overlay.overrides_root.symlink_to(home)
            with self.assertRaises(OverlayError):
                overlay.discover()

    def test_validate_overrides_reports_broken_fragments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            live = home / ".config" / "app.conf"
            live.parent.mkdir(parents=True)
            live.write_text("general {\n}\n", encoding="utf-8")
            override = home / ".config/znertia/overrides/app.conf"
            override.parent.mkdir(parents=True)
            override.write_text("general {\n", encoding="utf-8")
            problems = validate_overrides(
                home / ".config",
                home / ".config/znertia/overrides",
                {PurePosixPath("app.conf"): MergeStrategy.HYPRLAND_APPEND},
            )
            self.assertTrue(problems)
            self.assertIn("unbalanced", problems[0])


class DeploymentOverlayTests(unittest.TestCase):
    def test_text_override_is_deployed_and_user_file_is_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            override = home / ".config/znertia/overrides/app/plain.txt"
            override.parent.mkdir(parents=True)
            override.write_text("user customisation\n", encoding="utf-8")

            plan = plan_fixture(repo, home, manifest, overlay=overlay)
            self.assertFalse(plan.fatal, plan.override_errors)
            self.assertEqual(
                next(
                    op for op in plan.operations
                    if op.live == home / ".config/app/plain.txt"
                ).action,
                Action.CREATE,
            )
            make_engine(repo, home).apply(plan)

            live = home / ".config/app/plain.txt"
            self.assertEqual(live.read_text(encoding="utf-8"), "user customisation\n")
            self.assertEqual(
                override.read_text(encoding="utf-8"), "user customisation\n"
            )

            state = read_state(home / ".local/state/znertia/deploy-state.json")
            owned_files = dict(state["files"])
            second = plan_fixture(
                repo,
                home,
                manifest,
                owned_files=owned_files,
                owned_links=dict(state["links"]),
                overlay=overlay,
            )
            self.assertFalse(second.fatal)
            operation = next(
                op for op in second.operations if op.live == live
            )
            self.assertIs(operation.action, Action.UNCHANGED)

    def test_hyprland_append_survives_default_upgrades(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            overlay = fixture_overlay(home, {"app/app.conf": "hyprland-append"})
            override = home / ".config/znertia/overrides/app/app.conf"
            override.parent.mkdir(parents=True)
            override.write_text(
                "general {\n    gaps_in = 20\n}\n", encoding="utf-8"
            )

            plan = plan_fixture(repo, home, manifest, overlay=overlay)
            make_engine(repo, home).apply(plan)
            live = home / ".config/app/app.conf"
            first = live.read_text(encoding="utf-8")
            self.assertIn("gaps_in = 20", first)

            # Upgrade the shipped default. The override must still apply.
            (repo / "src/config/app.conf.template").write_text(
                "home={{HOME}}\n"
                "config={{CONFIG_HOME}}\n"
                "layout={{KEYBOARD_LAYOUT}}\n"
                "locale={{LOCALE}}\n"
                "new-default = yes\n",
                encoding="utf-8",
            )
            state = read_state(home / ".local/state/znertia/deploy-state.json")
            upgraded = plan_fixture(
                repo,
                home,
                manifest,
                owned_files=dict(state["files"]),
                owned_links=dict(state["links"]),
                overlay=overlay,
            )
            operation = next(op for op in upgraded.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)
            make_engine(repo, home).apply(upgraded)
            text = live.read_text(encoding="utf-8")
            self.assertIn("new-default = yes", text)
            self.assertIn("gaps_in = 20", text)
            self.assertEqual(
                override.read_text(encoding="utf-8"),
                "general {\n    gaps_in = 20\n}\n",
            )

    def test_invalid_override_blocks_deployment_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            overlay = fixture_overlay(home, {"app/app.conf": "hyprland-append"})
            override = home / ".config/znertia/overrides/app/app.conf"
            override.parent.mkdir(parents=True)
            override.write_text("general {\n", encoding="utf-8")

            plan = plan_fixture(repo, home, manifest, overlay=overlay)
            self.assertTrue(plan.fatal)
            self.assertTrue(plan.override_errors)
            with self.assertRaises(Exception):
                make_engine(repo, home).apply(plan)
            self.assertFalse((home / ".config/app/app.conf").exists())
            self.assertFalse(
                (home / ".local/state/znertia/deploy-state.json").exists()
            )

    def test_unknown_override_does_not_block_deployment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            unknown = home / ".config/znertia/overrides/notes/keep.txt"
            unknown.parent.mkdir(parents=True)
            unknown.write_text("keep me\n", encoding="utf-8")

            plan = plan_fixture(repo, home, manifest, overlay=overlay)
            self.assertFalse(plan.fatal)
            self.assertTrue(any("preserved" in warning for warning in plan.warnings))
            make_engine(repo, home).apply(plan)
            self.assertEqual(unknown.read_text(encoding="utf-8"), "keep me\n")

    def test_failed_upgrade_rolls_back_live_files_but_not_overrides(self) -> None:
        def broken(live: Path, entry) -> None:  # noqa: ANN001
            raise RuntimeError("generator exploded")

        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            override = home / ".config/znertia/overrides/app/plain.txt"
            override.parent.mkdir(parents=True)
            override.write_text("first override\n", encoding="utf-8")

            make_engine(repo, home).apply(
                plan_fixture(repo, home, manifest, overlay=overlay)
            )
            live = home / ".config/app/plain.txt"
            self.assertEqual(live.read_text(encoding="utf-8"), "first override\n")

            # Change both the default and the override, then fail mid-deploy.
            (repo / "src/config/plain.txt").write_text(
                "new default\n", encoding="utf-8"
            )
            override.write_text("second override\n", encoding="utf-8")
            state = read_state(home / ".local/state/znertia/deploy-state.json")
            plan = plan_fixture(
                repo,
                home,
                manifest,
                owned_files=dict(state["files"]),
                owned_links=dict(state["links"]),
                overlay=overlay,
            )
            with self.assertRaises(RuntimeError):
                make_engine(repo, home, generator_fn=broken).apply(plan)

            self.assertEqual(live.read_text(encoding="utf-8"), "first override\n")
            self.assertEqual(
                override.read_text(encoding="utf-8"), "second override\n"
            )
            self.assertFalse(list(home.rglob("*.znertia-new")))

    def test_local_edit_of_a_managed_file_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            make_engine(repo, home).apply(plan_fixture(repo, home, manifest))
            live = home / ".config/app/plain.txt"
            live.write_text("out-of-band edit\n", encoding="utf-8")

            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            state = read_state(home / ".local/state/znertia/deploy-state.json")
            plan = plan_fixture(
                repo,
                home,
                manifest,
                owned_files=dict(state["files"]),
                owned_links=dict(state["links"]),
                overlay=overlay,
            )
            self.assertFalse(plan.fatal)
            message = "\n".join(plan.warnings)
            self.assertIn("edited outside the override layer", message)
            self.assertIn(
                str(home / ".config/znertia/overrides/app/plain.txt"), message
            )

    def test_override_root_is_never_created_by_deployment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            overlay = fixture_overlay(home, {"app/plain.txt": "text-replace"})
            plan = plan_fixture(repo, home, manifest, overlay=overlay)
            make_engine(repo, home).apply(plan)
            self.assertFalse((home / ".config/znertia/overrides").exists())


if __name__ == "__main__":
    unittest.main()
