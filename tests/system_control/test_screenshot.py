from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-screenshot"
ACTION = REPO_ROOT / "src" / "system-control" / "bin" / "control-center-action"
STATUS = REPO_ROOT / "src" / "system-control" / "bin" / "control-center-status"
LIB = REPO_ROOT / "src" / "system-control" / "bin" / "system-control-lib"
TRIGGER_MENU = REPO_ROOT / "src" / "elephant" / "menus" / "control-trigger.toml"
SCREENSHOT_MENU = REPO_ROOT / "src" / "elephant" / "menus" / "control-screenshot.toml"
WALKER_CONFIG = REPO_ROOT / "src" / "walker" / "config.toml"
MENU_MAP = (
    REPO_ROOT
    / "src"
    / "theme-system"
    / "icons"
    / "adapters"
    / "walker"
    / "menu-map.toml"
)
KEYBINDINGS = REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "keybindings.conf"
WINDOWRULES = (
    REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "windowrules.conf"
)
UPSTREAM = REPO_ROOT / "bootstrap" / "upstream.toml"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
SATTY_WRAPPER = REPO_ROOT / "src" / "bin" / "satty.template"
MAKO_TEMPLATE = (
    REPO_ROOT / "src" / "theme-system" / "templates" / "mako" / "config.template"
)


def load_module():
    name = "znertia_screenshot_test"
    loader = importlib.machinery.SourceFileLoader(name, str(SCRIPT))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def load_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


