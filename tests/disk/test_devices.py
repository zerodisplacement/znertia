from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from installer.disk.devices import (
    MIN_INSTALL_DISK_BYTES,
    discover_disks,
    find_disk,
    format_size,
)


def make_disk(
    root: Path,
    name: str,
    *,
    gib: int = 20,
    model: str = "Test Disk",
    vendor: str = "TestVendor",
    removable: bool = False,
    read_only: bool = False,
    partitions: tuple[int, ...] = (),
    majmin: str = "8:0",
    partition_majmin: dict[int, str] | None = None,
    holders: tuple[str, ...] = (),
) -> Path:
    sys_block = root / "sys" / "block"
    block = sys_block / name
    (block / "device").mkdir(parents=True, exist_ok=True)
    (block / "queue").mkdir(parents=True, exist_ok=True)
    (block / "device" / "model").write_text(model + "\n", encoding="utf-8")
    (block / "device" / "vendor").write_text(vendor + "\n", encoding="utf-8")
    sectors = gib * 1024 * 1024 * 1024 // 512
    (block / "size").write_text(f"{sectors}\n", encoding="utf-8")
    (block / "queue" / "logical_block_size").write_text("512\n", encoding="utf-8")
    (block / "removable").write_text("1\n" if removable else "0\n", encoding="utf-8")
    (block / "ro").write_text("1\n" if read_only else "0\n", encoding="utf-8")
    (block / "dev").write_text(majmin + "\n", encoding="utf-8")
    if holders:
        (block / "holders").mkdir()
        for holder in holders:
            (block / "holders" / holder).mkdir()
    partition_majmin = partition_majmin or {}
    for number in partitions:
        prefix = f"{name}p" if name[-1:].isdigit() else name
        part = block / f"{prefix}{number}"
        part.mkdir()
        (part / "partition").write_text(f"{number}\n", encoding="utf-8")
        (part / "dev").write_text(partition_majmin.get(number, f"8:{number}") + "\n", encoding="utf-8")
    return block


