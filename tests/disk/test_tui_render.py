from __future__ import annotations

import unittest
from unittest import mock

from installer.disk.devices import DiskInfo, PartitionInfo
from installer.disk.plan import confirmation_phrase
from installer.tui import InstallerUI, TargetOption, disk_chart_lines


class FakeScreen:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.grid = [[" "] * width for _ in range(height)]
        self.attr_grid = [[0] * width for _ in range(height)]

    def getmaxyx(self) -> tuple[int, int]:
        return self.height, self.width

    def erase(self) -> None:
        self.grid = [[" "] * self.width for _ in range(self.height)]
        self.attr_grid = [[0] * self.width for _ in range(self.height)]

    def bkgd(self, *_args: object) -> None:
        return None

    def refresh(self) -> None:
        return None

    def addstr(self, y: int, x: int, text: str, attr: int = 0) -> None:
        if y < 0 or y >= self.height:
            return
        for offset, char in enumerate(text):
            if 0 <= x + offset < self.width:
                self.grid[y][x + offset] = char
                self.attr_grid[y][x + offset] = attr

    def has_underline(self) -> bool:
        import curses

        return any(
            bool(attr & curses.A_UNDERLINE)
            for row in self.attr_grid
            for attr in row
        )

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


def render_screen(ui: InstallerUI, width: int = 100, height: int = 32) -> FakeScreen:
    screen = FakeScreen(width, height)
    ui.stdscr = screen
    ui.draw()
    return screen


def render(ui: InstallerUI, width: int = 100, height: int = 32) -> str:
    return render_screen(ui, width, height).text()


