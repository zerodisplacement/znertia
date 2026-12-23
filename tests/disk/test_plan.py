from __future__ import annotations

import unittest

from installer.disk.devices import DiskError, DiskInfo, PartitionInfo
from installer.disk.plan import (
    ExtraUser,
    InstallPlan,
    confirmation_phrase,
    layout_for,
    partition_paths,
    validate_account_fields,
    validate_plan,
)


def disk(name: str = "sda", path: str = "/dev/sda", size_bytes: int = 20 * 1024 ** 3) -> DiskInfo:
    return DiskInfo(
        name=name,
        path=path,
        model="Example SSD",
        vendor="ACME",
        size_bytes=size_bytes,
        removable=False,
        read_only=False,
    )


def plan_for(target: DiskInfo, **overrides: object) -> InstallPlan:
    values = {
        "disk_name": target.name,
        "disk_path": target.path,
        "disk_model": target.model,
        "disk_size_bytes": target.size_bytes,
        "confirmation": confirmation_phrase(target),
        "username": "alice",
        "full_name": "Alice Example",
        "hostname": "znertia",
        "password": "correct-horse",
        "root_password": "root-horse",
    }
    values.update(overrides)
    return InstallPlan(**values)  # type: ignore[arg-type]


class PlanLayoutTests(unittest.TestCase):
    def test_partition_paths_for_sd_and_nvme(self) -> None:
        self.assertEqual(
            partition_paths(disk()),
            {"bios_boot": "/dev/sda1", "esp": "/dev/sda2", "root": "/dev/sda3"},
        )
        nvme = disk("nvme0n1", "/dev/nvme0n1")
        self.assertEqual(
            partition_paths(nvme),
            {
                "bios_boot": "/dev/nvme0n1p1",
                "esp": "/dev/nvme0n1p2",
                "root": "/dev/nvme0n1p3",
            },
        )

    def test_layout_has_bios_boot_esp_and_root(self) -> None:
        partitions = layout_for(disk())
        self.assertEqual([p.role for p in partitions], ["bios_boot", "esp", "root"])
        self.assertEqual(partitions[1].filesystem, "FAT32 / EFI System")
        self.assertEqual(partitions[1].mountpoint, "/boot/efi")
        self.assertEqual(partitions[2].mountpoint, "/")
        self.assertGreater(partitions[2].size_bytes, 18 * 1024 ** 3)

    def test_confirmation_is_exact_disk_path(self) -> None:
        target = disk()
        self.assertEqual(confirmation_phrase(target), "ERASE /dev/sda")
        self.assertEqual(confirmation_phrase("/dev/nvme0n1"), "ERASE /dev/nvme0n1")


