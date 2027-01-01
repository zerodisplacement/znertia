from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-first-login"
SERVICE = REPO_ROOT / "src" / "systemd" / "user" / "znertia-first-login.service"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
UPSTREAM = REPO_ROOT / "bootstrap" / "upstream.toml"
SYSTEM_FLATHUB_FILE = Path("/usr/share/znertia/system/flatpak/flathub.flatpakrepo")
FLATHUB_LOCATION = (
    str(SYSTEM_FLATHUB_FILE)
    if SYSTEM_FLATHUB_FILE.is_file()
    else "https://dl.flathub.org/repo/flathub.flatpakrepo"
)
FLATPAK_REMOTE_CALL = (
    "flatpak remote-add --user --if-not-exists flathub " + FLATHUB_LOCATION
)


def load_module():
    name = "znertia_first_login_test"
    loader = importlib.machinery.SourceFileLoader(name, str(SCRIPT))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class MimeDefaultsTests(unittest.TestCase):
    def test_merge_preserves_user_choices_comments_and_is_idempotent(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mimeapps.list"
            original = (
                "# user-owned associations\n"
                "[Default Applications]\n"
                "text/html=custom-browser.desktop\n"
                "image/png=custom-image.desktop\n"
                "\n"
                "[Added Associations]\n"
                "video/mp4=custom-player.desktop\n"
            )
            path.write_text(original, encoding="utf-8")

            added = module.merge_default_applications(path)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("text/html", added)
            self.assertIn("application/pdf", added)
            self.assertIn("# user-owned associations", text)
            self.assertIn("text/html=custom-browser.desktop", text)
            self.assertIn("image/png=custom-image.desktop", text)
            self.assertIn("x-scheme-handler/http=firefox-esr.desktop", text)
            self.assertIn("application/pdf=org.gnome.Evince.desktop", text)
            self.assertIn("application/zip=org.gnome.FileRoller.desktop", text)
            self.assertLess(text.index("application/pdf="), text.index("[Added Associations]"))
            self.assertIn("video/mp4=custom-player.desktop", text)
            for image_mime in (
                "image/avif",
                "image/bmp",
                "image/gif",
                "image/heif",
                "image/jpeg",
                "image/svg+xml",
                "image/tiff",
                "image/webp",
            ):
                with self.subTest(image_mime=image_mime):
                    self.assertIn(f"{image_mime}=imv.desktop", text)
                    self.assertIn(image_mime, added)
            self.assertEqual(text.count("image/png="), 1)

            before = path.read_bytes()
            self.assertEqual(module.merge_default_applications(path), [])
            self.assertEqual(path.read_bytes(), before)


class FirstLoginRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="znertia-first-login-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.config = self.root / "config"
        self.state = self.root / "state"
        self.bin = self.root / "bin"
        self.home.mkdir()
        self.config.mkdir()
        self.state.mkdir()
        self.bin.mkdir()
        self.calls = self.root / "calls"

        xdg = self.bin / "xdg-user-dirs-update"
        xdg.write_text(
            "#!/bin/sh\nprintf 'xdg-user-dirs-update\\n' >>\"$FIRST_LOGIN_CALLS\"\n",
            encoding="utf-8",
        )
        xdg.chmod(0o755)
        flatpak = self.bin / "flatpak"
        flatpak.write_text(
            "#!/bin/sh\nprintf 'flatpak %s\\n' \"$*\" >>\"$FIRST_LOGIN_CALLS\"\n",
            encoding="utf-8",
        )
        flatpak.chmod(0o755)
        core_engine = self.home / ".local" / "share" / "znertia" / "theme-system" / "bin" / "theme-engine.py"
        core_engine.parent.mkdir(parents=True)
        core_engine.write_text(
            "#!/usr/bin/env python3\n"
            "import os\n"
            "from pathlib import Path\n"
            "with open(os.environ['FIRST_LOGIN_CALLS'], 'a', encoding='utf-8') as handle:\n"
            "    handle.write('theme-engine ' + ' '.join(os.sys.argv[1:]) + '\\n')\n"
            "state = Path(os.environ['XDG_STATE_HOME']) / 'znertia' / 'theme' / 'state'\n"
            "state.mkdir(parents=True, exist_ok=True)\n"
            "(state / 'current-theme').write_text('nord\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )

        self.env = dict(os.environ)
        self.env.update(
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.config),
                "XDG_STATE_HOME": str(self.state),
                "PATH": f"{self.bin}:/usr/local/bin:/usr/bin:/bin",
                "FIRST_LOGIN_CALLS": str(self.calls),
                "ZNERTIA_FIRST_LOGIN_SKIP_SESSION_WAIT": "1",
                "ZNERTIA_THEME": "nord",
            }
        )

    def run_first_login(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
            timeout=15,
        )

    def call_lines(self) -> list[str]:
        if not self.calls.exists():
            return []
        return self.calls.read_text(encoding="utf-8").splitlines()

    def test_first_run_initializes_once_and_second_run_is_a_noop(self) -> None:
        first = self.run_first_login()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(
            self.call_lines(),
            ["xdg-user-dirs-update", FLATPAK_REMOTE_CALL, "theme-engine set nord"],
        )
        self.assertIn("text/html=firefox-esr.desktop", (self.config / "mimeapps.list").read_text())
        self.assertTrue((self.home / "Downloads").is_dir())
        self.assertIn(
            'XDG_DOWNLOAD_DIR="$HOME/Downloads"',
            (self.config / "user-dirs.dirs").read_text(encoding="utf-8"),
        )
        marker = json.loads((self.state / "znertia" / "first-login.json").read_text())
        self.assertTrue(marker["complete"])
        self.assertTrue(marker["theme_applied"])

        second = self.run_first_login()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("already complete", second.stdout)
        self.assertEqual(
            self.call_lines(),
            [
                "xdg-user-dirs-update",
                FLATPAK_REMOTE_CALL,
                "theme-engine set nord",
                FLATPAK_REMOTE_CALL,
            ],
        )

    def test_completed_first_login_still_adds_new_image_defaults(self) -> None:
        marker = self.state / "znertia" / "first-login.json"
        marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps({"complete": True}) + "\n", encoding="utf-8")
        mimeapps = self.config / "mimeapps.list"
        mimeapps.write_text(
            "[Default Applications]\nimage/png=custom-image.desktop\n",
            encoding="utf-8",
        )

        result = self.run_first_login()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("already complete", result.stdout)
        text = mimeapps.read_text(encoding="utf-8")
        self.assertIn("image/png=custom-image.desktop", text)
        for image_mime in ("image/avif", "image/gif", "image/svg+xml", "image/webp"):
            with self.subTest(image_mime=image_mime):
                self.assertIn(f"{image_mime}=imv.desktop", text)
        self.assertEqual(
            self.call_lines(),
            ["xdg-user-dirs-update", FLATPAK_REMOTE_CALL],
        )

    def test_existing_theme_is_never_replaced(self) -> None:
        state = self.state / "znertia" / "theme" / "state"
        state.mkdir(parents=True)
        (state / "current-theme").write_text("everforest\n", encoding="utf-8")

        result = self.run_first_login()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            self.call_lines(),
            ["xdg-user-dirs-update", FLATPAK_REMOTE_CALL],
        )
        self.assertEqual((state / "current-theme").read_text(), "everforest\n")
        marker = json.loads((self.state / "znertia" / "first-login.json").read_text())
        self.assertFalse(marker["theme_applied"])


