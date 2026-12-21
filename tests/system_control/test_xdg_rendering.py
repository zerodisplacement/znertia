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
    Path("src/hypr/hyprland.conf.template"),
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


def render_hyprland(
    home: Path, xdg_config_home: str | None, tmp_root: Path
) -> tuple[dict[str, str], Path]:
    env = {
        "HOME": str(home),
        "XKB_DEFAULT_LAYOUT": "us",
    }
    if xdg_config_home is not None:
        env["XDG_CONFIG_HOME"] = xdg_config_home
    tokens = build_tokens(home, env=env, root=tmp_root)
    config_home = Path(tokens["CONFIG_HOME"])
    sources = {
        "shim": REPO_ROOT / CONFIG_OWNED_HYPRLAND_SOURCES[0],
        "canonical": REPO_ROOT / CONFIG_OWNED_HYPRLAND_SOURCES[1],
        "programs": REPO_ROOT / CONFIG_OWNED_HYPRLAND_SOURCES[2],
        "autostart": REPO_ROOT / CONFIG_OWNED_HYPRLAND_SOURCES[3],
        "keybindings": REPO_ROOT / CONFIG_OWNED_HYPRLAND_SOURCES[4],
    }
    rendered = {
        name: render_text(
            path.read_text(encoding="utf-8"), tokens, origin=str(path)
        )
        for name, path in sources.items()
    }
    return rendered, config_home


class HyprlandXdgRenderingTests(unittest.TestCase):
    def test_no_home_dot_config_remains_in_confirmed_rendered_sources(self) -> None:
        for relative in CONFIG_OWNED_HYPRLAND_SOURCES:
            with self.subTest(source=str(relative)):
                source = (REPO_ROOT / relative).read_text(encoding="utf-8")
                self.assertNotIn("{{HOME}}/.config", source)
                self.assertNotIn("$HOME/.config", source)

    def test_default_xdg_renders_under_home_dot_config(self) -> None:
        home = Path("/home/test")
        with tempfile.TemporaryDirectory(prefix="znertia-xdg-") as tmp:
            rendered, config_home = render_hyprland(home, None, Path(tmp))
        root = (home / ".config").as_posix()
        self.assertEqual(config_home, home / ".config")
        self.assert_in_default_and_custom_xdg(rendered, root)

    def test_custom_xdg_renders_under_resolved_config_home_only(self) -> None:
        home = Path("/home/test")
        custom = Path("/tmp/znertia-xdg")
        with tempfile.TemporaryDirectory(prefix="znertia-xdg-") as tmp:
            rendered, config_home = render_hyprland(
                home, custom.as_posix(), Path(tmp)
            )
        root = custom.as_posix()
        self.assertEqual(config_home, custom)
        self.assert_in_default_and_custom_xdg(rendered, root)
        combined = "\n".join(rendered.values())
        self.assertNotIn((home / ".config").as_posix(), combined)
        self.assertNotIn(str(home / ".config"), combined)

    def assert_in_default_and_custom_xdg(self, rendered: dict[str, str], root: str) -> None:
        combined = "\n".join(rendered.values())
        self.assertNotIn("{{HOME}}", combined)
        self.assertNotIn("{{CONFIG_HOME}}", combined)
        self.assertNotIn("{{HOME}}/.config", combined)

        shim = rendered["shim"]
        self.assertIn(f"source = {root}/znertia/config/hyprland/hyprland.conf", shim)
        self.assertIn(
            f"source = {root}/theme-system/generated/hyprland/colors.conf", shim
        )

        canonical = rendered["canonical"]
        for module in (
            "monitors",
            "programs",
            "autostart",
            "environment",
            "appearance",
            "animations",
            "layouts",
            "misc",
            "input",
            "windowrules",
            "keybindings",
        ):
            self.assertIn(
                f"source = {root}/znertia/config/hyprland/{module}.conf",
                canonical,
            )

        programs = rendered["programs"]
        for helper in (
            "open-launcher",
            "open-control-center",
            "open-theme-selector",
            "open-wallpaper-selector",
            "launcher-escape",
        ):
            self.assertIn(f"= {root}/system-control/bin/{helper}", programs)

        autostart = rendered["autostart"]
        self.assertIn(f"exec-once = {root}/system-control/bin/power-profile init", autostart)

        keybindings = rendered["keybindings"]
        self.assertIn(
            f"exec, {root}/hypr/brightness-control.sh up", keybindings
        )
        self.assertIn(
            f"exec, {root}/hypr/brightness-control.sh down", keybindings
        )
        self.assertIn(
            f"bind = , Print, exec, "
            f"{root}/system-control/bin/znertia-screenshot region",
            keybindings,
        )
        self.assertIn(
            f"bind = CTRL SHIFT, S, exec, "
            f"{root}/system-control/bin/znertia-screenshot region",
            keybindings,
        )

    def test_unknown_tokens_still_fail_closed(self) -> None:
        with self.assertRaises(ValueError):
            render_text("{{NOT_A_REAL_TOKEN}}", {}, origin="xdg-test")


