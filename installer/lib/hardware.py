"""Read-only host detection.

Every function accepts an optional filesystem root so tests can use fixtures
instead of the running machine. Nothing in this module writes to the host.
"""

from __future__ import annotations

import fcntl
import os
import platform
import shutil
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .runner import Runner

DEFAULT_ROOT = Path("/")

PACKAGE_LOCK_PATHS = (
    "var/lib/dpkg/lock-frontend",
    "var/lib/dpkg/lock",
    "var/lib/apt/lists/lock",
    "var/cache/apt/archives/lock",
)

PACKAGE_PROCESS_NAMES = frozenset(
    {
        "apt",
        "apt-get",
        "aptitude",
        "dpkg",
        "unattended-upgr",
        "packagekitd",
    }
)

# Session providers that make this an upgrade/conflict rather than a fresh
# install. Hyprland itself is expected and is deliberately absent.
CONFLICTING_PROVIDERS = (
    ("gnome", "GNOME"),
    ("plasma", "KDE Plasma"),
    ("kde", "KDE Plasma"),
    ("xfce", "Xfce"),
    ("cinnamon", "Cinnamon"),
    ("mate", "MATE"),
    ("lxqt", "LXQt"),
    ("lxde", "LXDE"),
    ("budgie", "Budgie"),
    ("pantheon", "Pantheon"),
    ("deepin", "Deepin"),
    ("cosmic", "COSMIC"),
    ("sway", "Sway"),
    ("wayfire", "Wayfire"),
    ("river", "River"),
    ("labwc", "labwc"),
    ("weston", "Weston"),
    ("enlightenment", "Enlightenment"),
    ("unity", "Unity"),
)


@dataclass(frozen=True)
class OsInfo:
    id: str
    version_id: str
    codename: str
    pretty_name: str


@dataclass(frozen=True)
class DesktopSession:
    path: Path
    name: str
    desktop_names: tuple[str, ...]
    exec_line: str
    provider: str | None


@dataclass(frozen=True)
class PackageActivity:
    pid: int
    command: str