class FlathubRemoteSetupTests(unittest.TestCase):
    def make_flatpak(self, root: Path, script_body: str) -> tuple[Path, Path]:
        bin_dir = root / "bin"
        bin_dir.mkdir()
        calls = root / "calls"
        flatpak = bin_dir / "flatpak"
        flatpak.write_text(script_body, encoding="utf-8")
        flatpak.chmod(0o755)
        return bin_dir, calls

    def test_uses_vendored_flatpakrepo_file_and_is_idempotent(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_file = root / "flathub.flatpakrepo"
            repo_file.write_text("[Flatpak Repo]\n", encoding="utf-8")
            bin_dir, calls = self.make_flatpak(
                root,
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >>\"$FIRST_LOGIN_CALLS\"\n",
            )
            with mock.patch.object(module, "FLATHUB_REPO_FILE", repo_file), mock.patch.dict(
                os.environ,
                {"PATH": str(bin_dir), "FIRST_LOGIN_CALLS": str(calls)},
            ):
                self.assertTrue(module.ensure_flathub_remote())
                self.assertTrue(module.ensure_flathub_remote())
            expected = f"remote-add --user --if-not-exists flathub {repo_file}"
            self.assertEqual(
                calls.read_text(encoding="utf-8").splitlines(),
                [expected, expected],
            )

    def test_falls_back_to_flathub_url_when_bundled_file_is_missing(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir, calls = self.make_flatpak(
                root,
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >>\"$FIRST_LOGIN_CALLS\"\n",
            )
            with mock.patch.object(
                module, "FLATHUB_REPO_FILE", root / "missing.flatpakrepo"
            ), mock.patch.dict(
                os.environ,
                {"PATH": str(bin_dir), "FIRST_LOGIN_CALLS": str(calls)},
            ):
                self.assertTrue(module.ensure_flathub_remote())
            self.assertEqual(
                calls.read_text(encoding="utf-8").splitlines(),
                [
                    "remote-add --user --if-not-exists flathub "
                    "https://dl.flathub.org/repo/flathub.flatpakrepo"
                ],
            )

    def test_failure_is_reported_without_raising(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir, _calls = self.make_flatpak(
                root,
                "#!/bin/sh\necho 'remote unavailable' >&2\nexit 1\n",
            )
            stderr = io.StringIO()
            with mock.patch.dict(os.environ, {"PATH": str(bin_dir)}), contextlib.redirect_stderr(
                stderr
            ):
                self.assertFalse(module.ensure_flathub_remote())
            self.assertIn("could not add Flathub remote", stderr.getvalue())
            self.assertIn("remote unavailable", stderr.getvalue())


class InstallerBaselineTests(unittest.TestCase):
    def test_daily_driver_packages_and_commands_are_required(self) -> None:
        with UPSTREAM.open("rb") as handle:
            upstream = tomllib.load(handle)
        packages = set(upstream["apt"]["runtime"])
        commands = set(upstream["commands"]["required"])
        for package in (
            "evince",
            "file-roller",
            "firefox-esr",
            "libayatana-appindicator3-1",
            "libayatana-ido3-0.4-0",
            "libegl1",
            "libgdk-pixbuf2.0-bin",
            "libgles2",
            "librsvg2-common",
            "imv",
            "shared-mime-info",
            "wpasupplicant",
            "xdg-user-dirs",
            "xdg-utils",
        ):
            with self.subTest(package=package):
                self.assertIn(package, packages)
        for command in (
            "bluetoothctl",
            "bluetui",
            "evince",
            "file-roller",
            "firefox-esr",
            "flatpak",
            "gnome-calculator",
            "imv-wayland",
            "iotas",
            "localsend",
            "nmrs-tui",
            "nmtui",
            "xdg-mime",
            "xdg-open",
            "xdg-settings",
            "xdg-user-dirs-update",
        ):
            with self.subTest(command=command):
                self.assertIn(command, commands)
        self.assertNotIn("gnome-software", packages)
        self.assertNotIn("gnome-software", commands)
        # Debian 13's imv package exposes imv-wayland, not an imv command.
        self.assertNotIn("imv", commands)
        self.assertNotIn("imv", upstream["commands"].get("optional", {}).get("names", []))
        desktopapps = (REPO_ROOT / "src" / "elephant" / "desktopapplications.toml").read_text()
        self.assertIn("'^btop$'", desktopapps)
        self.assertIn("'^vim$'", desktopapps)
        blacklist = tomllib.loads(desktopapps)["blacklist"]
        for pattern in (
            r"^org\.gnome\.FileRoller$",
            r"^org\.pulseaudio\.pavucontrol$",
        ):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, blacklist)

    def test_first_login_service_is_deployed_and_enabled(self) -> None:
        text = SERVICE.read_text(encoding="utf-8")
        self.assertIn("Type=oneshot", text)
        self.assertIn("WantedBy=default.target", text)
        self.assertIn("ExecStart=%h/.local/share/znertia/system-control/bin/znertia-first-login", text)
        self.assertIn("TimeoutStartSec=180", text)
        self.assertIn("StartLimitBurst=10", text)
        with MANIFEST.open("rb") as handle:
            manifest = tomllib.load(handle)
        self.assertTrue(
            any(
                entry.get("repo") == "src/systemd/user/"
                and entry.get("live") == "~/.config/systemd/user/*.service"
                for entry in manifest["paths"]
            )
        )


    def test_enable_user_units_accepts_multiple_systemd_environment_lines(self) -> None:
        from installer.lib.user_units import enable_user_units

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            unit_dir = home / ".config/systemd/user"
            unit_dir.mkdir(parents=True)
            (unit_dir / "znertia-first-login.service").write_text(
                "[Unit]\nDescription=first login\n[Service]\nType=oneshot\n"
                "Environment=PATH=/usr/bin:/bin\n"
                "Environment=ZNERTIA_THEME=nord\n"
                "ExecStart=/bin/true\n[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
            enabled = enable_user_units(home)
            self.assertEqual(enabled, ["znertia-first-login.service"])
            link = unit_dir / "default.target.wants/znertia-first-login.service"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), (unit_dir / "znertia-first-login.service").resolve())

    def test_waybar_and_packages_use_installed_commands(self) -> None:
        waybar = (REPO_ROOT / "src" / "waybar" / "config.jsonc.template").read_text()
        self.assertIn("{{HOME}}/.local/bin/nmrs-tui", waybar)
        self.assertIn("{{CORE_HOME}}/system-control/bin/open-bluetui", waybar)
        self.assertNotIn(".cargo/bin/nmrs-tui", waybar)
        self.assertNotIn("-e nmtui", waybar)
        self.assertNotIn("-e bluetoothctl", waybar)
        action = (REPO_ROOT / "src" / "system-control" / "bin" / "control-center-action").read_text()
        self.assertIn("znertia-installer-window", action)
        self.assertIn("$HOME/.local/bin/nmrs-tui", action)
        self.assertNotIn("exec gnome-software", action)
        open_bt = (REPO_ROOT / "src" / "system-control" / "bin" / "open-bluetui").read_text()
        self.assertIn("$HOME/.local/bin/bluetui", open_bt)
        self.assertIn("bluetoothctl", open_bt)


if __name__ == "__main__":
    unittest.main()