class GeneratedSetupIconTests(unittest.TestCase):
    def _index(self, tool):  # noqa: ANN001,ANN202
        item = tool.ConfigFile(
            id="demo",
            label="Demo",
            subtext="",
            path="app/plain.txt",
            icon="action.config",
            keywords=(),
            live_path=Path("/tmp/config/app/plain.txt"),
            merge="none",
        )
        category = tool.Category(
            id="demo",
            label="Demo",
            description="Demo",
            icon="action.config",
            keywords=(),
            files=(item,),
        )
        return tool.ConfigIndex(
            categories=(category,),
            files_by_id={item.id: item},
        )

    def test_source_menus_use_config_home_for_icons(self) -> None:
        tool = load_config_tool()
        index = self._index(tool)
        rendered = tool.render_menus(index, "{{CONFIG_HOME}}")
        self.assertTrue(rendered)
        combined = "\n".join(rendered.values())
        self.assertIn(
            "{{CONFIG_HOME}}/theme-system/generated/icons/current/action.config.png",
            combined,
        )
        self.assertIn(
            "{{CONFIG_HOME}}/theme-system/generated/icons/current/menu.setup.png",
            combined,
        )
        self.assertNotIn("{{HOME}}/.config", combined)
        self.assertNotIn("{{HOME}}/theme-system", combined)

    def test_legacy_home_source_template_is_normalized_not_double_config(self) -> None:
        tool = load_config_tool()
        rendered = tool.render_menus(self._index(tool), "{{HOME}}")
        combined = "\n".join(rendered.values())
        self.assertIn("{{CONFIG_HOME}}/theme-system", combined)
        self.assertNotIn("{{HOME}}/.config", combined)
        self.assertNotIn("{{CONFIG_HOME}}/.config", combined)

    def test_live_menus_use_resolved_config_home(self) -> None:
        for config_home in (Path("/home/test/.config"), Path("/tmp/znertia-xdg")):
            with self.subTest(config_home=config_home):
                tool = load_config_tool()
                rendered = tool.render_menus(self._index(tool), str(config_home))
                combined = "\n".join(rendered.values())
                self.assertIn(
                    (config_home / "theme-system/generated/icons/current").as_posix(),
                    combined,
                )
                if config_home != Path("/home/test/.config"):
                    self.assertNotIn(
                        (Path("/home/test") / ".config").as_posix() + "/theme-system",
                        combined,
                    )

    def test_render_menus_is_deterministic(self) -> None:
        tool = load_config_tool()
        index = self._index(tool)
        first = tool.render_menus(index, "{{CONFIG_HOME}}")
        second = tool.render_menus(index, "{{CONFIG_HOME}}")
        self.assertEqual(first, second)

    def test_cli_accepts_config_home_template_alias_and_legacy_option(self) -> None:
        tool = load_config_tool()
        parser = tool.build_parser()
        for flag in ("--home-template", "--config-home-template"):
            args = parser.parse_args(
                ["menus", "--output", "x", flag, "{{CONFIG_HOME}}"]
            )
            self.assertEqual(args.home_template, "{{CONFIG_HOME}}")

    def test_committed_menus_match_regenerated_config_home_output(self) -> None:
        # The repository consistency test checks committed output; this test
        # checks that canonical CONFIG_HOME output itself contains no legacy
        # home-rooted icon convention.
        tool = load_config_tool()
        rendered = tool.render_menus(self._index(tool), "{{CONFIG_HOME}}")
        self.assertFalse(any("{{HOME}}/.config" in text for text in rendered.values()))


if __name__ == "__main__":
    unittest.main()
