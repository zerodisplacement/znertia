"""Installation plan model and validation for disk installation.

A plan describes the selected whole disk, the fixed safe partition layout,
and the target user/account settings. The target disk must be selected by an
exact disk identity from read-only discovery and confirmed with the literal
phrase ``ERASE <device path>``. No default disk is assumed.
"""

from __future__ import annotations

import re
import zoneinfo
from dataclasses import dataclass, field
from typing import Any, Iterable

from .devices import (
    DiskError,
    DiskInfo,
    MIN_INSTALL_DISK_BYTES,
    PartitionInfo,
    discover_disks,
    discover_partitions,
    esp_for_disk,
    find_disk,
    find_partition,
    format_size,
)

_MIB = 1024 * 1024
_GIB = 1024 * 1024 * 1024
ESP_SIZE_BYTES = 512 * _MIB
BIOS_BOOT_SIZE_BYTES = 1 * _MIB
LAYOUT_RESERVE_BYTES = 4 * _MIB  # GPT + alignment headroom
USERNAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
KEYBOARD_RE = re.compile(r"^[A-Za-z0-9_,-]{1,64}$")
LOCALE_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
TIMEZONE_RE = re.compile(r"^[A-Za-z0-9_+./-]{1,64}$")

RESIZE_KEEP_MIN_BYTES = MIN_INSTALL_DISK_BYTES


@dataclass(frozen=True)
class RootFilesystem:
    """Capability matrix for filesystems usable as the installed root.

    The installer and the updater both branch on this table: e.g. only
    ``btrfs`` offers snapshot rollback, only entries with ``shrink=True``
    may be the source of a non-destructive resize install. ``vfat`` is
    deliberately absent (ESP only — it cannot hold a Linux rootfs).
    Swap is provided by ZRAM, not a separate partition.
    """

    name: str
    label: str
    mkfs: str
    rollback: bool
    shrink: bool
    journal: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "rollback": self.rollback,
            "shrink": self.shrink,
            "journal": self.journal,
        }


ROOT_FILESYSTEMS: dict[str, RootFilesystem] = {
    "btrfs": RootFilesystem(
        "btrfs", "Btrfs (snapshots + rollback)", "mkfs.btrfs", True, True
    ),
    "ext4": RootFilesystem(
        "ext4", "ext4 (journaled, no snapshot rollback)", "mkfs.ext4", False, True
    ),
    "ext3": RootFilesystem(
        "ext3", "ext3 (legacy journaled, no rollback)", "mkfs.ext3", False, True
    ),
    # ext2 has no journal: power loss can mean fsck pain. Offered, warned.
    "ext2": RootFilesystem(
        "ext2",
        "ext2 (no journal — simple/legacy, not recommended)",
        "mkfs.ext2",
        False,
        True,
        journal=False,
    ),
    # XFS can grow online but cannot shrink — resize installs refuse it.
    "xfs": RootFilesystem(
        "xfs", "XFS (no shrink, no snapshot rollback)", "mkfs.xfs", False, False
    ),
    # Conservative: resize.f2fs shrink support varies by kernel/image.
    "f2fs": RootFilesystem(
        "f2fs", "f2fs (flash-friendly, no shrink)", "mkfs.f2fs", False, False
    ),
}

# fstypes reported by blkid for existing partitions, mapped to matrix names.
FSTYPE_ALIASES = {
    "btrfs": "btrfs",
    "ext4": "ext4",
    "ext3": "ext3",
    "ext2": "ext2",
    "xfs": "xfs",
    "f2fs": "f2fs",
}


def root_filesystem(name: str) -> RootFilesystem:
    try:
        return ROOT_FILESYSTEMS[name]
    except KeyError:
        raise DiskError(
            f"unsupported root filesystem {name!r}; choose one of: "
            + ", ".join(sorted(ROOT_FILESYSTEMS))
        ) from None