class TuiRenderTests(unittest.TestCase):
    def test_shell_is_borderless_and_adapts_to_multiple_sizes(self) -> None:
        ui = InstallerUI()
        for width, height in ((100, 32), (80, 24), (54, 20)):
            with self.subTest(width=width, height=height):
                text = render(ui, width, height)
                self.assertIn("Install Znertia", text)
                self.assertIn("Debian + Hyprland", text)
                self.assertNotIn("┌", text)
                self.assertNotIn("┐", text)
                self.assertNotIn("│", text)
                self.assertTrue(all(len(line) <= width for line in text.splitlines()))
        for width, height in ((100, 32), (80, 24), (54, 20)):
            self.assertFalse(render_screen(ui, width, height).has_underline())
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

    def test_target_screen_offers_two_storage_modes(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.screen = "disk"
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        self.assertEqual(len(ui.selectable), 2)
        self.assertEqual(
            [option.kind for option in ui.selectable],
            ["disk", "editor"],
        )
        text = render(ui, 110, 32)
        self.assertIn("Erases entire disk", text)
        self.assertIn("Shrink a partition", text)
        self.assertNotIn("ENTIRE DISK", text)
        self.assertNotIn("PARTITIONING", text)
        self.assertIn("/dev/nvme0n1", text)

        ui.uefi_boot = False
        ui._refresh_targets()
        self.assertEqual([option.kind for option in ui.selectable], ["disk"])

    def test_partition_tool_screen_describes_cfdisk_workflow(self) -> None:
        disk = sample_disk()
        ui = InstallerUI()
        ui.disks = [disk]
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._choose_target(1)
        self.assertEqual(ui.screen, "partition-tool")
        self.assertEqual(ui.editor_disk, disk)
        text = render(ui, 110, 32)
        self.assertIn("Partitioning tool", text)
        self.assertIn("cfdisk", text)
        self.assertIn("/dev/nvme0n1", text)
        self.assertIn("Open cfdisk", text)
        self.assertIn("EFI System", text)

    def test_partition_review_shows_disk_chart_and_selects_root(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._refresh_partition_targets(disk)
        self.assertEqual(len(ui.partition_selectable), 1)
        self.assertEqual(ui.partition_selectable[0].path, "/dev/nvme0n1p3")
        ui._open_partition_review(disk)
        text = render(ui, 110, 32)
        self.assertIn("Review partitions", text)
        self.assertIn("DISK MAP", text)
        self.assertIn("CURRENT LAYOUT", text)
        self.assertIn("root target", text)
        self.assertIn("ESP keep", text)
        self.assertIn("free", text)
        self.assertIn("/dev/nvme0n1p3", text)
        ui._select_partition_option(ui.partition_selectable[0])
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
        plan = ui._build_plan()
        self.assertEqual(plan.target_kind, "partition")
        self.assertFalse(plan.format_esp)

    def test_partition_editor_runs_cfdisk_and_refreshes_layout(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._choose_target(1)
        completed = mock.Mock(returncode=0)
        with mock.patch("installer.tui.subprocess.run", return_value=completed) as run, mock.patch(
            "installer.tui.discover_disks", return_value=[disk]
        ), mock.patch("installer.tui.discover_partitions", return_value=partitions):
            ui._run_partition_editor(disk)
        run.assert_called_once_with(["sudo", "-n", "cfdisk", "/dev/nvme0n1"], check=False)
        self.assertEqual(ui.screen, "partitions")
        self.assertEqual(ui.partition_disk, disk)
        self.assertEqual(ui.partition_selectable[0].path, "/dev/nvme0n1p3")

    def test_partition_editor_reports_launch_failure(self) -> None:
        disk = sample_disk()
        ui = InstallerUI()
        ui.disks = [disk]
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._choose_target(1)
        with mock.patch("installer.tui.subprocess.run", side_effect=OSError("no cfdisk")):
            ui._run_partition_editor(disk)
        self.assertEqual(ui.screen, "partition-tool")
        self.assertIn("Could not launch cfdisk", ui.disk_message)

    def test_unformatted_esp_is_formatted_for_partition_install(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        esp = PartitionInfo(
            name="nvme0n1p1",
            path="/dev/nvme0n1p1",
            disk_name=disk.name,
            disk_path=disk.path,
            disk_model=disk.display_name,
            disk_size_bytes=disk.size_bytes,
            size_bytes=512 * 1024 ** 2,
            start_bytes=1024 ** 2,
            fstype="",
            part_type="c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
        )
        target = partitions[1]
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = [esp, target]
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._refresh_partition_targets(disk)
        option = ui.partition_selectable[0]
        self.assertEqual(option.esp.path, "/dev/nvme0n1p1")
        ui._select_partition_option(option)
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
        plan = ui._build_plan()
        self.assertTrue(plan.format_esp)
        ui.screen = "confirm"
        text = render(ui, 110, 32)
        self.assertIn("new ESP", text)
        self.assertIn("ESP format", text)

    def test_disk_chart_renders_current_and_planned_layouts(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        current = "\n".join(
            disk_chart_lines(
                disk, partitions, target_path="/dev/nvme0n1p3", width=80
            )
        )
        self.assertIn("CURRENT LAYOUT", current)
        self.assertIn("ESP keep", current)
        self.assertIn("free", current)
        self.assertIn("█", current)
        self.assertIn("▓", current)
        planned = "\n".join(
            disk_chart_lines(disk, width=80, planned=True)
        )
        self.assertIn("PLANNED GPT", planned)
        self.assertIn("root target", planned)
        self.assertIn("ESP", planned)

    def test_partition_selection_builds_partition_plan_and_phrase(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._refresh_partition_targets(disk)
        ui._select_partition_option(ui.partition_selectable[0])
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

    def test_partition_tool_keys_open_editor_and_back_to_storage(self) -> None:
        disk = sample_disk()
        ui = InstallerUI()
        ui.disks = [disk]
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._choose_target(1)
        called: list[str] = []
        ui._run_partition_editor = lambda target: called.append(target.path)  # type: ignore[method-assign]
        ui.handle_key("\n")
        self.assertEqual(called, ["/dev/nvme0n1"])
        ui.menu_index = 1
        ui.handle_key("\n")
        self.assertEqual(ui.screen, "disk")
        ui._choose_target(1)
        ui.handle_key("\x1b")
        self.assertEqual(ui.screen, "disk")

    def test_partition_review_keys_choose_and_reopen_editor(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._open_partition_review(disk)
        ui.handle_key("\n")
        self.assertEqual(ui.screen, "account")
        self.assertEqual(ui.selected_partition.path, "/dev/nvme0n1p3")
        ui._open_partition_review(disk)
        ui.handle_key("c")
        self.assertEqual(ui.screen, "partition-tool")
        ui._open_partition_review(disk)
        ui.handle_key("\x1b")
        self.assertEqual(ui.screen, "disk")

    def test_partition_editor_nonzero_status_refreshes_with_message(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        ui = InstallerUI()
        ui.disks = [disk]
        ui.partitions = partitions
        ui.uefi_boot = True
        ui._refresh_targets()
        ui._choose_target(1)
        with mock.patch("installer.tui.subprocess.run", return_value=mock.Mock(returncode=1)), mock.patch(
            "installer.tui.discover_disks", return_value=[disk]
        ), mock.patch("installer.tui.discover_partitions", return_value=partitions):
            ui._run_partition_editor(disk)
        self.assertEqual(ui.screen, "partitions")
        self.assertIn("status 1", ui.disk_message)

    def test_confirm_screen_renders_sections_and_partition_warning(self) -> None:
        disk = sample_disk()
        partitions = sample_partitions(disk)
        esp, target = partitions
        ui = InstallerUI()
        ui.screen = "confirm"
        ui.partitions = partitions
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
        self.assertIn("DISK MAP", text)
        self.assertIn("CURRENT LAYOUT", text)
        self.assertIn("root target", text)
        self.assertIn("ESP keep", text)
        self.assertIn("LAYOUT & BOOT", text)
        self.assertIn("/dev/nvme0n1p3", text)
        self.assertIn("Install Znertia", text)
        self.assertNotIn("Type  ERASE", text)
        self.assertNotIn("ZRAM", text)
        self.assertNotIn("Swap", text)
        self.assertIn("Other partitions and existing boot entries are preserved.", text)

    def test_welcome_and_step_header_have_editorial_progress_rail(self) -> None:
        welcome = render(InstallerUI(), 100, 32)
        self.assertIn("Debian + Hyprland", welcome)
        self.assertIn("Install Znertia", welcome)
        for removed in (
            "Run compatibility checks",
            "Try the live desktop",
            "Network (optional)",
            "Reboot",
        ):
            self.assertNotIn(removed, welcome)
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
        self.assertIn("1 / 8 steps", progress_text)
        # Denominator is the fixed phase plan: adding STEP/DONE lines must
        # not renumber the progress as 2/3, 3/4, ... while installing.
        progress_ui.progress_done.add("format")
        progress_ui.progress_steps.append(("mount", "Mounting target"))
        progress_text2 = render(progress_ui, 100, 26)
        self.assertIn("2 / 8 steps", progress_text2)
        self.assertNotIn("2 / 3", progress_text2)


    def test_features_screen_only_offers_luks(self) -> None:
        ui = InstallerUI()
        ui.screen = "features"
        text = render(ui, 100, 32)
        self.assertIn("Additional security", text)
        self.assertIn("Disk encryption (LUKS)", text)
        for removed in (
            "RAID",
            "Additional users",
            "ZRAM",
            "LUKS passphrase",
            "snapshot rollback",
        ):
            self.assertNotIn(removed, text)
        ui.luks_enabled = True
        text = render(ui, 100, 32)
        self.assertIn("Additional security", text)
        self.assertIn("LUKS passphrase", text)
        self.assertNotIn("RAID", text)
        self.assertNotIn("ZRAM", text)
        self.assertFalse(render_screen(ui, 100, 32).has_underline())

    def test_root_filesystem_is_fixed_btrfs_with_no_picker(self) -> None:
        ui = InstallerUI()
        ui.screen = "account"
        ui.field_index = 6  # Root filesystem row
        text = render(ui, 100, 32)
        self.assertIn("Root filesystem   btrfs", text)
        self.assertNotIn("Root filesystem   btrfs  ›", text)
        ui.handle_key("\n")
        self.assertEqual(ui.screen, "account")
        self.assertEqual(ui.field_index, 7)
        self.assertEqual(ui.form["root_filesystem"], "btrfs")
        ui.field_index = 6
        ui.handle_key("x")
        ui.handle_key("\x7f")
        ui.handle_key("\x15")
        self.assertEqual(ui.form["root_filesystem"], "btrfs")
        self.assertEqual(
            [value for value, _ in ui._picker_options_for("root_filesystem")],
            ["btrfs"],
        )

    def test_account_screen_has_no_explanatory_underlines_or_help_copy(self) -> None:
        ui = InstallerUI()
        ui.screen = "account"
        screen = render_screen(ui, 100, 32)
        text = screen.text()
        self.assertIn("> Full name", text)
        self.assertNotIn("Names and regional defaults", text)
        self.assertNotIn("Enter chooses timezone", text)
        self.assertFalse(screen.has_underline())

    def test_confirm_enter_starts_install_without_phrase_typing(self) -> None:
        ui = InstallerUI()
        ui.screen = "confirm"
        with mock.patch.object(ui, "_start_install") as start_install:
            ui.handle_key("\n")
            start_install.assert_called_once_with()
        screen = render_screen(ui, 100, 32)
        self.assertIn("Install Znertia", screen.text())
        self.assertFalse(screen.has_underline())

    def test_complete_screen_is_minimal_with_only_reboot(self) -> None:
        ui = InstallerUI()
        ui.screen = "complete"
        text = render(ui, 100, 32)
        self.assertIn("Installation complete", text)
        self.assertIn("ZNERTIA is ready to boot", text)
        self.assertIn("Reboot", text)
        for removed in (
            "Try the live desktop",
            "Installed to",
            "Remove the installation media",
            "ZRAM",
            "Elapsed",
        ):
            self.assertNotIn(removed, text)
        self.assertFalse(render_screen(ui, 100, 32).has_underline())

    def test_progress_step_has_no_underline(self) -> None:
        ui = InstallerUI()
        ui.screen = "progress"
        ui.progress_steps = [("partition", "Preparing target")]
        screen = render_screen(ui, 100, 26)
        self.assertNotIn("Try the live desktop", screen.text())
        self.assertFalse(screen.has_underline())


if __name__ == "__main__":
    unittest.main()
