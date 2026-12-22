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
    discover_disks,
    find_disk,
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
        }
        if include_secret:
            data["password"] = self.password
            data["root_password"] = self.root_password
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


def layout_for(disk: DiskInfo) -> tuple[PartitionSpec, ...]:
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
            filesystem="btrfs",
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
    if theme not in {"nord", "everforest"}:
        errors.append("theme must be 'nord' or 'everforest'")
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


def validate_plan(
    plan: InstallPlan,
    *,
    disks: Iterable[DiskInfo] | None = None,
    sys_block_root=None,
    dev_root=None,
    mountinfo_path=None,
    swaps_path=None,
    min_size_bytes: int = MIN_INSTALL_DISK_BYTES,
) -> DiskInfo:
    """Validate a plan against current read-only disk state.

    Returns the re-discovered :class:`DiskInfo` for the selected disk. Raises
    :class:`DiskError` before any destructive operation if the target is not
    currently safe to erase or if the plan is malformed.
    """

    _validate_text_fields(plan)
    if disks is None:
        kwargs = {"min_size_bytes": min_size_bytes}
        if sys_block_root is not None:
            kwargs["sys_block_root"] = sys_block_root
        if dev_root is not None:
            kwargs["dev_root"] = dev_root
        if mountinfo_path is not None:
            kwargs["mountinfo_path"] = mountinfo_path
        if swaps_path is not None:
            kwargs["swaps_path"] = swaps_path
        available = discover_disks(**kwargs)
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
    reasons = disk.ineligibility_reasons(min_size_bytes=min_size_bytes)
    if reasons:
        raise DiskError(
            f"target disk {disk.path} is not eligible: " + "; ".join(reasons)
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
    "HOSTNAME_RE",
    "InstallPlan",
    "KEYBOARD_RE",
    "LOCALE_RE",
    "PartitionSpec",
    "TIMEZONE_RE",
    "USERNAME_RE",
    "confirmation_phrase",
    "layout_for",
    "partition_paths",
    "validate_account_fields",
    "validate_passwords",
    "validate_plan",
    "validate_system_fields",
]