class DeviceDiscoveryTests(unittest.TestCase):
    def test_eligible_disk_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(root, "sda", gib=20, model="Example SSD", vendor="ACME")
            (root / "proc").mkdir()
            (root / "proc" / "self").mkdir()
            (root / "proc" / "self" / "mountinfo").write_text("", encoding="utf-8")
            (root / "proc" / "swaps").write_text("Filename Type Size Used Priority\n", encoding="utf-8")
            disks = discover_disks(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
            )
            self.assertEqual(len(disks), 1)
            disk = disks[0]
            self.assertEqual(disk.name, "sda")
            self.assertEqual(disk.path, "/dev/sda")
            self.assertEqual(disk.display_name, "ACME Example SSD")
            self.assertEqual(disk.size_bytes, 20 * 1024 ** 3)
            self.assertEqual(disk.size_human, "20.0 GiB")
            self.assertTrue(disk.eligible)
            self.assertEqual(disk.ineligibility_reasons(), ())

    def test_mounted_partition_makes_disk_ineligible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(root, "sda", partitions=(1, 2), partition_majmin={1: "8:1", 2: "8:2"})
            (root / "proc" / "self").mkdir(parents=True)
            (root / "proc" / "self" / "mountinfo").write_text(
                "100 1 8:2 / /mnt/data rw,relatime - ext4 /dev/sda2 rw\n"
                "101 1 8:1 / /boot rw - vfat /dev/sda1 rw\n",
                encoding="utf-8",
            )
            (root / "proc" / "swaps").write_text("Filename Type Size Used Priority\n", encoding="utf-8")
            disks = discover_disks(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
            )
            disk = disks[0]
            self.assertFalse(disk.eligible)
            reasons = " ".join(disk.ineligibility_reasons())
            self.assertIn("mounted", reasons)
            self.assertIn("/dev/sda2", reasons)
            self.assertIn("/dev/sda1", reasons)

    def test_read_only_small_held_and_swap_disks_are_ineligible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(root, "sda", read_only=True)
            make_disk(root, "sdb", gib=8)
            make_disk(root, "sdc", holders=("dm-0",))
            make_disk(root, "sdd", partitions=(1,), partition_majmin={1: "8:41"})
            (root / "proc" / "self").mkdir(parents=True)
            (root / "proc" / "self" / "mountinfo").write_text("", encoding="utf-8")
            (root / "proc" / "swaps").write_text(
                "Filename Type Size Used Priority\n/dev/sdd1 partition 1024 0 -1\n",
                encoding="utf-8",
            )
            disks = discover_disks(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
            )
            by_name = {disk.name: disk for disk in disks}
            self.assertIn("read-only", " ".join(by_name["sda"].ineligibility_reasons()))
            self.assertIn("too small", " ".join(by_name["sdb"].ineligibility_reasons()))
            self.assertIn("dm-0", " ".join(by_name["sdc"].ineligibility_reasons()))
            self.assertIn("swap", " ".join(by_name["sdd"].ineligibility_reasons()))

    def test_skip_pseudo_devices_and_include_nvme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(root, "loop0")
            make_disk(root, "zram0")
            make_disk(root, "nvme0n1", model="NVMe Drive", partitions=(1, 2))
            (root / "proc" / "self").mkdir(parents=True)
            (root / "proc" / "self" / "mountinfo").write_text("", encoding="utf-8")
            (root / "proc" / "swaps").write_text("Filename Type Size Used Priority\n", encoding="utf-8")
            disks = discover_disks(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
            )
            self.assertEqual([disk.name for disk in disks], ["nvme0n1"])
            self.assertEqual(disks[0].partitions, ("nvme0n1p1", "nvme0n1p2"))

    def test_live_boot_medium_is_ineligible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(
                root,
                "sda",
                partitions=(1, 2),
                partition_majmin={1: "8:1", 2: "8:2"},
            )
            (root / "proc" / "self").mkdir(parents=True)
            (root / "proc" / "self" / "mountinfo").write_text(
                "100 1 8:1 / /run/live/medium ro - iso9660 /dev/sda1 ro\n",
                encoding="utf-8",
            )
            (root / "proc" / "swaps").write_text(
                "Filename Type Size Used Priority\n", encoding="utf-8"
            )
            disks = discover_disks(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
            )
            self.assertFalse(disks[0].eligible)
            reasons = " ".join(disks[0].ineligibility_reasons())
            self.assertIn("live installation medium", reasons)

    def test_missing_sysfs_returns_empty(self) -> None:
        self.assertEqual(discover_disks(sys_block_root=Path("/nonexistent")), [])

    def test_partition_discovery_identifies_esp_and_eligibility(self) -> None:
        from installer.disk.devices import (
            discover_partitions,
            esp_for_disk,
            find_partition,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            block = make_disk(
                root,
                "sda",
                gib=200,
                partitions=(1, 2, 3, 4, 5),
                partition_majmin={1: "8:1", 2: "8:2", 3: "8:3", 4: "8:4", 5: "8:5"},
            )
            sizes = {1: 0.5, 2: 16, 3: 120, 4: 4, 5: 60}
            for number, gib in sizes.items():
                part = block / f"sda{number}"
                (part / "size").write_text(
                    str(int(gib * 1024 * 1024 * 1024 // 512)) + "\n", encoding="utf-8"
                )
                (part / "ro").write_text("0\n", encoding="utf-8")
            (root / "proc" / "self").mkdir(parents=True)
            (root / "proc" / "self" / "mountinfo").write_text(
                "100 1 8:1 / /boot/efi rw - vfat /dev/sda1 rw\n"
                "101 1 8:2 / /mnt/old rw - ext4 /dev/sda2 rw\n",
                encoding="utf-8",
            )
            (root / "proc" / "swaps").write_text(
                "Filename Type Size Used Priority\n/dev/sda4 partition 1024 0 -1\n",
                encoding="utf-8",
            )
            metadata = {
                "sda1": ("vfat", "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),
                "sda2": ("ext4", "0fc63daf-8483-4772-8e79-3d69d8477de4"),
                "sda3": ("ext4", "0fc63daf-8483-4772-8e79-3d69d8477de4"),
                "sda4": ("btrfs", "0fc63daf-8483-4772-8e79-3d69d8477de4"),
                "sda5": ("ntfs", "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"),
            }
            partitions = discover_partitions(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
                probe=lambda: metadata,
            )
            by_name = {part.name: part for part in partitions}
            self.assertEqual(
                sorted(by_name), ["sda1", "sda2", "sda3", "sda4", "sda5"]
            )
            self.assertTrue(by_name["sda1"].is_esp)
            self.assertFalse(by_name["sda3"].is_esp)
            self.assertEqual(by_name["sda3"].fstype, "ext4")
            self.assertEqual(by_name["sda3"].size_bytes, 120 * 1024 ** 3)
            self.assertTrue(by_name["sda3"].eligible)
            # ESP is reserved for boot; mounted, too-small, swap, and other OS
            # partitions are not valid root targets.
            self.assertIn("EFI System Partition", " ".join(by_name["sda1"].ineligibility_reasons()))
            self.assertIn("mounted", " ".join(by_name["sda2"].ineligibility_reasons()))
            self.assertIn("swap", " ".join(by_name["sda4"].ineligibility_reasons()))
            self.assertIn("too small", " ".join(by_name["sda4"].ineligibility_reasons()))
            self.assertFalse(by_name["sda5"].eligible)
            self.assertEqual(find_partition(partitions, "/dev/sda3"), by_name["sda3"])
            self.assertEqual(esp_for_disk(partitions, "sda"), by_name["sda1"])

    def test_unformatted_efi_type_is_reserved_as_esp(self) -> None:
        from installer.disk.devices import discover_partitions, esp_for_disk

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(root, "sda", gib=20, partitions=(1, 2))
            block = root / "sys" / "block" / "sda"
            for number, gib in ((1, 0.5), (2, 12)):
                part = block / f"sda{number}"
                (part / "size").write_text(
                    str(int(gib * 1024 ** 3 // 512)) + "\n", encoding="utf-8"
                )
                (part / "ro").write_text("0\n", encoding="utf-8")
            (root / "proc" / "self").mkdir(parents=True)
            (root / "proc" / "self" / "mountinfo").write_text("", encoding="utf-8")
            (root / "proc" / "swaps").write_text(
                "Filename Type Size Used Priority\n", encoding="utf-8"
            )
            metadata = {
                "sda1": ("", "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),
                "sda2": ("", "0fc63daf-8483-4772-8e79-3d69d8477de4"),
            }
            partitions = discover_partitions(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
                probe=lambda: metadata,
            )
            by_name = {part.name: part for part in partitions}
            self.assertTrue(by_name["sda1"].is_esp)
            self.assertIn(
                "EFI System Partition",
                " ".join(by_name["sda1"].ineligibility_reasons()),
            )
            self.assertFalse(by_name["sda2"].is_esp)
            self.assertTrue(by_name["sda2"].eligible)
            self.assertEqual(esp_for_disk(partitions, "sda"), by_name["sda1"])

    def test_format_size_and_find_disk(self) -> None:
        self.assertEqual(format_size(20 * 1024 ** 3), "20.0 GiB")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_disk(root, "sda")
            (root / "proc").mkdir()
            (root / "proc" / "self").mkdir()
            (root / "proc" / "self" / "mountinfo").write_text("", encoding="utf-8")
            (root / "proc" / "swaps").write_text("Filename Type Size Used Priority\n", encoding="utf-8")
            disks = discover_disks(
                sys_block_root=root / "sys" / "block",
                dev_root=Path("/dev"),
                mountinfo_path=root / "proc" / "self" / "mountinfo",
                swaps_path=root / "proc" / "swaps",
            )
            self.assertIsNotNone(find_disk(disks, "sda"))
            self.assertIsNotNone(find_disk(disks, "/dev/sda"))
            self.assertIsNone(find_disk(disks, "sdz"))


if __name__ == "__main__":
    unittest.main()
