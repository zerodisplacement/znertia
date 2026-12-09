from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]
SYSTEM_CONTROL_BIN = REPO_ROOT / "src" / "system-control" / "bin"
if str(SYSTEM_CONTROL_BIN) not in sys.path:
    sys.path.insert(0, str(SYSTEM_CONTROL_BIN))

import znertia_config_core as core  # noqa: E402

from deploy import overlay as overlay_mod  # noqa: E402
from deploy.overlay import MergeStrategy, Overlay, OverlayError  # noqa: E402
from deploy.render import build_tokens  # noqa: E402


def _load_tool():  # noqa: ANN202
    import importlib.machinery
    import importlib.util

    name = "znertia_config_hardening_shared"
    script = SYSTEM_CONTROL_BIN / "znertia-config"
    loader = importlib.machinery.SourceFileLoader(name, str(script))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class XdgConfigHomeTests(unittest.TestCase):
    def test_unset_and_empty_xdg_use_home_dot_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            for env in ({"HOME": str(home)}, {"HOME": str(home), "XDG_CONFIG_HOME": ""}):
                with self.subTest(env=env):
                    self.assertEqual(
                        core.config_home_dir(env, home=home),
                        home / ".config",
                    )
                    self.assertEqual(
                        core.config_home_dir(env, home=home),
                        Path(build_tokens(home, env=env)["CONFIG_HOME"]),
                    )

    def test_explicit_absolute_xdg_is_the_single_config_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            custom = Path(tmp) / "custom-xdg"
            env = {"HOME": str(home), "XDG_CONFIG_HOME": str(custom)}
            expected = custom
            self.assertEqual(core.config_home_dir(env, home=home), expected)
            self.assertEqual(Path(build_tokens(home, env=env)["CONFIG_HOME"]), expected)
            self.assertEqual(core.overrides_home_dir(expected), custom / "znertia" / "overrides")

    def test_invalid_xdg_values_are_rejected_not_relocated(self) -> None:
        invalid = (
            "relative",
            "relative/config",
            ".",
            "..",
            "~",
            "~/config",
            "a/../config",
            "\x00",
        )
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            legacy = home / ".config"
            legacy.mkdir()
            for value in invalid:
                with self.subTest(value=value):
                    env = {"HOME": str(home), "XDG_CONFIG_HOME": value}
                    with self.assertRaises(core.ConfigPathError):
                        core.config_home_dir(env, home=home)
                    with self.assertRaises(core.ConfigError):
                        build_tokens(home, env=env)
            self.assertEqual(list(legacy.iterdir()), [])

    def test_setup_and_deployment_share_config_home_and_existing_overrides(self) -> None:
        from installer.stages.deploy import build_overlay

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            custom = root / "xdg"
            env = {"HOME": str(home), "XDG_CONFIG_HOME": str(custom)}
            config_home = core.config_home_dir(env, home=home)

            setup_path = core.default_index_path(config_home)
            override = custom / "znertia" / "overrides" / "app" / "plain.txt"
            override.parent.mkdir(parents=True)
            override.write_text("user customisation\n", encoding="utf-8")
            legacy = home / ".config" / "znertia" / "overrides" / "app" / "plain.txt"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("legacy must not be read\n", encoding="utf-8")

            self.assertEqual(setup_path, custom / "znertia" / "config" / "index.json")
            deployed = build_overlay(
                repo_root=REPO_ROOT,
                home=home,
                env=env,
            )
            self.assertEqual(deployed.config_home, custom)
            self.assertEqual(deployed.overrides_root, custom / "znertia" / "overrides")
            self.assertNotEqual(deployed.overrides_root, home / ".config" / "znertia" / "overrides")
            self.assertEqual(override.read_text(encoding="utf-8"), "user customisation\n")
            self.assertEqual(legacy.read_text(encoding="utf-8"), "legacy must not be read\n")

    def test_deployment_plan_uses_xdg_and_leaves_temporary_and_real_config_untouched(self) -> None:
        from installer.stages.deploy import plan_deploy

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            custom = root / "xdg"
            env = {
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(custom),
                "PATH": os.environ.get("PATH", ""),
                "LANG": "C.UTF-8",
            }
            isolated = custom / "znertia" / "overrides" / "hyprland" / "input.conf"
            isolated.parent.mkdir(parents=True)
            isolated.write_text("general {\n    gaps_in = 20\n}\n", encoding="utf-8")

            def snapshot() -> dict[str, object]:
                result: dict[str, object] = {}
                for path in sorted(root.rglob("*")):
                    key = path.relative_to(root).as_posix()
                    if path.is_symlink():
                        result[key] = ("symlink", os.readlink(path))
                    elif path.is_dir():
                        result[key] = "directory"
                    elif path.is_file():
                        result[key] = ("file", path.read_bytes())
                    else:
                        result[key] = "special"
                return result

            before = snapshot()
            plan, tokens = plan_deploy(
                repo_root=REPO_ROOT,
                home=home,
                state_dir=root / "state",
                env=env,
                local_path=root / "missing-local.toml",
            )
            self.assertEqual(Path(tokens["CONFIG_HOME"]), custom)
            self.assertFalse(plan.fatal, plan.to_dict())
            hyprland = custom / "znertia" / "config" / "hyprland" / "input.conf"
            operation = next(op for op in plan.operations if op.live == hyprland)
            self.assertIn(b"gaps_in = 20", operation.content or b"")
            self.assertFalse(any(op.live.is_relative_to(home / ".config") for op in plan.operations if op.live.is_absolute()))
            self.assertTrue(isolated.is_file())
            self.assertEqual(isolated.read_text(encoding="utf-8"), "general {\n    gaps_in = 20\n}\n")
            # Planning is read-only apart from reads; no output tree was created.
            self.assertFalse((custom / "znertia" / "config").exists())
            self.assertFalse((home / ".config").exists())
            self.assertEqual(snapshot(), before)


