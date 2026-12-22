from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SYSTEM_CONTROL_BIN = REPO_ROOT / "src" / "system-control" / "bin"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from deploy.render import build_tokens, render_text  # noqa: E402

CONFIG_OWNED_HYPRLAND_SOURCES = (
    Path("src/znertia/config/hyprland/hyprland.conf"),
    Path("src/znertia/config/hyprland/programs.conf"),
    Path("src/znertia/config/hyprland/autostart.conf"),
    Path("src/znertia/config/hyprland/keybindings.conf"),
)


def load_config_tool():  # noqa: ANN202
    name = "znertia_config_xdg_rendering"
    script = SYSTEM_CONTROL_BIN / "znertia-config"
    loader = importlib.machinery.SourceFileLoader(name, str(script))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def render_hyprland(home: Path, xdg_config_home: str | None, tmp_root: Path):
    env = {"HOME": str(home), "XKB_DEFAULT_LAYOUT": "us"}
    if xdg_config_home is not None:
        env["XDG_CONFIG_HOME"] = xdg_config_home
    tokens = build_tokens(home, env=env, root=tmp_root)
    sources = {name: REPO_ROOT / relative for relative, name in zip(CONFIG_OWNED_HYPRLAND_SOURCES, ("entry", "programs", "autostart", "keybindings"))}
    rendered = {
        name: render_text(path.read_text(encoding="utf-8"), tokens, origin=str(path))
        for name, path in sources.items()
    }
    return rendered, Path(tokens["CONFIG_HOME"]), Path(tokens["CORE_HOME"])


class HyprlandRenderingTests(unittest.TestCase):
    def test_sources_avoid_legacy_scattered_paths(self) -> None:
        for relative in CONFIG_OWNED_HYPRLAND_SOURCES:
            source = (REPO_ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("{{HOME}}/.config", source)
            self.assertNotIn("$HOME/.config", source)
            self.assertNotIn("znertia/config/hyprland", source)

    def test_default_and_custom_config_home(self) -> None:
        home = Path("/home/test")
        cases = [(None, home / ".config"), (Path("/tmp/znertia-xdg"), Path("/tmp/znertia-xdg"))]
        for custom, expected in cases:
            with self.subTest(custom=custom):
                with tempfile.TemporaryDirectory(prefix="znertia-xdg-") as tmp:
                    rendered, config_home, core_home = render_hyprland(
                        home, str(custom) if custom else None, Path(tmp)
                    )
                self.assertEqual(config_home, expected)
                combined = "\n".join(rendered.values())
                self.assertNotIn("{{", combined)
                entry = rendered["entry"]
                for module in (
                    "monitors", "programs", "autostart", "environment", "appearance",
                    "animations", "layouts", "misc", "input", "windowrules", "keybindings",
                ):
                    self.assertIn(f"source = {config_home}/hypr/{module}.conf", entry)
                self.assertIn(
                    f"source = {core_home}/theme-system/generated/hyprland/colors.conf", entry
                )
                programs = rendered["programs"]
                for helper in (
                    "open-launcher", "open-control-center", "open-theme-selector",
                    "open-wallpaper-selector", "launcher-escape",
                ):
                    self.assertIn(f"= {core_home}/system-control/bin/{helper}", programs)
                self.assertIn(
                    f"exec-once = {core_home}/system-control/bin/power-profile init",
                    rendered["autostart"],
                )
                bindings = rendered["keybindings"]
                self.assertIn(f"exec, {config_home}/hypr/brightness-control.sh up", bindings)
                self.assertIn(f"exec, {core_home}/system-control/bin/znertia-screenshot region", bindings)

    def test_unknown_tokens_still_fail_closed(self) -> None:
        with self.assertRaises(ValueError):
            render_text("{{NOT_A_REAL_TOKEN}}", {}, origin="xdg-test")


class GeneratedSetupIconTests(unittest.TestCase):
    def _index(self, tool):  # noqa: ANN001,ANN202
        item = tool.ConfigFile(
            id="demo", label="Demo", subtext="", path="hypr/plain.conf",
            icon="action.config", keywords=(), live_path=Path("/tmp/config/hypr/plain.conf"),
        )
        category = tool.Category(
            id="demo", label="Demo", description="Demo", icon="action.config",
            keywords=(), files=(item,),
        )
        return tool.ConfigIndex(categories=(category,), files_by_id={item.id: item})

    def test_source_menus_use_core_home_for_icons_and_actions(self) -> None:
        tool = load_config_tool()
        rendered = tool.render_menus(self._index(tool), "{{CORE_HOME}}")
        combined = "\n".join(rendered.values())
        self.assertIn(
            "{{CORE_HOME}}/theme-system/generated/icons/current/action.config.png", combined
        )
        self.assertIn(
            "{{CORE_HOME}}/theme-system/generated/icons/current/menu.setup.png", combined
        )
        self.assertIn(
            "{{CORE_HOME}}/system-control/bin/control-center-action %VALUE%", combined
        )
        self.assertNotIn("{{CONFIG_HOME}}", combined)

    def test_live_menus_use_resolved_core_home(self) -> None:
        tool = load_config_tool()
        for core_home in (Path("/home/test/.local/share/znertia"), Path("/tmp/core")):
            with self.subTest(core_home=core_home):
                combined = "\n".join(tool.render_menus(self._index(tool), str(core_home)).values())
                self.assertIn((core_home / "theme-system/generated/icons/current").as_posix(), combined)

    def test_render_menus_is_deterministic(self) -> None:
        tool = load_config_tool()
        index = self._index(tool)
        self.assertEqual(
            tool.render_menus(index, "{{CORE_HOME}}"),
            tool.render_menus(index, "{{CORE_HOME}}"),
        )

    def test_template_flags_are_aliases(self) -> None:
        tool = load_config_tool()
        parser = tool.build_parser()
        for flag in ("--home-template", "--config-home-template"):
            args = parser.parse_args(["menus", "--output", "x", flag, "{{CORE_HOME}}"])
            self.assertEqual(args.home_template, "{{CORE_HOME}}")


if __name__ == "__main__":
    unittest.main()
