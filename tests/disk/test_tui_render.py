from __future__ import annotations

import unittest

from installer.disk.devices import DiskInfo, PartitionInfo
from installer.disk.plan import confirmation_phrase
from installer.tui import InstallerUI, TargetOption


class FakeScreen:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.grid = [[" "] * width for _ in range(height)]

    def getmaxyx(self) -> tuple[int, int]:
        return self.height, self.width

    def erase(self) -> None:
        self.grid = [[" "] * self.width for _ in range(self.height)]

    def bkgd(self, *_args: object) -> None:
        return None

    def refresh(self) -> None:
        return None

    def addstr(self, y: int, x: int, text: str, _attr: int = 0) -> None:
        if y < 0 or y >= self.height:
            return
        for offset, char in enumerate(text):
            if 0 <= x + offset < self.width:
                self.grid[y][x + offset] = char

    def text(self) -> str:
        return "\n".join("".join(row).rstrip() for row in self.grid)


def sample_disk() -> DiskInfo:
    return DiskInfo(
        name="nvme0n1",
        path="/dev/nvme0n1",
        model="Samsung SSD 980 PRO 1TB",
        vendor="",
        size_bytes=int(476.9 * 1024 ** 3),
        removable=False,
        read_only=False,
    )


def sample_partitions(disk: DiskInfo) -> list[PartitionInfo]:
    common = dict(
        disk_name=disk.name,
        disk_path=disk.path,
        disk_model=disk.display_name,
        disk_size_bytes=disk.size_bytes,
    )
    return [
        PartitionInfo(
            name="nvme0n1p1",
            path="/dev/nvme0n1p1",
            size_bytes=512 * 1024 ** 2,
            start_bytes=1024 ** 2,
            fstype="vfat",
            part_type="c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
            **common,
        ),
        PartitionInfo(
            name="nvme0n1p3",
            path="/dev/nvme0n1p3",
            size_bytes=int(120 * 1024 ** 3),
            start_bytes=513 * 1024 ** 2,
            fstype="ext4",
            part_type="0fc63daf-8483-4772-8e79-3d69d8477de4",
            **common,
        ),
    ]


def render(ui: InstallerUI, width: int = 100, height: int = 32) -> str:
    screen = FakeScreen(width, height)
    ui.stdscr = screen
    ui.draw()
    return screen.text()


