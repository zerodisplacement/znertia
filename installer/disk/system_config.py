"""Target system configuration written before/inside the installed chroot.

These helpers only touch paths below an explicitly supplied target root.
They contain no destructive disk operations and are unit-testable against a
temporary directory.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

from ..lib.zram import ZRAM_CONFIG_RELATIVE, render_zram_config
from .plan import InstallPlan

DEFAULT_USER_GROUPS = (
    "sudo",
    "audio",
    "video",
    "plugdev",
    "netdev",
    "bluetooth",
    "render",
)

LIVE_ONLY_PATHS = (
    "etc/systemd/system/znertia-live-setup.service",
    "etc/systemd/system/graphical.target.wants/znertia-live-setup.service",
    "etc/systemd/system/greetd.service.d/10-znertia-live-console.conf",
    "etc/systemd/system/greetd.service.d/20-znertia-live-vt.conf",
    "etc/live/config.conf.d/010-znertia.conf",
    "usr/local/bin/znertia-live-setup",
    "usr/local/bin/znertia-installer-session",
    "usr/local/bin/znertia-install-live",
)


def write_target_file(
    root: Path, relative: str, text: str, *, mode: int = 0o644
) -> Path:
    target = Path(root) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.znertia-new")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return target


BTRFS_ROOT_SUBVOLUME = "@"
BTRFS_HOME_SUBVOLUME = "@home"
BTRFS_SNAPSHOTS_SUBVOLUME = "@snapshots"
BTRFS_SUBVOLUMES = (
    BTRFS_ROOT_SUBVOLUME,
    BTRFS_HOME_SUBVOLUME,
    BTRFS_SNAPSHOTS_SUBVOLUME,
)

APT_SOURCES = """\
# ZNERTIA Debian 13 (trixie) package sources.
# Updated by the ZNERTIA update manager; user edits are preserved as overrides.
deb https://deb.debian.org/debian trixie main contrib non-free-firmware
deb https://deb.debian.org/debian trixie-updates main contrib non-free-firmware
deb https://security.debian.org/debian-security trixie-security main contrib non-free-firmware
deb https://deb.debian.org/debian trixie-backports main contrib non-free-firmware
"""

APT_PREFERENCES = """\
# ZNERTIA APT preferences.
# Backports are explicitly lower priority than stable/security; ZNERTIA only
# targets trixie-backports for packages declared under [apt.backports].
Package: *
Pin: release a=trixie-backports
Pin-Priority: 100
"""

# NetworkManager is the single network manager. The ifupdown plugin is
# deliberately omitted: Debian's default plugins=ifupdown,keyfile plus
# managed=false leaves any interface mentioned in /etc/network/interfaces
# unmanaged, which can strand Ethernet or USB Wi-Fi after live-session state
# is copied. `rc-manager=file` makes NM rewrite /etc/resolv.conf even though
# the installer pre-seeds it as a regular fallback file (the default symlink
# mode refuses to replace a regular file, leaving DNS stuck on 1.1.1.1).
NETWORK_MANAGER_CONFIG = """\
[main]
plugins=keyfile
dhcp=internal
rc-manager=file