class ScreenshotPathTests(unittest.TestCase):
    def test_publish_capture_avoids_files_and_symlinks(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            existing = directory / "screenshot-stamp-full.png"
            existing.write_bytes(b"keep-me")
            (directory / "screenshot-stamp-full-1.png").symlink_to(
                directory / "missing.png"
            )
            source = directory / "source.png"
            source.write_bytes(b"new-image")
            published = module.publish_capture(source, directory, "full", "stamp")
            self.assertEqual(published.name, "screenshot-stamp-full-2.png")
            self.assertEqual(existing.read_bytes(), b"keep-me")
            self.assertEqual(published.read_bytes(), b"new-image")
            self.assertFalse(source.exists())

    def test_candidate_names_include_mode_and_collision_index(self) -> None:
        module = load_module()
        self.assertEqual(
            module.candidate_name("window", "2026-01-02_03-04-05"),
            "screenshot-2026-01-02_03-04-05-window.png",
        )
        self.assertEqual(
            module.candidate_name("annotate", "2026-01-02_03-04-05", 3),
            "screenshot-2026-01-02_03-04-05-annotate-3.png",
        )


class WindowGeometryTests(unittest.TestCase):
    def test_parses_hyprland_activewindow_json(self) -> None:
        module = load_module()
        self.assertEqual(
            module.parse_window_geometry(
                '{"at": [12, 44], "size": [1896, 1024], "class": "foot"}'
            ),
            "12,44 1896x1024",
        )

    def test_accepts_negative_multi_monitor_coordinates(self) -> None:
        module = load_module()
        self.assertEqual(
            module.parse_window_geometry('{"at": [-1920, 0], "size": [1920, 1080]}'),
            "-1920,0 1920x1080",
        )

    def test_rejects_missing_or_invalid_window_payloads(self) -> None:
        module = load_module()
        for payload in (
            "",
            "{}",
            "[]",
            "not json",
            '{"at": [0, 0]}',
            '{"at": [0, 0], "size": [0, 100]}',
            '{"at": [0, 0], "size": [100, -1]}',
            '{"at": [0, 0], "size": [true, 100]}',
            '{"at": ["0", 0], "size": [100, 100]}',
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(module.parse_window_geometry(payload))


class ScreenshotCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory(prefix="znertia-screenshot-")
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.runtime = self.root / "runtime"
        self.home.mkdir()
        self.bin.mkdir()
        self.runtime.mkdir()
        self.calls_file = self.root / "calls"
        self.clipboard = self.root / "clipboard"
        self.shots = self.home / "Pictures" / "Screenshots"

        self._write_fakes()
        self.env = {
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "PATH": f"{self.bin}:/usr/local/bin:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "SCREENSHOT_CALLS": str(self.calls_file),
            "SCREENSHOT_CLIPBOARD": str(self.clipboard),
        }

    def _write_fakes(self) -> None:
        write_executable(
            self.bin / "grim",
            """#!/bin/sh
printf 'grim %s\\n' "$*" >>"$SCREENSHOT_CALLS"
geometry=
output=
while [ $# -gt 0 ]; do
    case "$1" in
        -g) geometry=${2:-}; shift 2 ;;
        *) output=$1; shift ;;
    esac
done
if [ "${FAKE_GRIM_FAIL:-0}" = 1 ]; then
    printf 'grim synthetic failure\\n' >&2
    exit 1
fi
printf 'PNGDATA:%s' "${geometry:-full}" >"$output"
""",
        )
        write_executable(
            self.bin / "slurp",
            """#!/bin/sh
printf 'slurp\\n' >>"$SCREENSHOT_CALLS"
if [ "${FAKE_SLURP_STDIN_PARSE:-0}" = 1 ]; then
    if IFS= read -r line; then
        printf 'invalid box format: %s\\n' "$line" >&2
        exit 1
    fi
fi
case "${FAKE_SLURP:-ok}" in
    cancel) printf 'selection cancelled\\n' >&2; exit 1 ;;
    empty) exit 0 ;;
    fail) printf 'invalid box format: screenshot-region\\n' >&2; exit 1 ;;
    wait)
        trap 'exit 0' TERM INT
        while :; do sleep 0.05; done ;;
    *) printf '%s\\n' "${FAKE_SLURP_GEOMETRY:-10,20 300x200}" ;;
esac
""",
        )
        write_executable(
            self.bin / "wl-copy",
            """#!/bin/sh
printf 'wl-copy %s\\n' "$*" >>"$SCREENSHOT_CALLS"
/bin/cat >"$SCREENSHOT_CLIPBOARD"
if [ "${FAKE_WLCOPY_FAIL:-0}" = 1 ]; then
    printf 'wl-copy synthetic failure\\n' >&2
    exit 1
fi
if [ "${FAKE_WLCOPY_DAEMON:-0}" = 1 ]; then
    (sleep 3) &
fi
exit 0
""",
        )
        write_executable(
            self.bin / "notify-send",
            """#!/bin/sh
printf 'notify %s\\n' "$*" >>"$SCREENSHOT_CALLS"
exit 0
""",
        )
        write_executable(
            self.bin / "hyprctl",
            """#!/bin/sh
printf 'hyprctl %s\\n' "$*" >>"$SCREENSHOT_CALLS"
if [ "${FAKE_HYPRCTL_FAIL:-0}" = 1 ]; then
    exit 1
fi
if [ "${1:-} ${2:-}" = "activewindow -j" ]; then
    if [ -n "${FAKE_HYPRCTL_JSON:-}" ]; then
        printf '%s\\n' "$FAKE_HYPRCTL_JSON"
    else
        printf '{}\\n'
    fi
    exit 0
fi
printf '{}\\n'
""",
        )
        write_executable(
            self.bin / "satty",
            """#!/bin/sh
printf 'satty %s\\n' "$*" >>"$SCREENSHOT_CALLS"
input=
output=
while [ $# -gt 0 ]; do
    case "$1" in
        --filename) input=${2:-}; shift 2 ;;
        --output-filename) output=${2:-}; shift 2 ;;
        *) shift ;;
    esac
done
case "${FAKE_SATTY:-save}" in
    cancel) exit 0 ;;
    fail) printf 'satty synthetic failure\\n' >&2; exit 1 ;;
esac
if [ ! -s "$input" ]; then
    printf 'satty: missing input\\n' >&2
    exit 1
fi
printf 'ANNOTATED' >"$output"
""",
        )

    def calls(self) -> list[str]:
        if not self.calls_file.exists():
            return []
        return self.calls_file.read_text(encoding="utf-8").splitlines()

    def run_shot(
        self,
        mode: str,
        *,
        extra_env: dict[str, str] | None = None,
        path: str | None = None,
        stdin_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = dict(self.env)
        env["ZNERTIA_SCREENSHOT_TIMESTAMP"] = "2026-12-21_10-00-00"
        if extra_env:
            env.update(extra_env)
        if path is not None:
            env["PATH"] = path
        return subprocess.run(
            [sys.executable, str(SCRIPT), mode],
            env=env,
            capture_output=True,
            text=True,
            input=stdin_text,
            check=False,
            timeout=20,
        )

    def saved_files(self) -> list[Path]:
        if not self.shots.exists():
            return []
        return sorted(self.shots.iterdir())

    def test_full_capture_saves_copies_and_notifies(self) -> None:
        result = self.run_shot("full")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        image = self.shots / "screenshot-2026-12-21_10-00-00-full.png"
        self.assertTrue(image.is_file())
        self.assertEqual(image.read_bytes(), b"PNGDATA:full")
        self.assertEqual(self.clipboard.read_bytes(), b"PNGDATA:full")

        calls = self.calls()
        grim_calls = [line for line in calls if line.startswith("grim ")]
        self.assertEqual(len(grim_calls), 1)
        self.assertNotIn(" -g ", grim_calls[0])
        self.assertTrue(any(line == "wl-copy --type image/png" for line in calls))
        notify = [line for line in calls if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        notify_index = next(
            index for index, line in enumerate(calls) if line.startswith("notify ")
        )
        clipboard_index = next(
            index
            for index, line in enumerate(calls)
            if line.startswith("wl-copy ")
        )
        self.assertLess(notify_index, clipboard_index)
        self.assertIn("--app-name=ZNERTIA", notify[0])
        self.assertIn("--icon=camera-photo", notify[0])
        self.assertTrue(
            notify[0].endswith("-- Screenshot saved ~/Pictures/Screenshots"),
            notify[0],
        )
        self.assertNotIn("clipboard", notify[0])

        log = (self.home / ".local/state/system-control/actions.log").read_text()
        self.assertIn("screenshot full: saved", log)
        self.assertIn("(clipboard yes)", log)

    def test_saved_notification_uses_themed_icon_when_present(self) -> None:
        config = self.root / "config"
        icon = (
            config
            / "theme-system"
            / "generated"
            / "icons"
            / "current"
            / "action.screenshot.png"
        )
        icon.parent.mkdir(parents=True)
        icon.write_bytes(b"themed-icon")
        result = self.run_shot(
            "full", extra_env={"XDG_CONFIG_HOME": str(config)}
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        notify = [line for line in self.calls() if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertIn(f"--icon={icon}", notify[0])
        self.assertTrue(
            notify[0].endswith("-- Screenshot saved ~/Pictures/Screenshots"),
            notify[0],
        )

    def test_region_capture_handles_multi_monitor_geometry(self) -> None:
        result = self.run_shot(
            "region",
            extra_env={"FAKE_SLURP_GEOMETRY": "-1920,0 3840x1080"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        image = self.shots / "screenshot-2026-12-21_10-00-00-region.png"
        self.assertTrue(image.is_file())
        self.assertEqual(image.read_bytes(), b"PNGDATA:-1920,0 3840x1080")
        calls = self.calls()
        self.assertTrue(any(line == "slurp" for line in calls))
        self.assertTrue(any("-g -1920,0 3840x1080" in line for line in calls if line.startswith("grim ")))

    def test_region_ignores_piped_menu_value_on_stdin(self) -> None:
        # Elephant pipes the selected entry's value to menu actions. slurp
        # treats non-TTY stdin as predefined boxes, which used to make menu
        # Select Region fail instantly while the Print shortcut worked.
        result = self.run_shot(
            "region",
            extra_env={"FAKE_SLURP_STDIN_PARSE": "1"},
            stdin_text="screenshot-region\n",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        image = self.shots / "screenshot-2026-12-21_10-00-00-region.png"
        self.assertTrue(image.is_file())
        self.assertEqual(image.read_bytes(), b"PNGDATA:10,20 300x200")
        notify = [line for line in self.calls() if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertTrue(
            notify[0].endswith("-- Screenshot saved ~/Pictures/Screenshots"),
            notify[0],
        )

    def test_region_slurp_error_is_reported_as_failure(self) -> None:
        result = self.run_shot("region", extra_env={"FAKE_SLURP": "fail"})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.saved_files(), [])
        calls = self.calls()
        self.assertFalse(any(line.startswith("grim ") for line in calls))
        notify = [line for line in calls if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertIn("Screenshot failed", notify[0])
        self.assertIn("invalid box format", notify[0])
        log = (self.home / ".local/state/system-control/actions.log").read_text()
        self.assertIn("screenshot region: failed (slurp failed:", log)

    def test_region_cancellation_saves_nothing_and_notifies(self) -> None:
        for mode in ("cancel", "empty"):
            with self.subTest(mode=mode):
                result = self.run_shot("region", extra_env={"FAKE_SLURP": mode})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.saved_files(), [])
                calls = self.calls()
                self.assertFalse(any(line.startswith("grim ") for line in calls))
                notify = [line for line in calls if line.startswith("notify ")]
                self.assertEqual(len(notify), 1)
                self.assertIn("Screenshot cancelled", notify[0])
                self.assertIn("No image was saved", notify[0])
                self.calls_file.unlink()
                if self.shots.exists():
                    for child in self.shots.iterdir():
                        child.unlink()

    def test_second_region_press_cancels_active_selector(self) -> None:
        env = dict(self.env)
        env["ZNERTIA_SCREENSHOT_TIMESTAMP"] = "2026-12-21_10-00-00"
        env["FAKE_SLURP"] = "wait"
        first = subprocess.Popen(
            [sys.executable, str(SCRIPT), "region"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(
            lambda: first.kill() if first.poll() is None else None
        )
        lock = self.runtime / f"znertia-screenshot-{os.getuid()}.lock"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if lock.is_file() and any(
                line == "slurp" for line in self.calls()
            ):
                break
            time.sleep(0.02)
        self.assertTrue(lock.is_file(), "first selector never created its lock")
        first_pid = json.loads(lock.read_text(encoding="utf-8"))["pid"]

        second = self.run_shot(
            "region", extra_env={"FAKE_SLURP": "wait"}
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(second.stdout, "")
        stdout, stderr = first.communicate(timeout=10)
        self.assertEqual(first.returncode, 0, stdout + stderr)
        self.assertFalse(lock.exists())

        calls = self.calls()
        self.assertEqual(calls.count("slurp"), 1)
        self.assertFalse(any(line.startswith("grim ") for line in calls))
        self.assertEqual(self.saved_files(), [])
        log = (self.home / ".local/state/system-control/actions.log").read_text()
        self.assertIn(f"screenshot region: cancelled by toggle", log)
        self.assertIn("screenshot region: cancelled", log)
        self.assertTrue(first_pid > 0)

        third = self.run_shot("region")
        self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
        self.assertEqual(self.calls().count("slurp"), 2)
        self.assertTrue(
            (
                self.shots
                / "screenshot-2026-12-21_10-00-00-region.png"
            ).is_file()
        )

    def test_window_capture_uses_focused_hyprland_window(self) -> None:
        result = self.run_shot(
            "window",
            extra_env={
                "FAKE_HYPRCTL_JSON": '{"at": [12, 44], "size": [1896, 1024]}'
            },
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        image = self.shots / "screenshot-2026-12-21_10-00-00-window.png"
        self.assertTrue(image.is_file())
        self.assertEqual(image.read_bytes(), b"PNGDATA:12,44 1896x1024")
        calls = self.calls()
        self.assertTrue(any(line == "hyprctl activewindow -j" for line in calls))
        self.assertTrue(any("-g 12,44 1896x1024" in line for line in calls if line.startswith("grim ")))

    def test_window_capture_unavailable_is_reported(self) -> None:
        for extra in (
            {"FAKE_HYPRCTL_JSON": "{}"},
            {"FAKE_HYPRCTL_FAIL": "1"},
        ):
            with self.subTest(extra=extra):
                result = self.run_shot("window", extra_env=extra)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(self.saved_files(), [])
                calls = self.calls()
                self.assertFalse(any(line.startswith("grim ") for line in calls))
                notify = [line for line in calls if line.startswith("notify ")]
                self.assertEqual(len(notify), 1)
                self.assertIn("Screenshot failed", notify[0])
                self.calls_file.unlink()

    def test_annotate_opens_satty_and_publishes_saved_output(self) -> None:
        result = self.run_shot(
            "annotate",
            extra_env={"FAKE_SLURP_GEOMETRY": "10,20 300x200"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        image = self.shots / "screenshot-2026-12-21_10-00-00-annotate.png"
        self.assertTrue(image.is_file())
        self.assertEqual(image.read_bytes(), b"ANNOTATED")
        self.assertEqual(self.clipboard.read_bytes(), b"ANNOTATED")
        self.assertEqual(
            sorted(path.name for path in self.saved_files()),
            ["screenshot-2026-12-21_10-00-00-annotate.png"],
        )
        calls = self.calls()
        satty = [line for line in calls if line.startswith("satty ")]
        self.assertEqual(len(satty), 1)
        for fragment in (
            "--filename",
            "--output-filename",
            "--early-exit save",
            "--actions-on-escape exit",
            "--disable-notifications",
        ):
            self.assertIn(fragment, satty[0])

    def test_annotate_cancellation_and_failure_leave_no_image(self) -> None:
        for mode, code, summary in (
            ("cancel", 0, "Screenshot cancelled"),
            ("fail", 1, "Screenshot failed"),
        ):
            with self.subTest(mode=mode):
                result = self.run_shot("annotate", extra_env={"FAKE_SATTY": mode})
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assertEqual(self.saved_files(), [])
                notify = [line for line in self.calls() if line.startswith("notify ")]
                self.assertEqual(len(notify), 1)
                self.assertIn(summary, notify[0])
                self.calls_file.unlink()

    def test_missing_dependencies_fail_gracefully(self) -> None:
        cases = (
            ("full", "grim", "grim is not installed"),
            ("region", "slurp", "slurp is not installed"),
            ("annotate", "satty", "satty is not installed"),
        )
        for mode, tool, message in cases:
            with self.subTest(tool=tool):
                fake = self.bin / tool
                stored = fake.read_bytes()
                fake.unlink()
                try:
                    result = self.run_shot(mode, path=str(self.bin))
                finally:
                    fake.write_bytes(stored)
                    fake.chmod(0o755)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(self.saved_files(), [])
                notify = [line for line in self.calls() if line.startswith("notify ")]
                self.assertEqual(len(notify), 1)
                self.assertIn("Screenshot failed", notify[0])
                self.assertIn(message, notify[0])
                self.calls_file.unlink()

    def test_clipboard_and_notification_are_best_effort(self) -> None:
        (self.bin / "wl-copy").unlink()
        result = self.run_shot("full", path=str(self.bin))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.shots / "screenshot-2026-12-21_10-00-00-full.png").is_file())
        notify = [line for line in self.calls() if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertTrue(
            notify[0].endswith("-- Screenshot saved ~/Pictures/Screenshots"),
            notify[0],
        )
        self.assertNotIn("clipboard", notify[0])
        log = (self.home / ".local/state/system-control/actions.log").read_text()
        self.assertIn("clipboard no: wl-copy is not installed", log)

    def test_log_background_wl_copy_owner_does_not_block(self) -> None:
        started = time.monotonic()
        result = self.run_shot("full", extra_env={"FAKE_WLCOPY_DAEMON": "1"})
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(elapsed, 1.5)
        log = (self.home / ".local/state/system-control/actions.log").read_text()
        self.assertIn("(clipboard yes)", log)

    def test_wl_copy_failure_keeps_saved_screenshot(self) -> None:
        result = self.run_shot("full", extra_env={"FAKE_WLCOPY_FAIL": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.shots / "screenshot-2026-12-21_10-00-00-full.png").is_file())
        notify = [line for line in self.calls() if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertTrue(
            notify[0].endswith("-- Screenshot saved ~/Pictures/Screenshots"),
            notify[0],
        )
        self.assertNotIn("clipboard", notify[0])
        log = (self.home / ".local/state/system-control/actions.log").read_text()
        self.assertIn("clipboard no: wl-copy failed: wl-copy synthetic failure", log)

    def test_missing_notify_send_does_not_block_capture(self) -> None:
        (self.bin / "notify-send").unlink()
        result = self.run_shot("full", path=str(self.bin))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.shots / "screenshot-2026-12-21_10-00-00-full.png").is_file())

    def test_grim_failure_leaves_no_broken_file(self) -> None:
        result = self.run_shot("full", extra_env={"FAKE_GRIM_FAIL": "1"})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.saved_files(), [])
        notify = [line for line in self.calls() if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertIn("grim failed", notify[0])

    def test_existing_screenshots_are_never_overwritten(self) -> None:
        self.shots.mkdir(parents=True)
        existing = self.shots / "screenshot-2026-12-21_10-00-00-full.png"
        existing.write_bytes(b"older-capture")
        first = self.run_shot("full")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(existing.read_bytes(), b"older-capture")
        second = self.run_shot("full")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        names = sorted(path.name for path in self.saved_files())
        self.assertEqual(
            names,
            [
                "screenshot-2026-12-21_10-00-00-full-1.png",
                "screenshot-2026-12-21_10-00-00-full-2.png",
                "screenshot-2026-12-21_10-00-00-full.png",
            ],
        )

    def test_custom_screenshot_directory_override(self) -> None:
        custom = self.root / "custom-shots"
        result = self.run_shot(
            "full", extra_env={"ZNERTIA_SCREENSHOT_DIR": str(custom)}
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((custom / "screenshot-2026-12-21_10-00-00-full.png").is_file())
        self.assertFalse(self.shots.exists())
        notify = [line for line in self.calls() if line.startswith("notify ")]
        self.assertEqual(len(notify), 1)
        self.assertTrue(
            notify[0].endswith(f"-- Screenshot saved {custom}"), notify[0]
        )


class ScreenshotIntegrationTests(unittest.TestCase):
    def test_system_control_action_delegates_to_central_command(self) -> None:
        source = ACTION.read_text(encoding="utf-8")
        self.assertNotIn("wl-copy", source)
        self.assertNotIn("slurp", source)
        self.assertNotIn("grim", source)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config = root / "config"
            bin_dir = config / ".." / "share" / "znertia" / "system-control" / "bin"
            home.mkdir()
            bin_dir.mkdir(parents=True)
            shutil.copy2(ACTION, bin_dir / "control-center-action")
            shutil.copy2(LIB, bin_dir / "system-control-lib")
            write_executable(
                bin_dir / "znertia-screenshot",
                """#!/bin/sh
printf '%s\\n' "$*" >"$HOME/dispatched"
""",
            )
            env = {
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(config),
                "PATH": "/usr/bin:/bin",
                "LANG": "C.UTF-8",
            }
            for action, mode in (
                ("screenshot-full", "full"),
                ("screenshot-region", "region"),
                ("screenshot-window", "window"),
                ("screenshot-annotate", "annotate"),
            ):
                with self.subTest(action=action):
                    result = subprocess.run(
                        [str(bin_dir / "control-center-action"), action],
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(
                        (home / "dispatched").read_text(encoding="utf-8").strip(),
                        mode,
                    )

    def test_menu_screenshot_closes_walker_before_capture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config = root / "config"
            bin_dir = config / ".." / "share" / "znertia" / "system-control" / "bin"
            fake_bin = root / "bin"
            home.mkdir()
            bin_dir.mkdir(parents=True)
            fake_bin.mkdir()
            calls = root / "calls"
            visible = root / "visible"
            shutil.copy2(ACTION, bin_dir / "control-center-action")
            shutil.copy2(LIB, bin_dir / "system-control-lib")
            write_executable(
                bin_dir / "znertia-screenshot",
                """#!/bin/sh
printf 'screenshot %s\\n' "$*" >>"$CALL_LOG"
if IFS= read -r line; then
    printf 'stdin %s\\n' "$line" >>"$CALL_LOG"
fi
""",
            )
            write_executable(
                fake_bin / "walker",
                """#!/bin/sh
printf 'walker %s\\n' "$*" >>"$CALL_LOG"
if [ "${1:-}" = -q ]; then
    : >"$WALKER_VISIBLE"
fi
""",
            )
            write_executable(
                fake_bin / "hyprctl",
                """#!/bin/sh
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
            env = {
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(config),
                "XDG_RUNTIME_DIR": str(root / "runtime"),
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "CALL_LOG": str(calls),
                "WALKER_VISIBLE": str(visible),
            }
            for action, mode in (
                ("screenshot-full", "full"),
                ("screenshot-region", "region"),
            ):
                with self.subTest(action=action):
                    calls.write_text("", encoding="utf-8")
                    visible.write_text("walker\n", encoding="utf-8")
                    result = subprocess.run(
                        [str(bin_dir / "control-center-action"), action],
                        env=env,
                        input="screenshot-region\n",
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    lines = calls.read_text(encoding="utf-8").splitlines()
                    self.assertEqual(lines[0], "walker -q")
                    self.assertEqual(lines[-1], f"screenshot {mode}")
                    self.assertFalse(
                        any(line.startswith("stdin ") for line in lines), lines
                    )

    def test_trigger_menu_has_one_screenshot_submenu_and_no_recorder(self) -> None:
        menu = load_toml(TRIGGER_MENU)
        self.assertEqual(menu["parent"], "control-center")
        entries = {entry["text"]: entry for entry in menu["entries"]}
        self.assertEqual(
            set(entries),
            {"Night Light", "Screenshot", "Wi-Fi", "Bluetooth", "Audio"},
        )
        screenshot = entries["Screenshot"]
        self.assertEqual(screenshot["submenu"], "control-screenshot")
        self.assertEqual(screenshot["value"], "control-screenshot")
        for text, value in (
            ("Wi-Fi", "wifi"),
            ("Bluetooth", "bluetooth"),
            ("Audio", "audio"),
        ):
            with self.subTest(entry=text):
                entry = entries[text]
                self.assertEqual(entry["value"], value)
                self.assertEqual(
                    entry["actions"]["menus:default"],
                    "{{CORE_HOME}}/system-control/bin/control-center-action "
                    + value,
                )
                self.assertNotIn("submenu", entry)

        self.assertNotIn(
            "Screen recording",
            TRIGGER_MENU.read_text(encoding="utf-8"),
        )
        action_text = ACTION.read_text(encoding="utf-8")
        status_text = STATUS.read_text(encoding="utf-8")
        self.assertNotIn("screen-record", action_text)
        self.assertNotIn("recorder", status_text)

    def test_screenshot_submenu_and_walker_icon_map_cover_all_entries(self) -> None:
        menu = load_toml(SCREENSHOT_MENU)
        self.assertEqual(menu["parent"], "control-trigger")
        entries = {entry["text"]: entry for entry in menu["entries"]}
        expected = {
            "Full Screen": (
                "screenshot-full",
                "screenshot-full",
            ),
            "Select Region": (
                "screenshot-region",
                "screenshot-region",
            ),
        }
        self.assertEqual(set(entries), set(expected))
        for text, (value, action_suffix) in expected.items():
            with self.subTest(entry=text):
                entry = entries[text]
                self.assertEqual(entry["value"], value)
                self.assertEqual(
                    entry["actions"]["menus:default"],
                    "{{CORE_HOME}}/system-control/bin/control-center-action "
                    + action_suffix,
                )
                self.assertNotIn("async", entry)

        mapping = load_toml(MENU_MAP)
        specs = {
            item["file"]: item
            for item in mapping["menus"]
            if item["file"] in ("control-trigger.toml", "control-screenshot.toml")
        }
        self.assertEqual(
            set(specs), {"control-trigger.toml", "control-screenshot.toml"}
        )
        trigger = load_toml(TRIGGER_MENU)
        trigger_map = {
            entry["text"]: entry["icon"] for entry in specs["control-trigger.toml"]["entries"]
        }
        self.assertEqual(
            set(trigger_map), {entry["text"] for entry in trigger["entries"]}
        )
        for text in ("Night Light", "Screenshot"):
            self.assertEqual(trigger_map[text], "action.screenshot" if text == "Screenshot" else "action.night-light")
        mapped = {
            entry["text"]: entry["icon"]
            for entry in specs["control-screenshot.toml"]["entries"]
        }
        self.assertEqual(set(mapped), set(entries))
        for text in expected:
            self.assertEqual(mapped[text], "action.screenshot")

        walker = load_toml(WALKER_CONFIG)
        self.assertIn("menus:control-screenshot", walker["placeholders"])
        self.assertIn("Escape", walker["keybinds"]["close"])
        self.assertNotIn(
            "menus:control-screenshot", walker["providers"]["actions"]
        )

    def test_keybindings_use_the_unified_command(self) -> None:
        text = KEYBINDINGS.read_text(encoding="utf-8")
        self.assertIn(
            "bind = , Print, exec, {{CORE_HOME}}/system-control/bin/znertia-screenshot region",
            text,
        )
        self.assertIn(
            "bind = SHIFT, Print, exec, {{CORE_HOME}}/system-control/bin/znertia-screenshot full",
            text,
        )
        self.assertIn(
            "bind = CTRL SHIFT, S, exec, {{CORE_HOME}}/system-control/bin/znertia-screenshot region",
            text,
        )
        self.assertNotIn("grim", text)
        self.assertNotIn("slurp", text)

    def test_mako_template_styles_znertia_notifications(self) -> None:
        template = MAKO_TEMPLATE.read_text(encoding="utf-8")
        for section in (
            "[app-name=ZNERTIA]",
            '[app-name=ZNERTIA summary="Screenshot saved"]',
            '[app-name=ZNERTIA summary="Screenshot cancelled"]',
            '[app-name=ZNERTIA summary="Screenshot failed"]',
        ):
            with self.subTest(section=section):
                self.assertIn(section, template)
        for option in (
            "background-color={{ palette.surface.primary }}ff",
            "text-color={{ palette.foreground.primary }}ff",
            "border-size=2",
            "border-color={{ palette.status.success }}ff",
            "border-color={{ palette.border.inactive }}ff",
            "border-color={{ palette.status.error }}ff",
            "border-radius=0",
            "icon-border-radius=0",
            "max-icon-size=44",
        ):
            with self.subTest(option=option):
                self.assertIn(option, template)

    def test_status_reports_availability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            dirname = shutil.which("dirname") or "/usr/bin/dirname"
            (bin_dir / "dirname").symlink_to(dirname)
            for name in ("grim", "slurp", "wl-copy", "satty"):
                write_executable(bin_dir / name, "#!/bin/sh\nexit 0\n")
            env = {"HOME": str(root), "PATH": str(bin_dir), "LANG": "C.UTF-8"}
            available = subprocess.run(
                ["/bin/sh", str(STATUS), "screenshot"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(available.returncode, 0, available.stderr)
            self.assertIn("Screenshot - available", available.stdout)
            self.assertNotIn("(", available.stdout)
            self.assertNotIn("grim + slurp", available.stdout)

            (bin_dir / "wl-copy").unlink()
            degraded = subprocess.run(
                ["/bin/sh", str(STATUS), "screenshot"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertIn("Screenshot - unavailable", degraded.stdout)
            self.assertIn("wl-copy", degraded.stdout)

            annotate = subprocess.run(
                ["/bin/sh", str(STATUS), "screenshot-annotate"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(annotate.returncode, 0, annotate.stderr)
            self.assertIn("Annotation - available", annotate.stdout)
            self.assertNotIn("(", annotate.stdout)

            (bin_dir / "satty").unlink()
            missing = subprocess.run(
                ["/bin/sh", str(STATUS), "screenshot-annotate"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertIn("Annotation - unavailable", missing.stdout)
            self.assertIn("satty", missing.stdout)

    def test_satty_window_rule_keeps_annotation_floating(self) -> None:
        text = WINDOWRULES.read_text(encoding="utf-8")
        block = text.split("name = satty-annotation-window", 1)[1]
        block = block.split("}", 1)[0]
        self.assertIn("match:class = com.gabm.satty", block)
        self.assertIn("float = true", block)
        self.assertIn("center = true", block)

    def test_packaging_declares_screenshot_tools_once(self) -> None:
        upstream = load_toml(UPSTREAM)
        packages = upstream["apt"]["runtime"]
        commands = upstream["commands"]["required"]
        for package in ("grim", "slurp", "wl-clipboard", "libnotify-bin"):
            with self.subTest(package=package):
                self.assertEqual(packages.count(package), 1)
        for command in ("grim", "slurp", "wl-copy", "notify-send", "satty", "hyprctl"):
            with self.subTest(command=command):
                self.assertIn(command, commands)

        satty = [spec for spec in upstream["runtime"] if spec["name"] == "satty"]
        self.assertEqual(len(satty), 1)
        spec = satty[0]
        self.assertEqual(spec["kind"], "single-binary")
        self.assertEqual(spec["version"], "0.23.1")
        self.assertEqual(spec["command"], "satty")
        self.assertEqual(spec["license"], "MPL-2.0")
        self.assertEqual(
            spec["archive"], "satty-x86_64-unknown-linux-gnu.tar.gz"
        )
        self.assertRegex(spec["checksum"], r"^[0-9a-f]{64}$")
        self.assertTrue(spec["url"].startswith("https://"))

        manifest = load_toml(MANIFEST)
        lives = {entry["live"] for entry in manifest["paths"]}
        self.assertIn("~/.local/bin/satty", lives)
        self.assertIn("~/.local/share/satty/", lives)
        wrapper = SATTY_WRAPPER.read_text(encoding="utf-8")
        self.assertIn("{{HOME}}/.local/share/satty/current/satty", wrapper)


if __name__ == "__main__":
    unittest.main()