def parse_os_release(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def read_os_release(root: Path = DEFAULT_ROOT) -> dict[str, str]:
    path = root / "etc" / "os-release"
    try:
        return parse_os_release(path.read_text(encoding="utf-8"))
    except OSError:
        return {}


def detect_os(root: Path = DEFAULT_ROOT) -> OsInfo:
    data = read_os_release(root)
    return OsInfo(
        id=data.get("ID", ""),
        version_id=data.get("VERSION_ID", ""),
        codename=data.get("VERSION_CODENAME", ""),
        pretty_name=data.get("PRETTY_NAME", data.get("NAME", "unknown")),
    )


def normalize_arch(machine: str) -> str:
    mapping = {
        "x86_64": "amd64",
        "amd64": "amd64",
        "aarch64": "arm64",
        "arm64": "arm64",
        "armv7l": "armhf",
        "armv6l": "armhf",
        "i386": "i386",
        "i686": "i386",
        "riscv64": "riscv64",
    }
    return mapping.get(machine.lower(), machine.lower())


def detect_arch(runner: Runner) -> str:
    if runner.which("dpkg") is not None:
        result = runner.run(["dpkg", "--print-architecture"], timeout=10.0)
        if result.ok and result.stdout.strip():
            return result.stdout.strip().splitlines()[0].strip()
    return normalize_arch(platform.machine())


def read_mem_total_mib(root: Path = DEFAULT_ROOT) -> int:
    path = root / "proc" / "meminfo"
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                parts = line.split()
                if len(parts) >= 2:
                    return int(parts[1]) // 1024
    except (OSError, ValueError):
        pass
    return 0


def free_disk_gib(path: Path) -> float:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return 0.0
    return usage.free / (1024**3)


def _parse_desktop_entry(text: str) -> dict[str, str]:
    entry: dict[str, str] = {}
    in_main = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_main = line == "[Desktop Entry]"
            continue
        if not in_main or "=" not in line:
            continue
        key, value = line.split("=", 1)
        entry[key.strip()] = value.strip()
    return entry


def classify_session(filename: str, name: str, desktop_names: Iterable[str]) -> str | None:
    haystack = " ".join((filename, name, *desktop_names)).lower()
    for token, label in CONFLICTING_PROVIDERS:
        if token in haystack:
            return label
    return None


def list_desktop_sessions(
    root: Path = DEFAULT_ROOT,
    *,
    kind: str = "wayland",
) -> list[DesktopSession]:
    directory_name = "xsessions" if kind == "x11" else "wayland-sessions"
    directory = root / "usr" / "share" / directory_name
    if not directory.is_dir():
        return []

    sessions: list[DesktopSession] = []
    for path in sorted(directory.glob("*.desktop")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        entry = _parse_desktop_entry(text)
        name = entry.get("Name", path.stem)
        desktop_names = tuple(
            item.strip() for item in entry.get("DesktopNames", "").split(";") if item.strip()
        )
        exec_line = entry.get("Exec", "")
        sessions.append(
            DesktopSession(
                path=path,
                name=name,
                desktop_names=desktop_names,
                exec_line=exec_line,
                provider=classify_session(path.stem, name, desktop_names),
            )
        )
    return sessions


def detect_conflicting_desktops(
    root: Path = DEFAULT_ROOT,
) -> list[DesktopSession]:
    conflicts: list[DesktopSession] = []
    for kind in ("wayland", "x11"):
        for session in list_desktop_sessions(root, kind=kind):
            if session.provider is not None:
                conflicts.append(session)
    return conflicts


def detect_hyprland_sessions(root: Path = DEFAULT_ROOT) -> list[DesktopSession]:
    matches: list[DesktopSession] = []
    for kind in ("wayland", "x11"):
        for session in list_desktop_sessions(root, kind=kind):
            haystack = " ".join(
                (session.path.stem, session.name, *session.desktop_names)
            ).lower()
            if "hyprland" in haystack:
                matches.append(session)
    return matches


def detect_backlights(root: Path = DEFAULT_ROOT) -> list[str]:
    directory = root / "sys" / "class" / "backlight"
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir() if path.is_dir())


GPU_VENDORS = {
    "0x8086": "intel",
    "0x10de": "nvidia",
    "0x1002": "amd",
    "0x1af4": "virtio",
    "0x15ad": "vmware",
}


def detect_gpu_vendors(root: Path = DEFAULT_ROOT) -> list[str]:
    directory = root / "sys" / "class" / "drm"
    if not directory.is_dir():
        return []
    vendors: set[str] = set()
    for card in sorted(directory.glob("card[0-9]*")):
        vendor_file = card / "device" / "vendor"
        try:
            vendor_id = vendor_file.read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if vendor_id:
            vendors.add(GPU_VENDORS.get(vendor_id, vendor_id))
    return sorted(vendors)


def detect_batteries(root: Path = DEFAULT_ROOT) -> list[str]:
    directory = root / "sys" / "class" / "power_supply"
    if not directory.is_dir():
        return []
    return sorted(
        path.name
        for path in directory.iterdir()
        if path.name.startswith("BAT") and path.is_dir()
    )


def detect_package_activity(root: Path = DEFAULT_ROOT) -> list[PackageActivity]:
    proc = root / "proc"
    if not proc.is_dir():
        return []
    activity: list[PackageActivity] = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "comm").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if command in PACKAGE_PROCESS_NAMES:
            activity.append(PackageActivity(pid=int(entry.name), command=command))
    return sorted(activity)


def detect_held_package_locks(root: Path = DEFAULT_ROOT) -> list[str]:
    held: list[str] = []
    for relative in PACKAGE_LOCK_PATHS:
        path = root / relative
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held.append(str(path))
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return held


def network_probe(host: str, port: int, timeout: float = 5.0) -> bool:
    """Check TCP reachability without downloading anything."""

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def existing_install_journal(state_dir: Path) -> Path | None:
    path = state_dir / "install-state.json"
    return path if path.is_file() else None
