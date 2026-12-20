from __future__ import annotations

import unittest

from installer.disk.devices import DiskError, DiskInfo
from installer.disk.plan import (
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


if __name__ == "__main__":
    unittest.main()
