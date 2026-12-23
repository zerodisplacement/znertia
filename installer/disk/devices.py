"""Read-only target disk discovery for the ZNERTIA installer.

Nothing in this module writes to a block device. It reads sysfs, mountinfo,
and swap metadata so the installer can present real disks with model, size,
device path, and ineligibility reasons before any destructive action.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

MIN_INSTALL_DISK_BYTES = 12 * 1024 * 1024 * 1024  # 12 GiB
LIVE_MEDIUM_MOUNTPOINTS = (
    "/run/live/medium",
    "/lib/live/mount/medium",
)
_SKIP_PREFIXES = (
    "loop",
    "ram",
    "zram",
    "dm-",
    "md",
    "sr",
    "fd",
    "nbd",
    "rbd",
    "mtdblock",
    "zram",
)


class DiskError(ValueError):
    """Invalid or unsafe target disk selection."""


def _text(path: Path, *, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def _int(path: Path, *, default: int = 0) -> int:
    value = _text(path)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def format_size(size_bytes: int) -> str:
    gib = size_bytes / (1024 ** 3)
    if gib >= 10:
        return f"{gib:.1f} GiB"
    if gib >= 1:
        return f"{gib:.2f} GiB"
    mib = size_bytes / (1024 ** 2)
    return f"{mib:.0f} MiB"


@dataclass(frozen=True)
class DiskInfo:
    name: str
    path: str
    model: str
    vendor: str
    size_bytes: int
    removable: bool
    read_only: bool
    partitions: tuple[str, ...] = ()
    mounted: tuple[str, ...] = ()
    holders: tuple[str, ...] = ()

    @property
    def size_human(self) -> str:
        return format_size(self.size_bytes)

    @property
    def display_name(self) -> str:
        model = self.model or self.name
        vendor = self.vendor
        if vendor.startswith("0x"):
            vendor = ""
        if model == self.name and not vendor:
            if self.name.startswith("vd") or self.name.startswith("xvd"):
                return "Virtio block device"
            return f"Block device ({self.name})"
        if vendor and not model.lower().startswith(vendor.lower()):
            model = f"{vendor} {model}"
        return model

    def ineligibility_reasons(
        self, *, min_size_bytes: int = MIN_INSTALL_DISK_BYTES
    ) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.read_only:
            reasons.append("read-only device")
        if self.mounted:
            reasons.append("mounted: " + ", ".join(self.mounted))
        if self.holders:
            reasons.append("in use by: " + ", ".join(self.holders))
        if self.size_bytes < min_size_bytes:
            reasons.append(
                f"too small ({self.size_human}; minimum {format_size(min_size_bytes)})"
            )
        return tuple(reasons)

    @property
    def eligible(self) -> bool:
        return not self.ineligibility_reasons()


@dataclass(frozen=True)
class _Mount:
    majmin: str
    source: str
    mountpoint: str
    fstype: str


def _parse_mountinfo(path: Path) -> tuple[_Mount, ...]:
    mounts: list[_Mount] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 10 or "-" not in parts:
            continue
        try:
            separator = parts.index("-")
        except ValueError:
            continue
        if separator + 2 >= len(parts):
            continue
        mounts.append(
            _Mount(
                majmin=parts[2],
                mountpoint=parts[4],
                fstype=parts[separator + 1],
                source=parts[separator + 2],
            )
        )
    return tuple(mounts)


def _parse_swaps(path: Path) -> tuple[str, ...]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ()
    devices: list[str] = []
    for line in lines[1:]:
        fields = line.split()
        if fields:
            devices.append(fields[0])
    return tuple(devices)


def discover_disks(
    *,
    sys_block_root: Path = Path("/sys/block"),
    dev_root: Path = Path("/dev"),
    mountinfo_path: Path = Path("/proc/self/mountinfo"),
    swaps_path: Path = Path("/proc/swaps"),
    min_size_bytes: int = MIN_INSTALL_DISK_BYTES,
) -> list[DiskInfo]:
    """Return whole disks found in sysfs, sorted by name.

    The result is read-only discovery: no command is executed and no device
    is opened for writing. A disk with any mounted partition, swap use,
    holder, read-only flag, or insufficient capacity remains visible but is
    marked ineligible by :meth:`DiskInfo.ineligibility_reasons`.
    """

    sys_block_root = Path(sys_block_root)
    dev_root = Path(dev_root)
    if not sys_block_root.is_dir():
        return []

    mounts = _parse_mountinfo(Path(mountinfo_path))
    mounted_by_majmin: dict[str, list[str]] = {}
    mounted_by_source: dict[str, list[str]] = {}
    live_medium_majmin: set[str] = set()
    live_medium_sources: set[str] = set()
    for mount in mounts:
        mounted_by_majmin.setdefault(mount.majmin, []).append(mount.mountpoint)
        mounted_by_source.setdefault(mount.source, []).append(mount.mountpoint)
        mountpoint = mount.mountpoint.rstrip("/") or "/"
        if mountpoint in LIVE_MEDIUM_MOUNTPOINTS:
            if mount.majmin:
                live_medium_majmin.add(mount.majmin)
            if mount.source.startswith("/dev/"):
                live_medium_sources.add(mount.source)
    swaps = _parse_swaps(Path(swaps_path))

    disks: list[DiskInfo] = []
    for entry in sorted(sys_block_root.iterdir(), key=lambda item: item.name):
        name = entry.name
        if not entry.is_dir():
            continue
        if name.startswith(_SKIP_PREFIXES):
            continue
        if (entry / "partition").exists():
            continue
        sectors = _int(entry / "size")
        logical = _int(entry / "queue" / "logical_block_size", default=512)
        if logical <= 0:
            logical = 512
        size_bytes = sectors * logical
        if size_bytes <= 0:
            continue

        # Only present devices that are real block devices with a sysfs
        # device link or a conventional whole-disk name. This avoids exposing
        # synthetic kernel devices while keeping virtio/SCSI/NVMe/USB disks.
        has_device = (entry / "device").exists()
        if not has_device and not name.startswith(
            ("sd", "vd", "xvd", "hd", "nvme", "mmcblk")
        ):
            continue

        model = _text(entry / "device" / "model") or _text(entry / "device" / "name")
        vendor = _text(entry / "device" / "vendor")
        removable = _text(entry / "removable") == "1"
        read_only = _text(entry / "ro") == "1" or _text(
            entry / "queue" / "ro"
        ) == "1"

        partitions: list[str] = []
        for child in entry.iterdir():
            if child.is_dir() and (child / "partition").is_file():
                partitions.append(child.name)
        partitions.sort(
            key=lambda item: _int(entry / item / "partition", default=0)
        )

        blocks = [name, *partitions]
        reasons: list[str] = []
        for block in blocks:
            block_dev = entry / block if block != name else entry
            majmin = _text(block_dev / "dev")
            if majmin:
                for mountpoint in mounted_by_majmin.get(majmin, ()):
                    reasons.append(f"/dev/{block} mounted at {mountpoint}")
            source = str(dev_root / block)
            for mountpoint in mounted_by_source.get(source, ()):
                reasons.append(f"/dev/{block} mounted at {mountpoint}")
            if (majmin and majmin in live_medium_majmin) or source in live_medium_sources:
                reasons.append(f"/dev/{block} is the live installation medium")
            if source in swaps:
                reasons.append(f"/dev/{block} used as swap")

        holders: list[str] = []
        holders_dir = entry / "holders"
        if holders_dir.is_dir():
            holders = sorted(item.name for item in holders_dir.iterdir())

        disks.append(
            DiskInfo(
                name=name,
                path=str(dev_root / name),
                model=model or name,
                vendor=vendor,
                size_bytes=size_bytes,
                removable=removable,
                read_only=read_only,
                partitions=tuple(partitions),
                mounted=tuple(dict.fromkeys(reasons)),
                holders=tuple(holders),
            )
        )
    return disks


EFI_SYSTEM_PARTITION_TYPES = frozenset(
    {
        "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
        "0xef",
        "ef",
    }
)
LINUX_FILESYSTEM_TYPES = frozenset(
    {
        "0fc63daf-8483-4772-8e79-3d69d8477de4",
        "83",
        "0x83",
    }
)


def _lsblk_partition_metadata() -> dict[str, tuple[str, str]]:
    """Best-effort read-only fstype/partition-type lookup via lsblk."""

    try:
        result = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,FSTYPE,PARTTYPE"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return {}
        data = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    metadata: dict[str, tuple[str, str]] = {}

    def visit(items: Iterable[dict]) -> None:
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            if name:
                metadata[name] = (
                    str(item.get("fstype") or ""),
                    str(item.get("parttype") or ""),
                )
            children = item.get("children")
            if isinstance(children, list):
                visit(children)

    blockdevices = data.get("blockdevices")
    if isinstance(blockdevices, list):
        visit(blockdevices)
    return metadata


@dataclass(frozen=True)
class PartitionInfo:
    name: str
    path: str
    disk_name: str
    disk_path: str
    disk_model: str
    disk_size_bytes: int
    size_bytes: int
    start_bytes: int = 0
    fstype: str = ""
    part_type: str = ""
    removable: bool = False
    read_only: bool = False
    mounted: tuple[str, ...] = ()
    holders: tuple[str, ...] = ()

    @property
    def size_human(self) -> str:
        return format_size(self.size_bytes)

    @property
    def is_esp(self) -> bool:
        # A newly created EFI System partition may not be formatted yet (for
        # example after cfdisk sets its type). Treat the partition type GUID
        # (or MBR 0xef) as authoritative so it is reserved for the bootloader
        # and offered as an ESP; the backend formats it when plan.format_esp
        # is set. When the type is unavailable, fall back to a FAT filesystem.
        part_type = self.part_type.strip().lower()
        if part_type in EFI_SYSTEM_PARTITION_TYPES:
            return True
        fstype = self.fstype.strip().lower()
        return fstype in {"vfat", "fat", "fat32", "msdos"} and part_type == ""

    @property
    def is_linux_filesystem(self) -> bool:
        part_type = self.part_type.strip().lower()
        return part_type in {"", *LINUX_FILESYSTEM_TYPES}

    def ineligibility_reasons(
        self, *, min_size_bytes: int = MIN_INSTALL_DISK_BYTES
    ) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.read_only:
            reasons.append("read-only device")
        if self.is_esp:
            reasons.append("EFI System Partition (reserved for the bootloader)")
        if not self.is_linux_filesystem:
            reasons.append("not a Linux filesystem partition")
        if self.mounted:
            reasons.extend(self.mounted)
        if self.holders:
            reasons.append("in use by: " + ", ".join(self.holders))
        if self.size_bytes < min_size_bytes:
            reasons.append(
                f"too small ({self.size_human}; minimum {format_size(min_size_bytes)})"
            )
        return tuple(reasons)

    @property
    def eligible(self) -> bool:
        return not self.ineligibility_reasons()


def discover_partitions(
    *,
    sys_block_root: Path = Path("/sys/block"),
    dev_root: Path = Path("/dev"),
    mountinfo_path: Path = Path("/proc/self/mountinfo"),
    swaps_path: Path = Path("/proc/swaps"),
    min_size_bytes: int = MIN_INSTALL_DISK_BYTES,
    probe: Callable[[], Mapping[str, tuple[str, str]]] | None = None,
) -> list[PartitionInfo]:
    """Return partition entries for discovered disks (read-only)."""

    sys_block_root = Path(sys_block_root)
    dev_root = Path(dev_root)
    disks = discover_disks(
        sys_block_root=sys_block_root,
        dev_root=dev_root,
        mountinfo_path=mountinfo_path,
        swaps_path=swaps_path,
        min_size_bytes=min_size_bytes,
    )
    metadata = dict((probe or _lsblk_partition_metadata)())
    mounts = _parse_mountinfo(Path(mountinfo_path))
    mounted_by_majmin: dict[str, list[str]] = {}
    live_medium_majmin: set[str] = set()
    for mount in mounts:
        mounted_by_majmin.setdefault(mount.majmin, []).append(mount.mountpoint)
        mountpoint = mount.mountpoint.rstrip("/") or "/"
        if mountpoint in LIVE_MEDIUM_MOUNTPOINTS and mount.majmin:
            live_medium_majmin.add(mount.majmin)
    swaps = set(_parse_swaps(Path(swaps_path)))

    partitions: list[PartitionInfo] = []
    for disk in disks:
        disk_entry = sys_block_root / disk.name
        logical = _int(disk_entry / "queue" / "logical_block_size", default=512)
        if logical <= 0:
            logical = 512
        for partition_name in disk.partitions:
            part_entry = disk_entry / partition_name
            sectors = _int(part_entry / "size")
            size_bytes = sectors * logical
            if size_bytes <= 0:
                continue
            # /sys/block/<disk>/<part>/start is always expressed in 512-byte
            # sectors, independent of the device's logical block size.
            start_bytes = _int(part_entry / "start") * 512
            majmin = _text(part_entry / "dev")
            source = str(dev_root / partition_name)
            reasons: list[str] = []
            for mountpoint in mounted_by_majmin.get(majmin, ()):
                reasons.append(f"mounted at {mountpoint}")
            if (majmin and majmin in live_medium_majmin) or source in mounted_by_majmin:
                reasons.append("is the live installation medium")
            if source in swaps:
                reasons.append("used as swap")
            holders: list[str] = []
            holders_dir = part_entry / "holders"
            if holders_dir.is_dir():
                holders = sorted(item.name for item in holders_dir.iterdir())
            fstype, part_type = metadata.get(partition_name, ("", ""))
            partitions.append(
                PartitionInfo(
                    name=partition_name,
                    path=source,
                    disk_name=disk.name,
                    disk_path=disk.path,
                    disk_model=disk.display_name,
                    disk_size_bytes=disk.size_bytes,
                    size_bytes=size_bytes,
                    start_bytes=start_bytes,
                    fstype=str(fstype),
                    part_type=str(part_type),
                    removable=disk.removable,
                    read_only=disk.read_only
                    or _text(part_entry / "ro") == "1",
                    mounted=tuple(dict.fromkeys(reasons)),
                    holders=tuple(holders),
                )
            )
    return partitions


def find_partition(
    partitions: Iterable[PartitionInfo], name: str
) -> PartitionInfo | None:
    for partition in partitions:
        if partition.name == name or partition.path == name:
            return partition
    return None


def esp_for_disk(
    partitions: Iterable[PartitionInfo], disk_name: str
) -> PartitionInfo | None:
    for partition in partitions:
        if partition.disk_name == disk_name and partition.is_esp:
            return partition
    return None


def find_disk(disks: Iterable[DiskInfo], name: str) -> DiskInfo | None:
    for disk in disks:
        if disk.name == name or disk.path == name:
            return disk
    return None


__all__ = [
    "DiskError",
    "DiskInfo",
    "LIVE_MEDIUM_MOUNTPOINTS",
    "MIN_INSTALL_DISK_BYTES",
    "PartitionInfo",
    "discover_disks",
    "discover_partitions",
    "esp_for_disk",
    "find_disk",
    "find_partition",
    "format_size",
]
