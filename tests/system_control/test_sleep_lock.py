"""Sleep and resume lock hooks."""

from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HYPRIDLE_CONF = REPO_ROOT / "src/znertia/config/hyprland/hypridle.conf"
HYPRIDLE_UNIT = REPO_ROOT / "src/systemd/user/hypridle.service"
UPSTREAM = REPO_ROOT / "bootstrap/upstream.toml"


class SleepLockTests(unittest.TestCase):
    def test_hypridle_locks_before_sleep_and_on_resume(self) -> None:
        text = HYPRIDLE_CONF.read_text(encoding="utf-8")
        self.assertIn("lock_cmd = pidof hyprlock || hyprlock", text)
        self.assertIn("before_sleep_cmd = sh -c 'loginctl lock-session; sleep 0.5'", text)
        self.assertIn("hyprlock >/dev/null 2>&1", text)
        self.assertIn("hyprctl dispatch dpms on", text)
        self.assertIn("listener {", text)

    def test_hypridle_service_enabled_for_every_session(self) -> None:
        text = HYPRIDLE_UNIT.read_text(encoding="utf-8")
        self.assertIn("WantedBy=default.target", text)
        self.assertIn("graphical-env /usr/bin/hypridle", text)
        self.assertIn("-c %h/.config/hypr/hypridle.conf", text)
        manifest = tomllib.loads(UPSTREAM.read_text(encoding="utf-8"))
        self.assertIn("hypridle", manifest["apt"]["runtime"])
        self.assertIn("hypridle", manifest["apt"]["backports"]["packages"])


if __name__ == "__main__":
    unittest.main()