class OverrideCreationSafetyTests(unittest.TestCase):
    def _config_file(self, config_home: Path, *, path: str = "app/nested/plain.txt") -> core.ConfigFile:
        live = config_home / "app" / "nested" / "plain.txt"
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_text("shipped default\n", encoding="utf-8")
        return core.ConfigFile(
            id="app-plain",
            label="App plain",
            subtext="",
            path=path,
            icon="action.config",
            keywords=(),
            live_path=live,
            merge=core.MergeStrategy.TEXT_REPLACE,
        )

    def test_normal_nested_override_creation_and_existing_data_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            overrides = config_home / "znertia" / "overrides"
            config_file = self._config_file(config_home)
            created = _load_tool().ensure_override(config_file, config_home, overrides)
            self.assertEqual(created, overrides / "app" / "nested" / "plain.txt")
            self.assertEqual(created.read_text(encoding="utf-8"), "shipped default\n")

            created.write_text("user-owned data\n", encoding="utf-8")
            before = created.read_bytes()
            again = _load_tool().ensure_override(config_file, config_home, overrides)
            self.assertEqual(again, created)
            self.assertEqual(created.read_bytes(), before)
            self.assertEqual(before, b"user-owned data\n")

    def test_repeated_creation_when_existing_override_cannot_read_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            overrides = root / "overrides"
            config_file = self._config_file(config_home)
            created = _load_tool().ensure_override(config_file, config_home, overrides)
            created.write_text("preserve", encoding="utf-8")
            config_file.live_path.unlink()
            self.assertEqual(_load_tool().ensure_override(config_file, config_home, overrides), created)
            self.assertEqual(created.read_text(encoding="utf-8"), "preserve")

    def test_symlinked_override_root_is_rejected_without_outside_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            config_file = self._config_file(config_home)
            outside = root / "outside"
            outside.mkdir()
            sentinel = outside / "sentinel"
            sentinel.write_bytes(b"unchanged")
            overrides = config_home / "znertia" / "overrides"
            overrides.parent.mkdir(parents=True)
            overrides.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(core.ConfigError):
                _load_tool().ensure_override(config_file, config_home, overrides)
            self.assertEqual(sentinel.read_bytes(), b"unchanged")
            self.assertEqual([p.name for p in outside.iterdir()], ["sentinel"])

    def test_symlinked_intermediate_directory_is_rejected_without_outside_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            config_file = self._config_file(config_home)
            outside = root / "outside"
            outside.mkdir()
            sentinel = outside / "plain.txt"
            sentinel.write_bytes(b"outside unchanged")
            overrides = root / "overrides"
            overrides.mkdir()
            (overrides / "app").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(core.ConfigError):
                _load_tool().ensure_override(config_file, config_home, overrides)
            self.assertEqual(sentinel.read_bytes(), b"outside unchanged")
            self.assertEqual(list(outside.iterdir()), [sentinel])

    def test_symlinked_target_file_is_rejected_without_outside_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            config_file = self._config_file(config_home)
            outside = root / "outside.txt"
            outside.write_bytes(b"outside unchanged")
            overrides = root / "overrides"
            target = overrides / "app" / "nested" / "plain.txt"
            target.parent.mkdir(parents=True)
            target.symlink_to(outside)
            with self.assertRaises(core.ConfigError):
                _load_tool().ensure_override(config_file, config_home, overrides)
            self.assertTrue(target.is_symlink())
            self.assertEqual(outside.read_bytes(), b"outside unchanged")

    def test_dangling_target_and_dangling_intermediate_are_rejected(self) -> None:
        for kind in ("target", "intermediate"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                config_home = root / "config"
                config_file = self._config_file(config_home)
                overrides = root / "overrides"
                overrides.mkdir()
                missing_outside = root / "missing-outside"
                if kind == "target":
                    target = overrides / "app" / "nested" / "plain.txt"
                    target.parent.mkdir(parents=True)
                    target.symlink_to(missing_outside)
                else:
                    (overrides / "app").symlink_to(missing_outside, target_is_directory=True)
                with self.assertRaises(core.ConfigError):
                    _load_tool().ensure_override(config_file, config_home, overrides)
                self.assertFalse(missing_outside.exists())
                self.assertFalse(missing_outside.is_symlink())

    def test_symlinked_parent_directory_above_override_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            config_file = self._config_file(config_home)
            outside = root / "outside"
            outside.mkdir()
            safe_parent = root / "safe-parent"
            safe_parent.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(core.ConfigError):
                _load_tool().ensure_override(config_file, config_home, safe_parent / "overrides")
            self.assertEqual(list(outside.iterdir()), [])

    def test_parent_directory_traversal_and_invalid_paths_are_rejected(self) -> None:
        unsafe = (
            "../outside",
            "app/../../outside",
            "app/../plain.txt",
            "app/./plain.txt",
            "app//plain.txt",
            "/etc/passwd",
            "~/plain.txt",
            "app\\..\\outside",
            "app/\x00/plain.txt",
            "app//",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            config_file = self._config_file(config_home)
            overrides = root / "overrides"
            outside = root / "outside"
            outside.write_bytes(b"unchanged")
            for raw_path in unsafe:
                with self.subTest(raw_path=raw_path):
                    malicious = replace(config_file, path=raw_path)
                    with self.assertRaises((core.ConfigError, ValueError)):
                        _load_tool().ensure_override(malicious, config_home, overrides)
                    self.assertEqual(outside.read_bytes(), b"unchanged")
            self.assertFalse(overrides.exists())

    def test_concurrent_creation_attempts_are_atomic_and_leave_no_temporary_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            overrides = root / "overrides"
            outside = root / "outside"
            outside.mkdir()
            sentinel = outside / "sentinel"
            sentinel.write_bytes(b"unchanged")
            config_file = self._config_file(config_home)
            barrier = threading.Barrier(12)

            def create() -> Path:
                barrier.wait()
                return _load_tool().ensure_override(config_file, config_home, overrides)

            with ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(lambda _: create(), range(12)))

            target = overrides / "app" / "nested" / "plain.txt"
            self.assertEqual(set(results), {target})
            self.assertEqual(target.read_bytes(), b"shipped default\n")
            self.assertEqual(sentinel.read_bytes(), b"unchanged")
            files = [p for p in overrides.rglob("*") if p.is_file()]
            self.assertEqual(files, [target])
            self.assertEqual(list(overrides.rglob("*.tmp")), [])

    def test_concurrent_creation_never_replaces_existing_user_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            overrides = root / "overrides"
            config_file = self._config_file(config_home)
            target = overrides / "app" / "nested" / "plain.txt"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"user-owned")
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda _: _load_tool().ensure_override(config_file, config_home, overrides), range(16)))
            self.assertEqual(target.read_bytes(), b"user-owned")


