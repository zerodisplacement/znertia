from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "src" / "waybar" / "scripts" / "clock.sh"
CONFIG = REPO_ROOT / "src" / "waybar" / "config.jsonc.template"
WAYBAR_CSS = REPO_ROOT / "src" / "theme-system" / "templates" / "waybar" / "style.css.template"


def run_clock(env: dict[str, str], *args: str) -> str:
    completed = subprocess.run(
        ["sh", str(SCRIPT), *args],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    return completed.stdout


class WaybarClockPresetTests(unittest.TestCase):
    def test_clock_module_cycles_presets_without_dot_or_calendar(self) -> None:
        config = CONFIG.read_text(encoding="utf-8")
        self.assertIn('"modules-center": ["custom/clock"]', config)
        self.assertNotIn("{calendar}", config)
        self.assertNotIn('"calendar":', config)
        self.assertIn('"on-click": "{{HOME}}/.config/waybar/scripts/clock.sh --next"', config)
        self.assertIn("#clock,\n#custom-clock {", WAYBAR_CSS.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_STATE_HOME=tmp)
            state = Path(tmp) / "znertia" / "waybar" / "clock-preset"
            first = run_clock(env).strip()
            self.assertNotIn("·", first)
            self.assertNotIn("\n", first)
            seen = [first]
            for _ in range(5):
                run_clock(env, "--next")
                seen.append(run_clock(env).strip())
            # Five distinct formats, wrapping back to the starting preset.
            self.assertEqual(len(set(seen[:5])), 5, seen[:5])
            self.assertEqual(seen[5], first)
            self.assertEqual(state.read_text(encoding="utf-8").strip(), "1")


if __name__ == "__main__":
    unittest.main()
