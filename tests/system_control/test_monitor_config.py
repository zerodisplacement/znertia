from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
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
MONITORS_CONF = (
    REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "monitors.conf"
)
ENTRYPOINT = (
    REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "hyprland.conf"
)
INDEX_PATH = REPO_ROOT / "src" / "znertia" / "config" / "index.json"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
MENUS_ROOT = REPO_ROOT / "src" / "elephant" / "menus"
CONFIG_TOOL = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-config"

LIVE_MONITORS = Path("znertia/config/hyprland/monitors.conf")

ACTIVE_RULE_RE = re.compile(r"^\s*monitor\s*=\s*(.+?)\s*$")
EXAMPLE_RULE_RE = re.compile(r"^#\s(monitor\s*=\s*.+?)\s*$")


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


def split_rule(value: str) -> list[str]:
    return [part.strip() for part in value.split(",")]


def active_rules(text: str) -> list[list[str]]:
    rules: list[list[str]] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0]
        match = ACTIVE_RULE_RE.match(line)
        if match:
            rules.append(split_rule(match.group(1)))
    return rules


def example_rules(text: str) -> list[str]:
    rules: list[str] = []
    for raw_line in text.splitlines():
        match = EXAMPLE_RULE_RE.match(raw_line)
        if match:
            rules.append(match.group(1))
    return rules


def fixture_tokens(home: Path) -> dict[str, str]:
    root = home / "root"
    keyboard = root / "etc" / "default" / "keyboard"
    keyboard.parent.mkdir(parents=True, exist_ok=True)
    keyboard.write_text('XKBLAYOUT="us"\n', encoding="utf-8")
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


class MonitorConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = MONITORS_CONF.read_text(encoding="utf-8")
        cls.rendered_rules = active_rules(cls.source)

    def test_canonical_entrypoint_sources_the_monitor_module(self) -> None:
        entrypoint = ENTRYPOINT.read_text(encoding="utf-8")
        self.assertIn(
            "source = {{HOME}}/.config/znertia/config/hyprland/monitors.conf",
            entrypoint,
        )
        self.assertTrue(MONITORS_CONF.is_file())

    def test_default_is_a_universal_fallback_with_no_hardware_names(self) -> None:
        self.assertEqual(
            self.rendered_rules,
            [["", "preferred", "auto", "1"]],
        )
        active_text = "\n".join(
            line
            for line in self.source.splitlines()
            if line.strip().startswith("monitor =")
        )
        for hardware_name in ("eDP-", "DP-1", "HDMI-A-", "BOE", "Dell"):
            with self.subTest(hardware_name=hardware_name):
                self.assertNotIn(hardware_name, active_text)

    def test_default_fallback_preserves_previous_behaviour(self) -> None:
        fallback = self.rendered_rules[0]
        self.assertEqual(fallback[1], "preferred")
        self.assertEqual(fallback[2], "auto")
        self.assertEqual(fallback[3], "1")
        self.assertIn("preferred mode", self.source)
        self.assertIn("automatic", self.source)
        self.assertIn("placement, and scale 1", self.source)

    def test_required_capabilities_are_documented(self) -> None:
        for phrase in (
            "preferred",
            "highres",
            "highrr",
            "maxwidth",
            "2560x1440@144",
            "auto-right",
            "auto-left",
            "auto-up",
            "auto-down",
            "auto-center-right",
            "-2560x0",
            "0x-1080",
            "0x1080",
            "transform, 0..3",
            "transform, 1",
            "transform, 2",
            "transform, 3",
            "mirror,",
            "disable",
            "desc:",
            "auto",
            "1.25",
            "1.4",
            "divide",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.source)

    def test_documented_examples_are_specific_rules(self) -> None:
        examples = example_rules(self.source)
        self.assertGreaterEqual(len(examples), 10)
        for rule in examples:
            output = split_rule(rule.removeprefix("monitor ="))[0]
            with self.subTest(rule=rule):
                self.assertNotEqual(output, "")

    def test_fallback_is_wildcard_so_named_rules_take_precedence(self) -> None:
        fallback = self.rendered_rules[0]
        self.assertEqual(fallback[0], "")
        self.assertIn("Specific output rules take", self.source.replace("\n", " "))
        self.assertIn("precedence over the wildcard fallback", self.source)

    def test_hyprland_accepts_the_rendered_monitor_module(self) -> None:
        binary = shutil.which("Hyprland")
        if binary is None:
            self.skipTest("Hyprland is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            rendered = render_text(self.source, fixture_tokens(home))
            config = Path(tmp) / "monitors.conf"
            config.write_text(rendered, encoding="utf-8")
            result = subprocess.run(
                [binary, "--verify-config", "--config", str(config)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_documented_examples_parse_with_installed_hyprland(self) -> None:
        binary = shutil.which("Hyprland")
        if binary is None:
            self.skipTest("Hyprland is not installed")
        examples = example_rules(self.source)
        self.assertTrue(examples)
        config_text = "\n".join(examples) + "\nmonitor = , preferred, auto, 1\n"
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "monitors-examples.conf"
            config.write_text(config_text, encoding="utf-8")
            result = subprocess.run(
                [binary, "--verify-config", "--config", str(config)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_invalid_monitor_rule_is_rejected(self) -> None:
        binary = shutil.which("Hyprland")
        if binary is None:
            self.skipTest("Hyprland is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "invalid.conf"
            config.write_text(
                "monitor = , preferred, auto, 1\n"
                "monitor = eDP-1, badmode, 0x0, 1\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [binary, "--verify-config", "--config", str(config)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("invalid resolution", result.stdout + result.stderr)


class MonitorSetupIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tool = load_config_tool()

    def test_index_registers_monitors_under_its_stable_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_source_config_home(Path(tmp))
            index = self.tool.load_index(
                config_home / "znertia" / "config" / "index.json", config_home
            )
            config_file = self.tool.resolve_file(index, "hyprland-monitors")
            self.assertEqual(config_file.id, "hyprland-monitors")
            self.assertEqual(config_file.path, LIVE_MONITORS.as_posix())
            self.assertEqual(config_file.live_path, config_home / LIVE_MONITORS)

    def test_setup_menu_opens_monitors_by_value_not_path(self) -> None:
        menu = load_toml(MENUS_ROOT / "control-setup-hyprland.toml")
        entries = [entry for entry in menu["entries"] if entry["text"] == "Monitors"]
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["value"], "config-file:hyprland-monitors")
        self.assertNotIn("path", entry)
        self.assertIn("refresh rate", entry["keywords"])
        self.assertIn("rotation", entry["keywords"])
        self.assertNotIn(".conf", entry["value"])

    def test_missing_indexed_monitor_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = make_source_config_home(Path(tmp))
            (config_home / LIVE_MONITORS).unlink()
            with self.assertRaises(self.tool.ConfigError):
                self.tool.load_index(
                    config_home / "znertia" / "config" / "index.json", config_home
                )


class MonitorDeploymentTests(unittest.TestCase):
    def _plan(self, home: Path, *, owned: bool = False):
        manifest = load_manifest(MANIFEST)
        live = home / ".config" / LIVE_MONITORS
        return Planner(
            manifest,
            repo_root=REPO_ROOT,
            home=home,
            tokens=fixture_tokens(home),
            owned_files={str(live): "old"} if owned else None,
        ).plan()

    def test_manifest_renders_the_monitor_module_to_its_live_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            plan = self._plan(home)
            self.assertFalse(plan.fatal)
            live = home / ".config" / LIVE_MONITORS
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.CREATE)
            self.assertEqual(operation.source, MONITORS_CONF)
            self.assertEqual(operation.entry.strategy, "render-copy")
            content = (operation.content or b"").decode("utf-8")
            self.assertNotIn("{{", content)
            self.assertEqual(active_rules(content), [["", "preferred", "auto", "1"]])

    def test_deployment_output_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            first = self._plan(home)
            second = self._plan(home)
            live = home / ".config" / LIVE_MONITORS
            first_op = next(op for op in first.operations if op.live == live)
            second_op = next(op for op in second.operations if op.live == live)
            self.assertEqual(first_op.content, second_op.content)
            self.assertEqual(first_op.sha256, second_op.sha256)

    def test_unowned_user_monitor_file_is_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            live = home / ".config" / LIVE_MONITORS
            live.parent.mkdir(parents=True)
            user_rules = "monitor = eDP-1, 1920x1080@60, 0x0, 1\n"
            live.write_text(user_rules, encoding="utf-8")
            plan = self._plan(home)
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.CONFLICT)
            self.assertIn("unowned", operation.reason)
            self.assertIn(operation, plan.conflicts)
            self.assertEqual(live.read_text(encoding="utf-8"), user_rules)

    def test_owned_monitor_file_is_updated_instead_of_conflicting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            live = home / ".config" / LIVE_MONITORS
            live.parent.mkdir(parents=True)
            live.write_text("monitor = , preferred, auto, 1\n", encoding="utf-8")
            plan = self._plan(home, owned=True)
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)
            self.assertFalse(plan.fatal)

    def test_monitor_deployment_backs_up_and_can_be_rolled_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            home = root / "home"
            home.mkdir()
            live = home / ".config" / LIVE_MONITORS
            live.parent.mkdir(parents=True)
            previous = "monitor = , preferred, auto, 1\n# previous managed rules\n"
            live.write_text(previous, encoding="utf-8")

            source = repo / "src" / LIVE_MONITORS
            source.parent.mkdir(parents=True)
            shutil.copy2(MONITORS_CONF, source)
            manifest_path = write_manifest(
                repo,
                f"""
[[paths]]
component = "znertia"
live = "~/.config/{LIVE_MONITORS.as_posix()}"
repo = "src/{LIVE_MONITORS.as_posix()}"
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
            result = engine.apply(plan)
            deployed = active_rules(live.read_text(encoding="utf-8"))
            self.assertEqual(deployed, [["", "preferred", "auto", "1"]])

            self.assertIsNotNone(result.backup_dir)
            backup = result.backup_dir / ".config" / LIVE_MONITORS
            self.assertTrue(backup.is_file())
            self.assertEqual(backup.read_text(encoding="utf-8"), previous)

            engine.rollback()
            self.assertEqual(live.read_text(encoding="utf-8"), previous)


if __name__ == "__main__":
    unittest.main()
