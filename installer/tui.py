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
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from installer.disk.devices import (  # noqa: E402
    DiskInfo,
    MIN_INSTALL_DISK_BYTES,
    discover_disks,
    format_size,
)
from installer.disk.plan import (  # noqa: E402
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
)
PASSWORD_FIELDS = (
    ("password", "User password", "password"),
    ("password_confirm", "Confirm user password", "password_confirm"),
    ("root_password", "Root password", "root_password"),
    ("root_password_confirm", "Confirm root password", "root_password_confirm"),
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


def load_wordmark(max_width: int, *, repo_root: Path = REPO_ROOT) -> list[str]:
    """Return a centeredable wordmark that fits within ``max_width``."""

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
        if lines and max(len(line) for line in lines) <= max_width:
            return lines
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

    if disks is None:
        disks = discover_disks(sys_block_root=sys_block_root)
    eligible = [disk for disk in disks if disk.eligible]
    if eligible:
        names = ", ".join(f"{disk.path} ({disk.size_human})" for disk in eligible)
        checks.append(
            CheckItem(
                "disks",
                "Target disks",
                "OK",
                f"{len(eligible)} eligible disk(s): {names}",
            )
        )
    else:
        checks.append(
            CheckItem(
                "disks",
                "Target disks",
                "FAIL",
                f"no eligible target disk >= {format_size(MIN_INSTALL_DISK_BYTES)}",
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
        self.selectable: list[DiskInfo] = []
        self.disk_cursor = 0
        self.selected_disk: DiskInfo | None = None
        self.form = {
            "username": "znertia",
            "full_name": "ZNERTIA User",
            "hostname": "znertia",
            "keyboard_layout": "us",
            "timezone": "Etc/UTC",
            "locale": "en_US.UTF-8",
        }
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

    def _draw_shell(self, title: str, footer: str, *, big: bool = False) -> tuple[int, int]:
        assert self.stdscr is not None
        height, width = self._size()
        self.stdscr.erase()
        try:
            self.stdscr.bkgd(" ")
        except curses.error:
            pass
        self._put(0, 0, "┌" + "─" * max(0, width - 2) + "┐", curses.A_DIM)
        for y in range(1, height - 1):
            self._put(y, 0, "│", curses.A_DIM)
            self._put(y, width - 1, "│", curses.A_DIM)
        self._put(height - 1, 0, "└" + "─" * max(0, width - 2) + "┘", curses.A_DIM)
        row = 1
        if big:
            for line in load_wordmark(max(1, width - 4)):
                self._center(row, line, curses.A_BOLD)
                row += 1
            row += 1
        self._center(row, title, curses.A_BOLD)
        row += 2
        self._center(height - 2, footer, curses.A_DIM)
        return row, height - 3

    def _draw_menu(
        self,
        y: int,
        options: list[str],
        selected: int,
        *,
        disabled: set[int] | None = None,
    ) -> None:
        disabled = disabled or set()
        height, width = self._size()
        for index, option in enumerate(options):
            if y + index >= height - 3:
                break
            marker = "▸ " if index == selected else "  "
            attrs = curses.A_REVERSE if index == selected else 0
            if index in disabled:
                attrs = curses.A_DIM
            text = f"{marker}{option}"
            x = max(2, (width - len(text)) // 2)
            self._put(y + index, x, text, attrs)
            if index not in disabled:
                self._click_regions.append(
                    (y + index, x, x + len(text), "menu", index)
                )

    def _wrap(self, text: str, width: int) -> list[str]:
        return textwrap.wrap(text, width=max(10, width)) or [""]

    # -- screens -----------------------------------------------------------
    def draw(self) -> None:
        self._click_regions = []
        if self.screen == "welcome":
            self._draw_welcome()
        elif self.screen == "checks":
            self._draw_checks()
        elif self.screen == "disk":
            self._draw_disks()
        elif self.screen == "account":
            self._draw_account()
        elif self.screen == "passwords":
            self._draw_passwords()
        elif self.screen == "picker":
            self._draw_picker()
        elif self.screen == "confirm":
            self._draw_confirm()
        elif self.screen == "progress":
            self._draw_progress()
        elif self.screen == "failed":
            self._draw_failed()
        else:
            self._draw_complete()
        if self.stdscr is not None:
            self.stdscr.refresh()

    def _draw_welcome(self) -> None:
        row, _ = self._draw_shell(
            "INSTALL ZNERTIA",
            "[↑/↓] move   [Enter] select   [Q] quit",
            big=True,
        )
        self._center(row, "Debian 13 Trixie  ·  Hyprland  ·  Offline Installer", curses.A_DIM)
        row += 2
        options = [
            "Install ZNERTIA to disk",
            "Hardware & compatibility checks",
            "Try ZNERTIA live desktop",
            "Reboot",
        ]
        self._draw_menu(row, options, self.menu_index)

    def _draw_checks(self) -> None:
        row, bottom = self._draw_shell(
            "HARDWARE & COMPATIBILITY CHECKS",
            "[↑/↓] move   [Enter] select   [Esc] back",
        )
        height, width = self._size()
        total_lines = 0
        for check in self.checks:
            badge = {"OK": "[ OK ]", "WARN": "[WARN]", "FAIL": "[FAIL]", "INFO": "[INFO]"}[
                check.status
            ]
            attr = curses.A_BOLD if check.status in {"OK", "INFO"} else curses.A_DIM
            self._put(row, 2, f"{badge} {check.label}", attr)
            row += 1
            for line in self._wrap(check.detail, max(20, width - 10))[:2]:
                self._put(row, 7, line, curses.A_DIM)
                row += 1
                total_lines += 1
            if row >= bottom - 4:
                break
        row = max(row + 1, bottom - 3)
        if self.checks_message:
            self._center(row, self.checks_message, curses.A_BOLD)
            row += 2
        fatal = any(check.fatal for check in self.checks)
        options = ["Continue to disk selection", "Rescan checks", "Back to welcome"]
        disabled = {0} if fatal else set()
        self.menu_index = min(self.menu_index, len(options) - 1)
        self._draw_menu(min(row, bottom - 1), options, self.menu_index, disabled=disabled)
        if total_lines == 0:
            self._center(row, "Running checks...", curses.A_DIM)

    def _draw_disks(self) -> None:
        row, bottom = self._draw_shell(
            "SELECT TARGET DISK",
            "[↑/↓] select   [Enter] choose   [R] rescan   [Esc] back",
        )
        height, width = self._size()
        if not self.disks:
            self._center(row, "No eligible disks found.", curses.A_BOLD)
            row += 2
            self._center(row, "Connect a target disk (>= 12 GiB) and press R to rescan.", curses.A_DIM)
            return
        self.selectable = [disk for disk in self.disks if disk.eligible]
        if not self.selectable:
            self._center(row, "No eligible target disk found.", curses.A_BOLD)
            row += 2
            for disk in self.disks[:6]:
                reasons = "; ".join(disk.ineligibility_reasons())
                self._put(row, 2, f"{disk.path}  {disk.size_human}  {disk.display_name}  — {reasons}"[: width - 2], curses.A_DIM)
                row += 1
            return
        self.disk_cursor = max(0, min(self.disk_cursor, len(self.selectable) - 1))
        selected_name = self.selectable[self.disk_cursor].name
        for disk in self.disks[: max(1, bottom - row - 1)]:
            eligible = disk.eligible
            reasons = "" if eligible else "  — " + "; ".join(disk.ineligibility_reasons())
            removable = " [USB/removable]" if disk.removable else ""
            line = (
                f"{disk.path}   {disk.size_human:>10}   {disk.display_name}{removable}{reasons}"
            )
            attr = 0
            if eligible and disk.name == selected_name:
                attr = curses.A_REVERSE
            elif not eligible:
                attr = curses.A_DIM
            self._put(row, 2, line[: width - 3], attr)
            if eligible:
                disk_index = next(
                    (
                        index
                        for index, candidate in enumerate(self.selectable)
                        if candidate.name == disk.name
                    ),
                    -1,
                )
                if disk_index >= 0:
                    self._click_regions.append(
                        (row, 2, width - 1, "disk", disk_index)
                    )
            row += 1
        self._put(bottom - 1, 2, "Every partition on the selected disk will be erased after confirmation."[: width - 3], curses.A_DIM)

    def _draw_account(self) -> None:
        row, bottom = self._draw_shell(
            "SYSTEM & ACCOUNT SETUP",
            "[Tab/↑/↓] field   [Enter] next/choose   [Ctrl+U] clear   [Esc] back",
        )
        height, width = self._size()
        fields = list(self._system_fields())
        label_width = max(len(label) for _, label, _ in fields) + 2
        for index, (key, label, kind) in enumerate(fields):
            if row >= bottom - 4:
                break
            value = str(self.form.get(key, ""))
            active = index == self.field_index
            marker = "▸" if active else " "
            attr = curses.A_REVERSE if active else 0
            if kind == "picker" and active:
                value = f"{value}  [Enter to choose]"
            text = f"{marker} {label.ljust(label_width)} {value}"
            self._put(row, 4, text[: width - 6], attr)
            self._click_regions.append((row, 4, width - 2, "field", index))
            row += 1
        if row < bottom - 3:
            active = self.field_index == len(fields)
            marker = "▸" if active else " "
            attr = curses.A_REVERSE if active else 0
            text = f"{marker} Continue to passwords"
            self._put(row, 4, text, attr)
            self._click_regions.append((row, 4, 4 + len(text), "continue", 0))
            row += 1
        row += 1
        if self.form_error:
            for line in self._wrap(self.form_error, width - 8)[:2]:
                self._put(row, 4, line, curses.A_BOLD)
                row += 1
        else:
            self._put(
                row,
                4,
                "Choose timezone, keyboard layout, and locale with Enter. Name, username, and hostname are editable."[: width - 6],
                curses.A_DIM,
            )

    def _masked(self, key: str) -> str:
        values = {
            "password": self.password,
            "password_confirm": self.password_confirm,
            "root_password": self.root_password,
            "root_password_confirm": self.root_password_confirm,
        }
        return "*" * len(values.get(key, ""))

    def _draw_passwords(self) -> None:
        row, bottom = self._draw_shell(
            "SET ACCOUNT & ROOT PASSWORDS",
            "[Tab/↑/↓] field   [Enter] next/continue   [Ctrl+U] clear   [Esc] back",
        )
        height, width = self._size()
        fields = list(self._password_fields())
        label_width = max(len(label) for _, label, _ in fields) + 2
        for index, (key, label, _) in enumerate(fields):
            if row >= bottom - 4:
                break
            active = index == self.field_index
            marker = "▸" if active else " "
            attr = curses.A_REVERSE if active else 0
            text = f"{marker} {label.ljust(label_width)} {self._masked(key)}"
            self._put(row, 4, text[: width - 6], attr)
            self._click_regions.append((row, 4, width - 2, "field", index))
            row += 1
        if row < bottom - 3:
            active = self.field_index == len(fields)
            marker = "▸" if active else " "
            attr = curses.A_REVERSE if active else 0
            text = f"{marker} Continue to final confirmation"
            self._put(row, 4, text, attr)
            self._click_regions.append((row, 4, 4 + len(text), "continue", 0))
            row += 1
        row += 1
        if self.form_error:
            for line in self._wrap(self.form_error, width - 8)[:2]:
                self._put(row, 4, line, curses.A_BOLD)
                row += 1
        else:
            self._put(
                row,
                4,
                "Choose a user password and a separate root password. Both are at least 6 characters."[: width - 6],
                curses.A_DIM,
            )
            row += 1
            self._put(
                row,
                4,
                "Passwords are never logged or stored in plain text in the live session."[: width - 6],
                curses.A_DIM,
            )

    def _draw_picker(self) -> None:
        titles = {
            "timezone": "SELECT TIMEZONE",
            "keyboard_layout": "SELECT KEYBOARD LAYOUT",
            "locale": "SELECT LOCALE",
        }
        title = titles.get(self.picker_kind, "SELECT OPTION")
        row, bottom = self._draw_shell(
            title,
            "[Type] filter   [↑/↓ PgUp/PgDn] move   [Enter] choose   [Esc] cancel",
        )
        height, width = self._size()
        current = str(self.form.get(self.picker_kind, ""))
        search = self.picker_filter if self.picker_filter else "(type to filter)"
        self._put(row, 4, f"Search: {search}"[: width - 6], curses.A_DIM)
        row += 1
        visible = max(1, bottom - row - 2)
        options = self.picker_filtered
        if not options:
            self._center(row + 1, "No matching options.", curses.A_BOLD)
            return
        self.picker_cursor = max(0, min(self.picker_cursor, len(options) - 1))
        start = max(0, min(self.picker_cursor - visible // 2, len(options) - visible))
        end = min(len(options), start + visible)
        for index in range(start, end):
            value, label = options[index]
            marker = "▸" if index == self.picker_cursor else " "
            chosen = "*" if value == current else " "
            attr = curses.A_REVERSE if index == self.picker_cursor else 0
            text = f"{marker}{chosen} {value}  {label}"
            line = row + (index - start)
            self._put(line, 4, text[: width - 6], attr)
            self._click_regions.append(
                (line, 4, width - 2, "picker", index)
            )
        summary = f"{self.picker_cursor + 1}/{len(options)} shown — {len(options)} match(es)"
        self._put(bottom - 1, 4, summary[: width - 6], curses.A_DIM)

    def _draw_confirm(self) -> None:
        row, bottom = self._draw_shell(
            "FINAL CONFIRMATION",
            "[Enter] install now   [Esc] back",
        )
        height, width = self._size()
        disk = self.selected_disk
        if disk is None:
            self._center(row, "No target disk selected.", curses.A_BOLD)
            return
        self._put(row, 4, "TARGET DISK", curses.A_BOLD)
        row += 1
        self._put(
            row,
            4,
            f"{disk.path}   {disk.display_name}   {disk.size_human}"
            + ("   [USB/removable]" if disk.removable else ""),
            curses.A_REVERSE,
        )
        row += 2
        self._put(row, 4, "PARTITION LAYOUT (GPT)", curses.A_BOLD)
        row += 1
        for spec in layout_for(disk):
            mount = spec.mountpoint or "(none)"
            self._put(
                row,
                4,
                f"  {spec.device_suffix}. {spec.filesystem:<24} {spec.size_human:>10}  {mount}  {spec.label}",
            )
            row += 1
        row += 1
        self._put(row, 4, "SYSTEM SUMMARY", curses.A_BOLD)
        row += 1
        summary = (
            f"  Name: {self.form.get('full_name', '')} ({self.form.get('username', '')})",
            f"  Hostname: {self.form.get('hostname', '')}",
            f"  Timezone: {self.form.get('timezone', '')}",
            f"  Keyboard: {self.form.get('keyboard_layout', '')}   Locale: {self.form.get('locale', '')}",
            "  User and root passwords: configured (hidden)",
        )
        for line in summary:
            if row >= bottom - 7:
                break
            self._put(row, 4, line[: width - 6])
            row += 1
        row += 1
        for line in self._wrap(
            "WARNING: ALL EXISTING PARTITIONS AND DATA ON THIS DISK WILL BE PERMANENTLY ERASED.",
            width - 10,
        ):
            if row < bottom - 5:
                self._put(row, 4, line, curses.A_BOLD)
                row += 1
        for line in self._wrap(
            "The complete Debian 13 + ZNERTIA system is installed offline from this ISO.",
            width - 10,
        ):
            if row < bottom - 4:
                self._put(row, 4, line, curses.A_DIM)
                row += 1
        if row < bottom - 4:
            row += 1
        phrase = confirmation_phrase(disk)
        self._put(row, 4, f"Type exactly:  {phrase}", curses.A_BOLD)
        row += 1
        input_attr = curses.A_REVERSE
        self._put(row, 4, f"  > {self.confirm_text}_".ljust(min(width - 6, 60)), input_attr)
        matches = self.confirm_text == phrase
        row += 1
        if self.confirm_error:
            self._put(row, 4, self.confirm_error[: width - 6], curses.A_BOLD)
        elif matches:
            self._put(row, 4, "CONFIRMED — press Enter or click Install to erase the disk and install ZNERTIA.", curses.A_BOLD)
        else:
            self._put(row, 4, "Confirmation does not match yet.", curses.A_DIM)
        row += 2
        if row < bottom:
            text = "[ INSTALL ZNERTIA NOW ]"
            x = max(4, (width - len(text)) // 2)
            self._put(row, x, text, curses.A_REVERSE | curses.A_BOLD)
            self._click_regions.append(
                (row, x, x + len(text), "confirm", 0)
            )

    def _draw_progress(self) -> None:
        row, bottom = self._draw_shell(
            "INSTALLING ZNERTIA",
            "Installation in progress — do not remove the installation media",
        )
        height, width = self._size()
        if not self.progress_steps:
            self._put(row, 4, "Starting privileged installer backend...", curses.A_DIM)
        for step_id, label in self.progress_steps:
            if row >= bottom - 5:
                break
            if step_id in self.progress_done:
                marker = "[✓]"
                attr = curses.A_DIM
            else:
                marker = "[>]"
                attr = curses.A_BOLD
            self._put(row, 4, f"{marker} {label}"[: width - 6], attr)
            row += 1
        row = max(row + 1, bottom - 5)
        self._put(row, 4, "LATEST", curses.A_DIM)
        row += 1
        for line in self.progress_log[-4:]:
            display = line.replace("|", " · ")
            self._put(row, 4, display[: width - 6], curses.A_DIM)
            row += 1

    def _draw_failed(self) -> None:
        row, _ = self._draw_shell(
            "INSTALLATION FAILED",
            "[↑/↓] move   [Enter] select",
        )
        height, width = self._size()
        for line in self._wrap(
            self.failure_message or "The installation did not complete.",
            width - 10,
        )[:4]:
            self._put(row, 4, line, curses.A_BOLD)
            row += 1
        row += 1
        for line in self._wrap(
            "The target disk may be partially modified. Review the log, then retry only after reselecting and confirming the disk.",
            width - 10,
        )[:3]:
            self._put(row, 4, line, curses.A_DIM)
            row += 1
        row += 1
        self._put(row, 4, f"Log: {self.log_path}"[: width - 6], curses.A_DIM)
        row += 2
        self._draw_menu(row, ["Return to welcome", "Try ZNERTIA live desktop"], self.menu_index)

    def _draw_complete(self) -> None:
        row, _ = self._draw_shell(
            "INSTALLATION COMPLETE",
            "[↑/↓] move   [Enter] select",
            big=True,
        )
        height, width = self._size()
        self._center(row, "ZNERTIA is installed and ready to boot.", curses.A_BOLD)
        row += 2
        disk = self.selected_disk
        if disk is not None:
            self._center(row, f"Installed to {disk.path}  ({disk.size_human})", curses.A_DIM)
            row += 1
        self._center(
            row,
            f"User: {self.form.get('full_name', '')} ({self.form.get('username', '')})",
            curses.A_DIM,
        )
        row += 1
        self._center(
            row,
            f"Hostname: {self.form.get('hostname', '')}   Timezone: {self.form.get('timezone', '')}",
            curses.A_DIM,
        )
        row += 1
        self._center(row, "Root password configured. Remove the USB/ISO and reboot.", curses.A_DIM)
        row += 1
        row += 2
        if self.complete_message:
            for line in self._wrap(self.complete_message, width - 10)[:2]:
                self._center(row, line, curses.A_BOLD)
                row += 1
            row += 1
        self._draw_menu(
            max(row, height - 8),
            ["Reboot now", "Try ZNERTIA live desktop"],
            self.menu_index,
        )

    # -- transitions / input ----------------------------------------------
    def _enter_checks(self) -> None:
        self.checks = collect_checks()
        self.checks_message = ""
        self.menu_index = 0
        self.screen = "checks"
        self._log("hardware checks completed")

    def _enter_disks(self) -> None:
        self.disks = discover_disks()
        self.selectable = [disk for disk in self.disks if disk.eligible]
        self.disk_cursor = 0
        self.menu_index = 0
        self.screen = "disk"
        self._log(f"disk selection opened ({len(self.selectable)} eligible)")

    def _enter_account(self) -> None:
        self.field_index = 0
        self.form_error = ""
        self.screen = "account"

    def _enter_passwords(self) -> None:
        self.field_index = 0
        self.form_error = ""
        self.screen = "passwords"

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
        self.screen = "confirm"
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

    def _open_picker(self, kind: str, *, initial_filter: str = "") -> None:
        self.picker_kind = kind
        self.picker_options = list(self._picker_options_for(kind))
        self.picker_filter = initial_filter
        self.picker_cursor = 0
        self._refresh_picker()
        if not initial_filter:
            current = str(self.form.get(kind, ""))
            for index, (value, _) in enumerate(self.picker_filtered):
                if value == current:
                    self.picker_cursor = index
                    break
        self.form_error = ""
        self.screen = "picker"

    def _accept_picker(self) -> None:
        if not self.picker_filtered or not self.picker_kind:
            return
        chosen = self.picker_filtered[self.picker_cursor][0]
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
            self.screen = "account"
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

    def _build_plan(self) -> InstallPlan:
        disk = self.selected_disk
        if disk is None:
            raise RuntimeError("no target disk selected")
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
        )

    def _start_install(self) -> None:
        disk = self.selected_disk
        if disk is None:
            return
        try:
            plan = self._build_plan()
        except Exception as exc:  # noqa: BLE001
            self.confirm_error = str(exc)
            return
        if plan.confirmation != confirmation_phrase(disk):
            self.confirm_error = f"Type exactly: {confirmation_phrase(disk)}"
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
            plan.disk_path,
        ]
        self._log(f"starting disk installation on {plan.disk_path} for user {plan.username}")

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

    def _choose_disk(self, index: int) -> None:
        if index < 0 or index >= len(self.selectable):
            return
        self.disk_cursor = index
        self.selected_disk = self.selectable[index]
        self._log(
            f"target disk selected: {self.selected_disk.path} "
            f"({self.selected_disk.display_name}, {self.selected_disk.size_human})"
        )
        self._enter_account()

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
            self._choose_disk(index)
        elif kind == "picker":
            if 0 <= index < len(self.picker_filtered):
                self.picker_cursor = index
                self._accept_picker()
        elif kind == "confirm":
            disk = self.selected_disk
            if disk is not None and self.confirm_text == confirmation_phrase(disk):
                self._start_install()
            else:
                self.confirm_error = (
                    f"Type exactly: {confirmation_phrase(disk)}"
                    if disk is not None
                    else "No disk selected."
                )
        elif kind == "menu":
            self.menu_index = index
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
        for command in (["sudo", "-n", "systemctl", action], ["sudo", "-n", action]):
            try:
                completed = subprocess.run(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                    timeout=60,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self.complete_message = str(exc)
                return False
            if completed.returncode == 0:
                return True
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
            if self._handle_common_nav(ch, 4):
                return
            if ch in ("\n", "\r", curses.KEY_ENTER):
                if self.menu_index in (0, 1):
                    self._enter_checks()
                elif self.menu_index == 2:
                    self.exit_code = LIVE_SESSION_EXIT_CODE
                    self.running = False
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
                disk = self.selected_disk
                if disk is not None and self.confirm_text == confirmation_phrase(disk):
                    self._start_install()
                else:
                    self.confirm_error = (
                        f"Type exactly: {confirmation_phrase(disk)}"
                        if disk is not None
                        else "No disk selected."
                    )
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                self.confirm_text = self.confirm_text[:-1]
                self.confirm_error = ""
            elif ch == "\x1b":
                self._enter_passwords()
                self.field_index = len(self._password_fields())
            elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
                if len(self.confirm_text) < 96:
                    self.confirm_text += ch
                self.confirm_error = ""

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
