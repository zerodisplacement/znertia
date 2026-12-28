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

    def test_escape_uses_top_level_close_not_async_menu_transitions(self) -> None:
        config = load_toml(WALKER_CONFIG)
        self.assertIn("Escape", config["keybinds"]["close"])
        actions = config["providers"]["actions"]
        for name, bindings in actions.items():
            for binding in bindings:
                if binding.get("unset") is True:
                    continue
                with self.subTest(provider=name, binding=binding):
                    self.assertNotEqual(binding.get("action"), "menus:parent")
                    self.assertNotEqual(binding.get("bind"), "Escape")

        # Walker merges bundled provider actions by action name and retains
        # unspecified defaults, so the bundled Escape -> menus:parent binding
        # must be explicitly unset or it silently returns during config merge.
        fallback = actions["fallback"]
        self.assertIn(
            {"action": "menus:parent", "unset": True},
            fallback,
        )

        bundled = {
            "menus:open": {
                "action": "menus:open",
                "label": "open",
                "after": "Nothing",
            },
            "menus:default": {
                "action": "menus:default",
                "label": "run",
                "after": "Close",
            },
            "menus:parent": {
                "action": "menus:parent",
                "label": "back",
                "bind": "Escape",
                "after": "Nothing",
            },
            "erase_history": {
                "action": "erase_history",
                "label": "clear hist",
                "bind": "ctrl h",
                "after": "AsyncReload",
            },
        }
        user = {binding["action"]: binding for binding in fallback}
        bundled.update(user)
        active_fallback = [
            binding
            for binding in bundled.values()
            if binding.get("unset") is not True
        ]
        self.assertFalse(
            any(
                binding.get("action") == "menus:parent"
                or binding.get("bind") == "Escape"
                for binding in active_fallback
            )
        )

    def test_submenus_rely_on_escape_without_back_entries(self) -> None:
        # Escape closes Walker cleanly at the provider level; adding Back
        # entries to every child menu was noisy and redundant.
        for name, document in menu_documents().items():
            if not document.get("parent"):
                continue
            with self.subTest(menu=name):
                entries = document.get("entries", [])
                self.assertFalse(
                    any(entry.get("text") == "Back" for entry in entries),
                    f"{name} must not expose redundant Back entry",
                )
                # Confirmation dialogs keep their explicit Cancel choice; all
                # other parented menus have no cancel/back submenu link.
                if not name.startswith("control-confirm-"):
                    self.assertFalse(
                        any(entry.get("text") == "Cancel" for entry in entries),
                        f"{name} must not expose redundant Cancel entry",
                    )
        for path in sorted(MENU_TEMPLATES.glob("*.toml.template")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(template=path.name):
                self.assertNotIn('text = "Back"', text)
                self.assertNotIn('submenu = "control-style"', text)

    def test_walker_layer_has_instant_animations_disabled(self) -> None:
        appearance = (
            REPO_ROOT
            / "src"
            / "znertia"
            / "config"
            / "hyprland"
            / "appearance.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("layerrule = no_anim on, match:namespace walker", appearance)
        self.assertIn("layerrule = blur on, ignore_alpha 0, match:namespace walker", appearance)

    def test_walker_clean_item_layouts_cover_apps_and_menus(self) -> None:
        items = REPO_ROOT / "src" / "walker" / "items"
        providers = {"desktopapplications", "providerlist"}
        for name, document in menu_documents().items():
            if not document.get("parent") and name == "control-center":
                providers.add("menus:control-center")
            elif document.get("parent"):
                providers.add(f"menus:{name}")
        # Selector menus are generated, but their provider names are fixed.
        providers.update(
            {"menus:theme-selector", "menus:font-selector", "menus:theme-system-wallpapers"}
        )
        for provider in sorted(providers):
            filename = f"item_{provider.replace(':', '-')}.xml"
            with self.subTest(provider=provider):
                path = items / filename
                self.assertTrue(path.is_file(), f"missing clean Walker item layout: {filename}")
                xml = path.read_text(encoding="utf-8")
                self.assertNotIn("ItemSubtext", xml)
                self.assertNotIn("item-subtext", xml)
                self.assertIn('id="ItemText"', xml)
                self.assertIn('id="ItemImage"', xml)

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


class WalkerWrapperConfigStampTests(unittest.TestCase):
    def test_service_start_records_config_stamp(self) -> None:
        with tempfile.TemporaryDirectory(prefix="znertia-walker-wrapper-") as tmp:
            root = Path(tmp)
            home = root / "home"
            config_home = home / ".config"
            runtime = root / "runtime"
            runtime.mkdir(parents=True)
            config = config_home / "walker" / "config.toml"
            config.parent.mkdir(parents=True)
            config.write_text('theme = "theme-system"\n', encoding="utf-8")

            runtime_bin = (
                home / ".local" / "share" / "walker-runtime" / "current" / "walker"
            )
            runtime_bin.parent.mkdir(parents=True)
            log = root / "walker.log"
            runtime_bin.write_text(
                "#!/bin/sh\n"
                'printf "%s\\n" "$*" >"$WALKER_LOG"\n',
                encoding="utf-8",
            )
            runtime_bin.chmod(0o755)

            wrapper = root / "walker"
            wrapper.write_text(
                (REPO_ROOT / "src" / "bin" / "walker.template")
                .read_text(encoding="utf-8")
                .replace("{{HOME}}", str(home)),
                encoding="utf-8",
            )
            wrapper.chmod(0o755)

            env = dict(os.environ)
            env.update(
                {
                    "HOME": str(home),
                    "XDG_CONFIG_HOME": str(config_home),
                    "XDG_RUNTIME_DIR": str(runtime),
                    "WALKER_LOG": str(log),
                }
            )
            subprocess.run(
                [str(wrapper), "--gapplication-service"],
                env=env,
                check=True,
                timeout=10,
            )
            self.assertEqual(
                log.read_text(encoding="utf-8").strip(),
                "--gapplication-service",
            )
            expected = subprocess.check_output(
                ["stat", "-c", "%Y:%Z:%s:%i", str(config)],
                text=True,
            ).strip()
            stamp = runtime / "znertia-walker-config.stamp"
            self.assertEqual(
                stamp.read_text(encoding="utf-8").strip(),
                expected,
            )


class GraphicalEnvTests(unittest.TestCase):
    def test_graphical_env_selects_active_hyprland_socket(self) -> None:
        import socket as socketmod

        with tempfile.TemporaryDirectory(prefix="znertia-graphical-env-") as tmp:
            root = Path(tmp)
            runtime = root / "runtime"
            runtime.mkdir()
            bind = root / "bin"
            bind.mkdir()
            sockets = []
            for name in ("wayland-0", "wayland-1"):
                sock = socketmod.socket(socketmod.AF_UNIX, socketmod.SOCK_STREAM)
                sock.bind(str(runtime / name))
                sockets.append(sock)
            try:
                hyprctl = bind / "hyprctl"
                hyprctl.write_text(
                    "#!/bin/sh\n"
                    "printf '%s\\n' '["
                    '{"instance":"old-cage","time":10,"wl_socket":"wayland-0"},'
                    '{"instance":"active-hypr","time":20,"wl_socket":"wayland-1"}'
                    "]'\n",
                    encoding="utf-8",
                )
                hyprctl.chmod(0o777)
                env = dict(os.environ)
                env["XDG_RUNTIME_DIR"] = str(runtime)
                env["PATH"] = f"{bind}:/usr/bin:/bin"
                result = subprocess.run(
                    [
                        "sh",
                        str(SYSTEM_CONTROL_BIN / "graphical-env"),
                        "--print",
                        "--timeout",
                        "0",
                    ],
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                output = result.stdout.splitlines()
                self.assertIn("export HYPRLAND_INSTANCE_SIGNATURE=active-hypr", output)
                self.assertIn("export WAYLAND_DISPLAY=wayland-1", output)
                launched = subprocess.run(
                    [
                        "sh",
                        str(SYSTEM_CONTROL_BIN / "graphical-env"),
                        "--timeout",
                        "0",
                        "sh",
                        "-c",
                        'printf "%s|%s" "$WAYLAND_DISPLAY" "$HYPRLAND_INSTANCE_SIGNATURE"',
                    ],
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
                self.assertEqual(launched.returncode, 0, launched.stderr)
                self.assertEqual(launched.stdout, "wayland-1|active-hypr")
            finally:
                for sock in sockets:
                    sock.close()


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

    def _run_script(self, name: str, *args: str, visible: bool) -> list[str]:
        self.calls.write_text("", encoding="utf-8")
        self.hypr_calls.write_text("", encoding="utf-8")
        self.visible.write_text("walker\n" if visible else "", encoding="utf-8")
        subprocess.run(
            [str(SYSTEM_CONTROL_BIN / name), *args],
            env=self.env,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        return self.calls.read_text(encoding="utf-8").splitlines()

    def _run_opener(self, name: str, *, visible: bool) -> list[str]:
        return self._run_script(name, visible=visible)

    def test_external_openers_switch_provider_in_place(self) -> None:
        providers = {
            "open-control-center": "menus:control-center",
            "open-theme-selector": "menus:theme-selector",
            "open-font-selector": "menus:font-selector",
            "open-wallpaper-selector": "menus:theme-system-wallpapers",
        }
        for script, provider in providers.items():
            with self.subTest(script=script):
                calls = self._run_opener(script, visible=True)
                self.assertEqual(len(calls), 1)
                self.assertTrue(calls[0].startswith(f"walker --provider {provider} "), calls)
                self.assertFalse(any(" -q" in call for call in calls))

    def test_external_opener_does_not_send_close_when_already_hidden(self) -> None:
        calls = self._run_opener("open-control-center", visible=False)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("walker --provider menus:control-center "))
        self.assertNotIn("walker -q", calls)

    def test_opener_restarts_active_walker_when_config_changed(self) -> None:
        config = self.config_home / "walker" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('theme = "theme-system"\n', encoding="utf-8")
        stamp = self.runtime / "znertia-walker-config.stamp"
        stamp.write_text("stale\n", encoding="utf-8")
        self._write_executable(
            "systemctl",
            """#!/bin/sh
printf 'systemctl %s\\n' "$*" >>"$CALL_LOG"
case "$*" in
    *try-restart*walker.service*)
        stat -c '%Y:%Z:%s:%i' "$TEST_CONFIG" >"$TEST_STAMP"
        ;;
esac
exit 0
""",
        )
        self._write_executable("busctl", "#!/bin/sh\nexit 0\n")
        self.env["TEST_CONFIG"] = str(config)
        self.env["TEST_STAMP"] = str(stamp)

        calls = self._run_opener("open-control-center", visible=True)
        self.assertEqual(
            calls[:2],
            [
                "systemctl --user is-active --quiet walker.service",
                "systemctl --user try-restart walker.service",
            ],
        )
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[2].startswith("walker --provider menus:control-center "))

        # The matching stamp from the restarted service skips the restart.
        again = self._run_opener("open-control-center", visible=True)
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0].startswith("walker --provider menus:control-center "))

    def test_all_walker_openers_check_config_freshness(self) -> None:
        self.assertIn(
            "ensure_walker_config_fresh",
            (SYSTEM_CONTROL_BIN / "open-launcher").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "ensure_walker_config_fresh",
            (SYSTEM_CONTROL_BIN / "open-power-profiles").read_text(encoding="utf-8"),
        )
        lib = (SYSTEM_CONTROL_BIN / "system-control-lib").read_text(encoding="utf-8")
        opener = lib.index("open_walker_provider()")
        self.assertIn(
            "ensure_walker_config_fresh",
            lib[opener:],
        )

    def test_launcher_switches_in_place_and_arms_menu_escape_after_visible(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "open-launcher").read_text(encoding="utf-8")
        self.assertNotIn("close_walker", script)
        token = script.index('"$WALKER_LAUNCH_TOKEN_FILE"')
        provider = script.index("walker --provider desktopapplications")
        visible = script.index("walker_is_visible", provider)
        submap = script.index("hyprctl dispatch submap walker-launcher", visible)
        watcher = script.index('"$SCRIPT_DIR/walker-submap-watcher"', submap)
        self.assertLess(token, provider)
        self.assertLess(provider, visible)
        self.assertLess(visible, submap)
        self.assertLess(submap, watcher)
        self.assertIn('"$SCRIPT_DIR/walker-submap-watcher" "$launch_token"', script)
        self.assertIn("WALKER_LAUNCH_TOKEN_FILE", script)
        self.assertNotIn("walker -q", script)
        self.assertIn("--from-menu) origin=launcher-menu", script)
        self.assertIn('[ "$origin" = launcher-menu ]', script)
        self.assertIn('[ "$(walker_mode)" = launcher-menu ]', script)

    def test_direct_super_space_launcher_does_not_arm_escape_submap(self) -> None:
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        calls = self._run_script("open-launcher", visible=False)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("walker --provider desktopapplications "))
        self.assertNotIn(
            "hyprctl dispatch submap walker-launcher",
            self.hypr_calls.read_text(encoding="utf-8").splitlines(),
        )
        self.assertFalse((mode_dir / "launcher-token").exists())
        self.assertTrue((mode_dir / "mode").read_text(encoding="utf-8").startswith("launcher "))

    def test_menu_entries_open_launcher_with_return_to_menu_origin(self) -> None:
        control_center = (MENUS_ROOT / "control-center.toml").read_text(encoding="utf-8")
        control_apps = (MENUS_ROOT / "control-apps.toml").read_text(encoding="utf-8")
        action = (SYSTEM_CONTROL_BIN / "control-center-action").read_text(encoding="utf-8")
        self.assertIn("open-launcher --from-menu", control_center)
        self.assertIn("open-launcher --from-menu", control_apps)
        self.assertIn('exec "$SCRIPT_DIR/open-launcher" --from-menu', action)

    def test_launcher_watcher_does_not_disarm_a_superseded_launcher(self) -> None:
        state_dir = self.runtime / "system-control-walker"
        state_dir.mkdir()
        (state_dir / "mode").write_text("launcher-menu 1\n", encoding="utf-8")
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
        (state_dir / "mode").write_text("launcher-menu 1\n", encoding="utf-8")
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

    def test_other_direct_openers_switch_in_place(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "open-power-profiles").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("close_walker", script)
        self.assertIn("walker --provider menus:control-power-profiles", script)

    def test_launcher_escape_switches_in_place_to_control_center(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "launcher-escape").read_text(encoding="utf-8")
        self.assertNotIn("close_walker", script)
        reset = script.index("hyprctl dispatch submap reset")
        opener = script.index(
            'open_walker_provider control-center menus:control-center "System Control"'
        )
        self.assertLess(reset, opener)
        self.assertNotIn("walker --provider", script)
        self.assertNotIn("elephant menu control-center", script)
        self.assertIn('rm -f "$WALKER_LAUNCH_TOKEN_FILE"', script)

        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        mode = mode_dir / "mode"
        mode.write_text("launcher-menu 1\n", encoding="utf-8")
        token = mode_dir / "launcher-token"
        token.write_text("old-token\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=True)

        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("walker --provider menus:control-center "))
        self.assertNotIn("elephant menu control-center", calls)
        self.assertFalse(any(" -q" in call for call in calls))
        self.assertTrue(mode.read_text(encoding="utf-8").startswith("control-center "))
        self.assertFalse(token.exists())
        self.assertIn(
            "hyprctl dispatch submap reset",
            self.hypr_calls.read_text(encoding="utf-8").splitlines(),
        )

    def test_super_k_opens_keybindings_walker_dmenu(self) -> None:
        keybindings = KEYBINDINGS.read_text(encoding="utf-8")
        self.assertIn(
            "bind = $mainMod, K, exec, $keybindings", keybindings
        )
        programs = (
            REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "programs.conf"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "$keybindings = {{CORE_HOME}}/system-control/bin/open-keybindings",
            programs,
        )
        script = SYSTEM_CONTROL_BIN / "open-keybindings"
        self.assertTrue(script.is_file())
        self.assertTrue(os.access(script, os.X_OK))
        text = script.read_text(encoding="utf-8")
        for fragment in (
            "walker --dmenu",
            "Keybindings",
            "Super + K",
            "Super + Space",
            "Super + Alt + Space",
            "Super + Ctrl + T",
            "Super + Q",
            "Super + 1...0",
            "Super + Shift + 1...0",
            "Print",
            "Shift + Print",
        ):
            self.assertIn(fragment, text)
        self.assertNotIn("'Escape'", text)
        self.assertNotIn("Close menu / return to System Control", text)
        self.assertNotIn("…", text)

    def test_launcher_escape_uses_existing_clean_opener(self) -> None:
        script = (SYSTEM_CONTROL_BIN / "launcher-escape").read_text(encoding="utf-8")
        self.assertIn(
            'open_walker_provider control-center menus:control-center "System Control"',
            script,
        )
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        (mode_dir / "mode").write_text("launcher-menu 1\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("walker --provider menus:control-center "))
        self.assertRegex(calls[0], r"--placeholder System Control")
        self.assertRegex(
            calls[-1],
            r"--width 340 --minwidth 320 --maxwidth 320 --height 540",
        )

    def test_launcher_escape_closes_direct_super_space_launcher_immediately(self) -> None:
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        (mode_dir / "launcher-token").write_text("token-1\n", encoding="utf-8")
        (mode_dir / "mode").write_text("launcher 1\n", encoding="utf-8")
        calls = self._run_opener("launcher-escape", visible=True)

        self.assertEqual(calls, ["walker -q"])
        self.assertFalse((mode_dir / "launcher-token").exists())
        self.assertIn(
            "hyprctl dispatch submap reset",
            self.hypr_calls.read_text(encoding="utf-8").splitlines(),
        )

    def test_launcher_escape_ignores_hidden_stale_launcher_state(self) -> None:
        mode_dir = self.runtime / "system-control-walker"
        mode_dir.mkdir()
        (mode_dir / "mode").write_text("launcher-menu 1\n", encoding="utf-8")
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