[device]
wifi.backend=wpa_supplicant
wifi.scan-rand-mac-address=no
"""

LOOPBACK_INTERFACES = """\
# ZNERTIA keeps loopback on ifupdown; NetworkManager owns every other device.
auto lo
iface lo inet loopback
"""


ZRAM_CONFIG_PATH = ZRAM_CONFIG_RELATIVE


def render_fstab(
    root_uuid: str,
    esp_uuid: str,
    *,
    filesystem: str = "btrfs",
    root_subvolume: str = BTRFS_ROOT_SUBVOLUME,
    home_subvolume: str = BTRFS_HOME_SUBVOLUME,
    snapshots_subvolume: str = BTRFS_SNAPSHOTS_SUBVOLUME,
) -> str:
    """Render the installed system fstab for the chosen root filesystem.

    Btrfs keeps the named-subvolume layout: ``@`` is the active root,
    ``@home`` is separate so root rollback cannot discard user data, and
    ``@snapshots`` stores read-only root snapshots outside the rollback unit.
    Other filesystems get a single root line (``/home`` is a directory on
    the same filesystem) and no snapshots line — they have no rollback.
    Swap is ZRAM (configured by systemd-zram-generator), not an fstab entry.
    """
    header = (
        "# /etc/fstab - ZNERTIA installed system\n"
        "# <file system> <mount point> <type> <options> <dump> <pass>\n"
    )
    esp_line = f"UUID={esp_uuid} /boot/efi vfat umask=0077 0 1\n"
    if filesystem == "btrfs":

        def options(subvolume: str) -> str:
            # Btrfs has no errors=remount-ro mount option; adding an ext4-only
            # option makes systemd-remount-fs fail and leaves / read-only.
            values = (f"subvol={subvolume}", "noatime", "compress=zstd:3")
            return ",".join(values)

        return (
            header
            + f"UUID={root_uuid} / btrfs {options(root_subvolume)} 0 1\n"
            + f"UUID={root_uuid} /home btrfs {options(home_subvolume)} 0 2\n"
            + f"UUID={root_uuid} /.snapshots btrfs {options(snapshots_subvolume)} 0 2\n"
            + esp_line
        )
    options = "defaults,noatime"
    return (
        header
        + f"UUID={root_uuid} / {filesystem} {options} 0 1\n"
        + esp_line
    )


LUKS_MAPPER_NAME = "znertia_root"


def render_crypttab(luks_uuid: str) -> str:
    """crypttab entry unlocking the LUKS root at boot (initramfs prompt)."""
    return f"{LUKS_MAPPER_NAME} UUID={luks_uuid} none luks,discard\n"


def render_hosts(hostname: str) -> str:
    return (
        "127.0.0.1\tlocalhost\n"
        "127.0.1.1\t" + hostname + "\n"
        "::1\t\tlocalhost ip6-localhost ip6-loopback\n"
        "ff02::1\t\tip6-allnodes\n"
        "ff02::2\t\tip6-allrouters\n"
    )


def render_resolv_conf() -> str:
    """Fallback resolver config for a fresh target before DHCP runs.

    The installer excludes the live system's /etc/resolv.conf from rsync so
    captured live-boot DNS addresses never leak into the target. Writing a
    normal editable file also gives NetworkManager a resolv.conf to manage on
    the first connection instead of leaving the target with no resolver.
    """

    return (
        "# Generated by ZNERTIA installer; NetworkManager updates this on connect.\n"
        "nameserver 1.1.1.1\n"
        "nameserver 9.9.9.9\n"
    )


def read_build_channel(repo_root: Path, *, default: str = "main") -> str:
    """Return the update channel recorded in the staged ISO build source."""

    path = Path(repo_root) / ".znertia-channel"
    try:
        value = path.read_text(encoding="utf-8").strip().lower()
    except OSError:
        return default
    if value in ("main", "develop"):
        return value
    return default


def read_build_revision(repo_root: Path) -> str:
    """Return the 40-hex revision recorded by the ISO build, if available."""

    try:
        candidate = (
            (Path(repo_root) / ".znertia-revision")
            .read_text(encoding="utf-8", errors="replace")
            .strip()
            .lower()
        )
    except OSError:
        return ""
    if len(candidate) == 40 and all(ch in "0123456789abcdef" for ch in candidate):
        return candidate
    return ""


def seed_update_state(
    state_dir: Path, *, repo_root: Path, channel: str
) -> bool:
    """Seed the user's first update-state from the ISO build markers.

    Creates ``update-state.json`` once; existing state is never overwritten.
    The installation itself is a baseline (``last_successful_update`` stays
    empty), and the recorded revision lets the first check report up to date
    instead of offering a phantom update against the installed source.
    """

    state_dir = Path(state_dir)
    state_path = state_dir / "update-state.json"
    if state_path.exists():
        return False
    revision = read_build_revision(repo_root)
    payload: dict[str, object] = {
        "schema_version": 1,
        "channel": channel,
        "installed_revision": revision,
        "installed_revisions": {channel: revision} if revision else {},
        "available_revision": "",
        "last_result": "installed",
        "installed_at": dt.datetime.now(dt.timezone.utc).isoformat(
            timespec="seconds"
        ),
    }
    state_dir.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".update-state.", dir=str(state_dir))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, state_path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return True


GRUB_THEME_PATH = "boot/grub/themes/znertia/theme.txt"
GRUB_THEME = """\
# ZNERTIA installed-system GRUB theme: monochrome black and grey.
desktop-color: "#000000"
title-color: "#d0d0d0"
title-font: "GNU Unifont Regular 16"
title-text: "ZNERTIA"
message-color: "#a0a0a0"
message-bg-color: "#000000"
message-font: "GNU Unifont Regular 16"
terminal-font: "GNU Unifont Regular 16"

