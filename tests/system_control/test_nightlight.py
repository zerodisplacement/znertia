"""Night Light toggle state highlight contracts."""

from __future__ import annotations

import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN = REPO_ROOT / "src" / "system-control" / "bin"
MENU = REPO_ROOT / "src" / "elephant" / "menus" / "control-trigger.toml"


def run_sh(script: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-eu", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


class NightlightTests(unittest.TestCase):
    def test_status_reports_plain_label_without_temperature_suffix(self) -> None:
        result = subprocess.run(
            [str(BIN / "control-center-status"), "nightlight"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout, "Night Light\n")

    def test_trigger_menu_night_light_has_stable_label_and_toggle_value(self) -> None:
        doc = tomllib.loads(MENU.read_text(encoding="utf-8"))
        entries = {entry["text"]: entry for entry in doc["entries"]}
        entry = entries["Night Light"]
        self.assertEqual(entry["value"], "nightlight-toggle")
        self.assertNotIn("4500", MENU.read_text(encoding="utf-8"))
        active_selectors = (
            REPO_ROOT
            / "src"
            / "theme-system"
            / "templates"
            / "walker"
            / "style.css.template"
        ).read_text(encoding="utf-8")
        self.assertIn(".item-box.menus-control-trigger.active .item-text", active_selectors)

    def test_toggle_marks_active_state_only_while_night_light_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            menu = root / ".config" / "elephant" / "menus" / "control-trigger.toml"
            menu.parent.mkdir(parents=True)
            menu.write_text(
                '[[entries]]\ntext = "Night Light"\nvalue = "nightlight-toggle"\n\n'
                '[[entries]]\ntext = "Screenshot"\nvalue = "control-screenshot"\n',
                encoding="utf-8",
            )
            flag = root / "nightlight-on"
            scheduled = root / "scheduled"
            stub_bin = root / "bin"
            stub_bin.mkdir()
            stub = stub_bin / "systemd-run"
            stub.write_text(
                "#!/bin/sh\n"
                f'printf "%s\\n" "$*" > "{scheduled}"\n',
                encoding="utf-8",
            )
            stub.chmod(0o755)
            env = {
                "HOME": tmp,
                "XDG_CONFIG_HOME": str(root / ".config"),
                "PATH": f"{stub_bin}:/usr/bin:/bin",
            }
            script = f"""
SCRIPT_DIR='{BIN}'
. "$SCRIPT_DIR/system-control-lib"
nightlight_pids() {{ [ -f '{flag}' ] && printf '4242\\n' || true; }}
nightlight_start() {{ : > '{flag}'; }}
nightlight_stop() {{ rm -f '{flag}'; }}
nightlight_toggle
"""
            run_sh(script, env)
            text = menu.read_text(encoding="utf-8")
            self.assertEqual(text.count('state = ["active"]'), 1)
            self.assertIn(
                '[[entries]]\ntext = "Night Light"\nstate = ["active"]',
                text,
            )
            self.assertTrue(scheduled.is_file())
            self.assertIn("systemctl --user restart elephant.service", scheduled.read_text(encoding="utf-8"))

            run_sh(script, env)
            text = menu.read_text(encoding="utf-8")
            self.assertNotIn("state =", text)


if __name__ == "__main__":
    unittest.main()