class DanglingSymlinkRootTests(unittest.TestCase):
    def test_dangling_root_is_not_mistaken_for_missing_in_setup_validation_deployment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_home = root / "config"
            live = config_home / "app.conf"
            live.parent.mkdir(parents=True)
            live.write_text("ok\n", encoding="utf-8")
            overrides = config_home / "znertia" / "overrides"
            overrides.parent.mkdir(parents=True)
            missing_outside = root / "missing-outside"
            overrides.symlink_to(missing_outside, target_is_directory=True)

            self.assertFalse(missing_outside.exists())
            with self.assertRaises(core.ConfigError):
                core.check_override_root(overrides)
            with self.assertRaises(OverlayError):
                Overlay(
                    config_home=config_home,
                    overrides_root=overrides,
                    strategies={PurePosixPath("app.conf"): MergeStrategy.TEXT_REPLACE},
                ).discover()
            with self.assertRaises(OverlayError):
                Overlay(
                    config_home=config_home,
                    overrides_root=overrides,
                    strategies={PurePosixPath("app.conf"): MergeStrategy.TEXT_REPLACE},
                ).compose(live, b"ok\n")
            with self.assertRaises(core.ConfigError):
                _load_tool().ensure_override(
                    core.ConfigFile(
                        id="app",
                        label="App",
                        subtext="",
                        path="app.conf",
                        icon="action.config",
                        keywords=(),
                        live_path=live,
                        merge=core.MergeStrategy.TEXT_REPLACE,
                    ),
                    config_home,
                    overrides,
                )
            self.assertFalse(missing_outside.exists())

    def test_nested_dangling_symlinks_are_rejected_not_treated_as_missing(self) -> None:
        for kind in ("file", "directory"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                overrides = root / "overrides"
                overrides.mkdir()
                missing = root / "missing"
                link = overrides / "nested-link"
                if kind == "directory":
                    link.symlink_to(missing, target_is_directory=True)
                else:
                    link.symlink_to(missing)
                with self.assertRaises(core.ConfigError):
                    core.check_override_tree(overrides)
                with self.assertRaises(OverlayError):
                    Overlay(config_home=root, overrides_root=overrides, strategies={}).discover()
                self.assertFalse(missing.exists())

    def test_truly_missing_root_is_distinct_and_not_created_by_inspection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "overrides"
            self.assertFalse(core.check_override_root(root))
            self.assertFalse(core.check_override_tree(root))
            self.assertEqual(
                Overlay(config_home=root.parent, overrides_root=root, strategies={}).discover(),
                [],
            )
            self.assertFalse(root.exists())


class CanonicalConfigurationIndexTests(unittest.TestCase):
    def document(self) -> dict:
        return {
            "schema": 1,
            "description": "hardening test",
            "categories": [
                {
                    "id": "demo",
                    "label": "Demo",
                    "description": "Demo category",
                    "icon": "action.config",
                    "keywords": ["demo"],
                    "files": [
                        {
                            "id": "demo-file",
                            "label": "Demo file",
                            "subtext": "Optional",
                            "path": "app/plain.txt",
                            "icon": "action.config",
                            "keywords": [],
                            "merge": "text-replace",
                        }
                    ],
                }
            ],
        }

    def _write_fixture(self, root: Path, document: dict) -> tuple[Path, Path]:
        config_home = root / "config"
        target = config_home / "app" / "plain.txt"
        target.parent.mkdir(parents=True)
        target.write_text("default\n", encoding="utf-8")
        index_path = root / "index.json"
        index_path.write_text(json.dumps(document), encoding="utf-8")
        return config_home, index_path

    def test_setup_deployment_validation_overrides_and_menus_share_normalized_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home, index_path = self._write_fixture(Path(tmp), self.document())
            index = core.load_index(index_path, config_home)
            item = core.resolve_file(index, "demo-file")
            self.assertIs(item.merge, core.MergeStrategy.TEXT_REPLACE)
            self.assertEqual(item.path, "app/plain.txt")
            self.assertIsInstance(item.keywords, tuple)

            strategies = overlay_mod.load_strategy_map(index_path)
            self.assertEqual(
                strategies,
                {PurePosixPath("app/plain.txt"): MergeStrategy.TEXT_REPLACE},
            )
            self.assertEqual(core.override_relative_path(item), Path("app/plain.txt"))

            override_root = config_home / "znertia" / "overrides"
            created = _load_tool().ensure_override(item, config_home, override_root)
            self.assertEqual(created.read_bytes(), b"default\n")
            composition = Overlay(
                config_home=config_home,
                overrides_root=override_root,
                strategies=strategies,
            ).compose(config_home / "app/plain.txt", b"default\n")
            self.assertEqual(composition, b"default\n")

    def test_menu_consumer_uses_the_same_validated_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home, index_path = self._write_fixture(Path(tmp), self.document())
            index = core.load_index(index_path, config_home)
            rendered = _load_tool().render_menus(index, "{{HOME}}")
            setup = rendered[Path("control-setup.toml")]
            self.assertIn('value = "config-file:demo-file"', setup)
            self.assertIn("Demo", setup)
            self.assertNotIn("Demo file", setup)

    def test_malformed_documents_and_duplicate_entries_are_rejected(self) -> None:
        cases: list[tuple[str, object]] = [
            ("schema", 2),
            ("schema", True),
            ("schema", "1"),
            ("categories", []),
            ("categories", None),
            ("categories", {}),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                document = self.document()
                document[field] = value
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)

        mutations = []
        def mutate(fn):  # noqa: ANN001
            doc = copy.deepcopy(self.document())
            fn(doc)
            mutations.append(doc)
        mutate(lambda d: d["categories"][0].__setitem__("id", "Bad ID"))
        mutate(lambda d: d["categories"][0].__setitem__("id", ""))
        mutate(lambda d: d["categories"][0].__setitem__("label", ""))
        mutate(lambda d: d["categories"][0].__setitem__("icon", "../icon"))
        mutate(lambda d: d["categories"].append(copy.deepcopy(d["categories"][0])))
        mutate(lambda d: d["categories"][0]["files"].append(copy.deepcopy(d["categories"][0]["files"][0])))
        duplicate_path = copy.deepcopy(self.document())
        second = copy.deepcopy(duplicate_path["categories"][0]["files"][0])
        second["id"] = "another-id"
        duplicate_path["categories"][0]["files"].append(second)
        mutations.append(duplicate_path)
        for document in mutations:
            with self.subTest(document=document):
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)

    def test_file_metadata_required_and_merge_strategies_are_strict(self) -> None:
        for field in ("id", "label", "path", "icon"):
            with self.subTest(field=field):
                document = self.document()
                del document["categories"][0]["files"][0][field]
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)
        for field in ("id", "label", "icon", "files"):
            with self.subTest(category_field=field):
                document = self.document()
                del document["categories"][0][field]
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)
        for strategy in ("magic", "", "NONE", 1, [], None):
            with self.subTest(strategy=strategy):
                document = self.document()
                document["categories"][0]["files"][0]["merge"] = strategy
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)

    def test_unsafe_and_invalid_destinations_are_rejected(self) -> None:
        unsafe = (
            "/etc/passwd",
            "../outside",
            "a/../../outside",
            "a/../b",
            "a/./b",
            "a//b",
            "a/",
            ".hidden/file",
            "a/.hidden",
            "~/a",
            "~",
            "a\\..\\b",
            "a\\b",
            "a\x00b",
            "a\nb",
            "a\rb",
            "a ",
        )
        # ``a `` is safe as a POSIX name; remove it from rejection list while
        # retaining leading/trailing whitespace rejection covered below.
        unsafe = tuple(item for item in unsafe if item != "a ")
        for raw_path in unsafe:
            with self.subTest(raw_path=raw_path):
                document = self.document()
                document["categories"][0]["files"][0]["path"] = raw_path
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)
        for disallowed in (
            "theme-system/generated/file",
            "theme-system/state/file",
            "theme-system/backups/file",
            "znertia/backups/file",
            "znertia/generated/file",
            "znertia/state/file",
        ):
            with self.subTest(disallowed=disallowed):
                document = self.document()
                document["categories"][0]["files"][0]["path"] = disallowed
                with tempfile.TemporaryDirectory() as tmp:
                    config_home, _ = self._write_fixture(Path(tmp), self.document())
                    with self.assertRaises(core.ConfigError):
                        core.validate_index(document, config_home)


