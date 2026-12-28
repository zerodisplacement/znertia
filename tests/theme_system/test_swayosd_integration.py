"""SwayOSD integration contracts for volume, brightness, and lock-key OSDs."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
THEME_ROOT = REPO_ROOT / "src" / "theme-system"
UPSTREAM = REPO_ROOT / "bootstrap" / "upstream.toml"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
KEYBINDINGS = (
    REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "keybindings.conf"
)
WAYBAR_TEMPLATE = REPO_ROOT / "src" / "waybar" / "config.jsonc.template"
BRIGHTNESS_SCRIPT = REPO_ROOT / "src" / "hypr" / "brightness-control.sh"
SWAYOSD_CONFIG = REPO_ROOT / "src" / "swayosd" / "config.toml"
SWAYOSD_SERVICE = REPO_ROOT / "src" / "systemd" / "user" / "swayosd-server.service"


def load_engine(home: Path):
    root = home / ".local" / "share" / "znertia" / "theme-system"
    shutil.copytree(
        THEME_ROOT,
        root,
        ignore=shutil.ignore_patterns("__pycache__", "generated", "state", "backups"),
    )
    engine = root / "bin" / "theme-engine.py"
    with mock.patch.dict(
        os.environ,
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
        },
    ), mock.patch("pathlib.Path.home", return_value=home):
        spec = importlib.util.spec_from_file_location("theme_engine_swayosd_test", engine)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def load_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def rgba(hex_value: str, alpha: str) -> str:
    channels = [int(hex_value[i : i + 2], 16) for i in (1, 3, 5)]
    return f"rgba({channels[0]}, {channels[1]}, {channels[2]}, {alpha})"


class SwayOSDThemeTests(unittest.TestCase):
    def test_stylesheet_renders_for_both_themes_with_sharp_vertices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            for theme in ("nord", "everforest", "darknight"):
                with self.subTest(theme=theme):
                    rendered = module.render_all(theme)["swayosd/style.css"]
                    self.assertNotIn("{{", rendered)
                    for selector in (
                        "window#osd",
                        "window#osd #container",
                        "window#osd image",
                        "window#osd label",
                        "window#osd progressbar",
                        "window#osd trough",
                        "window#osd progress",
                    ):
                        self.assertIn(selector, rendered)
                    palette = module.load_palette(theme)["palette"]
                    self.assertIn(palette["accent"]["primary"], rendered)
                    self.assertIn(
                        f"background-color: {palette['background']['primary']};",
                        rendered,
                    )
                    self.assertIn(
                        f"border: 1px solid {palette['accent']['primary']};",
                        rendered,
                    )
                    self.assertNotIn("border-left:", rendered)
                    self.assertIn(
                        f"inset 0 0 2px {rgba(palette['accent']['primary'], '0.8')}",
                        rendered,
                    )
                    self.assertIn(
                        f"inset 0 0 12px {rgba(palette['accent']['primary'], '0.3')}",
                        rendered,
                    )
                    radii = [
                        value.strip()
                        for value in re.findall(
                            r"border-radius\s*:\s*([^;]+);", rendered
                        )
                    ]
                    self.assertTrue(radii)
                    self.assertEqual(set(radii), {"0"})

    def test_validator_rejects_rounded_swayosd_css(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            rendered = module.render_all("nord")["swayosd/style.css"]
            mixed = rendered.replace("border-radius: 0;", "border-radius: 8px;", 1)
            with self.assertRaises(module.ThemeError):
                module.validate_swayosd_css(mixed, "swayosd/style.css")

    def test_template_map_and_live_symlink_are_registered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            module = load_engine(home)
            self.assertEqual(
                module.TEMPLATE_MAP["swayosd/style.css"],
                "swayosd/style.css.template",
            )
            self.assertEqual(
                module.LIVE_SYMLINKS[home / ".config/swayosd/style.css"],
                module.GENERATED_ROOT / "swayosd/style.css",
            )

    def test_theme_and_font_apply_restart_swayosd(self) -> None:
        source = (THEME_ROOT / "bin" / "theme-engine.py").read_text(encoding="utf-8")
        self.assertIn('SWAYOSD_SERVICE = "swayosd-server.service"', source)
        self.assertIn('("swayosd", restart_swayosd)', source)
        self.assertGreaterEqual(source.count("restart_swayosd()"), 3)
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            with mock.patch.object(module, "systemctl_user") as systemctl:
                systemctl.side_effect = [
                    SimpleNamespace(returncode=0),
                    SimpleNamespace(returncode=0),
                ]
                module.restart_swayosd()
                systemctl.assert_any_call(
                    "restart", "swayosd-server.service", check=False, timeout=15
                )
            with mock.patch.object(module, "systemctl_user") as systemctl:
                systemctl.side_effect = [
                    SimpleNamespace(returncode=0),
                    SimpleNamespace(returncode=1, stderr="boom", stdout=""),
                ]
                with self.assertRaises(module.ThemeError):
                    module.restart_swayosd()


class SwayOSDIntegrationContractTests(unittest.TestCase):
    def test_server_config_is_deployed(self) -> None:
        data = load_toml(SWAYOSD_CONFIG)
        self.assertEqual(data["server"]["max_volume"], 100)
        self.assertTrue(data["server"]["show_percentage"])
        self.assertGreater(data["server"]["top_margin"], 0)
        self.assertLess(data["server"]["top_margin"], 1)

    def test_user_service_uses_graphical_env_wrapper(self) -> None:
        text = SWAYOSD_SERVICE.read_text(encoding="utf-8")
        self.assertIn(
            "ExecStart=%h/.local/share/znertia/system-control/bin/graphical-env /usr/bin/swayosd-server",
            text,
        )
        self.assertIn("WantedBy=default.target", text)
        self.assertIn("Restart=on-failure", text)

    def test_manifest_declares_swayosd_config_style_and_service(self) -> None:
        data = load_toml(MANIFEST)
        entries = data["paths"]
        by_live = {entry["live"]: entry for entry in entries}
        self.assertEqual(
            by_live["~/.config/swayosd/config.toml"]["repo"],
            "src/swayosd/config.toml",
        )
        style = by_live["~/.config/swayosd/style.css"]
        self.assertEqual(style["class"], "link")
        self.assertEqual(
            style["target"], "~/.local/share/znertia/theme-system/generated/swayosd/style.css"
        )
        self.assertEqual(
            by_live["~/.config/systemd/user/*.service"]["repo"],
            "src/systemd/user/",
        )

    def test_upstream_manifest_requires_swayosd(self) -> None:
        data = load_toml(UPSTREAM)
        self.assertIn("swayosd", data["apt"]["runtime"])
        self.assertIn("swayosd-client", data["commands"]["required"])

    def test_media_keys_use_swayosd_client_and_brightness_script(self) -> None:
        text = KEYBINDINGS.read_text(encoding="utf-8")
        self.assertIn(
            "bindl = , XF86AudioRaiseVolume, exec, swayosd-client --output-volume 5",
            text,
        )
        self.assertIn(
            "bindl = , XF86AudioLowerVolume, exec, swayosd-client --output-volume -5",
            text,
        )
        self.assertIn(
            "bindl = , XF86AudioMute, exec, swayosd-client --output-volume mute-toggle",
            text,
        )
        self.assertIn(
            "bindl = , XF86AudioMicMute, exec, swayosd-client --input-volume mute-toggle",
            text,
        )
        self.assertIn("brightness-control.sh up", text)
        self.assertIn("brightness-control.sh down", text)
        self.assertNotIn("wpctl set-volume", text)
        self.assertNotIn("wpctl set-mute", text)

    def test_waybar_audio_actions_use_swayosd_client(self) -> None:
        text = WAYBAR_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn(
            '"on-click-right": "swayosd-client --output-volume mute-toggle"', text
        )
        self.assertIn('"on-scroll-up": "swayosd-client --output-volume 5"', text)
        self.assertIn('"on-scroll-down": "swayosd-client --output-volume -5"', text)
        self.assertNotIn("wpctl set-mute", text)
        self.assertNotIn("wpctl set-volume", text)

    def test_swayosd_layer_skips_fade_animation_for_zero_delay(self) -> None:
        for path in (
            REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "appearance.conf",
        ):
            text = path.read_text(encoding="utf-8")
            self.assertIn(
                "layerrule = no_anim on, match:namespace swayosd", text
            )

    def test_brightness_script_uses_swayosd_progress_bar_with_logind_fallback(self) -> None:
        text = BRIGHTNESS_SCRIPT.read_text(encoding="utf-8")
        self.assertIn('swayosd-client --brightness="$swayosd_brightness"', text)
        self.assertIn("up) swayosd_brightness=raise ;;", text)
        self.assertIn("down) swayosd_brightness=lower ;;", text)
        self.assertIn(
            'swayosd-client --custom-message "Brightness ${percent}%"', text
        )
        self.assertIn("--custom-icon display-brightness-symbolic", text)
        self.assertIn("percent=$(( (target * 100 + max / 2) / max ))", text)
        swayosd = text.index("swayosd-client --brightness=")
        fallback = text.index("org.freedesktop.login1.Session SetBrightness")
        osd = text.index('show_osd "$percent"\n', fallback)
        self.assertLess(swayosd, fallback)
        self.assertGreater(osd, fallback)


if __name__ == "__main__":
    unittest.main()
