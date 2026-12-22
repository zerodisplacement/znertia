from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE = REPO_ROOT / "src" / "theme-system" / "bin" / "theme-wallpaper-service"


def make_graphical_env(home: Path) -> Path:
    helper = home / ".local" / "share" / "znertia" / "system-control" / "bin" / "graphical-env"
    helper.parent.mkdir(parents=True)
    helper.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$@" > "$HOME/swaybg-args"\n',
        encoding="utf-8",
    )
    helper.chmod(0o755)
    return helper


def make_wallpaper(home: Path) -> Path:
    image = (
        home
        / ".config"
        / "theme-system"
        / "themes"
        / "nord"
        / "wallpapers"
        / "Mountains.jpeg"
    )
    image.parent.mkdir(parents=True)
    image.write_bytes(b"wallpaper")
    link = home / ".local" / "share" / "znertia" / "theme-system" / "generated" / "wallpaper" / "current"
    link.parent.mkdir(parents=True)
    link.symlink_to(image)
    return link


def run_service(home: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["HOME"] = str(home)
    return subprocess.run(
        ["sh", str(SERVICE)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


class WallpaperServiceTests(unittest.TestCase):
    def test_first_login_uses_stable_link_when_state_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_graphical_env(home)
            link = make_wallpaper(home)

            result = run_service(home)

            self.assertEqual(result.returncode, 0, result.stderr)
            state_path = home / ".local/state/znertia/theme/state/wallpaper.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["path"], str(link))
            self.assertEqual(state["image"], "wallpapers/Mountains.jpeg")
            self.assertIsInstance(state["pid"], int)
            self.assertGreater(state["pid"], 0)
            self.assertEqual(
                (home / "swaybg-args").read_text(encoding="utf-8").splitlines(),
                ["swaybg", "-i", str(link), "-m", "fill"],
            )

    def test_existing_state_is_preserved_while_pid_is_refreshed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_graphical_env(home)
            link = make_wallpaper(home)
            state_path = home / ".local/state/znertia/theme/state/wallpaper.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "theme": "nord",
                        "path": str(link),
                        "image": "wallpapers/Custom.jpeg",
                        "pid": 1234,
                    }
                ),
                encoding="utf-8",
            )

            result = run_service(home)

            self.assertEqual(result.returncode, 0, result.stderr)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["theme"], "nord")
            self.assertEqual(state["image"], "wallpapers/Custom.jpeg")
            self.assertNotEqual(state["pid"], 1234)

    def test_missing_state_and_stable_link_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_graphical_env(home)

            result = run_service(home)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no stable link", result.stderr)


if __name__ == "__main__":
    unittest.main()