class TuiRenderTests(unittest.TestCase):
    def test_shell_is_borderless_and_adapts_to_multiple_sizes(self) -> None:
        ui = InstallerUI()
        for width, height in ((100, 32), (80, 24), (54, 20)):
            with self.subTest(width=width, height=height):
                text = render(ui, width, height)
                self.assertIn("ZNERTIA", text)
                self.assertIn("Install ZNERTIA", text)
                self.assertNotIn("┌", text)
                self.assertNotIn("┐", text)
                self.assertNotIn("│", text)
                self.assertTrue(all(len(line) <= width for line in text.splitlines()))
        tiny = render(ui, 50, 18)
        self.assertIn("Resize terminal", tiny)

    def test_checks_use_compact_status_rows_and_no_box_border(self) -> None:
        ui = InstallerUI()
        ui.screen = "checks"
        from installer.tui import CheckItem

        ui.checks = [
            CheckItem("arch", "Architecture", "OK", "x86_64 (amd64)"),
            CheckItem("root", "Privileges", "OK", "passwordless sudo available"),
            CheckItem("disks", "Target storage", "OK", "1 disk(s): /dev/nvme0n1"),
            CheckItem("offline", "Network", "INFO", "fully offline"),
        ]
        text = render(ui, 100, 32)
        self.assertIn("System readiness", text)
        self.assertIn("✓  Architecture", text)
        self.assertIn("Target storage", text)
        self.assertNotIn("│", text)

    def test_target_screen_offers_whole_disk_and_partition_choices(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.screen = "disk"
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        self.assertEqual(len(ui.selectable), 3)
        self.assertEqual(
            [option.kind for option in ui.selectable],
            ["disk", "partition", "resize"],
        )
        text = render(ui, 110, 32)
        self.assertIn("DISK", text)
        self.assertIn("PARTITION", text)
        self.assertIn("RESIZE", text)
        self.assertIn("/dev/nvme0n1", text)
        self.assertIn("/dev/nvme0n1p3", text)
        self.assertIn("ESP", text)

        ui.uefi_boot = False
        ui._refresh_targets()
        self.assertEqual([option.kind for option in ui.selectable], ["disk"])

    def test_partition_selection_builds_partition_plan_and_phrase(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._choose_target(1)
        self.assertEqual(ui.screen, "account")
        ui.form.update(
            {
                "full_name": "Alex Morgan",
                "username": "alex",
                "hostname": "znertia-laptop",
                "timezone": "Asia/Kolkata",
                "keyboard_layout": "us",
                "locale": "en_US.UTF-8",
            }
        )
        ui.confirm_text = confirmation_phrase("/dev/nvme0n1p3")
        self.assertEqual(ui._selected_target_phrase(), "ERASE /dev/nvme0n1p3")
        plan = ui._build_plan()
        self.assertEqual(plan.target_kind, "partition")
        self.assertEqual(plan.partition_name, "nvme0n1p3")
        self.assertEqual(plan.partition_path, "/dev/nvme0n1p3")
        self.assertEqual(plan.partition_size_bytes, 120 * 1024 ** 3)
        self.assertEqual(plan.esp_name, "nvme0n1p1")
        self.assertEqual(plan.esp_path, "/dev/nvme0n1p1")
        self.assertEqual(plan.confirmation, "ERASE /dev/nvme0n1p3")
        self.assertEqual(plan.target_path, "/dev/nvme0n1p3")

    def test_confirm_screen_renders_sections_and_partition_warning(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        esp, target = partitions
        ui = InstallerUI()
        ui.screen = "confirm"
        ui.selected_option = TargetOption(
            kind="partition", disk=disk, partition=target, esp=esp
        )
        ui.selected_disk = disk
        ui.selected_partition = target
        ui.selected_esp = esp
        ui.form.update(
            {
                "full_name": "Alex Morgan",
                "username": "alex",
                "hostname": "znertia-laptop",
                "timezone": "Asia/Kolkata",
                "keyboard_layout": "us",
                "locale": "en_US.UTF-8",
            }
        )
        text = render(ui, 110, 32)
        self.assertIn("TARGET", text)
        self.assertIn("LAYOUT & BOOT", text)
        self.assertIn("/dev/nvme0n1p3", text)
        self.assertIn("Type  ERASE /dev/nvme0n1p3  to confirm", text)
        self.assertIn("Other partitions and existing boot entries are preserved.", text)

    def test_welcome_and_step_header_have_editorial_progress_rail(self) -> None:
        welcome = render(InstallerUI(), 100, 32)
        self.assertIn("DEBIAN 13  ·  HYPRLAND  ·  OFFLINE INSTALLER", welcome)
        self.assertIn("─", welcome)
        self.assertNotIn("┌", welcome)
        self.assertNotIn("│", welcome)

        ui = InstallerUI()
        ui.screen = "checks"
        ui.checks = []
        text = render(ui, 100, 32)
        self.assertIn("01 / 07   CHECK", text)
        self.assertIn("━", text)
        self.assertNotIn("│", text)

    def test_picker_shows_each_option_once_and_progress_hides_raw_tokens(self) -> None:
        ui = InstallerUI()
        ui.screen = "picker"
        ui.picker_kind = "timezone"
        ui.picker_options = [
            ("Asia/Kolkata", "Asia/Kolkata  (UTC+05:30)"),
            ("Etc/UTC", "UTC — Coordinated Universal Time"),
        ]
        ui.picker_filtered = list(ui.picker_options)
        ui.picker_cursor = 0
        ui.form["timezone"] = "Asia/Kolkata"
        text = render(ui, 100, 24)
        self.assertNotIn("Asia/Kolkata  Asia/Kolkata", text)
        self.assertEqual(text.count("Asia/Kolkata"), 1)
        self.assertIn("●", text)

        progress_ui = InstallerUI()
        progress_ui.screen = "progress"
        progress_ui.progress_steps = [("partition", "Preparing target"), ("format", "Formatting")]
        progress_ui.progress_done = {"partition"}
        progress_ui.progress_log = [
            "STEP|format|Formatting",
            "DONE|partition",
            "creating subvolume @",
        ]
        progress_text = render(progress_ui, 100, 26)
        self.assertNotIn("STEP|", progress_text)
        self.assertIn("creating subvolume @", progress_text)
        self.assertIn("1 / 2 steps", progress_text)


if __name__ == "__main__":
    unittest.main()
