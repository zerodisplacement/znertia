#!/usr/bin/env python3
"""ZNERTIA full-screen installer UI (curses, pure black/white, ANSI Shadow).

Runs inside the live kiosk terminal and drives the privileged disk backend
through ``sudo -n``. The UI never writes to disks itself, never stores or logs
passwords, and requires an exact ``ERASE <device>`` confirmation before the
backend can start destructive work.
"""

from __future__ import annotations

import curses
import datetime as dt
import json
import locale
import os
import platform
import queue
import re
import subprocess
import sys
import textwrap
import threading
import time
import zoneinfo
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from installer.disk.devices import (  # noqa: E402
    DiskInfo,
    MIN_INSTALL_DISK_BYTES,
    PartitionInfo,
    discover_disks,
    discover_partitions,
    esp_for_disk,
    format_size,
)
from installer.disk.plan import (  # noqa: E402
    ROOT_FILESYSTEMS,
    USERNAME_RE,
    ExtraUser,
    InstallPlan,
    confirmation_phrase,
    layout_for,
    validate_passwords,
    validate_system_fields,
)
from installer.lib.payload import inspect_payload  # noqa: E402
from installer.lib.runner import Runner  # noqa: E402

PAYLOAD_ROOT = Path("/opt/znertia/payload")
BRANDING_UNICODE = REPO_ROOT / "src" / "branding" / "znertia-wordmark.txt"
BRANDING_ASCII = REPO_ROOT / "src" / "branding" / "znertia-wordmark.ascii.txt"
LIVE_SESSION_EXIT_CODE = 42
DEFAULT_ZONEINFO_TAB = Path("/usr/share/zoneinfo/zone1970.tab")
DEFAULT_XKB_RULES = Path("/usr/share/X11/xkb/rules/base.lst")

SYSTEM_FIELDS = (
    ("full_name", "Full name", "text"),
    ("username", "Username", "text"),
    ("hostname", "Hostname", "text"),
    ("timezone", "Timezone", "picker"),
    ("keyboard_layout", "Keyboard layout", "picker"),
    ("locale", "Locale", "picker"),
    ("root_filesystem", "Root filesystem", "picker"),
)

PASSWORD_FIELDS = (
    ("password", "User password", "password"),
    ("password_confirm", "Confirm user password", "password_confirm"),
    ("root_password", "Root password", "root_password"),
    ("root_password_confirm", "Confirm root password", "root_password_confirm"),
)
# The backend always runs these phases in this order. Keeping the plan in the
# UI means the progress denominator is known up front and never renumbers as
# STEP lines arrive (1/1, 1/2, 2/3, ...).
INSTALL_STEP_PLAN: tuple[tuple[str, str], ...] = (
    ("partition", "Preparing target partition"),
    ("format", "Formatting target filesystems"),
    ("mount", "Mounting target filesystems"),
    ("copy", "Copying ZNERTIA base system"),
    ("configure", "Configuring system and accounts"),
    ("deploy", "Deploying ZNERTIA desktop"),
    ("bootloader", "Installing bootloader and initramfs"),
    ("finish", "Syncing disks and finishing up"),
)
SUPPORTED_LOCALES = (
    ("en_US.UTF-8", "English (United States)"),
    ("en_GB.UTF-8", "English (United Kingdom)"),
    ("de_DE.UTF-8", "German"),
    ("fr_FR.UTF-8", "French"),
    ("es_ES.UTF-8", "Spanish"),
    ("it_IT.UTF-8", "Italian"),
    ("pt_BR.UTF-8", "Portuguese (Brazil)"),
    ("ru_RU.UTF-8", "Russian"),
    ("hi_IN.UTF-8", "Hindi"),
    ("ja_JP.UTF-8", "Japanese"),
    ("zh_CN.UTF-8", "Chinese (Simplified)"),
    ("ko_KR.UTF-8", "Korean"),
    ("pl_PL.UTF-8", "Polish"),
    ("nl_NL.UTF-8", "Dutch"),
    ("tr_TR.UTF-8", "Turkish"),
)
FALLBACK_KEYMAPS = (
    ("us", "English (US)"),
    ("gb", "English (UK)"),
    ("de", "German"),
    ("fr", "French"),
    ("es", "Spanish"),
    ("it", "Italian"),
    ("pt", "Portuguese"),
    ("br", "Portuguese (Brazil)"),
    ("in", "Indian"),
    ("ru", "Russian"),
    ("pl", "Polish"),
    ("nl", "Dutch"),
    ("se", "Swedish"),
    ("no", "Norwegian"),
    ("dk", "Danish"),
    ("fi", "Finnish"),
    ("tr", "Turkish"),
    ("jp", "Japanese"),
    ("cn", "Chinese"),
    ("kr", "Korean"),
)
FALLBACK_TIMEZONES = (
    "Asia/Kolkata",
    "Asia/Tokyo",
    "Asia/Singapore",
    "Europe/London",
    "Europe/Berlin",
    "Europe/Paris",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "Australia/Sydney",
)


