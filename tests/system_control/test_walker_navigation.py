from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MENUS_ROOT = REPO_ROOT / "src" / "elephant" / "menus"
MENU_TEMPLATES = REPO_ROOT / "src" / "theme-system" / "templates" / "elephant"
WALKER_CONFIG = REPO_ROOT / "src" / "walker" / "config.toml"
KEYBINDINGS = REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "keybindings.conf"
SYSTEM_CONTROL_BIN = REPO_ROOT / "src" / "system-control" / "bin"


def load_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def menu_documents() -> dict[str, dict]:
    """Return source menus plus the generated selector menu contracts."""

    menus: dict[str, dict] = {}
    for path in sorted(MENUS_ROOT.glob("*.toml")):
        document = load_toml(path)
        menus[document["name"]] = document

    # Font and wallpaper entries are generated dynamically, but their menu
    # names and parents are fixed in the templates and participate in Escape.
    for path in sorted(MENU_TEMPLATES.glob("*.toml.template")):
        text = path.read_text(encoding="utf-8")
        name_match = re.search(r'(?m)^name = "([^"]+)"$', text)
        if name_match is None:
            continue
        parent_match = re.search(r'(?m)^parent = "([^"]+)"$', text)
        menus[name_match.group(1)] = {
            "name": name_match.group(1),
            "parent": parent_match.group(1) if parent_match else "",
            "entries": [],
        }

    return menus


class ElephantMenuNavigationTests(unittest.TestCase):
    def test_every_forward_submenu_target_has_the_source_as_parent(self) -> None:
        menus = menu_documents()
        for name, document in menus.items():
            ancestors = set()
            parent = document.get("parent", "")
            while parent:
                ancestors.add(parent)
                parent = menus.get(parent, {}).get("parent", "")

            for entry in document.get("entries", []):
                target = entry.get("submenu")
                if not target or target.startswith("dmenu:"):
                    continue
                with self.subTest(menu=name, entry=entry.get("text"), target=target):
                    self.assertIn(target, menus)
                    # Confirmation menus use a native submenu link for their
                    # Cancel action too. An ancestor target is already a back
                    # link, not a new child in the navigation hierarchy.
                    if target in ancestors:
                        continue
                    self.assertEqual(menus[target].get("parent", ""), name)

    def test_every_parented_menu_has_a_native_escape_back_binding(self) -> None:
        actions = load_toml(WALKER_CONFIG)["providers"]["actions"]
        for name, document in menu_documents().items():
            if not document.get("parent"):
                continue
            provider = f"menus:{name}"
            with self.subTest(provider=provider):
                bindings = actions.get(provider, [])
                self.assertTrue(
                    any(
                        binding.get("action") == "menus:parent"
                        and binding.get("bind") == "Escape"
                        and binding.get("after") == "Nothing"
                        for binding in bindings
                    ),
                    f"{provider} must handle Escape with menus:parent",
                )

    def test_hyprland_only_binds_escape_inside_the_launcher_submap(self) -> None:
        source = KEYBINDINGS.read_text(encoding="utf-8")
        in_launcher_submap = False
        escape_binds: list[str] = []
        for raw_line in source.splitlines():
            line = raw_line.strip()
            if line == "submap = walker-launcher":
                in_launcher_submap = True
                continue
            if line == "submap = reset":
                in_launcher_submap = False
                continue
            if line.startswith("bind") and ", Escape," in line:
                self.assertTrue(
                    in_launcher_submap,
                    f"Escape must not be globally bound outside walker-launcher: {line}",
                )
                escape_binds.append(line)

        self.assertEqual(
            escape_binds, ["bind = , Escape, exec, $launcherEscape"]
        )
        self.assertNotIn("bindn = , Escape", source)

    def test_style_entries_never_switch_providers_through_action_scripts(self) -> None:
        style = menu_documents()["control-style"]
        links = {
            entry["text"]: entry.get("submenu")
            for entry in style.get("entries", [])
        }
        self.assertEqual(
            links,
            {
                "Themes": "theme-selector",
                "Font": "font-selector",
                "Wallpapers": "theme-system-wallpapers",
            },
        )


class WalkerProviderSwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory(prefix="znertia-walker-")
        self.root = Path(self.tempdir.name)
        self.home = self.root / "home"
        self.config_home = self.home / ".config"
        self.runtime = self.root / "runtime"
        self.fake_bin = self.root / "bin"
        self.config_home.mkdir(parents=True)
        self.runtime.mkdir()
        self.fake_bin.mkdir()
        self.calls = self.root / "calls"
        self.hypr_calls = self.root / "hyprcalls"
        self.visible = self.root / "visible"

        self._write_executable(
            "walker",
            """#!/bin/sh
printf 'walker %s\\n' "$*" >>"$CALL_LOG"
if [ "${1:-}" = -q ]; then
    : >"$WALKER_VISIBLE"
else
    printf 'walker\\n' >"$WALKER_VISIBLE"
fi
""",
        )
        self._write_executable(
            "elephant",
            """#!/bin/sh
printf 'elephant %s\\n' "$*" >>"$CALL_LOG"
exit "${ELEPHANT_MENU_RC:-0}"
""",
        )
        self._write_executable(
            "hyprctl",
            """#!/bin/sh
printf 'hyprctl %s\\n' "$*" >>"$HYPR_CALL_LOG"
if [ "${1:-}" = -j ] && [ "${2:-}" = layers ]; then
    if [ -s "$WALKER_VISIBLE" ]; then
        printf '{"namespace": "walker"}\\n'
    else
        printf '{}\\n'
    fi
fi
exit 0
""",
        )

        self.env = dict(os.environ)
        self.env.update(
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.config_home),
                "XDG_RUNTIME_DIR": str(self.runtime),
                "PATH": f"{self.fake_bin}:/usr/local/bin:/usr/bin:/bin",
                "CALL_LOG": str(self.calls),
                "HYPR_CALL_LOG": str(self.hypr_calls),
                "WALKER_VISIBLE": str(self.visible),
            }
        )

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _write_executable(self, name: str, content: str) -> None:
        path = self.fake_bin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def _run_opener(self, name: str, *, visible: bool) -> list[str]:
        self.calls.write_text("", encoding="utf-8")
        self.hypr_calls.write_text("", encoding="utf-8")
        self.visible.write_text("walker\n" if visible else "", encoding="utf-8")
        subprocess.run(
            [str(SYSTEM_CONTROL_BIN / name)],
            env=self.env,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_external_openers_close_and_drain_before_opening(self) -> None:
        providers = {
            "open-control-center": "menus:control-center",
            "open-theme-selector": "menus:theme-selector",
            "open-font-selector": "menus:font-selector",
            "open-wallpaper-selector": "menus:theme-system-wallpapers",
        }
        for script, provider in providers.items():
            with self.subTest(script=script):
                calls = self._run_opener(script, visible=True)
                self.assertEqual(calls[0], "walker -q")
                self.assertGreaterEqual(len(calls), 2)
                self.assertTrue(calls[1].startswith(f"walker --provider {provider} "))

    def test_external_opener_does_not_send_close_when_already_hidden(self) -> None:
        calls = self._run_opener("open-control-center", visible=False)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("walker --provider menus:control-center "))
        self.assertNotIn("walker -q", calls)

    def test_launcher_arms_escape_only_after_old_walker_is_closed(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "open-launcher").read_text(encoding="utf-8")
        close = script.index("close_walker")
        submap = script.index("hyprctl dispatch submap walker-launcher")
        watcher = script.index('"$SCRIPT_DIR/walker-submap-watcher"')
        provider = script.index("exec walker --provider desktopapplications")
        self.assertLess(close, submap)
        self.assertLess(submap, watcher)
        self.assertLess(watcher, provider)
        self.assertIn('"$SCRIPT_DIR/walker-submap-watcher" "$launch_token"', script)
        self.assertIn("WALKER_LAUNCH_TOKEN_FILE", script)

    def test_launcher_watcher_does_not_disarm_a_superseded_launcher(self) -> None:
        state_dir = self.runtime / "system-control-walker"
        state_dir.mkdir()
        (state_dir / "mode").write_text("launcher 1\n", encoding="utf-8")
        token_file = state_dir / "launcher-token"
        token_file.write_text("new-token\n", encoding="utf-8")
        self.calls.write_text("", encoding="utf-8")
        self.hypr_calls.write_text("", encoding="utf-8")
        self.visible.write_text("walker\n", encoding="utf-8")

        completed = subprocess.run(
            [str(SYSTEM_CONTROL_BIN / "walker-submap-watcher"), "old-token"],
            env=self.env,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=5,
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(self.hypr_calls.read_text(encoding="utf-8"), "")
        self.assertEqual(token_file.read_text(encoding="utf-8"), "new-token\n")

    def test_launcher_watcher_resets_submap_when_its_launcher_closes(self) -> None:
        state_dir = self.runtime / "system-control-walker"
        state_dir.mkdir()
        (state_dir / "mode").write_text("launcher 1\n", encoding="utf-8")
        (state_dir / "launcher-token").write_text("token-1\n", encoding="utf-8")
        self.calls.write_text("", encoding="utf-8")
        self.hypr_calls.write_text("", encoding="utf-8")
        self.visible.write_text("walker\n", encoding="utf-8")

        watcher = subprocess.Popen(
            [str(SYSTEM_CONTROL_BIN / "walker-submap-watcher"), "token-1"],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            time.sleep(0.15)
            self.assertIsNone(watcher.poll())
            self.visible.write_text("", encoding="utf-8")
            self.assertEqual(watcher.wait(timeout=5), 0)
        finally:
            if watcher.poll() is None:
                watcher.kill()
                watcher.wait(timeout=5)

        lines = self.hypr_calls.read_text(encoding="utf-8").splitlines()
        self.assertIn("hyprctl dispatch submap reset", lines)

    def test_other_direct_openers_close_before_exec(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "open-power-profiles").read_text(
            encoding="utf-8"
        )
        self.assertLess(
            script.index("close_walker"),
            script.index("exec walker --provider menus:control-power-profiles"),
        )

    def test_launcher_escape_cleanly_closes_before_opening_control_center(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "launcher-escape").read_text(encoding="utf-8")
        close = script.index("close_walker")
        reset = script.index("hyprctl dispatch submap reset", close)
        opener = script.index('exec "$SCRIPT_DIR/open-control-center"')
        self.assertLess(close, reset)
        self.assertLess(reset, opener)
        self.assertNotIn("walker --provider", script)
        self.assertNotIn("elephant menu control-center", script)
        self.assertIn('rm -f "$WALKER_LAUNCH_TOKEN_FILE"', script)

        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        mode = mode_dir / "mode"
        mode.write_text("launcher 1\n", encoding="utf-8")
        token = mode_dir / "launcher-token"
        token.write_text("old-token\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=True)

        self.assertEqual(calls[0], "walker -q")
        self.assertTrue(calls[-1].startswith("walker --provider menus:control-center "))
        self.assertNotIn("elephant menu control-center", calls)
        self.assertTrue(mode.read_text(encoding="utf-8").startswith("control-center "))
        self.assertFalse(token.exists())
        self.assertIn(
            "hyprctl dispatch submap reset",
            self.hypr_calls.read_text(encoding="utf-8").splitlines(),
        )

    def test_launcher_escape_uses_existing_clean_opener(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "launcher-escape").read_text(encoding="utf-8")
        self.assertIn('exec "$SCRIPT_DIR/open-control-center"', script)
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        (mode_dir / "mode").write_text("launcher 1\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=True)
        self.assertEqual(calls[0], "walker -q")
        self.assertTrue(calls[-1].startswith("walker --provider menus:control-center "))
        self.assertRegex(calls[-1], r"--placeholder System Control")
        self.assertRegex(calls[-1], r"--width 460 --height 460")

    def test_launcher_escape_ignores_hidden_stale_launcher_state(self) -> None:
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        (mode_dir / "mode").write_text("launcher 1\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=False)

        self.assertEqual(calls, [])
        self.assertIn(
            "hyprctl dispatch submap reset",
            self.hypr_calls.read_text(encoding="utf-8").splitlines(),
        )

    def test_launcher_escape_clears_stale_submap_outside_launcher_mode(self) -> None:
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        (mode_dir / "mode").write_text("control-center 1\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=True)

        self.assertEqual(calls, [])
        self.assertIn(
            "hyprctl dispatch submap reset",
            self.hypr_calls.read_text(encoding="utf-8").splitlines(),
        )


if __name__ == "__main__":
    unittest.main()