+ boot_menu {
    left = 25%
    top = 30%
    width = 50%
    height = 55%
    item_font = "GNU Unifont Regular 16"
    item_color = "#8c8c8c"
    selected_item_color = "#f0f0f0"
    selected_item_font = "GNU Unifont Regular 16"
    item_height = 20
    item_padding = 4
    item_spacing = 4
    icon_width = 0
    icon_height = 0
    item_icon_space = 0
}

+ progress_bar {
    id = "__timeout__"
    left = 15%
    top = 100%-72
    height = 16
    width = 70%
    font = "GNU Unifont Regular 16"
    text_color = "#000000"
    fg_color = "#d0d0d0"
    bg_color = "#303030"
    border_color = "#808080"
    text = "@TIMEOUT_NOTIFICATION_LONG@"
}
"""


def render_grub_defaults(*, enable_cryptodisk: bool = False) -> str:
    cryptodisk = "GRUB_ENABLE_CRYPTODISK=y\n" if enable_cryptodisk else ""
    return (
        "# ZNERTIA GRUB defaults\n"
        "GRUB_DEFAULT=0\n"
        "GRUB_TIMEOUT=5\n"
        'GRUB_DISTRIBUTOR="ZNERTIA"\n'
        'GRUB_DEFAULT_DISPLAY="quiet splash"\n'
        f'GRUB_THEME="/{GRUB_THEME_PATH}"\n'
        'GRUB_COLOR_NORMAL="light-gray/black"\n'
        'GRUB_COLOR_HIGHLIGHT="black/light-gray"\n'
        'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash loglevel=3"\n'
        'GRUB_CMDLINE_LINUX=""\n'
        f"{cryptodisk}"
        "GRUB_DISABLE_OS_PROBER=true\n"
    )


def render_keyboard(layout: str) -> str:
    return (
        'XKBMODEL="pc105"\n'
        f'XKBLAYOUT="{layout}"\n'
        'XKBVARIANT=""\n'
        'XKBOPTIONS=""\n'
        'BACKSPACE="guess"\n'
    )


def render_locale_gen(existing: str, locale: str) -> str:
    lines = existing.splitlines()
    found = False
    updated: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            candidate = stripped.lstrip("#").strip()
            if candidate.split()[:1] == [locale]:
                updated.append(f"{locale} UTF-8")
                found = True
                continue
        elif stripped.split()[:1] == [locale]:
            updated.append(f"{locale} UTF-8")
            found = True
            continue
        updated.append(line)
    if not found:
        updated.append(f"{locale} UTF-8")
    return "\n".join(updated).rstrip("\n") + "\n"


def existing_groups(root: Path) -> set[str] | None:
    path = Path(root) / "etc/group"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    groups: set[str] = set()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        name = line.split(":", 1)[0]
        if name:
            groups.add(name)
    return groups


def select_user_groups(root: Path, requested: tuple[str, ...] = DEFAULT_USER_GROUPS) -> tuple[str, ...]:
    available = existing_groups(root)
    if available is None:
        return tuple(requested)
    return tuple(group for group in requested if group in available)


def ensure_symlink(root: Path, relative: str, target: str) -> Path:
    link = Path(root) / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() and os.readlink(link) == target:
        return link
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(target)
    return link


def remove_target_path(root: Path, relative: str) -> None:
    path = Path(root) / relative
    try:
        if path.is_dir() and not path.is_symlink():
            return
        path.unlink(missing_ok=True)
    except OSError:
        pass


def unit_file(root: Path, name: str) -> str | None:
    for prefix in ("usr/lib/systemd/system", "lib/systemd/system"):
        if (Path(root) / prefix / name).exists():
            return f"/{prefix}/{name}"
    return None




LIVE_USERNAME = "znertia"


def sanitize_live_user(root: Path, username: str = LIVE_USERNAME) -> None:
    """Remove the runtime live-config user and NOPASSWD sudo rule from target.

    The live system's overlay contains the autologin user created by
    live-config (including /etc/passwd, shadow, group entries, and
    /etc/sudoers.d/live). Those must never be copied into an installed system.
    """

    root = Path(root)
    etc = root / "etc"
    for name in ("passwd", "shadow", "gshadow", "subuid", "subgid"):
        path = etc / name
        if path.is_file():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            kept = [
                line
                for line in lines
                if not (line.split(":", 1)[0] == username and ":" in line)
            ]
            if kept != lines:
                write_target_file(root, f"etc/{name}", "\n".join(kept) + "\n")
    for name in ("group", "gshadow"):
        path = etc / name
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        out: list[str] = []
        changed = False
        for line in lines:
            fields = line.split(":")
            if fields and fields[0] == username:
                changed = True
                continue
            if len(fields) >= 4 and fields[3]:
                members = [m for m in fields[3].split(",") if m and m != username]
                new = ",".join(members)
                if new != fields[3]:
                    fields[3] = new
                    line = ":".join(fields)
                    changed = True
            out.append(line)
        if changed:
            write_target_file(root, f"etc/{name}", "\n".join(out) + "\n")

    for relative in (
        "etc/sudoers.d/live",
        "etc/passwd-",
        "etc/shadow-",
        "etc/group-",
        "etc/gshadow-",
        "etc/subuid-",
        "etc/subgid-",
        "home/" + username,
        "var/lib/live",
        "var/log/live",
    ):
        path = root / relative
        if path.is_dir() and not path.is_symlink():
            import shutil

            shutil.rmtree(path, ignore_errors=True)
        elif path.exists() or path.is_symlink():
            path.unlink(missing_ok=True)


def configure_target_system(
    root: Path,
    plan: InstallPlan,
    *,
    root_uuid: str,
    esp_uuid: str,
    luks_uuid: str = "",
) -> tuple[str, ...]:
    """Write target identity/config files and clean live-only units.

    Returns the selected existing group list for the target user.
    """

    root = Path(root)
    sanitize_live_user(root)
    write_target_file(
        root,
        "etc/fstab",
        render_fstab(
            root_uuid,
            esp_uuid,
            filesystem=plan.root_filesystem,
        ),
    )
    if plan.encryption == "luks" and luks_uuid:
        write_target_file(root, "etc/crypttab", render_crypttab(luks_uuid))
    write_target_file(
        root, ZRAM_CONFIG_PATH, render_zram_config()
    )
    write_target_file(root, "etc/apt/sources.list", APT_SOURCES)
    write_target_file(
        root, "etc/apt/preferences.d/znertia-backports", APT_PREFERENCES
    )
    sources_dir = root / "etc/apt/sources.list.d"
    if sources_dir.is_dir():
        for stale in sources_dir.iterdir():
            if stale.is_file() or stale.is_symlink():
                stale.unlink(missing_ok=True)
    write_target_file(root, "etc/hostname", plan.hostname + "\n")
    write_target_file(root, "etc/hosts", render_hosts(plan.hostname))
    write_target_file(root, "etc/resolv.conf", render_resolv_conf())
    write_target_file(root, "etc/NetworkManager/NetworkManager.conf", NETWORK_MANAGER_CONFIG)
    write_target_file(root, "etc/network/interfaces", LOOPBACK_INTERFACES)
    write_target_file(
        root,
        "etc/default/grub",
        render_grub_defaults(enable_cryptodisk=plan.encryption == "luks"),
    )
    write_target_file(root, GRUB_THEME_PATH, GRUB_THEME)
    write_target_file(root, "etc/default/keyboard", render_keyboard(plan.keyboard_layout))
    write_target_file(root, "etc/timezone", plan.timezone + "\n")
    localtime = root / "etc/localtime"
    if localtime.is_symlink() or localtime.exists():
        localtime.unlink()
    localtime.parent.mkdir(parents=True, exist_ok=True)
    localtime.symlink_to(f"/usr/share/zoneinfo/{plan.timezone}")

    locale_gen_path = root / "etc/locale.gen"
    try:
        existing_locale_gen = locale_gen_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        existing_locale_gen = ""
    write_target_file(
        root, "etc/locale.gen", render_locale_gen(existing_locale_gen, plan.locale)
    )
    write_target_file(root, "etc/default/locale", f"LANG={plan.locale}\n")

    for relative in LIVE_ONLY_PATHS:
        remove_target_path(root, relative)
    for wants in ("etc/systemd/system/basic.target.wants", "etc/systemd/system/sysinit.target.wants"):
        remove_target_path(root, f"{wants}/live-config.service")

    ensure_symlink(
        root,
        "etc/systemd/system/default.target",
        "/usr/lib/systemd/system/graphical.target",
    )
    greetd_unit = unit_file(root, "greetd.service")
    if greetd_unit:
        ensure_symlink(root, "etc/systemd/system/display-manager.service", greetd_unit)

    for service in ("seatd.service", "NetworkManager.service", "bluetooth.service"):
        unit = unit_file(root, service)
        if unit:
            ensure_symlink(
                root, f"etc/systemd/system/multi-user.target.wants/{service}", unit
            )

    swayosd = unit_file(root, "swayosd-libinput-backend.service")
    if swayosd:
        ensure_symlink(
            root,
            "etc/systemd/system/graphical.target.wants/swayosd-libinput-backend.service",
            swayosd,
        )

    # Keep greetd on VT 1 without competing getty@tty1 (Stage E greeter uses
    # VT 1). The live drop-in was removed above; install the system equivalent.
    write_target_file(
        root,
        "etc/systemd/system/greetd.service.d/20-znertia-vt.conf",
        "[Unit]\nConflicts=getty@tty1.service\nAfter=getty@tty1.service\n",
    )

    for relative, mode in (
        ("tmp", 0o1777),
        ("run", 0o755),
        ("var/tmp", 0o1777),
        ("dev", 0o755),
        ("proc", 0o755),
        ("sys", 0o755),
        ("mnt", 0o755),
        ("media", 0o755),
        ("home", 0o755),
        (".snapshots", 0o755),
        ("boot/efi", 0o700),
    ):
        path = root / relative
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, mode)
        except OSError:
            pass

    return select_user_groups(root)


def write_install_metadata(
    root: Path,
    *,
    channel: str = "main",
    revision: str = "",
    source: str = "iso",
    root_subvolume: str = BTRFS_ROOT_SUBVOLUME,
    home_subvolume: str = BTRFS_HOME_SUBVOLUME,
    snapshots_subvolume: str = BTRFS_SNAPSHOTS_SUBVOLUME,
    filesystem: str = "btrfs",
    encryption: str = "none",
    raid_level: str = "none",
) -> Path:
    """Record installed-system identity for the update helper.

    This is installer-owned system state, not user configuration. The update
    manager reads it to choose system phases; user update history is seeded
    separately under the target user's XDG state directory. ``filesystem``
    is what makes the updater branch: snapshot rollback exists only when
    it records ``btrfs``.
    """

    import json

    is_btrfs = filesystem == "btrfs"
    payload = {
        "schema_version": 1,
        "distribution": "trixie",
        "channel": channel,
        "installed_revision": revision.strip().lower(),
        "source": source,
        "filesystem": filesystem,
        "encryption": encryption,
        "raid_level": raid_level,
        "root_subvolume": root_subvolume if is_btrfs else "",
        "home_subvolume": home_subvolume if is_btrfs else "",
        "snapshots_subvolume": snapshots_subvolume if is_btrfs else "",
        "snapshots_path": "/.snapshots" if is_btrfs else "",
    }
    return write_target_file(
        root,
        "var/lib/znertia/install.json",
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
    )


__all__ = [
    "APT_PREFERENCES",
    "APT_SOURCES",
    "BTRFS_HOME_SUBVOLUME",
    "BTRFS_ROOT_SUBVOLUME",
    "BTRFS_SNAPSHOTS_SUBVOLUME",
    "BTRFS_SUBVOLUMES",
    "DEFAULT_USER_GROUPS",
    "GRUB_THEME",
    "GRUB_THEME_PATH",
    "LUKS_MAPPER_NAME",
    "LIVE_ONLY_PATHS",
    "LOOPBACK_INTERFACES",
    "NETWORK_MANAGER_CONFIG",
    "ZRAM_CONFIG_PATH",
    "configure_target_system",
    "ensure_symlink",
    "existing_groups",
    "read_build_channel",
    "read_build_revision",
    "remove_target_path",
    "render_crypttab",
    "render_fstab",
    "render_grub_defaults",
    "render_hosts",
    "render_keyboard",
    "render_locale_gen",
    "render_resolv_conf",
    "render_zram_config",
    "seed_update_state",
    "select_user_groups",
    "sanitize_live_user",
    "unit_file",
    "write_install_metadata",
    "write_target_file",
]