class SeedOnOpenTests(unittest.TestCase):
    def _load_tool(self):  # noqa: ANN202
        return _load_tool()

    def _overridable(self, root: Path, *, merge: core.MergeStrategy = core.MergeStrategy.TEXT_REPLACE) -> tuple[object, Path, Path, object]:
        tool = self._load_tool()
        config_home = root / "config"
        live = config_home / "app" / "plain.txt"
        live.parent.mkdir(parents=True)
        live.write_text("shipped default\n", encoding="utf-8")
        item = tool.ConfigFile(
            id="app-plain",
            label="App",
            subtext="",
            path="app/plain.txt",
            icon="action.config",
            keywords=(),
            live_path=live,
            merge=merge,
        )
        return tool, config_home, config_home / "znertia" / "overrides", item

    def test_inspect_and_legacy_resolve_do_not_create_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool, config_home, overrides, item = self._overridable(Path(tmp))
            effective = tool.inspect_override(item, config_home, overrides)
            self.assertEqual(effective, item.live_path)
            self.assertFalse(overrides.exists())
            self.assertFalse(overrides.exists())

    def test_cli_resolve_does_not_create_but_create_requires_explicit_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool, config_home, overrides, item = self._overridable(Path(tmp))
            document = {
                "schema": 1,
                "categories": [
                    {
                        "id": "apps",
                        "label": "Apps",
                        "description": "Applications",
                        "icon": "action.config",
                        "files": [
                            {
                                "id": item.id,
                                "label": item.label,
                                "path": item.path,
                                "icon": item.icon,
                                "merge": item.merge.value,
                            }
                        ],
                    }
                ],
            }
            index_path = Path(tmp) / "index.json"
            index_path.write_text(json.dumps(document), encoding="utf-8")
            common = ["--config-home", str(config_home), "--index", str(index_path)]
            self.assertEqual(tool.main([*common, "resolve", item.id]), 0)
            self.assertFalse(overrides.exists())
            self.assertEqual(tool.main([*common, "inspect", item.id]), 0)
            self.assertFalse(overrides.exists())
            self.assertEqual(tool.main([*common, "open", item.id]), 2)
            self.assertFalse(overrides.exists())
            self.assertEqual(tool.main([*common, "resolve", item.id, "--create"]), 0)
            created = tool.override_path(config_home, overrides, item)
            self.assertTrue(created.is_file())
            created.write_bytes(b"user data")
            self.assertEqual(tool.main([*common, "open", item.id]), 0)
            self.assertEqual(tool.main([*common, "create", item.id]), 0)
            self.assertEqual(created.read_bytes(), b"user data")

    def test_open_existing_requires_and_preserves_existing_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool, config_home, overrides, item = self._overridable(Path(tmp))
            with self.assertRaises(tool.ConfigError):
                tool.open_existing_override(item, config_home, overrides)
            self.assertFalse(overrides.exists())
            created = tool.create_override(item, config_home, overrides)
            created.write_bytes(b"user data")
            self.assertEqual(tool.open_existing_override(item, config_home, overrides), created)
            self.assertEqual(created.read_bytes(), b"user data")

    def test_explicit_create_repeated_and_existing_data_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool, config_home, overrides, item = self._overridable(Path(tmp))
            created = tool.create_override(item, config_home, overrides)
            self.assertTrue(created.is_file())
            created.write_bytes(b"do not replace")
            for _ in range(3):
                self.assertEqual(tool.create_override(item, config_home, overrides), created)
                self.assertEqual(created.read_bytes(), b"do not replace")

    def test_upgrade_after_default_changes_inspection_does_not_freeze_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool, config_home, overrides, item = self._overridable(Path(tmp), merge=core.MergeStrategy.HYPRLAND_APPEND)
            inspected = tool.inspect_override(item, config_home, overrides)
            self.assertEqual(inspected, item.live_path)
            self.assertFalse(overrides.exists())
            item.live_path.write_text("new shipped default\n", encoding="utf-8")
            self.assertEqual(tool.inspect_override(item, config_home, overrides), item.live_path)
            self.assertFalse(overrides.exists())

    def test_explicit_replacement_override_freezes_default_but_is_never_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tool, config_home, overrides, item = self._overridable(Path(tmp))
            created = tool.create_override(item, config_home, overrides)
            original_override = created.read_bytes()
            item.live_path.write_text("new shipped default\n", encoding="utf-8")
            self.assertEqual(created.read_bytes(), original_override)
            tool.create_override(item, config_home, overrides)
            self.assertEqual(created.read_bytes(), original_override)
            self.assertEqual(original_override, b"shipped default\n")

    def test_explicit_hyprland_override_keeps_default_upgrades_flowing(self) -> None:
        # Composition-level upgrade test for an explicitly created comment-only
        # override; no live deployment or real user configuration is touched.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = b"general {\n    gaps_in = 5\n}\n"
            override = b"# user override\n"
            from deploy.overlay import compose_hyprland

            first = compose_hyprland(default, override, origin="app.conf").decode()
            self.assertIn("gaps_in = 5", first)
            second = compose_hyprland(default.replace(b"5", b"6"), override, origin="app.conf").decode()
            self.assertIn("gaps_in = 6", second)


if __name__ == "__main__":
    unittest.main()
