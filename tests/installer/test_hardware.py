from __future__ import annotations

import fcntl
import os
import socket
import tempfile
import unittest
from pathlib import Path

from installer.lib import hardware


def write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class OsReleaseTests(unittest.TestCase):
    def test_parse_quotes_and_comments(self) -> None:
        data = hardware.parse_os_release(
            "\n".join(
                [
                    "# comment",
                    'ID=debian',
                    'VERSION_ID="13"',
                    "VERSION_CODENAME='trixie'",
                    'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"',
                ]
            )
        )
        self.assertEqual(data["ID"], "debian")
        self.assertEqual(data["VERSION_ID"], "13")
        self.assertEqual(data["VERSION_CODENAME"], "trixie")
        self.assertIn("Debian GNU/Linux 13", data["PRETTY_NAME"])

    def test_detect_os(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            write(
                root / "etc/os-release",
                'ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n'
                'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n',
            )
            info = hardware.detect_os(root)
            self.assertEqual(info.id, "debian")
            self.assertEqual(info.version_id, "13")
            self.assertEqual(info.codename, "trixie")


class ArchitectureTests(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(hardware.normalize_arch("x86_64"), "amd64")
        self.assertEqual(hardware.normalize_arch("aarch64"), "arm64")
        self.assertEqual(hardware.normalize_arch("riscv64"), "riscv64")
        self.assertEqual(hardware.normalize_arch("unknown"), "unknown")


class MemoryAndDiskTests(unittest.TestCase):
    def test_memory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            write(
                root / "proc/meminfo",
                "MemTotal:       16384000 kB\nMemFree:  100 kB\n",
            )
            self.assertEqual(hardware.read_mem_total_mib(root), 16000)

    def test_memory_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(hardware.read_mem_total_mib(Path(temp_dir)), 0)

    def test_free_disk(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertGreater(hardware.free_disk_gib(Path(temp_dir)), 0.0)


class SessionTests(unittest.TestCase):
    def test_sessions_and_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            write(
                root / "usr/share/wayland-sessions/hyprland.desktop",
                "[Desktop Entry]\nName=Hyprland\nExec=/usr/bin/start-hyprland\n",
            )
            write(
                root / "usr/share/wayland-sessions/gnome.desktop",
                "[Desktop Entry]\nName=GNOME\nDesktopNames=GNOME\nExec=gnome-session\n",
            )
            write(
                root / "usr/share/xsessions/xfce.desktop",
                "[Desktop Entry]\nName=Xfce Session\nExec=startxfce4\n",
            )

            wayland = hardware.list_desktop_sessions(root, kind="wayland")
            self.assertEqual(len(wayland), 2)

            conflicts = hardware.detect_conflicting_desktops(root)
            providers = {session.provider for session in conflicts}
            self.assertEqual(providers, {"GNOME", "Xfce"})

            hyprland = hardware.detect_hyprland_sessions(root)
            self.assertEqual([session.name for session in hyprland], ["Hyprland"])

    def test_missing_session_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(hardware.list_desktop_sessions(Path(temp_dir)), [])


class HardwareProfileTests(unittest.TestCase):
    def test_backlight_gpu_battery(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "sys/class/backlight/acpi_video0").mkdir(parents=True)
            write(root / "sys/class/drm/card0/device/vendor", "0x8086\n")
            write(root / "sys/class/drm/card1/device/vendor", "0x10de\n")
            (root / "sys/class/power_supply/BAT0").mkdir(parents=True)

            self.assertEqual(hardware.detect_backlights(root), ["acpi_video0"])
            self.assertEqual(hardware.detect_gpu_vendors(root), ["intel", "nvidia"])
            self.assertEqual(hardware.detect_batteries(root), ["BAT0"])

    def test_no_hardware(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.assertEqual(hardware.detect_backlights(root), [])
            self.assertEqual(hardware.detect_gpu_vendors(root), [])
            self.assertEqual(hardware.detect_batteries(root), [])


class PackageActivityTests(unittest.TestCase):
    def test_process_scan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            write(root / "proc/123/comm", "apt-get\n")
            write(root / "proc/456/comm", "bash\n")
            activity = hardware.detect_package_activity(root)
            self.assertEqual(len(activity), 1)
            self.assertEqual(activity[0].pid, 123)
            self.assertEqual(activity[0].command, "apt-get")

    def test_held_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            lock_path = root / "var/lib/dpkg/lock-frontend"
            lock_path.parent.mkdir(parents=True)
            lock_path.write_text("", encoding="utf-8")
            fd = os.open(lock_path, os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = hardware.detect_held_package_locks(root)
                self.assertIn(str(lock_path), held)
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

            self.assertEqual(hardware.detect_held_package_locks(root), [])


class NetworkProbeTests(unittest.TestCase):
    def test_reachable_port(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        try:
            self.assertTrue(hardware.network_probe("127.0.0.1", port, timeout=2.0))
        finally:
            server.close()

    def test_unreachable_port(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        server.close()
        self.assertFalse(hardware.network_probe("127.0.0.1", port, timeout=0.2))


if __name__ == "__main__":
    unittest.main()