@dataclass(frozen=True)
class ExtraUser:
    """An optional additional login account created during installation."""

    username: str
    full_name: str
    password: str = field(repr=False, compare=False)

    def to_dict(self, *, include_secret: bool = False) -> dict[str, Any]:
        data = {"username": self.username, "full_name": self.full_name}
        if include_secret:
            data["password"] = self.password
        return data


@dataclass(frozen=True)
class PartitionSpec:
    number: int
    role: str
    label: str
    filesystem: str
    mountpoint: str
    size_bytes: int
    size_human: str
    device_suffix: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "role": self.role,
            "label": self.label,
            "filesystem": self.filesystem,
            "mountpoint": self.mountpoint,
            "size_bytes": self.size_bytes,
            "size_human": self.size_human,
            "device_suffix": self.device_suffix,
        }


@dataclass(frozen=True)
class InstallPlan:
    disk_name: str
    disk_path: str
    disk_model: str
    disk_size_bytes: int
    confirmation: str
    username: str
    full_name: str
    hostname: str
    password: str = field(repr=False, compare=False)
    root_password: str = field(repr=False, compare=False)
    keyboard_layout: str = "us"
    locale: str = "en_US.UTF-8"
    timezone: str = "Etc/UTC"
    theme: str = "nord"
    session_id: str = "znertia"
    target_kind: str = "disk"
    partition_name: str = ""
    partition_path: str = ""
    partition_size_bytes: int = 0
    partition_start_bytes: int = 0
    partition_fstype: str = ""
    esp_name: str = ""
    esp_path: str = ""
    esp_size_bytes: int = 0
    # Newly created/unformatted ESP selected in the partition editor: format it
    # during installation. Existing FAT32 ESPs leave this false and are kept.
    format_esp: bool = False
    # -- optional features (Additional features screen; all off by default)
    root_filesystem: str = "btrfs"
    encryption: str = "none"  # "none" | "luks"
    luks_passphrase: str = field(default="", repr=False, compare=False)
    raid_level: str = "none"  # "none" | "raid1" (whole-disk mode only)
    raid_disks: tuple[str, ...] = ()  # disk names, primary first
    extra_users: tuple[ExtraUser, ...] = ()
    # -- non-destructive resize installs (target_kind == "resize")
    # partition_* identify the *source* partition that keeps its data and
    # is shrunk; resize_new_* identify the partition created in freed space.
    resize_new_partition_name: str = ""
    resize_new_partition_path: str = ""
    resize_new_partition_size_bytes: int = 0

    @property
    def target_path(self) -> str:
        if self.target_kind == "partition":
            return self.partition_path
        if self.target_kind == "resize":
            return self.resize_new_partition_path
        return self.disk_path

    @property
    def target_model(self) -> str:
        return self.disk_model

    @property
    def target_size_bytes(self) -> int:
        if self.target_kind == "partition":
            return self.partition_size_bytes
        if self.target_kind == "resize":
            return self.resize_new_partition_size_bytes
        return self.disk_size_bytes

    @property
    def rollback_available(self) -> bool:
        """True only when the chosen root filesystem supports rollback."""
        spec = ROOT_FILESYSTEMS.get(self.root_filesystem)
        return bool(spec and spec.rollback)

    def to_dict(self, *, include_secret: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schema_version": 1,
            "disk_name": self.disk_name,
            "disk_path": self.disk_path,
            "disk_model": self.disk_model,
            "disk_size_bytes": self.disk_size_bytes,
            "confirmation": self.confirmation,
            "username": self.username,
            "full_name": self.full_name,
            "hostname": self.hostname,
            "keyboard_layout": self.keyboard_layout,
            "locale": self.locale,
            "timezone": self.timezone,
            "theme": self.theme,
            "session_id": self.session_id,
            "target_kind": self.target_kind,
            "partition_name": self.partition_name,
            "partition_path": self.partition_path,
            "partition_size_bytes": self.partition_size_bytes,
            "partition_start_bytes": self.partition_start_bytes,
            "partition_fstype": self.partition_fstype,
            "esp_name": self.esp_name,
            "esp_path": self.esp_path,
            "esp_size_bytes": self.esp_size_bytes,
            "format_esp": self.format_esp,
            "root_filesystem": self.root_filesystem,
            "encryption": self.encryption,
            "raid_level": self.raid_level,
            "raid_disks": list(self.raid_disks),
            "extra_users": [
                user.to_dict(include_secret=include_secret)
                for user in self.extra_users
            ],
            "resize_new_partition_name": self.resize_new_partition_name,
            "resize_new_partition_path": self.resize_new_partition_path,
            "resize_new_partition_size_bytes": (
                self.resize_new_partition_size_bytes
            ),
        }
        if include_secret:
            data["password"] = self.password
            data["root_password"] = self.root_password
            data["luks_passphrase"] = self.luks_passphrase
        return data

    def backend_payload(self) -> dict[str, Any]:
        """Payload sent to the privileged backend over stdin only."""

        return self.to_dict(include_secret=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InstallPlan":
        if not isinstance(data, dict):
            raise DiskError("installation plan must be a JSON object")
        try:
            return cls(
                disk_name=str(data["disk_name"]),
                disk_path=str(data["disk_path"]),
                disk_model=str(data["disk_model"]),
                disk_size_bytes=int(data["disk_size_bytes"]),
                confirmation=str(data["confirmation"]),
                username=str(data["username"]),
                full_name=str(data["full_name"]),
                hostname=str(data["hostname"]),
                password=str(data["password"]),
                root_password=str(data["root_password"]),
                keyboard_layout=str(data.get("keyboard_layout", "us")),
                locale=str(data.get("locale", "en_US.UTF-8")),
                timezone=str(data.get("timezone", "Etc/UTC")),
                theme=str(data.get("theme", "nord")),
                session_id=str(data.get("session_id", "znertia")),
                target_kind=str(data.get("target_kind", "disk")),
                partition_name=str(data.get("partition_name", "")),
                partition_path=str(data.get("partition_path", "")),
                partition_size_bytes=int(data.get("partition_size_bytes", 0)),
                partition_start_bytes=int(data.get("partition_start_bytes", 0)),
                partition_fstype=str(data.get("partition_fstype", "")),
                esp_name=str(data.get("esp_name", "")),
                esp_path=str(data.get("esp_path", "")),
                esp_size_bytes=int(data.get("esp_size_bytes", 0)),
                format_esp=bool(data.get("format_esp", False)),
                root_filesystem=str(data.get("root_filesystem", "btrfs")),
                encryption=str(data.get("encryption", "none")),
                luks_passphrase=str(data.get("luks_passphrase", "")),
                raid_level=str(data.get("raid_level", "none")),
                raid_disks=tuple(
                    str(name) for name in data.get("raid_disks", ()) or ()
                ),
                extra_users=tuple(
                    ExtraUser(
                        username=str(user["username"]),
                        full_name=str(user["full_name"]),
                        password=str(user.get("password", "")),
                    )
                    for user in (data.get("extra_users", ()) or ())
                ),
                resize_new_partition_name=str(
                    data.get("resize_new_partition_name", "")
                ),
                resize_new_partition_path=str(
                    data.get("resize_new_partition_path", "")
                ),
                resize_new_partition_size_bytes=int(
                    data.get("resize_new_partition_size_bytes", 0)
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise DiskError(f"malformed installation plan: {exc}") from exc


def confirmation_phrase(disk: DiskInfo | str) -> str:
    path = disk.path if isinstance(disk, DiskInfo) else str(disk)
    return f"ERASE {path}"


def partition_paths(disk: DiskInfo) -> dict[str, str]:
    base = disk.path
    prefix = base + ("p" if disk.name[-1:].isdigit() else "")
    return {
        "bios_boot": f"{prefix}1",
        "esp": f"{prefix}2",
        "root": f"{prefix}3",
    }


def layout_for(
    disk: DiskInfo,
    *,
    root_filesystem: str = "btrfs",
) -> tuple[PartitionSpec, ...]:
    try:
        spec = ROOT_FILESYSTEMS[root_filesystem]
    except KeyError:
        raise DiskError(
            f"unsupported root filesystem {root_filesystem!r}; choose one of: "
            + ", ".join(sorted(ROOT_FILESYSTEMS))
        ) from None
    root_size = max(
        0,
        disk.size_bytes
        - BIOS_BOOT_SIZE_BYTES
        - ESP_SIZE_BYTES
        - LAYOUT_RESERVE_BYTES,
    )
    return (
        PartitionSpec(
            number=1,
            role="bios_boot",
            label="",
            filesystem="BIOS boot (unformatted)",
            mountpoint="",
            size_bytes=BIOS_BOOT_SIZE_BYTES,
            size_human=format_size(BIOS_BOOT_SIZE_BYTES),
            device_suffix="1",
        ),
        PartitionSpec(
            number=2,
            role="esp",
            label="ZNERTIA_ESP",
            filesystem="FAT32 / EFI System",
            mountpoint="/boot/efi",
            size_bytes=ESP_SIZE_BYTES,
            size_human=format_size(ESP_SIZE_BYTES),
            device_suffix="2",
        ),
        PartitionSpec(
            number=3,
            role="root",
            label="ZNERTIA_ROOT",
            filesystem=spec.name,
            mountpoint="/",
            size_bytes=root_size,
            size_human=format_size(root_size),
            device_suffix="3",
        ),
    )


def _password_errors(label: str, value: str) -> list[str]:
    if not value or len(value) < 6 or len(value) > 1024:
        return [f"{label} must be between 6 and 1024 characters"]
    if any(ch in value for ch in "\x00\r\n"):
        return [f"{label} must not contain NUL or newline characters"]
    return []


def validate_system_fields(
    *,
    username: str,
    full_name: str,
    hostname: str,
    keyboard_layout: str = "us",
    locale: str = "en_US.UTF-8",
    timezone: str = "Etc/UTC",
    theme: str = "nord",
    session_id: str = "znertia",
) -> list[str]:
    errors: list[str] = []
    if not USERNAME_RE.fullmatch(username) or username == "root":
        errors.append(
            "username must start with a lowercase letter and contain only "
            "lowercase letters, digits, '_' or '-' (not 'root')"
        )
    if not full_name.strip() or len(full_name) > 128:
        errors.append("full name must be between 1 and 128 characters")
    elif any(ord(ch) < 32 for ch in full_name):
        errors.append("full name must not contain control characters")
    if not HOSTNAME_RE.fullmatch(hostname) or len(hostname) > 63:
        errors.append("hostname must be 1-63 letters, digits, or hyphens")
    if not KEYBOARD_RE.fullmatch(keyboard_layout):
        errors.append("keyboard layout contains invalid characters")
    if not LOCALE_RE.fullmatch(locale):
        errors.append("locale contains invalid characters")
    if (
        not TIMEZONE_RE.fullmatch(timezone)
        or ".." in timezone
        or timezone.startswith("/")
    ):
        errors.append("timezone contains invalid characters")
    else:
        try:
            zoneinfo.ZoneInfo(timezone)
        except (ValueError, zoneinfo.ZoneInfoNotFoundError):
            errors.append(f"unknown timezone: {timezone}")
    if theme not in {"nord", "everforest", "darknight"}:
        errors.append("theme must be 'nord', 'everforest', or 'darknight'")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", session_id):
        errors.append("session id contains invalid characters")
    return errors


def validate_passwords(
    *,
    password: str,
    root_password: str,
    password_confirm: str | None = None,
    root_password_confirm: str | None = None,
) -> list[str]:
    errors = _password_errors("password", password)
    errors.extend(_password_errors("root password", root_password))
    if password_confirm is not None and password != password_confirm:
        errors.append("passwords do not match")
    if root_password_confirm is not None and root_password != root_password_confirm:
        errors.append("root passwords do not match")
    return errors


def validate_account_fields(
    *,
    username: str,
    full_name: str,
    password: str,
    root_password: str,
    hostname: str,
    password_confirm: str | None = None,
    root_password_confirm: str | None = None,
    keyboard_layout: str = "us",
    locale: str = "en_US.UTF-8",
    timezone: str = "Etc/UTC",
    theme: str = "nord",
    session_id: str = "znertia",
) -> list[str]:
    errors = validate_system_fields(
        username=username,
        full_name=full_name,
        hostname=hostname,
        keyboard_layout=keyboard_layout,
        locale=locale,
        timezone=timezone,
        theme=theme,
        session_id=session_id,
    )
    errors.extend(
        validate_passwords(
            password=password,
            root_password=root_password,
            password_confirm=password_confirm,
            root_password_confirm=root_password_confirm,
        )
    )
    return errors


def _validate_optional_features(plan: InstallPlan) -> None:
    """Validate the opt-in Additional-features fields (all default off)."""
    root_filesystem(plan.root_filesystem)  # raises DiskError if unsupported

    if plan.encryption not in {"none", "luks"}:
        raise DiskError(f"unsupported encryption mode: {plan.encryption!r}")
    if plan.encryption == "luks":
        errors = _password_errors("LUKS passphrase", plan.luks_passphrase)
        if errors:
            raise DiskError(errors[0])

    if plan.raid_level not in {"none", "raid1"}:
        raise DiskError(f"unsupported RAID level: {plan.raid_level!r}")
    if plan.format_esp and plan.target_kind != "partition":
        raise DiskError("format_esp is only valid for partition installation")

    if plan.raid_level == "raid1":
        if plan.target_kind != "disk":
            raise DiskError("RAID1 requires whole-disk installation")
        if len(plan.raid_disks) < 2:
            raise DiskError("RAID1 requires at least two member disks")
        if len(set(plan.raid_disks)) != len(plan.raid_disks):
            raise DiskError("RAID1 member disks must be distinct")
        if plan.raid_disks[0] != plan.disk_name:
            raise DiskError("RAID1 primary disk must be the selected disk")

    seen: set[str] = {plan.username}
    for user in plan.extra_users:
        if not USERNAME_RE.fullmatch(user.username) or user.username == "root":
            raise DiskError(
                f"additional username {user.username!r} is invalid "
                "(lowercase letter, then lowercase letters/digits/_/-)"
            )
        if user.username in seen:
            raise DiskError(f"duplicate username: {user.username}")
        seen.add(user.username)
        if not user.full_name.strip() or len(user.full_name) > 128:
            raise DiskError(
                f"full name for {user.username} must be 1-128 characters"
            )
        if any(ord(ch) < 32 for ch in user.full_name):
            raise DiskError(f"full name for {user.username} has control characters")
        errors = _password_errors(
            f"password for {user.username}", user.password
        )
        if errors:
            raise DiskError(errors[0])


def _validate_text_fields(plan: InstallPlan) -> None:
    errors = validate_account_fields(
        username=plan.username,
        full_name=plan.full_name,
        password=plan.password,
        root_password=plan.root_password,
        hostname=plan.hostname,
        keyboard_layout=plan.keyboard_layout,
        locale=plan.locale,
        timezone=plan.timezone,
        theme=plan.theme,
        session_id=plan.session_id,
    )
    if errors:
        raise DiskError(errors[0])
    _validate_optional_features(plan)


def validate_plan(
    plan: InstallPlan,
    *,
    disks: Iterable[DiskInfo] | None = None,
    partitions: Iterable[PartitionInfo] | None = None,
    sys_block_root=None,
    dev_root=None,
    mountinfo_path=None,
    swaps_path=None,
    min_size_bytes: int = MIN_INSTALL_DISK_BYTES,
    partition_probe=None,
) -> DiskInfo:
    """Validate a plan against current read-only disk state.

    Returns the re-discovered parent :class:`DiskInfo` for the selected target.
    Raises :class:`DiskError` before any destructive operation if the target
    is not currently safe to erase/format or if the plan is malformed.
    """

    _validate_text_fields(plan)
    if plan.target_kind not in {"disk", "partition", "resize"}:
        raise DiskError(f"unsupported installation target: {plan.target_kind!r}")

    discovery_kwargs = {"min_size_bytes": min_size_bytes}
    if sys_block_root is not None:
        discovery_kwargs["sys_block_root"] = sys_block_root
    if dev_root is not None:
        discovery_kwargs["dev_root"] = dev_root
    if mountinfo_path is not None:
        discovery_kwargs["mountinfo_path"] = mountinfo_path
    if swaps_path is not None:
        discovery_kwargs["swaps_path"] = swaps_path
    if disks is None:
        available = discover_disks(**discovery_kwargs)
    else:
        available = list(disks)

    disk = find_disk(available, plan.disk_name)
    if disk is None:
        raise DiskError(f"selected disk no longer exists: {plan.disk_name!r}")
    if disk.path != plan.disk_path:
        raise DiskError(
            f"disk path changed: plan has {plan.disk_path}, system reports {disk.path}"
        )
    if disk.size_bytes != plan.disk_size_bytes:
        raise DiskError(
            f"disk size changed: plan has {plan.disk_size_bytes} bytes, "
            f"system reports {disk.size_bytes}"
        )
    if disk.model != plan.disk_model:
        raise DiskError(
            f"disk model changed: plan has {plan.disk_model!r}, system reports {disk.model!r}"
        )

    if plan.target_kind in {"partition", "resize"}:
        if partitions is None:
            partition_kwargs = dict(discovery_kwargs)
            if partition_probe is not None:
                partition_kwargs["probe"] = partition_probe
            available_partitions = discover_partitions(**partition_kwargs)
        else:
            available_partitions = list(partitions)
        partition = find_partition(available_partitions, plan.partition_name)
        if partition is None:
            raise DiskError(
                f"selected partition no longer exists: {plan.partition_name!r}"
            )
        if partition.path != plan.partition_path:
            raise DiskError(
                f"partition path changed: plan has {plan.partition_path}, "
                f"system reports {partition.path}"
            )
        if partition.disk_name != disk.name:
            raise DiskError(
                f"partition {partition.path} is not on selected disk {disk.path}"
            )
        if partition.size_bytes != plan.partition_size_bytes:
            raise DiskError(
                f"partition size changed: plan has {plan.partition_size_bytes} bytes, "
                f"system reports {partition.size_bytes}"
            )
        reasons = partition.ineligibility_reasons(min_size_bytes=min_size_bytes)
        if reasons:
            raise DiskError(
                f"target partition {partition.path} is not eligible: "
                + "; ".join(reasons)
            )
        esp = esp_for_disk(available_partitions, disk.name)
        if esp is None:
            raise DiskError(
                f"no EFI System Partition was found on {disk.path}; "
                "partition installation requires an existing ESP"
            )
        if not plan.esp_path or not plan.esp_name:
            raise DiskError(
                "partition installation plan is missing EFI System Partition identity"
            )
        if plan.esp_path:
            if esp.path != plan.esp_path:
                raise DiskError(
                    f"EFI System Partition changed: plan has {plan.esp_path}, "
                    f"system reports {esp.path}"
                )
            if plan.esp_name != esp.name:
                raise DiskError(
                    f"EFI System Partition name changed: plan has {plan.esp_name}, "
                    f"system reports {esp.name}"
                )
            if plan.esp_size_bytes and plan.esp_size_bytes != esp.size_bytes:
                raise DiskError(
                    f"EFI System Partition size changed: plan has {plan.esp_size_bytes}, "
                    f"system reports {esp.size_bytes}"
                )
        if esp.read_only:
            raise DiskError(
                f"EFI System Partition {esp.path} is read-only"
            )
        if plan.target_kind == "resize":
            # Non-destructive layout: the source partition keeps its data,
            # shrinks from the tail, and a new partition is created in the
            # freed space. The source filesystem must support shrinking and
            # must be unmounted (offline resize is the safe common path).
            if not plan.resize_new_partition_path or not plan.resize_new_partition_name:
                raise DiskError(
                    "resize installation plan is missing the new partition identity"
                )
            if partition.start_bytes <= 0:
                raise DiskError(
                    f"cannot determine the start offset of {partition.path}; "
                    "refusing to resize without a verified partition layout"
                )
            if plan.partition_start_bytes != partition.start_bytes:
                raise DiskError(
                    f"source partition start changed: plan has "
                    f"{plan.partition_start_bytes}, system reports "
                    f"{partition.start_bytes}"
                )
            source_spec_name = FSTYPE_ALIASES.get(
                (partition.fstype or plan.partition_fstype or "").lower(), ""
            )
            source_spec = ROOT_FILESYSTEMS.get(source_spec_name)
            if source_spec is None or not source_spec.shrink:
                raise DiskError(
                    f"source partition {partition.path} filesystem "
                    f"{partition.fstype or 'unknown'!r} cannot be shrunk safely; "
                    "choose a btrfs/ext2/ext3/ext4 partition or a destructive install"
                )
            if partition.mounted:
                raise DiskError(
                    f"source partition {partition.path} is mounted; "
                    "unmount it before a resize installation"
                )
            new_size = plan.resize_new_partition_size_bytes
            keep_bytes = max(min_size_bytes, RESIZE_KEEP_MIN_BYTES)
            if new_size < min_size_bytes:
                raise DiskError(
                    f"new partition size {format_size(new_size)} is below the "
                    f"minimum {format_size(min_size_bytes)}"
                )
            if partition.size_bytes - new_size < keep_bytes:
                raise DiskError(
                    f"source partition {partition.path} "
                    f"({format_size(partition.size_bytes)}) is too small to split: "
                    f"both the kept data and the new partition need at least "
                    f"{format_size(keep_bytes)}"
                )
            expected = confirmation_phrase(plan.resize_new_partition_path)
        else:
            expected = confirmation_phrase(plan.partition_path)
        if plan.confirmation != expected:
            raise DiskError(
                f"explicit destructive confirmation is required; type exactly: {expected}"
            )
        return disk

    reasons = disk.ineligibility_reasons(min_size_bytes=min_size_bytes)
    if reasons:
        raise DiskError(
            f"target disk {disk.path} is not eligible: " + "; ".join(reasons)
        )
    if plan.raid_level == "raid1":
        # Every member must be an eligible, near-equal disk. mdadm uses the
        # smallest member, so members far smaller than the primary would
        # silently waste most of it — require >= primary size - 1 GiB.
        slack = 1 * _GIB
        for member_name in plan.raid_disks[1:]:
            member = find_disk(available, member_name)
            if member is None:
                raise DiskError(
                    f"RAID member disk no longer exists: {member_name!r}"
                )
            member_reasons = member.ineligibility_reasons(
                min_size_bytes=min_size_bytes
            )
            if member_reasons:
                raise DiskError(
                    f"RAID member disk {member.path} is not eligible: "
                    + "; ".join(member_reasons)
                )
            if member.size_bytes < disk.size_bytes - slack:
                raise DiskError(
                    f"RAID member disk {member.path} "
                    f"({format_size(member.size_bytes)}) is much smaller than "
                    f"the primary {disk.path} ({format_size(disk.size_bytes)}); "
                    "RAID members must be near-equal in size"
                )
    expected = confirmation_phrase(disk)
    if plan.confirmation != expected:
        raise DiskError(
            f"explicit destructive confirmation is required; type exactly: {expected}"
        )
    return disk


__all__ = [
    "BIOS_BOOT_SIZE_BYTES",
    "ESP_SIZE_BYTES",
    "ExtraUser",
    "FSTYPE_ALIASES",
    "HOSTNAME_RE",
    "InstallPlan",
    "KEYBOARD_RE",
    "LOCALE_RE",
    "PartitionSpec",
    "RESIZE_KEEP_MIN_BYTES",
    "ROOT_FILESYSTEMS",
    "RootFilesystem",
    "TIMEZONE_RE",
    "USERNAME_RE",
    "confirmation_phrase",
    "layout_for",
    "partition_paths",
    "root_filesystem",
    "validate_account_fields",
    "validate_passwords",
    "validate_plan",
    "validate_system_fields",
]
