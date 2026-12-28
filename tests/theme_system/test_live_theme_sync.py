from __future__ import annotations

import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.theme_system.test_foot_dialect import load_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
NAUTILUS_SHIM_SOURCE = REPO_ROOT / "src" / "theme-system" / "bin" / "nautilus-live-css.c"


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

    def test_write_changed_updates_gtk_stylesheets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            for rel in ("gtk/gtk-3.css", "gtk/gtk-4.css"):
                with self.subTest(rel=rel):
                    path = module.GENERATED_ROOT / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("old css\n", encoding="utf-8")
                    changed = module.write_changed({rel: "new css\n"})
                    self.assertEqual(changed, [rel])
                    self.assertEqual(path.read_text(encoding="utf-8"), "new css\n")

    def test_nautilus_shim_is_scoped_to_nautilus_and_reloads_gtk4_user_css(self) -> None:
        source = NAUTILUS_SHIM_SOURCE.read_text(encoding="utf-8")
        self.assertIn('strcmp(comm, "nautilus")', source)
        self.assertIn("gtk_css_provider_load_from_path", source)
        self.assertIn("gtk_style_context_add_provider_for_display", source)
        self.assertIn("801", source)
        self.assertIn("gtk-4.0", source)
        self.assertIn("read_file_hash", source)
        wrapper = (REPO_ROOT / "src" / "bin" / "nautilus.template").read_text(
            encoding="utf-8"
        )
        self.assertIn("-shared -fPIC -O2", wrapper)
        self.assertIn("nautilus-live-css.c", wrapper)
        self.assertIn("LD_PRELOAD", wrapper)

    def test_sync_signals_only_detected_opencode_tuis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            config = module.HOME / ".config/opencode/cli.json"
            config.parent.mkdir(parents=True)
            config.write_text('{"theme":{"name":"system"}}\n', encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(module.HOME / ".config")}),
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
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(module.HOME / ".config")}),
                mock.patch.object(module, "terminal_ptys", return_value=[]),
                mock.patch.object(module, "opencode_tui_pids", return_value=[1234]),
                mock.patch.object(module, "foot_osc_payload", return_value=b""),
                mock.patch.object(module.os, "kill") as kill,
            ):
                module.sync_running_terminals({})
            kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
