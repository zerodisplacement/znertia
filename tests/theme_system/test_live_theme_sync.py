from __future__ import annotations

import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.theme_system.test_foot_dialect import load_engine


class LiveThemeSyncTests(unittest.TestCase):
    def test_foot_osc_payload_carries_live_palette_colours(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            palette = module.load_palette("darknight")["palette"]
            payload = module.foot_osc_payload(palette).lower()
        self.assertIn(b"\x1b]4;0;rgb:0d0d/0d0d/0d0d\x1b\\", payload)
        self.assertIn(b"\x1b]10;rgb:e0e0/e0e0/e0e0\x1b\\", payload)
        self.assertIn(b"\x1b]11;rgb:0d0d/0d0d/0d0d\x1b\\", payload)
        self.assertIn(b"\x1b]17;rgb:2222/2222/2222\x1b\\", payload)
        self.assertIn(b"\x1b]19;rgb:ffff/ffff/ffff\x1b\\", payload)

    def test_terminal_ptys_collects_terminal_descendants_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            proc = Path(tmp) / "proc"
            foot = proc / "100"
            bash = proc / "101"
            browser = proc / "200"
            for path in (foot, bash, browser):
                (path / "fd").mkdir(parents=True)
            (foot / "comm").write_text("foot\n", encoding="utf-8")
            (foot / "stat").write_text("100 (foot) S 1 1 1\n", encoding="utf-8")
            (bash / "comm").write_text("bash\n", encoding="utf-8")
            (bash / "stat").write_text("101 (bash) S 100 100 100\n", encoding="utf-8")
            (browser / "comm").write_text("firefox\n", encoding="utf-8")
            (browser / "stat").write_text("200 (firefox) S 1 1 1\n", encoding="utf-8")
            os.symlink("/dev/pts/5", bash / "fd" / "0")
            os.symlink("/dev/pts/9", browser / "fd" / "0")
            self.assertEqual(module.terminal_ptys(proc), ["/dev/pts/5"])

    def test_opencode_tui_pids_excludes_unrelated_processes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            proc = Path(tmp) / "proc"
            foot = proc / "100"
            opencode = proc / "101"
            service = proc / "200"
            for path in (foot, opencode, service):
                (path / "fd").mkdir(parents=True)
            (foot / "comm").write_text("foot\n", encoding="utf-8")
            (foot / "stat").write_text("100 (foot) S 1 1 1\n", encoding="utf-8")
            (opencode / "comm").write_text("opencode\n", encoding="utf-8")
            (opencode / "stat").write_text("101 (opencode) S 100 100 100\n", encoding="utf-8")
            (service / "comm").write_text("opencode\n", encoding="utf-8")
            (service / "stat").write_text("200 (opencode) S 1 1 1\n", encoding="utf-8")
            os.symlink("/dev/pts/5", opencode / "fd" / "0")
            os.symlink("/dev/pts/9", service / "fd" / "0")
            self.assertEqual(module.opencode_tui_pids(proc), [101])

    def test_live_gtk_stylesheet_write_preserves_inode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            for name in ("gtk-3.css", "gtk-4.css"):
                with self.subTest(name=name):
                    rel = f"gtk/{name}"
                    path = module.GENERATED_ROOT / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("old css\n", encoding="utf-8")
                    inode = path.stat().st_ino

                    changed = module.write_changed({rel: "new css\n"})

                    self.assertEqual(changed, [rel])
                    self.assertEqual(path.stat().st_ino, inode)
                    self.assertEqual(path.read_text(encoding="utf-8"), "new css\n")

    def test_sync_signals_only_detected_opencode_tuis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            config = module.HOME / ".config/opencode/cli.json"
            config.parent.mkdir(parents=True)
            config.write_text('{"theme":{"name":"system"}}\n', encoding="utf-8")
            with (
                mock.patch.object(module, "terminal_ptys", return_value=[]),
                mock.patch.object(module, "opencode_tui_pids", return_value=[1234]),
                mock.patch.object(module, "foot_osc_payload", return_value=b""),
                mock.patch.object(module.os, "kill") as kill,
            ):
                module.sync_running_terminals({})
            kill.assert_called_once_with(1234, signal.SIGUSR2)

    def test_sync_does_not_signal_non_system_opencode_theme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            config = module.HOME / ".config/opencode/cli.json"
            config.parent.mkdir(parents=True)
            config.write_text('{"theme":{"name":"nord"}}\n', encoding="utf-8")
            with (
                mock.patch.object(module, "terminal_ptys", return_value=[]),
                mock.patch.object(module, "opencode_tui_pids", return_value=[1234]),
                mock.patch.object(module, "foot_osc_payload", return_value=b""),
                mock.patch.object(module.os, "kill") as kill,
            ):
                module.sync_running_terminals({})
            kill.assert_not_called()

    def test_named_gtk_theme_bundle_includes_base_and_palette(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            rendered = module.render_all("nord")
            files = module.gtk_named_theme_files(rendered)
        self.assertEqual(
            set(files),
            {
                "gtk-3.0/gtk.css",
                "gtk-3.0/gtk-dark.css",
                "gtk-4.0/gtk.css",
                "gtk-4.0/gtk-dark.css",
            },
        )
        for rel, text in files.items():
            self.assertTrue(text.startswith("@import url("), rel)
            self.assertNotIn("{{", text)
            if rel.startswith("gtk-4"):
                self.assertIn("window.nautilus-window", text)
        self.assertIn("gtk-contained-dark.css", files["gtk-3.0/gtk.css"])
        self.assertIn("Adwaita/styles/base.css", files["gtk-4.0/gtk.css"])
        self.assertIn("Adwaita/styles/defaults-dark.css", files["gtk-4.0/gtk.css"])

    def test_named_gtk_theme_alternates_and_matches_active_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            self.assertEqual(module.next_gtk_theme_name("Adwaita-dark"), "Znertia-Dark-A")
            self.assertEqual(module.next_gtk_theme_name("Znertia-Dark-A"), "Znertia-Dark-B")
            self.assertEqual(module.next_gtk_theme_name("Znertia-Dark-B"), "Znertia-Dark-A")
            rendered = module.render_all("everforest")
            module.write_gtk_named_theme("Znertia-Dark-A", rendered)
            with mock.patch.object(module, "current_gtk_theme_name", return_value="Znertia-Dark-A"):
                self.assertTrue(module.gtk_live_theme_matches(rendered))
                self.assertFalse(module.gtk_live_theme_matches(module.render_all("nord")))
                path = module.gtk_theme_root() / "Znertia-Dark-A" / "gtk-4.0/gtk.css"
                path.write_text("stale\n", encoding="utf-8")
                self.assertFalse(module.gtk_live_theme_matches(rendered))

    def test_user_gtk_css_is_palette_free_and_live_symlinks_point_to_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            module = load_engine(home)
            rendered = module.render_all("darknight")
            for key in ("gtk/gtk-user-3.css", "gtk/gtk-user-4.css"):
                text = rendered[key]
                self.assertNotIn("{{", text)
                self.assertNotIn("@define-color", text)
                self.assertNotIn("background-color", text)
                self.assertNotIn("#", text)
            settings = rendered["gtk/settings.ini"]
            self.assertNotIn("\ngtk-theme-name=", settings)
            self.assertNotIn("\ngtk-application-prefer-dark-theme=", settings)
            self.assertEqual(
                module.LIVE_SYMLINKS[home / ".config/gtk-3.0/gtk.css"],
                module.GENERATED_ROOT / "gtk/gtk-user-3.css",
            )
            self.assertEqual(
                module.LIVE_SYMLINKS[home / ".config/gtk-4.0/gtk.css"],
                module.GENERATED_ROOT / "gtk/gtk-user-4.css",
            )

    def test_gtk_live_environment_propagates_empty_gtk_theme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            calls = []

            def fake_run(argv, **kwargs):
                calls.append((argv, kwargs))
                return mock.Mock(returncode=0, stdout="", stderr="")

            with (
                mock.patch.dict(os.environ, {}, clear=False),
                mock.patch.object(module, "run", side_effect=fake_run),
                mock.patch.object(module, "pids_for_comm", return_value=[]),
            ):
                warnings = module.sync_gtk_live_environment()
                self.assertEqual(module.os.environ.get("GTK_THEME"), "")
            self.assertEqual(warnings, [])
            commands = [argv for argv, _ in calls]
            self.assertIn(["systemctl", "--user", "set-environment", "GTK_THEME="], commands)
            dbus_call = next(call for call in calls if call[0][0] == "dbus-update-activation-environment")
            self.assertEqual(dbus_call[1]["env"]["GTK_THEME"], "")

    def test_stale_walker_bin_service_gets_deferred_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            calls = []

            def fake_run(argv, **kwargs):
                calls.append(argv)
                return mock.Mock(returncode=0, stdout="", stderr="")

            def fake_pids(comm):
                return [42] if comm == "walker.bin" else []

            with (
                mock.patch.dict(os.environ, {}, clear=False),
                mock.patch.object(module, "run", side_effect=fake_run),
                mock.patch.object(module, "pids_for_comm", side_effect=fake_pids),
                mock.patch.object(module, "pid_has_empty_gtk_theme", return_value=False),
                mock.patch.object(
                    module, "systemctl_user", return_value=mock.Mock(returncode=0)
                ),
            ):
                warnings = module.sync_gtk_live_environment()
            self.assertEqual(warnings, [])
            systemd_run = next(argv for argv in calls if argv and argv[0] == "systemd-run")
            self.assertIn("walker.service", " ".join(systemd_run))


if __name__ == "__main__":
    unittest.main()