def _utc_offset_label(value: str) -> str:
    try:
        now = dt.datetime.now(dt.timezone.utc).astimezone(zoneinfo.ZoneInfo(value))
    except Exception:  # noqa: BLE001 - unavailable tzdata for a single zone
        return ""
    offset = now.utcoffset()
    if offset is None:
        return ""
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    total_minutes = abs(total_minutes)
    return f"UTC{sign}{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def load_timezone_options(
    tab_path: Path = DEFAULT_ZONEINFO_TAB,
) -> list[tuple[str, str]]:
    zones = {"Etc/UTC"}
    try:
        lines = Path(tab_path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        columns = stripped.split("\t")
        if len(columns) >= 3:
            value = columns[2].strip()
            if value:
                zones.add(value)
    if len(zones) == 1:
        zones.update(FALLBACK_TIMEZONES)
    ordered = sorted(zones, key=lambda value: (value != "Etc/UTC", value.lower()))
    options: list[tuple[str, str]] = []
    for value in ordered:
        if value == "Etc/UTC":
            label = "UTC — Coordinated Universal Time"
        else:
            offset = _utc_offset_label(value)
            label = f"{value}  ({offset})" if offset else value
        options.append((value, label))
    return options


def load_keyboard_options(
    rules_path: Path = DEFAULT_XKB_RULES,
) -> list[tuple[str, str]]:
    options: list[tuple[str, str]] = []
    try:
        lines = Path(rules_path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    in_layout = False
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("!"):
            in_layout = stripped == "! layout"
            continue
        if not in_layout:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        code, description = parts
        if not re.fullmatch(r"[A-Za-z0-9_,-]{1,64}", code):
            continue
        options.append((code, description.strip()))
    if not options:
        options = list(FALLBACK_KEYMAPS)
    seen: set[str] = set()
    result: list[tuple[str, str]] = []
    for code, description in options:
        if code in seen:
            continue
        seen.add(code)
        result.append((code, f"{description} ({code})"))
    return result


def load_locale_options() -> list[tuple[str, str]]:
    return [(value, f"{label}  ({value})") for value, label in SUPPORTED_LOCALES]


def filter_picker_options(
    options: list[tuple[str, str]], query: str
) -> list[tuple[str, str]]:
    terms = [term for term in query.lower().split() if term]
    if not terms:
        return list(options)
    matched: list[tuple[str, str]] = []
    for value, label in options:
        haystack = f"{value} {label}".lower()
        if all(term in haystack for term in terms):
            matched.append((value, label))
    return matched


@dataclass(frozen=True)
class CheckItem:
    key: str
    label: str
    status: str  # OK, WARN, FAIL, INFO
    detail: str
    fatal: bool = False


@dataclass(frozen=True)
class TargetOption:
    """A selectable target: whole disk, cfdisk editor row, or root partition."""

    kind: str
    disk: DiskInfo
    partition: PartitionInfo | None = None
    esp: PartitionInfo | None = None
    reason: str = ""
    # kind == "resize": the non-destructive scheme. `partition` is the
    # source whose data is kept; these describe the partition created in
    # the freed tail space.
    resize_new_name: str = ""
    resize_new_path: str = ""
    resize_new_size: int = 0

    @property
    def path(self) -> str:
        if self.kind == "resize" and self.resize_new_path:
            return self.resize_new_path
        return self.partition.path if self.partition is not None else self.disk.path

    @property
    def name(self) -> str:
        if self.kind == "resize" and self.resize_new_name:
            return self.resize_new_name
        return self.partition.name if self.partition is not None else self.disk.name

    @property
    def display_name(self) -> str:
        if self.partition is None:
            return self.disk.display_name
        return self.partition.disk_model or self.disk.display_name

    @property
    def size_bytes(self) -> int:
        if self.kind == "resize" and self.resize_new_size:
            return self.resize_new_size
        if self.partition is not None:
            return self.partition.size_bytes
        return self.disk.size_bytes

    @property
    def size_human(self) -> str:
        return format_size(self.size_bytes)

    @property
    def eligible(self) -> bool:
        return not self.reason

    @property
    def confirmation(self) -> str:
        return confirmation_phrase(self.path)


def load_wordmark(max_width: int, *, repo_root: Path = REPO_ROOT) -> list[str]:
    """Return a centeredable wordmark that fits within ``max_width``.

    Every line is padded to the block width so callers centering each line
    individually keep the columns aligned even when the terminal width has an
    odd number of columns (the ANSI Shadow source has a shorter first row).
    """

    for relative in (
        Path("src/branding/znertia-wordmark.txt"),
        Path("src/branding/znertia-wordmark.ascii.txt"),
    ):
        try:
            text = (repo_root / relative).read_text(encoding="utf-8")
        except OSError:
            continue
        lines = [line.rstrip("\n") for line in text.splitlines()]
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            width = max(len(line) for line in lines)
            if width <= max_width:
                return [line.ljust(width) for line in lines]
    return ["ZNERTIA"]


def _memory_mib(meminfo: Path = Path("/proc/meminfo")) -> int:
    try:
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                fields = line.split()
                return int(fields[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def collect_checks(
    *,
    repo_root: Path = REPO_ROOT,
    payload_root: Path = PAYLOAD_ROOT,
    sys_block_root: Path = Path("/sys/block"),
    efi_root: Path = Path("/sys/firmware/efi"),
    meminfo: Path = Path("/proc/meminfo"),
    disks: list[DiskInfo] | None = None,
    partitions: list[PartitionInfo] | None = None,
    root_probe: Callable[[], bool] | None = None,
    arch: str | None = None,
) -> list[CheckItem]:
    """Run read-only hardware/compatibility checks for the installer UI."""

    checks: list[CheckItem] = []
    machine = arch or platform.machine()
    if machine in {"x86_64", "amd64"}:
        checks.append(CheckItem("arch", "Architecture", "OK", "x86_64 (amd64)"))
    else:
        checks.append(
            CheckItem(
                "arch",
                "Architecture",
                "FAIL",
                f"unsupported architecture: {machine} (amd64 required)",
                fatal=True,
            )
        )

    if efi_root.is_dir():
        checks.append(CheckItem("uefi", "Firmware", "OK", "UEFI firmware detected"))
    else:
        checks.append(
            CheckItem(
                "uefi",
                "Firmware",
                "WARN",
                "not booted in UEFI mode; the installer writes a UEFI bootloader to the ESP",
            )
        )

    if root_probe is None:
        def root_probe() -> bool:
            try:
                result = Runner().run(["sudo", "-n", "true"], timeout=5.0)
                return result.ok
            except Exception:  # noqa: BLE001
                return False

    if root_probe():
        checks.append(CheckItem("root", "Installer privileges", "OK", "passwordless sudo available"))
    else:
        checks.append(
            CheckItem(
                "root",
                "Installer privileges",
                "FAIL",
                "sudo -n is not available; cannot write the target disk",
                fatal=True,
            )
        )

    status = inspect_payload(payload_root, repo_root)
    if status.ready:
        checks.append(
            CheckItem("payload", "Offline payload", "OK", status.summary())
        )
    else:
        checks.append(
            CheckItem(
                "payload",
                "Offline payload",
                "FAIL",
                status.summary(),
                fatal=True,
            )
        )

    explicit_disks = disks is not None
    if disks is None:
        disks = discover_disks(sys_block_root=sys_block_root)
    if partitions is None:
        partitions = (
            []
            if explicit_disks
            else discover_partitions(sys_block_root=sys_block_root)
        )
    eligible = [disk for disk in disks if disk.eligible]
    eligible_parts = [
        part
        for part in partitions
        if part.eligible and esp_for_disk(partitions, part.disk_name) is not None
    ]
    can_use_parts = efi_root.is_dir() and bool(eligible_parts)
    if eligible or can_use_parts:
        details: list[str] = []
        if eligible:
            names = ", ".join(disk.path for disk in eligible)
            details.append(f"{len(eligible)} disk(s): {names}")
        if can_use_parts:
            names = ", ".join(part.path for part in eligible_parts)
            details.append(f"{len(eligible_parts)} partition(s): {names}")
        checks.append(
            CheckItem(
                "disks",
                "Target storage",
                "OK",
                " · ".join(details),
            )
        )
    else:
        checks.append(
            CheckItem(
                "disks",
                "Target storage",
                "FAIL",
                f"no eligible target disk or UEFI partition >= {format_size(MIN_INSTALL_DISK_BYTES)}",
                fatal=True,
            )
        )

    mem = _memory_mib(meminfo)
    if mem >= 2048:
        checks.append(CheckItem("memory", "Memory", "OK", f"{mem} MiB detected"))
    else:
        checks.append(
            CheckItem(
                "memory",
                "Memory",
                "WARN",
                f"{mem} MiB detected (2048 MiB recommended for Hyprland)",
            )
        )

    checks.append(
        CheckItem(
            "offline",
            "Network requirement",
            "INFO",
            "installation is fully offline from the ISO payload",
        )
    )
    return checks


def _partition_number(name: str) -> int:
    digits = ""
    for ch in reversed(name):
        if ch.isdigit():
            digits = ch + digits
        else:
            break
    return int(digits) if digits else 0


def cfdisk_command(disk_path: str) -> list[str]:
    """Return the privileged command used to open the interactive editor."""

    return ["sudo", "-n", "cfdisk", disk_path]


def _chart_bar(width: int, segments: list[tuple[str, int]]) -> str:
    total = sum(size for _char, size in segments if size > 0)
    if total <= 0 or width <= 0:
        return "░" * max(0, width)
    widths = [0] * len(segments)
    for index, (_char, size) in enumerate(segments):
        if size <= 0:
            continue
        widths[index] = max(1, int(round(width * size / total)))
    # Rebalance while keeping every non-empty segment visible when possible.
    while sum(widths) > width:
        index = max(range(len(widths)), key=lambda i: widths[i])
        if widths[index] <= 1:
            break
        widths[index] -= 1
    while sum(widths) < width:
        index = max(
            (i for i, (_c, size) in enumerate(segments) if size > 0),
            key=lambda i: width * segments[i][1] / total - widths[i],
        )
        widths[index] += 1
    return "".join(char * count for (char, _size), count in zip(segments, widths))


def disk_chart_lines(
    disk: DiskInfo,
    partitions: Iterable[PartitionInfo] | None = None,
    *,
    target_path: str = "",
    planned: bool = False,
    root_filesystem: str = "btrfs",
    width: int = 72,
) -> list[str]:
    """Return a compact monochrome disk map plus per-segment legend.

    ``planned=True`` renders the automatic GPT whole-disk layout. Otherwise the
    current partition table is drawn (including free gaps), marking the chosen
    root target and any EFI System Partition.
    """

    segments: list[tuple[str, int]] = []
    legend: list[str] = []
    bar_width = max(12, min(64, max(12, width - 2)))
    if planned:
        heading = f"DISK MAP  {disk.path}  ·  {disk.size_human}  ·  PLANNED GPT"
        specs = layout_for(disk, root_filesystem=root_filesystem)
        used = 0
        for spec in specs:
            if spec.role == "esp":
                char = "▓"
                role = "ESP"
            elif spec.role == "root":
                char = "█"
                role = "root target"
            else:
                char = "▒"
                role = "BIOS boot"
            segments.append((char, spec.size_bytes))
            used += spec.size_bytes
            legend.append(
                f"  {spec.device_suffix:>2}  {spec.size_human:>9}  "
                f"{spec.filesystem.split()[0]:<10} {role}"
            )
        free = max(0, disk.size_bytes - used)
        if free:
            segments.append(("░", free))
            legend.append(f"  ·  {format_size(free):>9}  free reserve")
    else:
        heading = f"DISK MAP  {disk.path}  ·  {disk.size_human}  ·  CURRENT LAYOUT"
        parts = sorted(
            list(partitions or ()),
            key=lambda p: (
                p.start_bytes if p.start_bytes > 0 else 10**18,
                _partition_number(p.name),
            ),
        )
        cursor = 0
        for part in parts:
            start = part.start_bytes if part.start_bytes > 0 else cursor
            if start > cursor:
                gap = start - cursor
                segments.append(("░", gap))
                legend.append(f"  ·  {format_size(gap):>9}  free")
            if part.path == target_path:
                char, role = "█", "root target"
            elif part.is_esp:
                char = "▓"
                role = "ESP format" if not part.fstype.strip() else "ESP keep"
            else:
                char, role = "▒", "kept"
            segments.append((char, part.size_bytes))
            fs = (part.fstype or "raw")[:8]
            legend.append(
                f"  {_partition_number(part.name):>2}  {part.path:<15} "
                f"{format_size(part.size_bytes):>9}  {fs:<8} {role}"
            )
            cursor = max(cursor, start + part.size_bytes)
        if cursor < disk.size_bytes:
            gap = disk.size_bytes - cursor
            segments.append(("░", gap))
            legend.append(f"  ·  {format_size(gap):>9}  free")
        if not parts:
            segments.append(("░", disk.size_bytes))
            legend.append(f"  ·  {disk.size_human:>9}  free")
    if not segments:
        segments.append(("░", max(disk.size_bytes, 1)))
    return [heading, "  " + _chart_bar(bar_width, segments), *legend]


class InstallerUI:
    def __init__(self, stdscr=None) -> None:
        self.stdscr = stdscr
        self.screen = "welcome"
        self.running = True
        self.exit_code = 0
        self.menu_index = 0
        self.checks: list[CheckItem] = []
        self.checks_message = ""
        self.disks: list[DiskInfo] = []
        self.partitions: list[PartitionInfo] = []
        self.target_options: list[TargetOption] = []
        self.selectable: list[TargetOption] = []
        self.disk_cursor = 0
        self.partition_targets: list[TargetOption] = []
        self.partition_selectable: list[TargetOption] = []
        self.partition_cursor = 0
        self.partition_disk: DiskInfo | None = None
        self.editor_disk: DiskInfo | None = None
        self.disk_message = ""
        self.selected_option: TargetOption | None = None
        self.selected_disk: DiskInfo | None = None
        self.selected_partition: PartitionInfo | None = None
        self.selected_esp: PartitionInfo | None = None
        self.uefi_boot = Path("/sys/firmware/efi").is_dir()
        self.form = {
            "username": "znertia",
            "full_name": "ZNERTIA User",
            "hostname": "znertia",
            "keyboard_layout": "us",
            "timezone": "Etc/UTC",
            "locale": "en_US.UTF-8",
            "root_filesystem": "btrfs",
        }
        # Additional features (all optional, all off by default).
        self.luks_enabled = False
        self.luks_passphrase = ""
        self.luks_confirm = ""
        self.raid_enabled = False
        self.feature_index = 0
        self.features_error = ""
        self.picker_return = "account"
        # Optional additional user accounts.
        self.extra_users: list[dict[str, str]] = []
        self.users_cursor = 0
        self.users_mode = "list"  # "list" | "add"
        self.extra_form = {
            "username": "",
            "full_name": "",
            "password": "",
            "password_confirm": "",
        }
        self.extra_field_index = 0
        self.users_error = ""
        # Optional live networking (nmcli via passwordless sudo).
        self.network_devices: list[tuple[str, str, str]] = []
        self.network_wifi: list[tuple[str, str, str]] = []  # ssid, signal, security
        self.network_cursor = 0
        self.network_mode = "list"  # "list" | "password"
        self.network_password = ""
        self.network_ssid = ""
        self.network_message = ""
        self.password = ""
        self.password_confirm = ""
        self.root_password = ""
        self.root_password_confirm = ""
        self.field_index = 0
        self.form_error = ""
        self.picker_kind = ""
        self.picker_options: list[tuple[str, str]] = []
        self.picker_filtered: list[tuple[str, str]] = []
        self.picker_filter = ""
        self.picker_cursor = 0
        self._picker_cache: dict[str, list[tuple[str, str]]] = {}
        self.confirm_text = ""
        self.confirm_error = ""
        self.failure_message = ""
        self.progress_steps: list[tuple[str, str]] = []
        self.progress_done: set[str] = set()
        self.progress_log: list[str] = []
        self.progress_error = ""
        self.progress_result: tuple[str, str] | None = None
        self.progress_queue: queue.Queue[object] | None = None
        self.progress_thread: threading.Thread | None = None
        self.progress_exit_code: int | None = None
        self.complete_message = ""
        self._click_regions: list[tuple[int, int, int, str, int]] = []
        self.log_path = Path.home() / ".local" / "state" / "znertia" / "installer-ui.log"

    # -- logging (never includes secrets) ---------------------------------
    def _log(self, message: str) -> None:
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp} {message}\n")
        except OSError:
            pass

    def _log_progress_line(self, line: str) -> None:
        if line.startswith("RESULT|"):
            return
        self._log(line)
        self.progress_log.append(line)
        if len(self.progress_log) > 200:
            self.progress_log = self.progress_log[-200:]

    # -- curses drawing helpers -------------------------------------------
    def _size(self) -> tuple[int, int]:
        assert self.stdscr is not None
        return self.stdscr.getmaxyx()

    def _put(self, y: int, x: int, text: str, attr: int = 0) -> None:
        if self.stdscr is None:
            return
        height, width = self.stdscr.getmaxyx()
        if y < 0 or y >= height or x >= width:
            return
        if x < 0:
            text = text[-x:]
            x = 0
        available = width - x - (1 if y == height - 1 else 0)
        if available <= 0:
            return
        clipped = text[:available]
        try:
            self.stdscr.addstr(y, x, clipped, attr)
        except curses.error:
            pass

    def _center(self, y: int, text: str, attr: int = 0) -> None:
        _, width = self._size()
        self._put(y, max(0, (width - len(text)) // 2), text, attr)

    def _content(self) -> tuple[int, int, int]:
        _, width = self._size()
        if width >= 100:
            margin = 6
        elif width >= 72:
            margin = 4
        elif width >= 60:
            margin = 2
        else:
            margin = 1
        content_width = max(20, min(86, width - margin * 2))
        left = max(1, (width - content_width) // 2)
        return left, left + content_width - 1, content_width

    def _rule(self, y: int) -> None:
        left, _right, width = self._content()
        self._put(y, left, "─" * width, curses.A_DIM)

    def _progress_rule(self, y: int, index: int, total: int) -> None:
        left, _right, width = self._content()
        ratio = max(0.0, min(1.0, index / max(1, total)))
        filled = int(round(width * ratio))
        if filled:
            self._put(y, left, "━" * filled, curses.A_BOLD)
        if filled < width:
            self._put(y, left + filled, "─" * (width - filled), curses.A_DIM)

    def _step_header(self, step: str, index: int, total: int = 7) -> int:
        height, width = self._size()
        if height < 2:
            return 2
        left, right, content_width = self._content()
        self._put(1, left, "ZNERTIA", curses.A_BOLD)
        self._put(1, left + 8, "·  INSTALLER", curses.A_DIM)
        step_text = f"{index:02d} / {total:02d}   {step}"
        if len(step_text) + 2 <= content_width - 18:
            self._put(1, right - len(step_text) + 1, step_text, curses.A_BOLD)
        else:
            short = f"{index:02d} / {total:02d}"
            self._put(1, right - len(short) + 1, short, curses.A_DIM)
        self._progress_rule(2, index, total)
        return 4

    def _footer(self, hints: str, right_text: str = "") -> None:
        height, _width = self._size()
        if height < 4:
            return
        left, right, content_width = self._content()
        y = height - 2
        text = hints.upper()
        if right_text and len(text) + len(right_text) + 4 <= content_width:
            self._put(y, right - len(right_text) + 1, right_text.upper(), curses.A_DIM)
            limit = right - len(right_text) - 2
        else:
            limit = right
        self._put(y, left, text[: max(0, limit - left + 1)], curses.A_DIM)

    def _min_size_ok(self) -> bool:
        height, width = self._size()
        return width >= 54 and height >= 20

    def _draw_too_small(self) -> None:
        height, width = self._size()
        self.stdscr.erase()
        hint = f"Resize terminal · minimum 54x20 · now {width}x{height}"
        if width < len(hint):
            hint = "Resize terminal · minimum 54x20"
        self._center(max(0, height // 2 - 2), "ZNERTIA"[: max(1, width - 1)], curses.A_BOLD)
        if height > 4:
            self._center(max(0, height // 2 - 1), "·"[: max(1, width - 1)], curses.A_DIM)
        self._center(max(0, height // 2), hint[: max(1, width - 1)], curses.A_DIM)

    def _draw_menu(
        self,
        y: int,
        options: list[str],
        selected: int,
        *,
        disabled: set[int] | None = None,
        width: int | None = None,
        center: bool = False,
    ) -> None:
        disabled = disabled or set()
        height, _width = self._size()
        left, _right, content_width = self._content()
        menu_width = max(1, min(width or content_width, content_width))
        x = left + (content_width - menu_width) // 2 if center else left
        text_width = max((len(option) + 2 for option in options), default=1)
        pill_width = max(1, min(menu_width, text_width))
        for index, option in enumerate(options):
            row = y + index
            if row >= height - 2:
                break
            is_disabled = index in disabled
            active = index == selected and not is_disabled
            marker = "▸ " if active else "  "
            text = f"{marker}{option}"[:menu_width]
            if active:
                # Compact inverted pill rather than a full-width white bar.
                self._put(row, x, text.ljust(pill_width), curses.A_REVERSE | curses.A_BOLD)
            else:
                self._put(row, x, text, curses.A_DIM if is_disabled else 0)
            if not is_disabled:
                self._click_regions.append((row, x, x + menu_width, "menu", index))

    def _wrap(self, text: str, width: int) -> list[str]:
        return textwrap.wrap(text, width=max(10, width)) or [""]

    # -- screens -----------------------------------------------------------
    def draw(self) -> None:
        self._click_regions = []
        if self.stdscr is None:
            return
        height, width = self._size()
        if width < 54 or height < 20:
            self._draw_too_small()
        elif self.screen == "welcome":
            self._draw_welcome()
        elif self.screen == "checks":
            self._draw_checks()
        elif self.screen == "disk":
            self._draw_disks()
        elif self.screen == "partition-tool":
            self._draw_partition_tool()
        elif self.screen == "partitions":
            self._draw_partition_review()
        elif self.screen == "account":
            self._draw_account()
        elif self.screen == "passwords":
            self._draw_passwords()
        elif self.screen == "picker":
            self._draw_picker()
        elif self.screen == "features":
            self._draw_features()
        elif self.screen == "users":
            self._draw_users()
        elif self.screen == "network":
            self._draw_network()
        elif self.screen == "confirm":
            self._draw_confirm()
        elif self.screen == "progress":
            self._draw_progress()
        elif self.screen == "failed":
            self._draw_failed()
        else:
            self._draw_complete()
        try:
            self.stdscr.refresh()
        except curses.error:
            pass

    def _draw_welcome(self) -> None:
        height, width = self._size()
        self.stdscr.erase()
        _left, _right, content_width = self._content()
        if height < 22:
            wordmark = ["ZNERTIA"]
        else:
            wordmark = load_wordmark(min(content_width, 72))
        options = [
            "Install ZNERTIA",
            "Run compatibility checks",
            "Try the live desktop",
            "Network (optional)",
            "Reboot",
        ]
        block_height = len(wordmark) + 4 + len(options) + 1
        row = max(1, (height - block_height) // 2 - 1)
        for line in wordmark:
            if row >= height - 5:
                break
            self._center(row, line[: max(1, width - 1)], curses.A_BOLD)
            row += 1
        if row < height - 5:
            row += 1
            self._center(row, "DEBIAN 13  ·  HYPRLAND  ·  OFFLINE INSTALLER", curses.A_DIM)
            row += 1
            rule_width = max(12, min(34, content_width // 2))
            self._center(row, "─" * rule_width, curses.A_DIM)
            row += 1
        menu_width = min(content_width, 48)
        max_menu_rows = max(1, height - 5 - row)
        self._draw_menu(
            row,
            options[:max_menu_rows],
            min(self.menu_index, max_menu_rows - 1),
            width=menu_width,
            center=True,
        )
        self._footer("[↑/↓] navigate   [Enter] select   [Q] quit", "OFFLINE")

    def _draw_checks(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("CHECK", 1)
        left, right, content_width = self._content()
        self._put(top, left, "System readiness", curses.A_BOLD)
        failed = sum(1 for check in self.checks if check.status == "FAIL")
        warned = sum(1 for check in self.checks if check.status == "WARN")
        if failed:
            summary = f"{failed} ISSUE{'S' if failed != 1 else ''}"
            summary_attr = curses.A_BOLD
        elif warned:
            summary = f"{warned} NOTE{'S' if warned != 1 else ''}"
            summary_attr = curses.A_DIM
        else:
            summary = "READY" if self.checks else "RUNNING"
            summary_attr = curses.A_DIM
        self._put(top, max(left, right - len(summary) + 1), summary, summary_attr)
        row = top + 2
        options = [
            "Continue to target selection",
            "Run checks again",
            "Back to welcome",
        ]
        action_y = max(row, height - 5)
        bottom = action_y - 2
        label_width = min(28, max(16, content_width // 3))
        for check in self.checks:
            if row > bottom:
                break
            symbol = {"OK": "✓", "WARN": "!", "FAIL": "✕", "INFO": "·"}.get(
                check.status, "·"
            )
            attr = (
                curses.A_BOLD
                if check.status == "FAIL"
                else curses.A_DIM
                if check.status == "INFO"
                else 0
            )
            label = f"{symbol}  {check.label}"[:label_width]
            self._put(row, left, label, attr)
            detail_x = left + label_width + 2
            if detail_x < right - 8:
                detail_width = right - detail_x + 1
                self._put(row, detail_x, check.detail[:detail_width], curses.A_DIM)
            else:
                row += 1
                if row <= bottom:
                    self._put(row, left + 3, check.detail[: max(1, content_width - 3)], curses.A_DIM)
            row += 1
        if not self.checks and row <= bottom:
            self._put(row, left, "Running checks…", curses.A_DIM)
        if self.checks_message and row < action_y:
            self._put(min(action_y - 1, row + 1), left, self.checks_message[:content_width], curses.A_BOLD)
        fatal = any(check.fatal for check in self.checks)
        self._draw_menu(
            action_y,
            options,
            min(self.menu_index, len(options) - 1),
            disabled={0} if fatal else set(),
        )
        self._footer("[↑/↓] move   [Enter] select   [R] rescan   [Esc] back", "OFFLINE")

    def _target_rows(self) -> list[tuple[str, object]]:
        rows: list[tuple[str, object]] = []
        rows.append(("header", "ENTIRE DISK  ·  erase disk, automatic GPT layout"))
        for option in self.target_options:
            if option.kind == "disk":
                rows.append(("option", option))
        rows.append(("blank", ""))
        rows.append(
            ("header", "PARTITIONING  ·  cfdisk (create / resize / delete)")
        )
        editors = [o for o in self.target_options if o.kind == "editor"]
        if editors:
            for option in editors:
                rows.append(("option", option))
        else:
            rows.append(("note", "No disk available for partitioning."))
        return rows

    def _option_line(self, option: TargetOption) -> str:
        if option.kind == "resize" and option.partition is not None:
            keep = option.partition.size_bytes - option.resize_new_size
            line = (
                f"{option.partition.path:<15} {format_size(option.partition.size_bytes):>9}"
                f"  shrink to {format_size(keep)} → new {option.resize_new_path} "
                f"{option.size_human}"
            )
        elif option.kind == "partition":
            fstype = option.partition.fstype if option.partition and option.partition.fstype else "unformatted"
            line = f"{option.path:<15} {option.size_human:>9}  {fstype:<10}"
            if option.esp is not None:
                line += f" → ESP {option.esp.path}"
        elif option.kind == "editor":
            line = f"{option.path:<15} {option.size_human:>9}  {option.display_name}  → cfdisk"
        else:
            line = f"{option.path:<15} {option.size_human:>9}  {option.display_name}"
        if option.reason:
            line += f"  —  {option.reason}"
        return line

    def _draw_disks(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("TARGET", 2)
        left, right, content_width = self._content()
        self._put(top, left, "Choose installation target", curses.A_BOLD)
        subtitle = (
            "Erase an entire disk automatically, or edit partitions in cfdisk first."
            if self.target_options
            else "Connect an unmounted disk (minimum 12 GiB) to install ZNERTIA."
        )
        self._put(top + 1, left, subtitle[:content_width], curses.A_DIM)
        rows = self._target_rows()
        selected = (
            self.selectable[self.disk_cursor]
            if self.selectable and 0 <= self.disk_cursor < len(self.selectable)
            else None
        )
        list_top = top + 3
        list_bottom = max(list_top, height - 5)
        visible = max(1, list_bottom - list_top + 1)
        selected_row = 0
        for index, (kind, payload) in enumerate(rows):
            if kind == "option" and payload is selected:
                selected_row = index
                break
        scroll = 0
        if len(rows) > visible:
            scroll = max(0, min(selected_row - visible // 2, len(rows) - visible))
        y = list_top
        for index in range(scroll, min(len(rows), scroll + visible)):
            kind, payload = rows[index]
            if kind == "header":
                self._put(y, left, str(payload)[:content_width], curses.A_BOLD)
            elif kind == "note":
                self._put(y, left, str(payload)[:content_width], curses.A_DIM)
            elif kind == "blank":
                pass
            else:
                option = payload
                assert isinstance(option, TargetOption)
                active = option is selected and option.eligible
                text = self._option_line(option)
                if active:
                    self._put(
                        y,
                        left,
                        ("▸ " + text)[:content_width],
                        curses.A_BOLD | curses.A_UNDERLINE,
                    )
                else:
                    attr = curses.A_DIM if option.reason else 0
                    self._put(y, left, ("  " + text)[:content_width], attr)
                if option.eligible:
                    target_index = next(
                        (
                            i
                            for i, candidate in enumerate(self.selectable)
                            if candidate is option
                        ),
                        -1,
                    )
                    if target_index >= 0:
                        self._click_regions.append(
                            (y, left, right + 1, "disk", target_index)
                        )
            y += 1
        if selected is not None:
            if selected.kind == "editor":
                hint = (
                    f"Open cfdisk on {selected.path} · create/resize partitions, "
                    "then choose the root partition."
                )
            elif selected.kind == "partition":
                hint = f"Only {selected.path} is formatted · other partitions stay intact."
            else:
                hint = f"{selected.path} will be erased and repartitioned automatically."
        elif self.target_options:
            hint = "No eligible target found. Use R to rescan."
        else:
            hint = "No block devices found. Connect a disk (minimum 12 GiB) and press R."
        self._put(height - 4, left, hint[:content_width], curses.A_DIM)
        self._footer("[↑/↓] select   [Enter] choose   [R] rescan   [Esc] back", "OFFLINE")

    def _draw_partition_tool(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("PARTITION", 2)
        left, _right, content_width = self._content()
        disk = self.editor_disk
        if disk is None:
            self._put(top, left, "No disk selected for partitioning.", curses.A_BOLD)
            self._footer("[Esc] back", "OFFLINE")
            return
        self._put(top, left, "Partitioning tool · cfdisk", curses.A_BOLD)
        self._put(
            top + 1,
            left,
            f"{disk.path}  ·  {disk.size_human}  ·  {disk.display_name}"[:content_width],
            curses.A_DIM,
        )
        guide = [
            "cfdisk opens in this terminal to create, resize, or delete partitions.",
            "For a fresh disk choose a GPT label, add an EFI System Partition",
            "(512 MiB+, type EFI System) and a Linux root partition (12 GiB+).",
            "Choose Write, then Quit. Partition-table changes apply immediately.",
            "The next screen shows the resulting disk chart before you choose the root.",
        ]
        row = top + 3
        for line in guide:
            if row >= height - 8:
                break
            wrapped = self._wrap(line, content_width)
            for piece in wrapped:
                if row >= height - 8:
                    break
                self._put(row, left, piece[:content_width], curses.A_DIM)
                row += 1
        if self.disk_message and row < height - 7:
            row += 1
            for piece in self._wrap(self.disk_message, content_width)[:2]:
                if row >= height - 7:
                    break
                self._put(row, left, piece[:content_width], curses.A_BOLD)
                row += 1
        menu_y = max(row + 1, height - 7)
        self._draw_menu(
            menu_y,
            ["Open cfdisk", "Back to storage choices"],
            min(self.menu_index, 1),
        )
        self._footer("[↑/↓] move   [Enter] select   [Esc] back", "OFFLINE")

    def _draw_partition_review(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("LAYOUT", 2)
        left, right, content_width = self._content()
        disk = self.partition_disk
        if disk is None:
            self._put(top, left, "No partition layout to review.", curses.A_BOLD)
            self._footer("[Esc] back", "OFFLINE")
            return
        self._put(top, left, f"Review partitions · {disk.path}", curses.A_BOLD)
        selected = (
            self.partition_selectable[self.partition_cursor]
            if self.partition_selectable
            and 0 <= self.partition_cursor < len(self.partition_selectable)
            else None
        )
        disk_parts = [p for p in self.partitions if p.disk_name == disk.name]
        chart = disk_chart_lines(
            disk,
            disk_parts,
            target_path=(
                selected.partition.path
                if selected is not None and selected.partition is not None
                else ""
            ),
            width=content_width,
        )
        row = top + 1
        chart_limit = max(row + 2, height - 10)
        for index, line in enumerate(chart):
            if row >= chart_limit:
                break
            attr = curses.A_BOLD if index == 0 else (curses.A_DIM if index >= 2 else 0)
            self._put(row, left, line[:content_width], attr)
            row += 1
        row += 1
        if row < height - 5:
            self._put(
                row,
                left,
                "ROOT PARTITION  ·  chosen partition is formatted; others kept",
                curses.A_BOLD,
            )
            row += 1
        list_top = row
        list_bottom = max(list_top, height - 5)
        options = self.partition_targets
        if options:
            selected_row = 0
            for index, option in enumerate(options):
                if option is selected:
                    selected_row = index
                    break
            visible = max(1, list_bottom - list_top)
            scroll = 0
            if len(options) > visible:
                scroll = max(
                    0,
                    min(selected_row - visible // 2, len(options) - visible),
                )
            for index in range(scroll, min(len(options), scroll + visible)):
                option = options[index]
                part = option.partition
                y = list_top + (index - scroll)
                active = option is selected
                fstype = (
                    (part.fstype or "unformatted")
                    if part is not None
                    else ""
                )
                text = f"{option.path:<15} {option.size_human:>9}  {fstype:<11}"
                if option.reason:
                    text += f" — {option.reason}"
                if active:
                    self._put(
                        y,
                        left,
                        ("▸ " + text)[:content_width],
                        curses.A_BOLD | curses.A_UNDERLINE,
                    )
                else:
                    self._put(
                        y,
                        left,
                        ("  " + text)[:content_width],
                        curses.A_DIM if option.reason else 0,
                    )
                if option.eligible:
                    selectable_index = next(
                        (
                            i
                            for i, candidate in enumerate(self.partition_selectable)
                            if candidate is option
                        ),
                        -1,
                    )
                    if selectable_index >= 0:
                        self._click_regions.append(
                            (
                                y,
                                left,
                                right + 1,
                                "partition_target",
                                selectable_index,
                            )
                        )
        elif list_top < height - 5:
            self._put(
                list_top,
                left,
                "No partitions found — press C to open cfdisk and create one.",
                curses.A_DIM,
            )
        if self.disk_message:
            hint = self.disk_message
        elif selected is not None and selected.partition is not None:
            esp = selected.esp
            esp_path = esp.path if esp is not None else "?"
            esp_mode = (
                "new ESP formatted"
                if esp is not None and not esp.fstype.strip()
                else "existing ESP kept"
            )
            hint = (
                f"{selected.path} will be formatted · {esp_path} · {esp_mode}."
            )
        elif options:
            hint = "No eligible root partition yet — adjust in cfdisk (C) or rescan (R)."
        else:
            hint = "Create a Linux root partition and an EFI System Partition in cfdisk (C)."
        self._put(height - 4, left, hint[:content_width], curses.A_DIM)
        self._footer(
            "[↑/↓] select   [Enter] choose   [C] cfdisk   [R] rescan   [Esc] back",
            "OFFLINE",
        )

    def _draw_account(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("ACCOUNT", 3)
        left, _right, content_width = self._content()
        self._put(top, left, "System & account", curses.A_BOLD)
        self._put(top + 1, left, "Names and regional defaults for the installed system.", curses.A_DIM)
        fields = list(self._system_fields())
        label_width = max(len(label) for _, label, _ in fields) + 2
        row = top + 3
        for index, (key, label, kind) in enumerate(fields):
            if row >= height - 4:
                break
            value = str(self.form.get(key, ""))
            active = index == self.field_index
            marker = "▸ " if active else "  "
            suffix = "  ›" if kind == "picker" else ""
            text = f"{marker}{label.ljust(label_width)} {value}{suffix}"
            if active:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            else:
                self._put(row, left, text[:content_width])
            self._click_regions.append((row, left, left + content_width, "field", index))
            row += 1
        if row < height - 4:
            active = self.field_index == len(fields)
            marker = "▸ " if active else "  "
            text = f"{marker}Continue to passwords  →"
            if active:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            else:
                self._put(row, left, text[:content_width], curses.A_BOLD)
            self._click_regions.append((row, left, left + content_width, "continue", 0))
            row += 1
        row += 1
        if self.form_error:
            for line in self._wrap(self.form_error, content_width)[:2]:
                if row >= height - 3:
                    break
                self._put(row, left, line, curses.A_BOLD)
                row += 1
        else:
            for line in self._wrap(
                "Enter chooses timezone, keyboard layout, and locale. Name, username, and hostname are editable.",
                content_width,
            )[:2]:
                if row >= height - 3:
                    break
                self._put(row, left, line, curses.A_DIM)
                row += 1
        self._footer("[Tab/↑/↓] field   [Enter] next/choose   [Ctrl+U] clear   [Esc] back")

    def _masked(self, key: str) -> str:
        values = {
            "password": self.password,
            "password_confirm": self.password_confirm,
            "root_password": self.root_password,
            "root_password_confirm": self.root_password_confirm,
        }
        return "*" * len(values.get(key, ""))

    def _draw_passwords(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("SECURITY", 4)
        left, _right, content_width = self._content()
        self._put(top, left, "Set passwords", curses.A_BOLD)
        self._put(top + 1, left, "User and root credentials for the installed system.", curses.A_DIM)
        fields = list(self._password_fields())
        label_width = max(len(label) for _, label, _ in fields) + 2
        row = top + 3
        for index, (key, label, _) in enumerate(fields):
            if row >= height - 4:
                break
            active = index == self.field_index
            marker = "▸ " if active else "  "
            text = f"{marker}{label.ljust(label_width)} {self._masked(key)}"
            if active:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            else:
                self._put(row, left, text[:content_width])
            self._click_regions.append((row, left, left + content_width, "field", index))
            row += 1
        if row < height - 4:
            active = self.field_index == len(fields)
            marker = "▸ " if active else "  "
            text = f"{marker}Continue to confirmation  →"
            if active:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            else:
                self._put(row, left, text[:content_width], curses.A_BOLD)
            self._click_regions.append((row, left, left + content_width, "continue", 0))
            row += 1
        row += 1
        if self.form_error:
            for line in self._wrap(self.form_error, content_width)[:2]:
                if row >= height - 3:
                    break
                self._put(row, left, line, curses.A_BOLD)
                row += 1
        else:
            for line in (
                "Use at least 6 characters for each password.",
                "Passwords stay hidden and are never logged or stored in plain text.",
            ):
                if row >= height - 3:
                    break
                self._put(row, left, line[:content_width], curses.A_DIM)
                row += 1
        self._footer("[Tab/↑/↓] field   [Enter] next/continue   [Ctrl+U] clear   [Esc] back")

    def _draw_picker(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("ACCOUNT", 3)
        left, right, content_width = self._content()
        titles = {
            "timezone": "Choose timezone",
            "keyboard_layout": "Choose keyboard layout",
            "locale": "Choose locale",
            "root_filesystem": "Choose root filesystem",
        }
        title = titles.get(self.picker_kind, "Choose option")
        self._put(top, left, title, curses.A_BOLD)
        self._put(top + 1, left, "Type to filter · Enter selects · Esc cancels.", curses.A_DIM)
        row = top + 3
        label = "Search  "
        self._put(row, left, label, curses.A_DIM)
        search = self.picker_filter if self.picker_filter else "type to filter"
        field_width = max(10, min(content_width - len(label) - 1, 42))
        field = f" {search}"
        attr = curses.A_UNDERLINE | curses.A_BOLD if self.picker_filter else curses.A_DIM
        self._put(row, left + len(label), field[:field_width].ljust(field_width), attr)
        row += 2
        options = self.picker_filtered
        if not options:
            self._put(row + 1, left, "No matching options.", curses.A_BOLD)
            self._footer("[Type] filter   [Backspace] erase   [Esc] cancel")
            return
        summary_y = height - 4
        visible = max(1, summary_y - row)
        self.picker_cursor = max(0, min(self.picker_cursor, len(options) - 1))
        start = max(0, min(self.picker_cursor - visible // 2, len(options) - visible))
        end = min(len(options), start + visible)
        current = str(self.form.get(self.picker_kind, ""))
        for index in range(start, end):
            value, option_label = options[index]
            marker = "▸" if index == self.picker_cursor else " "
            chosen = "●" if value == current else " "
            text = f"{marker}{chosen} {option_label}"
            line_y = row + (index - start)
            if index == self.picker_cursor:
                self._put(
                    line_y,
                    left,
                    text[:content_width],
                    curses.A_BOLD | curses.A_UNDERLINE,
                )
            else:
                self._put(
                    line_y,
                    left,
                    text[:content_width],
                    curses.A_DIM if value != current else 0,
                )
            self._click_regions.append((line_y, left, right + 1, "picker", index))
        summary = f"{self.picker_cursor + 1} of {len(options)} matches"
        self._put(summary_y, left, summary[:content_width], curses.A_DIM)
        self._footer("[Type] filter   [↑/↓ PgUp/PgDn] move   [Enter] choose   [Esc] cancel")

    def _confirm_lines(
        self, compact: bool, ultra: bool, *, width: int = 86
    ) -> list[tuple[str, int]]:
        option = self.selected_option
        disk = option.disk if option is not None else self.selected_disk
        partition = option.partition if option is not None else self.selected_partition
        esp = option.esp if option is not None else self.selected_esp
        if disk is None:
            return [("No target disk selected.", curses.A_BOLD)]
        is_partition = partition is not None
        is_resize = option is not None and option.kind == "resize"
        chosen_fs = str(self.form.get("root_filesystem", "btrfs"))
        target_path = self._selected_target_path()
        target_size = (
            format_size(option.resize_new_size)
            if is_resize and option is not None
            else partition.size_human if partition is not None else disk.size_human
        )
        display = disk.display_name
        disk_parts = (
            [p for p in self.partitions if p.disk_name == disk.name]
            if is_partition
            else []
        )
        if is_partition and not disk_parts:
            disk_parts = [
                p
                for p in (esp, partition)
                if p is not None and p.disk_name == disk.name
            ]
        chart = disk_chart_lines(
            disk,
            disk_parts,
            target_path=target_path if is_partition else "",
            planned=not is_partition,
            root_filesystem=chosen_fs,
            width=width,
        )
        format_esp = bool(
            is_partition
            and esp is not None
            and (esp.fstype or "").strip().lower()
            not in {"vfat", "fat", "fat32", "msdos"}
        )
        if is_resize and partition is not None:
            warning = (
                f"! {partition.path} will shrink (data preserved); "
                f"new partition {target_path} will be formatted."
            )
        else:
            warning = f"! All data on {target_path} will be erased."
        mode_line = (
            "  Resize · source data preserved"
            if is_resize
            else "  Partition · other partitions preserved"
            if is_partition
            else "  Whole disk · GPT automatic layout"
        )
        if ultra:
            lines: list[tuple[str, int]] = [
                ("TARGET", curses.A_BOLD),
                (f"  {target_path}  ·  {target_size}  ·  {display}", 0),
                (mode_line, curses.A_DIM),
                (chart[1] if len(chart) > 1 else "", 0),
                (
                    f"  {chosen_fs} on {target_path} · ESP {esp.path if esp else '?'}"
                    if is_partition
                    else f"  1M BIOS boot · 512M ESP · {target_size} {chosen_fs} root",
                    0,
                ),
                (
                    f"  {self.form.get('full_name', '')} ({self.form.get('username', '')}) · "
                    f"{self.form.get('hostname', '')} · {self.form.get('timezone', '')}",
                    0,
                ),
                (warning, curses.A_BOLD),
            ]
            return lines
        lines = [
            ("TARGET", curses.A_BOLD),
            (f"  {target_path}   {target_size}   {display}", 0),
            (mode_line, curses.A_DIM),
        ]
        if not compact:
            lines.append(("", 0))
        lines.append((chart[0], curses.A_BOLD))
        if len(chart) > 1:
            lines.append((chart[1], 0))
        for chart_line in chart[2:]:
            lines.append((chart_line, curses.A_DIM))
        if not compact:
            lines.append(("", 0))
        lines.append(("LAYOUT" if not is_partition else "LAYOUT & BOOT", curses.A_BOLD))
        if is_partition:
            if is_resize:
                lines.append((
                    f"  Shrink {partition.path} ({partition.fstype}) · "
                    f"new {chosen_fs} partition {target_path}",
                    0,
                ))
            elif chosen_fs == "btrfs":
                lines.append((f"  Btrfs on {partition.path} · subvolumes @, @home, @snapshots", 0))
            else:
                lines.append((f"  {chosen_fs} on {partition.path} (no snapshot rollback)", 0))
            esp_note = (
                "new ESP · formatted during install"
                if format_esp
                else "existing ESP · kept"
            )
            lines.append((
                f"  ESP {esp.path if esp else '?'} · "
                f"{esp.size_human if esp else '?'} · {esp_note}",
                0,
            ))
            lines.append(("  GRUB UEFI install to the ESP; other boot entries preserved.", curses.A_DIM))
        else:
            for spec in layout_for(
                disk,
                root_filesystem=chosen_fs,
            ):
                mount = spec.mountpoint or ""
                if mount:
                    text = (
                        f"  {spec.device_suffix}  {spec.filesystem:<24} {spec.size_human:>10}  "
                        f"{mount:<10} {spec.label}"
                    )
                else:
                    text = f"  {spec.device_suffix}  {spec.filesystem:<24} {spec.size_human:>10}"
                lines.append((text, 0))
        if not compact:
            lines.append(("", 0))
        lines.append(("SYSTEM", curses.A_BOLD))
        if compact:
            lines.append((
                f"  {self.form.get('full_name', '')} ({self.form.get('username', '')}) · "
                f"{self.form.get('hostname', '')}",
                0,
            ))
            lines.append((
                f"  {self.form.get('timezone', '')} · {self.form.get('keyboard_layout', '')} · "
                f"{self.form.get('locale', '')}",
                0,
            ))
            summary_options = [chosen_fs, "passwords set"]
            if self.luks_enabled:
                summary_options.append("LUKS on")
            if self.raid_enabled:
                summary_options.append("RAID1 " + ",".join(self._raid_member_names()))
            if self.extra_users:
                summary_options.append(
                    "extra: " + ",".join(user["username"] for user in self.extra_users)
                )
            summary_options.append("ZRAM 2×RAM")
            lines.append(("  " + " · ".join(summary_options), curses.A_DIM))
        else:
            lines.append((f"  User       {self.form.get('full_name', '')} ({self.form.get('username', '')})", 0))
            lines.append((f"  Host       {self.form.get('hostname', '')}", 0))
            lines.append((
                f"  Region     {self.form.get('timezone', '')} · "
                f"{self.form.get('keyboard_layout', '')} · {self.form.get('locale', '')}",
                0,
            ))
            lines.append(("  Passwords  configured (hidden)", curses.A_DIM))
            options_text = f"  Root FS    {chosen_fs}"
            if chosen_fs != "btrfs":
                options_text += " (no snapshot rollback)"
            lines.append((options_text, 0))
            if self.luks_enabled:
                lines.append(("  Encryption LUKS on root (unlock at boot)", 0))
            if self.raid_enabled:
                members = ", ".join(self._raid_member_names())
                lines.append((f"  RAID1      members: {members}", 0))
            lines.append(("  Swap       ZRAM · 2x RAM · zstd", 0))
            if self.extra_users:
                names = ", ".join(u["username"] for u in self.extra_users)
                lines.append((f"  Extra users {names}", 0))
        if not compact:
            lines.append(("", 0))
        lines.append((warning, curses.A_BOLD))
        if is_resize:
            lines.append(
                ("  The source partition keeps its files; only its tail is freed.", curses.A_DIM)
            )
        elif is_partition:
            lines.append(
                ("  Other partitions and existing boot entries are preserved.", curses.A_DIM)
            )
        elif not compact:
            lines.append(
                (
                    f"  The disk is repartitioned into BIOS boot, ESP, and {chosen_fs} root.",
                    curses.A_DIM,
                )
            )
        return lines

    def _draw_confirm(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("CONFIRM", 6)
        left, _right, content_width = self._content()
        self._put(top, left, "Review & confirm", curses.A_BOLD)
        content_top = top + 2
        content_bottom = height - 3
        button_y = content_bottom
        status_y = button_y - 1
        input_y = status_y - 1
        phrase_y = input_y - 1
        available = max(1, (phrase_y - 2) - content_top + 1)
        lines = self._confirm_lines(compact=False, ultra=False, width=content_width)
        if len(lines) > available:
            lines = self._confirm_lines(compact=True, ultra=False, width=content_width)
        if len(lines) > available:
            lines = self._confirm_lines(compact=True, ultra=True, width=content_width)
        for offset, (text, attr) in enumerate(lines[:available]):
            self._put(content_top + offset, left, text[:content_width], attr)
        phrase = self._selected_target_phrase()
        if phrase:
            self._put(phrase_y, left, f"Type  {phrase}  to confirm"[:content_width], curses.A_BOLD)
        else:
            self._put(phrase_y, left, "Select a target to continue.", curses.A_BOLD)
        field_width = max(18, min(content_width - 2, max(len(phrase) + 8, 28)))
        input_text = f"› {self.confirm_text}"
        matches = bool(phrase) and self.confirm_text == phrase
        self._put(
            input_y,
            left,
            input_text[:field_width].ljust(field_width),
            curses.A_UNDERLINE | (curses.A_BOLD if matches else 0),
        )
        if self.confirm_error:
            self._put(status_y, left, self.confirm_error[:content_width], curses.A_BOLD)
        elif matches:
            self._put(status_y, left, "✓ Confirmed — press Enter or click Install.", curses.A_BOLD)
        else:
            self._put(status_y, left, "Confirmation does not match yet.", curses.A_DIM)
        label = "[ INSTALL ZNERTIA ]"
        x = left + max(0, (content_width - len(label)) // 2)
        attr = (curses.A_REVERSE | curses.A_BOLD) if matches else (curses.A_BOLD | curses.A_DIM)
        self._put(button_y, x, label, attr)
        self._click_regions.append((button_y, x, x + len(label), "confirm", 0))
        self._footer("Type the phrase   [Enter] install   [Esc] back")

    def _display_log_lines(self) -> list[str]:
        lines: list[str] = []
        for raw in self.progress_log:
            text = raw.strip()
            if not text:
                continue
            if text.startswith(("STEP|", "DONE|", "RESULT|", "ERROR|", "INFO|")):
                continue
            if text.startswith("WARN|"):
                text = "! " + text[5:].replace("|", " · ")
            else:
                text = text.replace("|", " · ")
            lines.append(text)
        return lines

    def _draw_progress(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("INSTALL", 7)
        left, _right, content_width = self._content()
        plan = list(INSTALL_STEP_PLAN)
        labels = dict(plan)
        started: set[str] = set()
        for sid, label in self.progress_steps:
            labels[sid] = label
            started.add(sid)
        total = len(plan)
        done_count = sum(1 for sid, _label in plan if sid in self.progress_done)
        current_id = next(
            (
                sid
                for sid, _label in plan
                if sid in started and sid not in self.progress_done
            ),
            None,
        )
        compact = height < 24
        if not compact:
            self._put(top, left, "Installing ZNERTIA", curses.A_BOLD)
            bar_y = top + 1
            step_start = bar_y + 2
        else:
            bar_y = top
            step_start = top + 2
        count_text = f"{done_count} / {total} steps"
        bar_width = max(8, min(40, content_width - len(count_text) - 4))
        filled = int(round(bar_width * done_count / max(1, total)))
        self._put(bar_y, left, "━" * filled, curses.A_BOLD)
        self._put(bar_y, left + filled, "─" * (bar_width - filled), curses.A_DIM)
        self._put(bar_y, left + bar_width + 2, count_text, curses.A_DIM)

        row = step_start
        for sid, default_label in plan:
            if row >= height - 4:
                break
            label = labels.get(sid, default_label)
            if sid in self.progress_done:
                marker, attr = "✓", curses.A_DIM
            elif sid == current_id:
                marker, attr = "▸", curses.A_BOLD
            else:
                marker, attr = "·", curses.A_DIM
            text = f"  {marker}  {label}"
            if sid == current_id:
                self._put(
                    row,
                    left,
                    text[:content_width],
                    curses.A_BOLD | curses.A_UNDERLINE,
                )
            else:
                self._put(row, left, text[:content_width], attr)
            row += 1

        latest_title_y = step_start + total + 1
        if latest_title_y < height - 3:
            self._put(latest_title_y, left, "LATEST", curses.A_DIM)
            max_lines = max(1, min(6, height - 3 - (latest_title_y + 1)))
            shown = self._display_log_lines()[-max_lines:]
            if not shown:
                shown = ["Waiting for output…"]
            for offset, text in enumerate(shown):
                y = latest_title_y + 1 + offset
                if y >= height - 3:
                    break
                self._put(y, left, ("  " + text)[:content_width], curses.A_DIM)
        self._footer("Installing — do not remove the installation media")

    def _draw_failed(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("STOPPED", 7)
        left, _right, content_width = self._content()
        self._put(top, left, "✕  Installation stopped", curses.A_BOLD)
        row = top + 2
        for line in self._wrap(
            self.failure_message or "The installation did not complete.", content_width
        )[:4]:
            if row >= height - 8:
                break
            self._put(row, left, line, curses.A_BOLD)
            row += 1
        row += 1
        for line in self._wrap(
            "The target may be partially modified. Review the log before retrying and select the target again explicitly.",
            content_width,
        )[:3]:
            if row >= height - 7:
                break
            self._put(row, left, line, curses.A_DIM)
            row += 1
        row += 1
        if row < height - 6:
            self._put(row, left, f"Log  {self.log_path}"[:content_width], curses.A_DIM)
            row += 2
        action_y = max(row, height - 6)
        self._draw_menu(action_y, ["Return to welcome", "Try the live desktop"], self.menu_index)
        self._footer("[↑/↓] move   [Enter] select")

    def _draw_complete(self) -> None:
        self.stdscr.erase()
        height, width = self._size()
        top = self._step_header("DONE", 7)
        left, _right, content_width = self._content()
        if height < 24:
            wordmark = ["ZNERTIA"]
        else:
            wordmark = load_wordmark(min(content_width, 72))
        info_lines: list[str] = []
        disk = self.selected_disk
        if disk is not None:
            target = self._selected_target_path() or disk.path
            info_lines.append(f"Installed to {target}  ·  {(self.selected_partition.size_human if self.selected_partition else disk.size_human)}")
        info_lines.append(
            f"User {self.form.get('full_name', '')} ({self.form.get('username', '')})  ·  Host {self.form.get('hostname', '')}"
        )
        info_lines.append(
            f"{self.form.get('timezone', '')}  ·  {self.form.get('locale', '')}  ·  Remove the installation media and reboot."
        )
        if self.complete_message:
            wrapped = self._wrap(self.complete_message, content_width)[:2]
        else:
            wrapped = []
        block_height = len(wordmark) + 5 + len(info_lines) + len(wrapped) + 4
        row = max(top + 1, (height - block_height) // 2)
        for line in wordmark:
            if row >= height - 10:
                break
            self._center(row, line[: max(1, width - 1)], curses.A_BOLD)
            row += 1
        if row < height - 9:
            row += 1
            self._center(row, "✓  INSTALLATION COMPLETE", curses.A_BOLD)
            row += 1
            self._center(row, "ZNERTIA is installed and ready to boot.", curses.A_BOLD)
            row += 1
            rule_width = max(12, min(34, content_width // 2))
            self._center(row, "─" * rule_width, curses.A_DIM)
            row += 1
        for line in info_lines:
            if row >= height - 8:
                break
            self._center(row, line[: max(1, width - 2)], curses.A_DIM)
            row += 1
        for line in wrapped:
            if row >= height - 7:
                break
            self._center(row, line, curses.A_BOLD)
            row += 1
        menu_y = max(row + 1, height - 7)
        self._draw_menu(
            menu_y,
            ["Reboot now", "Try the live desktop"],
            self.menu_index,
            width=min(content_width, 42),
            center=True,
        )
        self._footer("[↑/↓] move   [Enter] select")

    # -- transitions / input ----------------------------------------------
    def _enter_checks(self) -> None:
        self.checks = collect_checks()
        firmware = next((c for c in self.checks if c.key == "uefi"), None)
        if firmware is not None:
            self.uefi_boot = firmware.status == "OK"
        self.checks_message = ""
        self.menu_index = 0
        self.screen = "checks"
        self._log("hardware checks completed")

    def _refresh_targets(self) -> None:
        self.target_options = []
        for disk in self.disks:
            disk_reasons = "; ".join(disk.ineligibility_reasons())
            self.target_options.append(
                TargetOption(kind="disk", disk=disk, reason=disk_reasons)
            )
            editor_reasons = list(disk.ineligibility_reasons())
            if not self.uefi_boot:
                editor_reasons.append("UEFI boot required for partition install")
            self.target_options.append(
                TargetOption(
                    kind="editor",
                    disk=disk,
                    reason="; ".join(editor_reasons),
                )
            )
        self.selectable = [option for option in self.target_options if option.eligible]
        self.disk_cursor = max(0, min(self.disk_cursor, max(0, len(self.selectable) - 1)))

    def _refresh_partition_targets(self, disk: DiskInfo) -> None:
        self.partition_targets = []
        esp = esp_for_disk(self.partitions, disk.name)
        partitions = sorted(
            [
                part
                for part in self.partitions
                if part.disk_name == disk.name and not part.is_esp
            ],
            key=lambda part: (
                part.start_bytes if part.start_bytes > 0 else 10**18,
                _partition_number(part.name),
            ),
        )
        for partition in partitions:
            reasons = list(partition.ineligibility_reasons())
            if not self.uefi_boot:
                reasons.append("UEFI boot required for partition install")
            if esp is None:
                reasons.append("no EFI System Partition on this disk")
            elif esp.read_only:
                reasons.append("EFI System Partition is read-only")
            self.partition_targets.append(
                TargetOption(
                    kind="partition",
                    disk=disk,
                    partition=partition,
                    esp=esp,
                    reason="; ".join(reasons),
                )
            )
        self.partition_selectable = [
            option for option in self.partition_targets if option.eligible
        ]
        self.partition_cursor = max(
            0, min(self.partition_cursor, max(0, len(self.partition_selectable) - 1))
        )

    def _enter_partition_tool(self, disk: DiskInfo) -> None:
        self.editor_disk = disk
        self.disk_message = ""
        self.menu_index = 0
        self.screen = "partition-tool"

    def _open_partition_review(self, disk: DiskInfo) -> None:
        self.partition_disk = disk
        self.partition_cursor = 0
        self._refresh_partition_targets(disk)
        self.menu_index = 0
        self.screen = "partitions"

    def _run_partition_editor(self, disk: DiskInfo) -> None:
        self.disk_message = ""
        if self.stdscr is not None:
            try:
                curses.def_prog_mode()
            except curses.error:
                pass
            try:
                curses.endwin()
            except curses.error:
                pass
        result = None
        try:
            result = subprocess.run(cfdisk_command(disk.path), check=False)
        except OSError as exc:
            self.disk_message = f"Could not launch cfdisk: {exc}"
            self._log(f"cfdisk launch failed for {disk.path}: {exc}")
            return
        finally:
            if self.stdscr is not None:
                try:
                    curses.reset_prog_mode()
                except curses.error:
                    pass
                try:
                    self.stdscr.refresh()
                except curses.error:
                    pass
        self._log(f"cfdisk closed for {disk.path} with status {result.returncode}")
        if result.returncode != 0:
            self.disk_message = (
                f"cfdisk exited with status {result.returncode}; review the layout."
            )
        self._after_partition_editor(disk)

    def _after_partition_editor(self, disk: DiskInfo) -> None:
        self.disks = discover_disks()
        self.partitions = discover_partitions()
        updated = next((item for item in self.disks if item.name == disk.name), None)
        if updated is None:
            self.disk_message = f"{disk.path} is no longer available."
            self._refresh_targets()
            self.screen = "disk"
            self.menu_index = 0
            return
        self._refresh_targets()
        self._log(
            f"partition layout refreshed for {updated.path}: "
            f"{len([p for p in self.partitions if p.disk_name == updated.name])} partition(s)"
        )
        self._open_partition_review(updated)

    def _select_partition_option(self, option: TargetOption) -> None:
        if not option.eligible:
            return
        self.selected_option = option
        self.selected_disk = option.disk
        self.selected_partition = option.partition
        self.selected_esp = option.esp
        self._log(
            f"partition target selected: {option.path} "
            f"({option.display_name}, {option.size_human})"
        )
        self._enter_account()

    def _enter_disks(self) -> None:
        self.disks = discover_disks()
        self.partitions = discover_partitions()
        self._refresh_targets()
        self.disk_cursor = 0
        self.menu_index = 0
        self.disk_message = ""
        self.partition_disk = None
        self.editor_disk = None
        self.screen = "disk"
        self._log(
            f"target selection opened ({len(self.disks)} disk(s), "
            f"{len(self.partitions)} partition(s), {len(self.selectable)} eligible)"
        )

    def _enter_account(self) -> None:
        self.field_index = 0
        self.form_error = ""
        self.screen = "account"

    def _enter_passwords(self) -> None:
        self.field_index = 0
        self.form_error = ""
        self.screen = "passwords"

    # -- additional features (optional) ------------------------------------
    def _enter_features(self) -> None:
        self.feature_index = 0
        self.features_error = ""
        self.screen = "features"

    def _eligible_disks(self) -> list[DiskInfo]:
        return [d for d in self.disks if d.eligible]

    def _raid_eligible(self) -> tuple[bool, str]:
        option = self.selected_option
        if option is not None and option.kind != "disk":
            return False, "RAID1 needs whole-disk installation"
        if len(self._eligible_disks()) < 2:
            return False, "RAID1 needs at least 2 eligible disks"
        return True, ""

    def _raid_member_names(self) -> tuple[str, ...]:
        primary = None
        if self.selected_option is not None:
            primary = self.selected_option.disk.name
        elif self.selected_disk is not None:
            primary = self.selected_disk.name
        names = [d.name for d in self._eligible_disks()]
        if primary and primary in names:
            names.remove(primary)
            return tuple([primary, *names])
        return tuple(names)

    def _feature_rows(self) -> list[tuple[str, str, str, str]]:
        """(key, label, value, kind) rows; kind: picker|toggle|password|link"""
        raid_ok, raid_reason = self._raid_eligible()
        raid_value = "on · RAID1 mirror" if self.raid_enabled else "off"
        if not raid_ok and not self.raid_enabled:
            raid_value = f"off ({raid_reason})"
        rows = [
            (
                "luks",
                "Disk encryption (LUKS)",
                "on" if self.luks_enabled else "off",
                "toggle",
            ),
            (
                "luks_passphrase",
                "LUKS passphrase",
                "*" * len(self.luks_passphrase) if self.luks_enabled else "—",
                "password",
            ),
            (
                "luks_confirm",
                "Confirm LUKS passphrase",
                "*" * len(self.luks_confirm) if self.luks_enabled else "—",
                "password_confirm",
            ),
            ("raid", "RAID1 mirror (2+ disks)", raid_value, "toggle"),
            (
                "extra_users",
                "Additional users",
                f"{len(self.extra_users)} configured" if self.extra_users else "none",
                "link",
            ),
        ]
        return rows

    def _draw_features(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("FEATURES", 5)
        left, _right, content_width = self._content()
        self._put(top, left, "Additional features (optional)", curses.A_BOLD)
        self._put(
            top + 1,
            left,
            "Everything here is optional and off by default · installation stays offline.",
            curses.A_DIM,
        )
        rows = self._feature_rows()
        label_width = max(len(label) for _, label, _, _ in rows) + 2
        row = top + 3
        raid_ok, _ = self._raid_eligible()
        for index, (key, label, value, kind) in enumerate(rows):
            if row >= height - 4:
                break
            disabled = (key == "raid" and not raid_ok) or (
                kind.startswith("password") and not self.luks_enabled
            )
            active = index == self.feature_index
            marker = "▸ " if active else "  "
            suffix = "  ›" if kind == "picker" else ""
            if kind == "toggle":
                suffix = "  [Enter] toggle"
            text = f"{marker}{label.ljust(label_width)} {value}{suffix}"
            if active and not disabled:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            elif disabled:
                self._put(row, left, text[:content_width], curses.A_DIM)
            else:
                self._put(row, left, text[:content_width])
            self._click_regions.append((row, left, left + content_width, "feature", index))
            row += 1
        if row < height - 4:
            active = self.feature_index == len(rows)
            marker = "▸ " if active else "  "
            text = f"{marker}Continue to confirmation  →"
            if active:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            else:
                self._put(row, left, text[:content_width], curses.A_BOLD)
            self._click_regions.append((row, left, left + content_width, "feature_continue", 0))
            row += 1
        row += 1
        notes = [
            "ZRAM swap is automatic: twice physical RAM, zstd compressed.",
            "LUKS encrypts the root partition; you unlock it at boot.",
            "RAID1 mirrors the root across all eligible disks (whole-disk only).",
            "Non-Btrfs roots have no snapshot rollback in the updater.",
        ]
        if self.features_error:
            notes = [self.features_error]
        for line in notes[:3]:
            if row < height - 3:
                self._put(row, left, line[:content_width], curses.A_DIM if not self.features_error else curses.A_BOLD)
                row += 1
        self._footer("[Tab/↑/↓] field   [Enter] choose/toggle   [Esc] passwords")

    def _submit_features(self) -> None:
        if self.luks_enabled:
            if len(self.luks_passphrase) < 6:
                self.features_error = "LUKS passphrase must be at least 6 characters."
                return
            if self.luks_passphrase != self.luks_confirm:
                self.features_error = "LUKS passphrases do not match."
                return
        if self.raid_enabled:
            ok, reason = self._raid_eligible()
            if not ok:
                self.features_error = f"RAID1 unavailable: {reason}."
                return
        self.features_error = ""
        self.confirm_text = ""
        self.confirm_error = ""
        self.screen = "confirm"
        self._log("additional features accepted; awaiting explicit confirmation")

    def _handle_features_key(self, ch: object) -> None:
        rows = self._feature_rows()
        total = len(rows) + 1
        if ch == curses.KEY_UP:
            self.feature_index = (self.feature_index - 1) % total
            self.features_error = ""
        elif ch in (curses.KEY_DOWN, "\t"):
            self.feature_index = (self.feature_index + 1) % total
            self.features_error = ""
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            if self.feature_index == len(rows):
                self._submit_features()
                return
            key, _label, _value, kind = rows[self.feature_index]
            if key == "luks":
                self.luks_enabled = not self.luks_enabled
                self.features_error = ""
            elif key == "raid":
                ok, reason = self._raid_eligible()
                if not ok:
                    self.features_error = f"RAID1 unavailable: {reason}."
                else:
                    self.raid_enabled = not self.raid_enabled
                    self.features_error = ""
            elif key == "extra_users":
                self.users_mode = "list"
                self.users_cursor = 0
                self.users_error = ""
                self.screen = "users"
            else:  # passphrase rows: Enter advances
                self.feature_index = min(self.feature_index + 1, len(rows))
                self.features_error = ""
        elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            if self.feature_index < len(rows):
                key = rows[self.feature_index][0]
                if key == "luks_passphrase":
                    self.luks_passphrase = self.luks_passphrase[:-1]
                elif key == "luks_confirm":
                    self.luks_confirm = self.luks_confirm[:-1]
                self.features_error = ""
        elif ch == "\x15":
            if self.feature_index < len(rows):
                key = rows[self.feature_index][0]
                if key == "luks_passphrase":
                    self.luks_passphrase = ""
                elif key == "luks_confirm":
                    self.luks_confirm = ""
        elif ch == "\x1b":
            self._enter_passwords()
            self.field_index = len(self._password_fields())
        elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
            if self.feature_index < len(rows) and self.luks_enabled:
                key = rows[self.feature_index][0]
                if key == "luks_passphrase" and len(self.luks_passphrase) < 256:
                    self.luks_passphrase += ch
                elif key == "luks_confirm" and len(self.luks_confirm) < 256:
                    self.luks_confirm += ch

    # -- extra users ---------------------------------------------------------
    def _draw_users(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("FEATURES", 5)
        left, _right, content_width = self._content()
        self._put(top, left, "Additional users", curses.A_BOLD)
        self._put(
            top + 1, left,
            "Extra login accounts created offline during installation.",
            curses.A_DIM,
        )
        row = top + 3
        if self.users_mode == "add":
            fields = (
                ("username", "Username"),
                ("full_name", "Full name"),
                ("password", "Password"),
                ("password_confirm", "Confirm password"),
            )
            label_width = max(len(label) for _, label in fields) + 2
            for index, (key, label) in enumerate(fields):
                if row >= height - 4:
                    break
                value = self.extra_form[key]
                shown = "*" * len(value) if key.startswith("password") else value
                active = index == self.extra_field_index
                marker = "▸ " if active else "  "
                text = f"{marker}{label.ljust(label_width)} {shown}"
                if active:
                    self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
                else:
                    self._put(row, left, text[:content_width])
                row += 1
            if row < height - 4:
                active = self.extra_field_index == len(fields)
                text = f"{'▸ ' if active else '  '}Save user  →"
                attr = curses.A_BOLD | curses.A_UNDERLINE if active else curses.A_BOLD
                self._put(row, left, text[:content_width], attr)
                row += 1
        else:
            if self.extra_users:
                for index, user in enumerate(self.extra_users):
                    if row >= height - 4:
                        break
                    active = index == self.users_cursor
                    text = f"{user['username']}  ·  {user['full_name']}"
                    if active:
                        self._put(row, left, ("▸ " + text)[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
                    else:
                        self._put(row, left, ("  " + text)[:content_width])
                    row += 1
            else:
                if row < height - 4:
                    self._put(row, left, "No additional users yet.", curses.A_DIM)
                    row += 1
            menu = ["Add user", "Delete selected user", "Back to features"]
            for index, label in enumerate(menu):
                if row >= height - 4:
                    break
                user_index = len(self.extra_users) + index
                active = self.users_cursor == user_index
                disabled = label.startswith("Delete") and not self.extra_users
                text = f"{'▸ ' if active else '  '}{label}"
                if active and not disabled:
                    self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
                elif disabled:
                    self._put(row, left, text[:content_width], curses.A_DIM)
                else:
                    self._put(row, left, text[:content_width])
                row += 1
        row += 1
        if self.users_error and row < height - 3:
            self._put(row, left, self.users_error[:content_width], curses.A_BOLD)
        if self.users_mode == "add":
            self._footer("[Tab/↑/↓] field   [Enter] next/save   [Esc] cancel")
        else:
            self._footer("[↑/↓] move   [Enter] select   [D] delete   [Esc] back")

    def _save_extra_user(self) -> None:
        username = self.extra_form["username"].strip()
        full_name = self.extra_form["full_name"].strip()
        password = self.extra_form["password"]
        if not USERNAME_RE.fullmatch(username) or username == "root":
            self.users_error = "Username must start with a lowercase letter (a-z, 0-9, _, -)."
            return
        if username == str(self.form.get("username", "")):
            self.users_error = "That is the primary user; choose a different name."
            return
        if any(u["username"] == username for u in self.extra_users):
            self.users_error = "That username already exists in the list."
            return
        if not full_name or len(full_name) > 128:
            self.users_error = "Full name must be 1-128 characters."
            return
        if len(password) < 6:
            self.users_error = "Password must be at least 6 characters."
            return
        if password != self.extra_form["password_confirm"]:
            self.users_error = "Passwords do not match."
            return
        self.extra_users.append(
            {"username": username, "full_name": full_name, "password": password}
        )
        self.extra_form = {
            "username": "", "full_name": "", "password": "", "password_confirm": "",
        }
        self.extra_field_index = 0
        self.users_cursor = len(self.extra_users) - 1
        self.users_mode = "list"
        self.users_error = ""
        self._log(f"additional user staged: {username}")

    def _handle_users_key(self, ch: object) -> None:
        fields = ("username", "full_name", "password", "password_confirm")
        if self.users_mode == "add":
            total = len(fields) + 1
            if ch == curses.KEY_UP:
                self.extra_field_index = (self.extra_field_index - 1) % total
                self.users_error = ""
            elif ch in (curses.KEY_DOWN, "\t"):
                self.extra_field_index = (self.extra_field_index + 1) % total
                self.users_error = ""
            elif ch in ("\n", "\r", curses.KEY_ENTER):
                if self.extra_field_index < len(fields):
                    self.extra_field_index += 1
                else:
                    self._save_extra_user()
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                if self.extra_field_index < len(fields):
                    key = fields[self.extra_field_index]
                    self.extra_form[key] = self.extra_form[key][:-1]
                    self.users_error = ""
            elif ch == "\x15":
                if self.extra_field_index < len(fields):
                    self.extra_form[fields[self.extra_field_index]] = ""
            elif ch == "\x1b":
                self.users_mode = "list"
                self.users_error = ""
                self.extra_form = {
                    "username": "", "full_name": "",
                    "password": "", "password_confirm": "",
                }
                self.extra_field_index = 0
            elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
                if self.extra_field_index < len(fields):
                    key = fields[self.extra_field_index]
                    if len(self.extra_form[key]) < 128:
                        self.extra_form[key] += ch
                        self.users_error = ""
            return
        total = len(self.extra_users) + 3
        if ch == curses.KEY_UP:
            self.users_cursor = (self.users_cursor - 1) % total
            self.users_error = ""
        elif ch in (curses.KEY_DOWN, "\t"):
            self.users_cursor = (self.users_cursor + 1) % total
            self.users_error = ""
        elif ch in ("d", "D", curses.KEY_DC):
            if self.extra_users and self.users_cursor < len(self.extra_users):
                removed = self.extra_users.pop(self.users_cursor)
                self.users_cursor = min(
                    self.users_cursor, max(0, len(self.extra_users) + 2)
                )
                self._log(f"additional user removed: {removed['username']}")
            self.users_error = ""
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            count = len(self.extra_users)
            if self.users_cursor < count:
                return
            choice = self.users_cursor - count
            if choice == 0:  # Add user
                self.users_mode = "add"
                self.extra_field_index = 0
                self.users_error = ""
            elif choice == 1:  # Delete selected
                if self.extra_users:
                    idx = min(self.users_cursor, len(self.extra_users) - 1)
                    removed = self.extra_users.pop(max(0, idx))
                    self._log(f"additional user removed: {removed['username']}")
                self.users_cursor = 0
                self.users_error = ""
            else:  # Back
                self._enter_features()
        elif ch == "\x1b":
            self._enter_features()

    # -- optional networking (live environment only) -------------------------
    def _enter_network(self) -> None:
        self.network_mode = "list"
        self.network_password = ""
        self.network_ssid = ""
        self.network_message = "Scanning…"
        self.screen = "network"
        self._refresh_network()

    def _nmcli(self, *args: str, timeout: float = 30.0):
        return Runner().run(["sudo", "-n", "nmcli", *args], timeout=timeout)

    def _refresh_network(self) -> None:
        self.network_devices = []
        self.network_wifi = []
        try:
            devices = self._nmcli("-t", "-f", "DEVICE,TYPE,STATE", "dev", "status")
            if devices.ok:
                for line in devices.stdout.splitlines():
                    parts = line.split(":")
                    if len(parts) >= 3:
                        self.network_devices.append(
                            (parts[0], parts[1], ":".join(parts[2:]))
                        )
            wifi = self._nmcli(
                "-t", "-f", "SSID,SIGNAL,SECURITY", "dev", "wifi",
                "list", "--rescan", "yes", timeout=60.0,
            )
            if wifi.ok:
                for line in wifi.stdout.splitlines():
                    parts = line.replace("\\:", "\x00").split(":")
                    if len(parts) >= 3:
                        ssid = parts[0].replace("\x00", ":")
                        self.network_wifi.append(
                            (ssid, parts[1], ":".join(parts[2:]))
                        )
            elif not self.network_devices:
                self.network_message = "NetworkManager (nmcli) is not available."
                return
        except Exception as exc:  # noqa: BLE001 - live-env best effort
            self.network_message = f"Network scan failed: {exc}"
            return
        connected = [d for d in self.network_devices if d[2] == "connected"]
        self.network_message = (
            f"Connected: {connected[0][0]}" if connected
            else "Not connected — pick a Wi-Fi network below (or plug in Ethernet)."
        )
        self.network_cursor = 0

    def _draw_network(self) -> None:
        self.stdscr.erase()
        height, _width = self._size()
        top = self._step_header("NETWORK", 0, total=7)
        left, _right, content_width = self._content()
        self._put(top, left, "Network (optional)", curses.A_BOLD)
        self._put(
            top + 1, left,
            "ZNERTIA installs fully offline; connect only if you want to.",
            curses.A_DIM,
        )
        row = top + 3
        if row < height - 4:
            self._put(row, left, (self.network_message or "")[:content_width], curses.A_DIM)
            row += 2
        if self.network_mode == "password":
            self._put(row, left, f"Wi-Fi  {self.network_ssid}", curses.A_BOLD)
            row += 1
            self._put(row, left, f"› {'*' * len(self.network_password)}", curses.A_UNDERLINE)
            row += 1
            self._put(row, left, "[Enter] connect   [Esc] back", curses.A_DIM)
            self._footer("Type the Wi-Fi password")
            return
        for device, dtype, state in self.network_devices:
            if row >= height - 4:
                break
            self._put(row, left, f"{device:<16} {dtype:<10} {state}"[:content_width], curses.A_DIM)
            row += 1
        if row < height - 4:
            self._put(row, left, "WI-FI NETWORKS", curses.A_BOLD)
            row += 1
        for index, (ssid, signal, security) in enumerate(self.network_wifi):
            if row >= height - 4:
                break
            active = index == self.network_cursor
            lock = "" if security in ("", "--", "-") else "  [locked]"
            text = f"{'▸ ' if active else '  '}{ssid}  ·  {signal}%{lock}"
            if active:
                self._put(row, left, text[:content_width], curses.A_BOLD | curses.A_UNDERLINE)
            else:
                self._put(row, left, text[:content_width])
            self._click_regions.append((row, left, left + content_width, "wifi", index))
            row += 1
        if not self.network_wifi and row < height - 4:
            self._put(row, left, "No Wi-Fi networks found.", curses.A_DIM)
        self._footer("[↑/↓] select   [Enter] connect   [R] rescan   [Esc] back")

    def _connect_wifi(self, ssid: str, password: str) -> None:
        argv = ["sudo", "-n", "nmcli", "--ask", "dev", "wifi", "con", ssid]
        try:
            result = Runner().run(
                argv,
                timeout=90.0,
                input_text=(password + "\n") if password else None,
            )
        except Exception as exc:  # noqa: BLE001
            self.network_message = f"Connection failed: {exc}"
            return
        self.network_password = ""
        self.network_mode = "list"
        if result.ok:
            self.network_message = f"Connected to {ssid}."
            self._log(f"live Wi-Fi connected: {ssid}")
            self._refresh_network()
            self.network_message = f"Connected to {ssid}."
        else:
            detail = (result.stderr or result.stdout or "unknown error").strip()
            self.network_message = f"Could not connect to {ssid}: {detail[:120]}"

    def _handle_network_key(self, ch: object) -> None:
        if self.network_mode == "password":
            if ch in ("\n", "\r", curses.KEY_ENTER):
                self._connect_wifi(self.network_ssid, self.network_password)
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                self.network_password = self.network_password[:-1]
            elif ch == "\x15":
                self.network_password = ""
            elif ch == "\x1b":
                self.network_mode = "list"
                self.network_password = ""
            elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
                if len(self.network_password) < 256:
                    self.network_password += ch
            return
        count = max(1, len(self.network_wifi))
        if ch == curses.KEY_UP:
            self.network_cursor = (self.network_cursor - 1) % count
        elif ch in (curses.KEY_DOWN, "\t"):
            self.network_cursor = (self.network_cursor + 1) % count
        elif ch in ("r", "R"):
            self.network_message = "Scanning…"
            self._refresh_network()
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            if self.network_wifi:
                ssid, _signal, security = self.network_wifi[
                    min(self.network_cursor, len(self.network_wifi) - 1)
                ]
                self.network_ssid = ssid
                if security in ("", "--", "-"):
                    self._connect_wifi(ssid, "")
                else:
                    self.network_password = ""
                    self.network_mode = "password"
        elif ch == "\x1b":
            self.screen = "welcome"
            self.menu_index = 0

    def _system_fields(self) -> tuple[tuple[str, str, str], ...]:
        return SYSTEM_FIELDS

    def _password_fields(self) -> tuple[tuple[str, str, str], ...]:
        return PASSWORD_FIELDS

    def _text_value(self, key: str) -> str:
        return str(self.form.get(key, ""))

    def _set_text_value(self, key: str, value: str) -> None:
        self.form[key] = value

    def _edit_account_char(self, ch: object) -> None:
        if not isinstance(ch, str) or len(ch) != 1 or not ch.isprintable() or ch in "\r\n\t":
            return
        fields = self._system_fields()
        if self.field_index >= len(fields):
            return
        key, _, kind = fields[self.field_index]
        if kind == "picker":
            self._open_picker(key, initial_filter=ch)
            return
        value = self._text_value(key)
        if len(value) < 128:
            self._set_text_value(key, value + ch)
        self.form_error = ""

    def _backspace_account(self) -> None:
        fields = self._system_fields()
        if self.field_index >= len(fields):
            return
        key, _, kind = fields[self.field_index]
        if kind == "picker":
            return
        self._set_text_value(key, self._text_value(key)[:-1])
        self.form_error = ""

    def _clear_account_field(self) -> None:
        fields = self._system_fields()
        if self.field_index >= len(fields):
            return
        key, _, kind = fields[self.field_index]
        if kind == "picker":
            return
        self._set_text_value(key, "")
        self.form_error = ""

    def _submit_system_settings(self) -> None:
        errors = validate_system_fields(
            username=str(self.form.get("username", "")),
            full_name=str(self.form.get("full_name", "")),
            hostname=str(self.form.get("hostname", "")),
            keyboard_layout=str(self.form.get("keyboard_layout", "us")),
            locale=str(self.form.get("locale", "en_US.UTF-8")),
            timezone=str(self.form.get("timezone", "Etc/UTC")),
        )
        if errors:
            self.form_error = errors[0]
            return
        self.form_error = ""
        self._enter_passwords()
        self._log("system settings accepted; awaiting user and root passwords")

    def _current_password_key(self) -> str:
        fields = self._password_fields()
        if self.field_index >= len(fields):
            return ""
        return fields[self.field_index][0]

    def _edit_password_char(self, ch: object) -> None:
        if not isinstance(ch, str) or len(ch) != 1 or not ch.isprintable() or ch in "\r\n\t":
            return
        key = self._current_password_key()
        if not key:
            return
        if key == "password":
            if len(self.password) < 1024:
                self.password += ch
        elif key == "password_confirm":
            if len(self.password_confirm) < 1024:
                self.password_confirm += ch
        elif key == "root_password":
            if len(self.root_password) < 1024:
                self.root_password += ch
        elif key == "root_password_confirm":
            if len(self.root_password_confirm) < 1024:
                self.root_password_confirm += ch
        self.form_error = ""

    def _backspace_password(self) -> None:
        key = self._current_password_key()
        if key == "password":
            self.password = self.password[:-1]
        elif key == "password_confirm":
            self.password_confirm = self.password_confirm[:-1]
        elif key == "root_password":
            self.root_password = self.root_password[:-1]
        elif key == "root_password_confirm":
            self.root_password_confirm = self.root_password_confirm[:-1]
        else:
            return
        self.form_error = ""

    def _clear_password_field(self) -> None:
        key = self._current_password_key()
        if key == "password":
            self.password = ""
        elif key == "password_confirm":
            self.password_confirm = ""
        elif key == "root_password":
            self.root_password = ""
        elif key == "root_password_confirm":
            self.root_password_confirm = ""
        else:
            return
        self.form_error = ""

    def _submit_passwords(self) -> None:
        errors = validate_passwords(
            password=self.password,
            root_password=self.root_password,
            password_confirm=self.password_confirm,
            root_password_confirm=self.root_password_confirm,
        )
        if errors:
            self.form_error = errors[0]
            return
        self.form_error = ""
        self.confirm_text = ""
        self.confirm_error = ""
        self._enter_features()
        self._log("account and passwords accepted; awaiting explicit disk erase confirmation")

    def _picker_options_for(self, kind: str) -> list[tuple[str, str]]:
        cached = self._picker_cache.get(kind)
        if cached is not None:
            return cached
        if kind == "timezone":
            options = load_timezone_options()
        elif kind == "keyboard_layout":
            options = load_keyboard_options()
        elif kind == "locale":
            options = load_locale_options()
        elif kind == "root_filesystem":
            options = [
                (spec.name, spec.label) for spec in ROOT_FILESYSTEMS.values()
            ]
        else:
            options = []
        self._picker_cache[kind] = options
        return options

    def _refresh_picker(self) -> None:
        self.picker_filtered = filter_picker_options(self.picker_options, self.picker_filter)
        if self.picker_filtered:
            self.picker_cursor = max(
                0, min(self.picker_cursor, len(self.picker_filtered) - 1)
            )
        else:
            self.picker_cursor = 0

    def _open_picker(
        self, kind: str, *, initial_filter: str = "", return_to: str = "account"
    ) -> None:
        self.picker_kind = kind
        self.picker_return = return_to
        self.picker_options = list(self._picker_options_for(kind))
        self.picker_filter = initial_filter
        self.picker_cursor = 0
        self._refresh_picker()
        if not initial_filter:
            current = self._picker_current_value(kind)
            for index, (value, _) in enumerate(self.picker_filtered):
                if value == current:
                    self.picker_cursor = index
                    break
        self.form_error = ""
        self.screen = "picker"

    def _picker_current_value(self, kind: str) -> str:
        return str(self.form.get(kind, ""))

    def _accept_picker(self) -> None:
        if not self.picker_filtered or not self.picker_kind:
            return
        chosen = self.picker_filtered[self.picker_cursor][0]
        return_to = self.picker_return or "account"
        if return_to == "features":
            self.form[self.picker_kind] = chosen
            self.form_error = ""
            self.screen = "features"
            return
        self.form[self.picker_kind] = chosen
        fields = self._system_fields()
        keys = [key for key, _, _ in fields]
        try:
            current_index = keys.index(self.picker_kind)
        except ValueError:
            current_index = len(fields) - 1
        self.field_index = min(current_index + 1, len(fields))
        self.form_error = ""
        self.screen = "account"

    def _handle_picker_key(self, ch: object) -> None:
        count = len(self.picker_filtered)
        if ch == curses.KEY_UP and count:
            self.picker_cursor = (self.picker_cursor - 1) % count
        elif ch == curses.KEY_DOWN and count:
            self.picker_cursor = (self.picker_cursor + 1) % count
        elif ch == curses.KEY_PPAGE and count:
            self.picker_cursor = max(0, self.picker_cursor - 10)
        elif ch == curses.KEY_NPAGE and count:
            self.picker_cursor = min(count - 1, self.picker_cursor + 10)
        elif ch == curses.KEY_HOME and count:
            self.picker_cursor = 0
        elif ch == curses.KEY_END and count:
            self.picker_cursor = count - 1
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            self._accept_picker()
        elif ch == "\x1b":
            self.screen = self.picker_return or "account"
            self.form_error = ""
        elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            self.picker_filter = self.picker_filter[:-1]
            self.picker_cursor = 0
            self._refresh_picker()
        elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
            if len(self.picker_filter) < 96:
                self.picker_filter += ch
            self.picker_cursor = 0
            self._refresh_picker()

    def _selected_target_path(self) -> str:
        if self.selected_option is not None:
            return self.selected_option.path
        if self.selected_partition is not None:
            return self.selected_partition.path
        if self.selected_disk is not None:
            return self.selected_disk.path
        return ""

    def _selected_target_phrase(self) -> str:
        path = self._selected_target_path()
        return confirmation_phrase(path) if path else ""

    def _build_plan(self) -> InstallPlan:
        option = self.selected_option
        disk = option.disk if option is not None else self.selected_disk
        if disk is None:
            raise RuntimeError("no target disk selected")
        partition = option.partition if option is not None else self.selected_partition
        esp = option.esp if option is not None else self.selected_esp
        if option is not None and option.kind == "resize":
            target_kind = "resize"
        elif (option is not None and option.kind == "partition") or (
            option is None and partition is not None
        ):
            target_kind = "partition"
        else:
            target_kind = "disk"
        format_esp = bool(
            target_kind == "partition"
            and esp is not None
            and (esp.fstype or "").strip().lower()
            not in {"vfat", "fat", "fat32", "msdos"}
        )
        return InstallPlan(
            disk_name=disk.name,
            disk_path=disk.path,
            disk_model=disk.model,
            disk_size_bytes=disk.size_bytes,
            confirmation=self.confirm_text,
            username=str(self.form["username"]),
            full_name=str(self.form["full_name"]),
            hostname=str(self.form["hostname"]),
            password=self.password,
            root_password=self.root_password,
            keyboard_layout=str(self.form.get("keyboard_layout", "us")),
            locale=str(self.form.get("locale", "en_US.UTF-8")),
            timezone=str(self.form.get("timezone", "Etc/UTC")),
            theme="nord",
            session_id="znertia",
            target_kind=target_kind,
            partition_name=partition.name if partition is not None else "",
            partition_path=partition.path if partition is not None else "",
            partition_size_bytes=partition.size_bytes if partition is not None else 0,
            partition_start_bytes=partition.start_bytes if partition is not None else 0,
            partition_fstype=partition.fstype if partition is not None else "",
            esp_name=esp.name if esp is not None else "",
            esp_path=esp.path if esp is not None else "",
            esp_size_bytes=esp.size_bytes if esp is not None else 0,
            format_esp=format_esp,
            root_filesystem=str(self.form.get("root_filesystem", "btrfs")),
            encryption="luks" if self.luks_enabled else "none",
            luks_passphrase=self.luks_passphrase if self.luks_enabled else "",
            raid_level="raid1" if self.raid_enabled else "none",
            raid_disks=self._raid_member_names() if self.raid_enabled else (),
            extra_users=tuple(
                ExtraUser(
                    username=user["username"],
                    full_name=user["full_name"],
                    password=user["password"],
                )
                for user in self.extra_users
            ),
            resize_new_partition_name=(
                option.resize_new_name if option is not None else ""
            ),
            resize_new_partition_path=(
                option.resize_new_path if option is not None else ""
            ),
            resize_new_partition_size_bytes=(
                option.resize_new_size if option is not None else 0
            ),
        )

    def _start_install(self) -> None:
        if self.selected_disk is None and self.selected_option is None:
            return
        try:
            plan = self._build_plan()
        except Exception as exc:  # noqa: BLE001
            self.confirm_error = str(exc)
            return
        expected_phrase = confirmation_phrase(plan.target_path)
        if plan.confirmation != expected_phrase:
            self.confirm_error = f"Type exactly: {expected_phrase}"
            return
        self.progress_steps = []
        self.progress_done = set()
        self.progress_log = []
        self.progress_error = ""
        self.progress_result = None
        self.progress_exit_code = None
        self.progress_queue = queue.Queue()
        payload = json.dumps(plan.backend_payload())
        command = [
            "sudo",
            "-n",
            "env",
            f"PYTHONPATH={REPO_ROOT}",
            "LC_ALL=C.UTF-8",
            "/usr/bin/python3",
            "-m",
            "installer.disk.cli",
            "install",
            "--plan",
            "-",
            "--expected-disk",
            plan.target_path,
        ]
        self._log(f"starting disk installation on {plan.target_path} for user {plan.username}")

        def worker() -> None:
            assert self.progress_queue is not None
            try:
                proc = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    cwd=str(REPO_ROOT),
                )
                assert proc.stdin is not None and proc.stdout is not None
                try:
                    proc.stdin.write(payload)
                    proc.stdin.close()
                except OSError:
                    pass
                for raw in proc.stdout:
                    self.progress_queue.put(raw.rstrip("\n"))
                code = proc.wait()
                self.progress_queue.put(("__EXIT__", code))
            except Exception as exc:  # noqa: BLE001
                self.progress_queue.put(f"ERROR|{exc}")
                self.progress_queue.put(("__EXIT__", 1))

        self.progress_thread = threading.Thread(target=worker, daemon=True)
        self.progress_thread.start()
        self.screen = "progress"

    def _poll_progress(self) -> None:
        q = self.progress_queue
        if q is None:
            return
        while True:
            try:
                item = q.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, tuple) and item[0] == "__EXIT__":
                self.progress_exit_code = int(item[1])
                continue
            if not isinstance(item, str):
                continue
            self._log_progress_line(item)
            parts = item.split("|")
            kind = parts[0]
            if kind == "STEP" and len(parts) >= 3:
                for index, (existing, _label) in enumerate(self.progress_steps):
                    if existing == parts[1]:
                        self.progress_steps[index] = (parts[1], parts[2])
                        break
                else:
                    self.progress_steps.append((parts[1], parts[2]))
            elif kind == "DONE" and len(parts) >= 2:
                self.progress_done.add(parts[1])
            elif kind == "WARN" and len(parts) >= 2:
                self.progress_log.append("WARN: " + "|".join(parts[1:]))
            elif kind == "ERROR" and len(parts) >= 2:
                self.progress_error = "|".join(parts[1:])
            elif kind == "RESULT" and len(parts) >= 3:
                self.progress_result = (parts[1], "|".join(parts[2:]))
        if self.progress_exit_code is None:
            return
        if self.progress_thread is not None and self.progress_thread.is_alive():
            return
        ok = (
            self.progress_exit_code == 0
            and not self.progress_error
            and (self.progress_result is None or self.progress_result[0] == "success")
        )
        if ok:
            self.menu_index = 0
            self.complete_message = ""
            self.screen = "complete"
            self._log("installation completed successfully")
        else:
            self.failure_message = (
                self.progress_error
                or (self.progress_result[1] if self.progress_result else "")
                or f"installer backend exited with code {self.progress_exit_code}"
            )
            self.menu_index = 0
            self.screen = "failed"
            self._log(f"installation failed: {self.failure_message}")

    def _choose_target(self, index: int) -> None:
        if index < 0 or index >= len(self.selectable):
            return
        self.disk_cursor = index
        option = self.selectable[index]
        if option.kind == "editor":
            self._enter_partition_tool(option.disk)
            return
        self.selected_option = option
        self.selected_disk = option.disk
        self.selected_partition = option.partition
        self.selected_esp = option.esp
        kind = "partition" if option.kind == "partition" else "disk"
        self._log(
            f"target {kind} selected: {option.path} "
            f"({option.display_name}, {option.size_human})"
        )
        self._enter_account()

    def _choose_disk(self, index: int) -> None:
        self._choose_target(index)

    def _activate_click(self, kind: str, index: int) -> None:
        if kind == "field":
            self.field_index = index
            self.form_error = ""
        elif kind == "continue":
            if self.screen == "account":
                self._submit_system_settings()
            elif self.screen == "passwords":
                self._submit_passwords()
        elif kind == "disk":
            self._choose_target(index)
        elif kind == "partition_target":
            if 0 <= index < len(self.partition_selectable):
                self.partition_cursor = index
                self._select_partition_option(self.partition_selectable[index])
        elif kind == "picker":
            if 0 <= index < len(self.picker_filtered):
                self.picker_cursor = index
                self._accept_picker()
        elif kind == "confirm":
            phrase = self._selected_target_phrase()
            if phrase and self.confirm_text == phrase:
                self._start_install()
            else:
                self.confirm_error = (
                    f"Type exactly: {phrase}" if phrase else "No target selected."
                )
        elif kind == "menu":
            self.menu_index = index
            self.handle_key("\n")
        elif kind == "feature":
            self.feature_index = index
            self.features_error = ""
            self.handle_key("\n")
        elif kind == "feature_continue":
            self._submit_features()
        elif kind == "wifi":
            self.network_cursor = index
            self.handle_key("\n")

    def _handle_mouse(self) -> None:
        try:
            _, mouse_x, mouse_y, _, bstate = curses.getmouse()
        except curses.error:
            return
        click_mask = curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED
        if not bstate & click_mask:
            return
        for row, start, end, kind, index in self._click_regions:
            if mouse_y == row and start <= mouse_x < end:
                self._activate_click(kind, index)
                return

    def _system_action(self, action: str) -> bool:
        self._log(f"requested system action: {action}")
        commands = [["sudo", "-n", "systemctl", action]]
        if action in {"reboot", "poweroff", "suspend"}:
            # A live/installer inhibitor should not leave the reboot menu dead;
            # the user has already explicitly selected the action.
            commands.append(["sudo", "-n", "systemctl", action, "-i"])
        commands.append(["sudo", "-n", action])
        try:
            for command in commands:
                completed = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                    timeout=60,
                )
                if completed.returncode == 0:
                    return True
        except (OSError, subprocess.SubprocessError) as exc:
            self.complete_message = str(exc)
            return False
        self.complete_message = f"could not run {action}; use the system menu or power button"
        return False

    def _handle_common_nav(self, ch: object, option_count: int) -> bool:
        if ch in (curses.KEY_UP, "k"):
            self.menu_index = (self.menu_index - 1) % max(1, option_count)
            return True
        if ch in (curses.KEY_DOWN, "j"):
            self.menu_index = (self.menu_index + 1) % max(1, option_count)
            return True
        return False

    def handle_key(self, ch: object) -> None:
        if self.screen == "welcome":
            if self._handle_common_nav(ch, 5):
                return
            if ch in ("\n", "\r", curses.KEY_ENTER):
                if self.menu_index in (0, 1):
                    self._enter_checks()
                elif self.menu_index == 2:
                    self.exit_code = LIVE_SESSION_EXIT_CODE
                    self.running = False
                elif self.menu_index == 3:
                    self._enter_network()
                else:
                    if self._system_action("reboot"):
                        self.running = False
                        self.exit_code = 0
            elif ch in ("q", "Q", "\x1b"):
                self.exit_code = 0
                self.running = False

        elif self.screen == "checks":
            if self._handle_common_nav(ch, 3):
                return
            if ch in ("\n", "\r", curses.KEY_ENTER):
                if self.menu_index == 0:
                    if any(check.fatal for check in self.checks):
                        self.checks_message = "Resolve failed checks before continuing."
                    else:
                        self._enter_disks()
                elif self.menu_index == 1:
                    self._enter_checks()
                else:
                    self.menu_index = 0
                    self.screen = "welcome"
            elif ch in ("r", "R"):
                self._enter_checks()
            elif ch == "\x1b":
                self.menu_index = 0
                self.screen = "welcome"

        elif self.screen == "disk":
            count = max(1, len(self.selectable))
            if ch in (curses.KEY_UP, "k"):
                self.disk_cursor = (self.disk_cursor - 1) % count
            elif ch in (curses.KEY_DOWN, "j"):
                self.disk_cursor = (self.disk_cursor + 1) % count
            elif ch in ("r", "R"):
                self._enter_disks()
            elif ch in ("\n", "\r", curses.KEY_ENTER):
                if self.selectable:
                    self._choose_disk(self.disk_cursor)
            elif ch == "\x1b":
                self.screen = "checks"
                self.menu_index = 0

        elif self.screen == "partition-tool":
            if self._handle_common_nav(ch, 2):
                return
            if ch in ("\n", "\r", curses.KEY_ENTER):
                if self.menu_index == 0 and self.editor_disk is not None:
                    self._run_partition_editor(self.editor_disk)
                else:
                    self.screen = "disk"
                    self.menu_index = 0
                    self._refresh_targets()
            elif ch in ("c", "C") and self.editor_disk is not None:
                self._run_partition_editor(self.editor_disk)
            elif ch == "\x1b":
                self.screen = "disk"
                self.menu_index = 0
                self._refresh_targets()

        elif self.screen == "partitions":
            count = max(1, len(self.partition_selectable))
            if ch in (curses.KEY_UP, "k"):
                self.partition_cursor = (self.partition_cursor - 1) % count
                self.disk_message = ""
            elif ch in (curses.KEY_DOWN, "j"):
                self.partition_cursor = (self.partition_cursor + 1) % count
                self.disk_message = ""
            elif ch in ("\n", "\r", curses.KEY_ENTER):
                if self.partition_selectable:
                    self._select_partition_option(
                        self.partition_selectable[self.partition_cursor]
                    )
            elif ch in ("c", "C"):
                if self.partition_disk is not None:
                    self._enter_partition_tool(self.partition_disk)
            elif ch in ("r", "R"):
                if self.partition_disk is not None:
                    self._after_partition_editor(self.partition_disk)
            elif ch == "\x1b":
                self.menu_index = 0
                self._refresh_targets()
                if self.partition_disk is not None:
                    for index, option in enumerate(self.selectable):
                        if (
                            option.kind == "editor"
                            and option.disk.name == self.partition_disk.name
                        ):
                            self.disk_cursor = index
                            break
                self.screen = "disk"

        elif self.screen == "account":
            fields = self._system_fields()
            total = len(fields) + 1
            if ch == curses.KEY_UP:
                self.field_index = (self.field_index - 1) % total
                self.form_error = ""
            elif ch in (curses.KEY_DOWN, "\t"):
                self.field_index = (self.field_index + 1) % total
                self.form_error = ""
            elif ch in ("\n", "\r", curses.KEY_ENTER):
                if self.field_index < len(fields):
                    kind = fields[self.field_index][2]
                    if kind == "picker":
                        self._open_picker(fields[self.field_index][0])
                    else:
                        self.field_index += 1
                        self.form_error = ""
                else:
                    self._submit_system_settings()
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                self._backspace_account()
            elif ch == "\x15":
                self._clear_account_field()
            elif ch == "\x1b":
                if (
                    self.selected_option is not None
                    and self.selected_option.kind == "partition"
                    and self.selected_disk is not None
                ):
                    self._open_partition_review(self.selected_disk)
                else:
                    self.screen = "disk"
                    self.menu_index = 0
            elif isinstance(ch, str) and len(ch) == 1:
                self._edit_account_char(ch)

        elif self.screen == "picker":
            self._handle_picker_key(ch)

        elif self.screen == "passwords":
            fields = self._password_fields()
            total = len(fields) + 1
            if ch == curses.KEY_UP:
                self.field_index = (self.field_index - 1) % total
                self.form_error = ""
            elif ch in (curses.KEY_DOWN, "\t"):
                self.field_index = (self.field_index + 1) % total
                self.form_error = ""
            elif ch in ("\n", "\r", curses.KEY_ENTER):
                if self.field_index < len(fields):
                    self.field_index += 1
                    self.form_error = ""
                else:
                    self._submit_passwords()
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                self._backspace_password()
            elif ch == "\x15":
                self._clear_password_field()
            elif ch == "\x1b":
                self._enter_account()
                self.field_index = len(self._system_fields())
            elif isinstance(ch, str) and len(ch) == 1:
                self._edit_password_char(ch)

        elif self.screen == "confirm":
            if ch in ("\n", "\r", curses.KEY_ENTER):
                phrase = self._selected_target_phrase()
                if phrase and self.confirm_text == phrase:
                    self._start_install()
                else:
                    self.confirm_error = (
                        f"Type exactly: {phrase}" if phrase else "No target selected."
                    )
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                self.confirm_text = self.confirm_text[:-1]
                self.confirm_error = ""
            elif ch == "\x1b":
                self._enter_features()
                self.feature_index = len(self._feature_rows())
            elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
                if len(self.confirm_text) < 96:
                    self.confirm_text += ch
                self.confirm_error = ""

        elif self.screen == "features":
            self._handle_features_key(ch)

        elif self.screen == "users":
            self._handle_users_key(ch)

        elif self.screen == "network":
            self._handle_network_key(ch)

        elif self.screen == "complete":
            if self._handle_common_nav(ch, 2):
                return
            if ch in ("\n", "\r", curses.KEY_ENTER):
                if self.menu_index == 0:
                    if self._system_action("reboot"):
                        self.running = False
                        self.exit_code = 0
                else:
                    self.exit_code = LIVE_SESSION_EXIT_CODE
                    self.running = False

        elif self.screen == "failed":
            if self._handle_common_nav(ch, 2):
                return
            if ch in ("\n", "\r", curses.KEY_ENTER):
                if self.menu_index == 0:
                    self.selected_disk = None
                    self.menu_index = 0
                    self.screen = "welcome"
                else:
                    self.exit_code = LIVE_SESSION_EXIT_CODE
                    self.running = False

    # -- main loop ---------------------------------------------------------
    def run(self) -> int:
        if self.stdscr is None:
            self.stdscr = curses.initscr()
        stdscr = self.stdscr
        try:
            curses.noecho()
            curses.cbreak()
            stdscr.keypad(True)
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            try:
                if curses.has_colors():
                    curses.start_color()
                    curses.use_default_colors()
                    curses.init_pair(1, curses.COLOR_WHITE, curses.COLOR_BLACK)
            except curses.error:
                pass
            try:
                curses.mousemask(
                    curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION
                )
                curses.mouseinterval(0)
            except curses.error:
                pass
            stdscr.timeout(100)
            while self.running:
                if self.screen == "progress":
                    self._poll_progress()
                self.draw()
                try:
                    ch = stdscr.get_wch()
                except curses.error:
                    continue
                if ch == curses.KEY_RESIZE:
                    continue
                if self.screen == "progress":
                    continue
                if ch == curses.KEY_MOUSE:
                    self._handle_mouse()
                    continue
                self.handle_key(ch)
            return self.exit_code
        finally:
            try:
                curses.endwin()
            except curses.error:
                pass


def main(argv: list[str] | None = None) -> int:
    del argv
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    app = InstallerUI()
    try:
        return app.run()
    except Exception as exc:  # noqa: BLE001
        try:
            app._log(f"UI crashed: {exc}")
        except Exception:  # noqa: BLE001
            pass
        print(f"ZNERTIA installer UI error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
