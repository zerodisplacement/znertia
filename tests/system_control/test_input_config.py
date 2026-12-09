from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from deploy.engine import DeployEngine
from deploy.manifest import load_manifest
from deploy.plan import Action, Planner
from deploy.render import build_tokens, render_text

from tests.deploy.helpers import write_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
INPUT_CONF = (
    REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "input.conf"
)
ENTRYPOINT = (
    REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "hyprland.conf"
)
INDEX_PATH = REPO_ROOT / "src" / "znertia" / "config" / "index.json"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
MENUS_ROOT = REPO_ROOT / "src" / "elephant" / "menus"
CONFIG_TOOL = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-config"

LIVE_INPUT = Path("znertia/config/hyprland/input.conf")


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


def read_assignments(text: str) -> dict[tuple[str | None, str], str]:
    """Read simple Hyprland assignments, including one nested block."""

    assignments: dict[tuple[str | None, str], str] = {}
    section: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.endswith("{"):
            section = line[:-1].strip() or None
            continue
        if line == "}":
            section = None
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        assignments[(section, key.strip())] = value.strip()
    return assignments


def input_source_assignments() -> dict[tuple[str | None, str], str]:
    return read_assignments(INPUT_CONF.read_text(encoding="utf-8"))


def fixture_tokens(home: Path, *, layout: str = "us") -> dict[str, str]:
    root = home / "root"
    keyboard = root / "etc" / "default" / "keyboard"
    keyboard.parent.mkdir(parents=True, exist_ok=True)
    keyboard.write_text(f'XKBLAYOUT="{layout}"\n', encoding="utf-8")
    return build_tokens(
        home,
        env={
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "LANG": "C.UTF-8",
            "USER": "fixture",
        },
        root=root,
    )


def make_source_config_home(root: Path) -> Path:
    """Copy every indexed source file into a disposable config home."""

    document = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    config_home = root / ".config"
    for category in document["categories"]:
        for item in category["files"]:
            source = REPO_ROOT / "src" / item["path"]
            destination = config_home / item["path"]
            destination.parent.mkdir(parents=True, exist_ok=True)
            if source.is_file():
                shutil.copy2(source, destination)
            else:
                # Indexed live names can differ from template source names.
                destination.write_text(
                    f"# fixture: {item['id']}\n", encoding="utf-8"
                )
    index = config_home / "znertia" / "config" / "index.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(INDEX_PATH, index)
    return config_home


class InputConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = INPUT_CONF.read_text(encoding="utf-8")
        cls.values = input_source_assignments()

    def test_canonical_entrypoint_sources_the_input_module(self) -> None:
        entrypoint = ENTRYPOINT.read_text(encoding="utf-8")
        self.assertIn(
            "source = {{HOME}}/.config/znertia/config/hyprland/input.conf",
            entrypoint,
        )
        self.assertTrue(INPUT_CONF.is_file())

    def test_all_required_keyboard_mouse_and_touchpad_settings_exist(self) -> None:
        expected = {
            ("input", "kb_layout"),
            ("input", "kb_variant"),
            ("input", "kb_model"),
            ("input", "kb_options"),
            ("input", "kb_rules"),
            ("input", "repeat_rate"),
            ("input", "repeat_delay"),
            ("input", "numlock_by_default"),
            ("input", "sensitivity"),
            ("input", "accel_profile"),
            ("input", "follow_mouse"),
            ("touchpad", "natural_scroll"),
            ("touchpad", "clickfinger_behavior"),
            ("touchpad", "scroll_factor"),
            ("touchpad", "disable_while_typing"),
            ("touchpad", "tap-to-click"),
        }
        self.assertEqual(set(self.values), expected)

    def test_znertia_defaults_preserve_existing_behaviour(self) -> None:
        self.assertEqual(self.values[("input", "kb_layout")], "{{KEYBOARD_LAYOUT}}")
        self.assertEqual(self.values[("input", "repeat_rate")], "40")
        self.assertEqual(self.values[("input", "repeat_delay")], "300")
        self.assertEqual(self.values[("input", "numlock_by_default")], "false")
        self.assertEqual(self.values[("input", "sensitivity")], "0")
        self.assertEqual(self.values[("input", "accel_profile")], "adaptive")
        self.assertEqual(self.values[("input", "follow_mouse")], "1")
        self.assertEqual(self.values[("touchpad", "natural_scroll")], "false")
        self.assertEqual(self.values[("touchpad", "clickfinger_behavior")], "false")
        self.assertEqual(self.values[("touchpad", "scroll_factor")], "1.0")
        self.assertEqual(self.values[("touchpad", "disable_while_typing")], "true")
        self.assertEqual(self.values[("touchpad", "tap-to-click")], "true")

    def test_comments_document_units_and_behaviour(self) -> None:
        for phrase in (
            "repeats per second",
            "milliseconds",
            "scroll speed multiplier",
            "accel_profile",
            "Num Lock",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.source)

    def test_default_layout_renders_as_us_and_local_override_is_honoured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            rendered = render_text(
                self.source, fixture_tokens(home, layout="us")
            )
            self.assertEqual(
                read_assignments(rendered)[("input", "kb_layout")], "us"
            )

            overridden = build_tokens(
                home,
                env={"HOME": str(home), "LANG": "C.UTF-8"},
                local={"KEYBOARD_LAYOUT": "de"},
                root=home,
            )
            rendered_override = render_text(self.source, overridden)
            self.assertEqual(
                read_assignments(rendered_override)[("input", "kb_layout")], "de"
            )

    def test_hyprland_accepts_the_input_module_syntax(self) -> None:
        binary = shutil.which("Hyprland")
        if binary is None:
            self.skipTest("Hyprland is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            rendered = render_text(self.source, fixture_tokens(home))
            config = Path(tmp) / "input.conf"
            config.write_text(rendered, encoding="utf-8")
            result = subprocess.run(
                [binary, "--verify-config", "--config", str(config)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class InputSetupIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tool = load_config_tool()

    def test_index_registers_input_under_its_stable_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_source_config_home(Path(tmp))
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            config_file = self.tool.resolve_file(index, "hyprland-input")
            self.assertEqual(config_file.id, "hyprland-input")
            self.assertEqual(config_file.path, LIVE_INPUT.as_posix())
            self.assertEqual(config_file.live_path, config_home / LIVE_INPUT)

    def test_setup_menu_opens_input_by_value_not_path(self) -> None:
        menu = load_toml(MENUS_ROOT / "control-setup-hyprland.toml")
        entries = [entry for entry in menu["entries"] if entry["text"] == "Input"]
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["value"], "config-file:hyprland-input")
        self.assertNotIn("path", entry)
        self.assertIn("repeat rate", entry["keywords"])
        self.assertNotIn(".conf", entry["value"])

    def test_missing_indexed_input_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_source_config_home(Path(tmp))
            (config_home / LIVE_INPUT).unlink()
            with self.assertRaises(self.tool.ConfigError):
                self.tool.load_index(
                    config_home / "znertia" / "config" / "index.json", config_home
                )


class InputDeploymentTests(unittest.TestCase):
    def _plan(self, home: Path, *, owned: bool = False):
        manifest = load_manifest(MANIFEST)
        live = home / ".config" / LIVE_INPUT
        return Planner(
            manifest,
            repo_root=REPO_ROOT,
            home=home,
            tokens=fixture_tokens(home),
            owned_files={str(live): "old"} if owned else None,
        ).plan()

    def test_manifest_renders_the_input_module_to_its_live_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            plan = self._plan(home)
            self.assertFalse(plan.fatal)
            live = home / ".config" / LIVE_INPUT
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.CREATE)
            self.assertEqual(operation.source, INPUT_CONF)
            self.assertEqual(operation.entry.strategy, "render-copy")
            content = (operation.content or b"").decode("utf-8")
            self.assertNotIn("{{", content)
            rendered = read_assignments(content)
            self.assertEqual(rendered[("input", "kb_layout")], "us")
            self.assertEqual(rendered[("input", "repeat_rate")], "40")
            self.assertEqual(rendered[("input", "repeat_delay")], "300")

    def test_unowned_user_input_file_is_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            live = home / ".config" / LIVE_INPUT
            live.parent.mkdir(parents=True)
            live.write_text("# user custom input\n", encoding="utf-8")
            plan = self._plan(home)
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.CONFLICT)
            self.assertIn("unowned", operation.reason)
            self.assertIn(operation, plan.conflicts)

    def test_owned_input_file_is_updated_instead_of_conflicting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            live = home / ".config" / LIVE_INPUT
            live.parent.mkdir(parents=True)
            live.write_text("# previous managed input\n", encoding="utf-8")
            plan = self._plan(home, owned=True)
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)
            self.assertFalse(plan.fatal)

    def test_input_deployment_can_be_rolled_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            home = root / "home"
            home.mkdir()
            live = home / ".config" / LIVE_INPUT
            live.parent.mkdir(parents=True)
            live.write_text("# previous managed input\n", encoding="utf-8")

            source = repo / "src" / LIVE_INPUT
            source.parent.mkdir(parents=True)
            shutil.copy2(INPUT_CONF, source)
            manifest_path = write_manifest(
                repo,
                f"""
[[paths]]
component = "znertia"
live = "~/.config/{LIVE_INPUT.as_posix()}"
repo = "src/{LIVE_INPUT.as_posix()}"
class = "source"
strategy = "render-copy"
""",
            )
            manifest = load_manifest(manifest_path)
            plan = Planner(
                manifest,
                repo_root=repo,
                home=home,
                tokens=fixture_tokens(home),
                owned_files={str(live): "old"},
            ).plan()
            self.assertFalse(plan.fatal)

            engine = DeployEngine(
                repo_root=repo,
                home=home,
                state_path=home / ".local/state/znertia/deploy-state.json",
                backup_root=home / ".local/state/znertia/backups",
            )
            engine.apply(plan)
            deployed = read_assignments(live.read_text(encoding="utf-8"))
            self.assertEqual(deployed[("input", "repeat_rate")], "40")
            self.assertEqual(deployed[("touchpad", "tap-to-click")], "true")

            engine.rollback()
            self.assertEqual(
                live.read_text(encoding="utf-8"), "# previous managed input\n"
            )


if __name__ == "__main__":
    unittest.main()