class PlanValidationTests(unittest.TestCase):
    def test_valid_plan_matches_selected_disk(self) -> None:
        target = disk()
        result = validate_plan(plan_for(target), disks=[target])
        self.assertEqual(result, target)

    def test_confirmation_mismatch_rejected(self) -> None:
        target = disk()
        with self.assertRaises(DiskError) as raised:
            validate_plan(plan_for(target, confirmation="yes"), disks=[target])
        self.assertIn("ERASE /dev/sda", str(raised.exception))

    def test_mounted_or_missing_or_changed_disk_rejected(self) -> None:
        target = disk()
        mounted = DiskInfo(
            name=target.name,
            path=target.path,
            model=target.model,
            vendor=target.vendor,
            size_bytes=target.size_bytes,
            removable=False,
            read_only=False,
            mounted=("/dev/sda1 mounted at /",),
        )
        with self.assertRaises(DiskError):
            validate_plan(plan_for(target), disks=[mounted])
        with self.assertRaises(DiskError):
            validate_plan(plan_for(target), disks=[])
        changed = DiskInfo(
            name=target.name,
            path=target.path,
            model="Different Model",
            vendor=target.vendor,
            size_bytes=target.size_bytes,
            removable=False,
            read_only=False,
        )
        with self.assertRaises(DiskError):
            validate_plan(plan_for(target), disks=[changed])
        smaller = DiskInfo(
            name=target.name,
            path=target.path,
            model=target.model,
            vendor=target.vendor,
            size_bytes=target.size_bytes - 1,
            removable=False,
            read_only=False,
        )
        with self.assertRaises(DiskError):
            validate_plan(plan_for(target), disks=[smaller])

    def test_invalid_account_fields_rejected(self) -> None:
        errors = validate_account_fields(
            username="root",
            full_name="",
            password="short",
            root_password="bad",
            hostname="-bad-",
        )
        self.assertEqual(len(errors), 5)
        self.assertTrue(
            validate_account_fields(
                username="alice",
                full_name="Alice Example",
                password="secret1",
                root_password="rootsecret1",
                hostname="znertia",
            )
            == []
        )
        with self.assertRaises(DiskError):
            validate_plan(plan_for(disk(), username="root"), disks=[disk()])
        with self.assertRaises(DiskError):
            validate_plan(plan_for(disk(), password="bad"), disks=[disk()])
        with self.assertRaises(DiskError):
            validate_plan(plan_for(disk(), root_password="bad"), disks=[disk()])
        with self.assertRaises(DiskError):
            validate_plan(plan_for(disk(), hostname="bad host"), disks=[disk()])
        with self.assertRaises(DiskError):
            validate_plan(plan_for(disk(), timezone="Mars/Olympus"), disks=[disk()])
        nested = plan_for(
            target := disk(),
            timezone="Asia/Kolkata",
            locale="hi_IN.UTF-8",
            keyboard_layout="in",
        )
        self.assertEqual(validate_plan(nested, disks=[target]), target)

    def test_plan_serialization_hides_passwords_by_default(self) -> None:
        target = disk()
        plan = plan_for(target)
        self.assertNotIn("correct-horse", repr(plan))
        self.assertNotIn("root-horse", repr(plan))
        public = plan.to_dict()
        self.assertNotIn("password", public)
        self.assertNotIn("root_password", public)
        backend = plan.to_dict(include_secret=True)
        self.assertEqual(backend["password"], "correct-horse")
        self.assertEqual(backend["root_password"], "root-horse")
        rebuilt = InstallPlan.from_dict(backend)
        self.assertEqual(rebuilt, plan)

    def test_partition_plan_validation_and_serialization(self) -> None:
        parent = disk()
        esp = PartitionInfo(
            name="sda1",
            path="/dev/sda1",
            disk_name="sda",
            disk_path="/dev/sda",
            disk_model="Example SSD",
            disk_size_bytes=20 * 1024 ** 3,
            size_bytes=512 * 1024 ** 2,
            fstype="vfat",
            part_type="c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
        )
        target = PartitionInfo(
            name="sda3",
            path="/dev/sda3",
            disk_name="sda",
            disk_path="/dev/sda",
            disk_model="Example SSD",
            disk_size_bytes=20 * 1024 ** 3,
            size_bytes=18 * 1024 ** 3,
            fstype="ext4",
            part_type="0fc63daf-8483-4772-8e79-3d69d8477de4",
        )
        plan = InstallPlan(
            disk_name="sda",
            disk_path="/dev/sda",
            disk_model="Example SSD",
            disk_size_bytes=20 * 1024 ** 3,
            confirmation="ERASE /dev/sda3",
            username="alice",
            full_name="Alice Example",
            hostname="znertia",
            password="correct-horse",
            root_password="root-horse",
            target_kind="partition",
            partition_name="sda3",
            partition_path="/dev/sda3",
            partition_size_bytes=18 * 1024 ** 3,
            partition_fstype="ext4",
            esp_name="sda1",
            esp_path="/dev/sda1",
            esp_size_bytes=512 * 1024 ** 2,
        )
        self.assertEqual(validate_plan(plan, disks=[parent], partitions=[esp, target]), parent)
        self.assertEqual(plan.target_path, "/dev/sda3")
        self.assertEqual(plan.target_size_bytes, 18 * 1024 ** 3)
        rebuilt = InstallPlan.from_dict(plan.to_dict(include_secret=True))
        self.assertEqual(rebuilt.target_kind, "partition")
        self.assertEqual(rebuilt.partition_path, "/dev/sda3")
        self.assertEqual(rebuilt.esp_path, "/dev/sda1")
        with self.assertRaises(DiskError) as raised:
            validate_plan(
                plan_for(parent, target_kind="partition", partition_name="sda3",
                         partition_path="/dev/sda3", partition_size_bytes=18 * 1024 ** 3,
                         esp_name="sda1", esp_path="/dev/sda1", confirmation="ERASE /dev/sda"),
                disks=[parent],
                partitions=[esp, target],
            )
        self.assertIn("ERASE /dev/sda3", str(raised.exception))
        with self.assertRaises(DiskError):
            validate_plan(plan, disks=[parent], partitions=[esp])
        mounted_target = PartitionInfo(
            name="sda3", path="/dev/sda3", disk_name="sda", disk_path="/dev/sda",
            disk_model="Example SSD", disk_size_bytes=20 * 1024 ** 3,
            size_bytes=18 * 1024 ** 3, fstype="ext4",
            part_type="0fc63daf-8483-4772-8e79-3d69d8477de4",
            mounted=("mounted at /mnt/data",),
        )
        with self.assertRaises(DiskError):
            validate_plan(plan, disks=[parent], partitions=[esp, mounted_target])
        with self.assertRaises(DiskError):
            validate_plan(plan, disks=[parent], partitions=[target])  # no ESP
        import dataclasses

        with_esp_format = dataclasses.replace(plan, format_esp=True)
        self.assertEqual(
            validate_plan(with_esp_format, disks=[parent], partitions=[esp, target]),
            parent,
        )
        self.assertTrue(with_esp_format.to_dict()["format_esp"])
        self.assertTrue(
            InstallPlan.from_dict(with_esp_format.to_dict(include_secret=True)).format_esp
        )
        with self.assertRaises(DiskError):
            validate_plan(
                dataclasses.replace(plan_for(parent), format_esp=True),
                disks=[parent],
            )

    def test_optional_filesystem_and_features_validation(self) -> None:
        target = disk()
        # ext4 whole-disk plan validates and records no rollback.
        plan = plan_for(target, root_filesystem="ext4")
        self.assertEqual(validate_plan(plan, disks=[target]), target)
        self.assertFalse(plan.rollback_available)
        self.assertTrue(plan_for(target).rollback_available)
        # Unknown filesystem rejected.
        with self.assertRaises(DiskError):
            validate_plan(
                plan_for(target, root_filesystem="ntfs"), disks=[target]
            )
        # LUKS requires a real passphrase; passphrase never in public dict.
        with self.assertRaises(DiskError):
            validate_plan(
                plan_for(target, encryption="luks", luks_passphrase="short"),
                disks=[target],
            )
        luks_plan = plan_for(
            target, encryption="luks", luks_passphrase="disk-secret-1"
        )
        self.assertEqual(validate_plan(luks_plan, disks=[target]), target)
        self.assertNotIn("luks_passphrase", luks_plan.to_dict())
        self.assertNotIn("disk-secret-1", repr(luks_plan.to_dict()))
        self.assertEqual(
            luks_plan.backend_payload()["luks_passphrase"], "disk-secret-1"
        )
        # RAID1 needs two distinct near-equal eligible disks.
        second = disk("sdb", "/dev/sdb")
        raid_plan = plan_for(
            target, raid_level="raid1", raid_disks=("sda", "sdb")
        )
        self.assertEqual(
            validate_plan(raid_plan, disks=[target, second]), target
        )
        with self.assertRaises(DiskError):
            validate_plan(raid_plan, disks=[target])  # member missing
        with self.assertRaises(DiskError):
            validate_plan(
                plan_for(
                    target,
                    raid_level="raid1",
                    raid_disks=("sda", "sda"),
                ),
                disks=[target],
            )
        # Extra users: valid one passes, duplicates/collisions rejected.
        ok = plan_for(
            target,
            extra_users=(ExtraUser("bob", "Bob Example", "bob-secret-1"),),
        )
        self.assertEqual(validate_plan(ok, disks=[target]), target)
        self.assertNotIn("bob-secret-1", repr(ok.to_dict()))
        with self.assertRaises(DiskError):
            validate_plan(
                plan_for(
                    target,
                    extra_users=(ExtraUser("alice", "A", "alice-secret-1"),),
                ),
                disks=[target],
            )

    def test_resize_plan_requires_shrinkable_source(self) -> None:
        parent = disk(size_bytes=64 * 1024**3)
        esp = PartitionInfo(
            name="sda1", path="/dev/sda1", disk_name="sda", disk_path="/dev/sda",
            disk_model="Example SSD", disk_size_bytes=64 * 1024**3,
            size_bytes=512 * 1024**2, fstype="vfat",
            part_type="c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
        )
        source = PartitionInfo(
            name="sda3", path="/dev/sda3", disk_name="sda", disk_path="/dev/sda",
            disk_model="Example SSD", disk_size_bytes=64 * 1024**3,
            size_bytes=48 * 1024**3, start_bytes=1024**2, fstype="ext4",
            part_type="0fc63daf-8483-4772-8e79-3d69d8477de4",
        )
        common = {
            "disk_name": "sda", "disk_path": "/dev/sda",
            "disk_model": "Example SSD", "disk_size_bytes": 64 * 1024**3,
            "username": "alice", "full_name": "Alice Example",
            "hostname": "znertia", "password": "correct-horse",
            "root_password": "root-horse", "target_kind": "resize",
            "partition_name": "sda3", "partition_path": "/dev/sda3",
            "partition_size_bytes": 48 * 1024**3,
            "partition_start_bytes": 1024**2,
            "partition_fstype": "ext4",
            "esp_name": "sda1", "esp_path": "/dev/sda1",
            "esp_size_bytes": 512 * 1024**2,
            "resize_new_partition_name": "sda4",
            "resize_new_partition_path": "/dev/sda4",
            "resize_new_partition_size_bytes": 24 * 1024**3,
            "confirmation": "ERASE /dev/sda4",
        }
        plan = InstallPlan(**common)  # type: ignore[arg-type]
        self.assertEqual(
            validate_plan(plan, disks=[parent], partitions=[esp, source]),
            parent,
        )
        shifted = InstallPlan(
            **{**common, "partition_start_bytes": 0}  # type: ignore[arg-type]
        )
        with self.assertRaises(DiskError):
            validate_plan(shifted, disks=[parent], partitions=[esp, source])
        xfs_source = PartitionInfo(
            name="sda3", path="/dev/sda3", disk_name="sda", disk_path="/dev/sda",
            disk_model="Example SSD", disk_size_bytes=64 * 1024**3,
            size_bytes=48 * 1024**3, start_bytes=1024**2, fstype="xfs",
            part_type="0fc63daf-8483-4772-8e79-3d69d8477de4",
        )
        xfs_plan = InstallPlan(
            **{**common, "partition_fstype": "xfs"}  # type: ignore[arg-type]
        )
        with self.assertRaises(DiskError):
            validate_plan(xfs_plan, disks=[parent], partitions=[esp, xfs_source])


if __name__ == "__main__":
    unittest.main()
