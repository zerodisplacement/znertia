"""Destructive disk installation backend for ZNERTIA.

This module performs the actual target-disk installation only when called
with a fully validated :class:`InstallPlan`. All destructive operations are
explicit command vectors through an injectable executor, which keeps tests
isolated from real block devices. The live system's filesystem is copied to
the generated root partition, then the existing installer deployment stages
configure the target user inside a chroot. No live-disk operation happens at
import or during read-only discovery.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from .devices import DiskError, DiskInfo, MIN_INSTALL_DISK_BYTES, discover_disks
from .update_support import UpdateSupportError, install_update_support
from .executor import DiskInstallError, Executor, Progress
from .plan import (
    ROOT_FILESYSTEMS,
    FSTYPE_ALIASES,
    InstallPlan,
    partition_paths,
    validate_plan,
)
from .system_config import (
    BTRFS_HOME_SUBVOLUME,
    BTRFS_ROOT_SUBVOLUME,
    BTRFS_SNAPSHOTS_SUBVOLUME,
    LUKS_MAPPER_NAME,
    configure_target_system,
    read_build_channel,
    write_install_metadata,
    write_target_file,
)

MD_DEVICE = "/dev/md/znertia"
LUKS_DEVICE = f"/dev/mapper/{LUKS_MAPPER_NAME}"
_MIB = 1024 * 1024


def _member_partition_path(disk_path: str, disk_name: str, number: int) -> str:
    prefix = disk_path + ("p" if disk_name[-1:].isdigit() else "")
    return f"{prefix}{number}"


def _partition_number(name: str) -> int:
    digits = ""
    for ch in reversed(name):
        if ch.isdigit():
            digits = ch + digits
        else:
            break
    if not digits:
        raise DiskInstallError(f"cannot determine partition number from {name!r}")
    return int(digits)


def _mkfs_argv(filesystem: str, device: str) -> list[str]:
    """mkfs command for a root filesystem (capability matrix in plan.py)."""
    if filesystem == "btrfs":
        return ["mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", device]
    if filesystem in {"ext4", "ext3", "ext2"}:
        return [f"mkfs.{filesystem}", "-L", "ZNERTIA_ROOT", "-F", device]
    if filesystem == "xfs":
        return ["mkfs.xfs", "-f", "-L", "ZNERTIA_ROOT", device]
    if filesystem == "f2fs":
        return ["mkfs.f2fs", "-f", "-l", "ZNERTIA_ROOT", device]
    raise DiskInstallError(f"unsupported root filesystem: {filesystem!r}")


def _sgdisk_layout_argv(
    disk_path: str,
) -> list[str]:
    return [
        "sgdisk",
        "--clear",
        "--new=1:0:+1M",
        "--typecode=1:EF02",
        "--new=2:0:+512M",
        "--typecode=2:EF00",
        "--change-name=2:ZNERTIA_ESP",
        "--new=3:0:0",
        "--typecode=3:8300",
        "--change-name=3:ZNERTIA_ROOT",
    ]


def _resize_source_partition(
    executor: Executor,
    plan: InstallPlan,
    disk: DiskInfo,
    *,
    target_root: Path,
    mounted: list[str],
) -> None:
    """Shrink the source partition (data preserved) and create the new one.

    Filesystem first (``resize2fs`` / ``btrfs filesystem resize`` move data
    out of the tail internally — the GParted-style behaviour), then the
    partition table (``parted resizepart``), then ``sgdisk`` creates the
    new ZNERTIA partition in the freed tail space.
    """
    source = plan.partition_path
    source_fstype = FSTYPE_ALIASES.get(
        (plan.partition_fstype or "").lower(), ""
    )
    # Keep 1 MiB of slack between the shrunk filesystem and the partition
    # boundary so a one-sector edge difference can never overrun the table.
    keep_bytes = (
        (plan.partition_size_bytes - plan.resize_new_partition_size_bytes)
        // _MIB
        * _MIB
    )
    fs_keep_bytes = keep_bytes - _MIB
    if fs_keep_bytes <= 0:
        raise DiskInstallError("resize leaves no room for the source filesystem")
    fs_keep_human = f"{fs_keep_bytes // _MIB}M"
    new_end_bytes = plan.partition_start_bytes + keep_bytes
    if plan.partition_start_bytes <= 0:
        raise DiskInstallError(
            "resize plan is missing a verified source partition start offset"
        )

    if source_fstype in {"ext2", "ext3", "ext4"}:
        executor.run(
            ["e2fsck", "-f", "-y", source],
            timeout=1800.0,
            action="check source filesystem before resize",
        )
        executor.run(
            ["resize2fs", source, fs_keep_human],
            timeout=1800.0,
            action="shrink source filesystem",
        )
    elif source_fstype == "btrfs":
        target_root.mkdir(parents=True, exist_ok=True)
        executor.run(
            ["mount", "-t", "btrfs", source, str(target_root)],
            timeout=120.0,
            action="mount source Btrfs for resize",
        )
        mounted.append(str(target_root))
        try:
            executor.run(
                ["btrfs", "filesystem", "resize", fs_keep_human, str(target_root)],
                timeout=1800.0,
                action="shrink source Btrfs filesystem",
            )
        finally:
            executor.run(
                ["umount", str(target_root)],
                timeout=120.0,
                action="unmount source Btrfs after resize",
            )
            mounted.remove(str(target_root))
    else:  # pragma: no cover - validate_plan rejects non-shrinkable sources
        raise DiskInstallError(
            f"cannot shrink source filesystem {plan.partition_fstype!r}"
        )

    executor.run(
        [
            "parted",
            "-s",
            disk.path,
            "resizepart",
            str(_partition_number(plan.partition_name)),
            f"{new_end_bytes}B",
        ],
        timeout=300.0,
        action="shrink source partition",
    )
    new_sectors = plan.resize_new_partition_size_bytes // 512
    new_number = _partition_number(plan.resize_new_partition_name)
    new_start_sector = new_end_bytes // 512
    executor.run(
        [
            "sgdisk",
            f"--new={new_number}:{new_start_sector}:+{new_sectors}s",
            f"--typecode={new_number}:8300",
            f"--change-name={new_number}:ZNERTIA_ROOT",
            disk.path,
        ],
        timeout=180.0,
        action="create new partition in freed space",
    )
    executor.run(["partprobe", disk.path], timeout=60.0, action="partprobe")
    executor.run(
        ["udevadm", "settle", "--timeout=30"],
        timeout=60.0,
        action="udevadm settle",
    )

DEFAULT_TARGET_ROOT = Path("/mnt/znertia-target")
DEFAULT_PAYLOAD_HOST = Path("/opt/znertia/payload")
DEFAULT_SOURCE_ROOT = Path("/")

RSYNC_EXCLUDES = (
    "/proc",
    "/sys",
    "/dev",
    "/run",
    "/tmp",
    "/var/tmp",
    "/mnt",
    "/media",
    "/lost+found",
    "/opt/znertia",
    "/home/znertia",
    "/boot/efi",
    "/etc/machine-id",
    "/var/lib/dbus/machine-id",
    "/etc/resolv.conf",
    "/etc/mtab",
    "/etc/fstab",
    "/etc/hostname",
    "/etc/hosts",
    "/var/lib/live",
    "/var/log/live",
    "/var/cache/apt/archives/*.deb",
    "/var/cache/apt/archives/partial",
    "/usr/local/bin/znertia-live-setup",
    "/usr/local/bin/znertia-live-session",
    "/usr/local/bin/znertia-installer-session",
    "/usr/local/bin/znertia-install-live",
    "/usr/share/znertia-live",
    "/etc/systemd/system/znertia-live-setup.service",
    "/etc/systemd/system/graphical.target.wants/znertia-live-setup.service",
    "/etc/live/config.conf.d/010-znertia.conf",
    "/etc/sudoers.d/live",
)

CHROOT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def _used_ids(root: Path, relative: str, field_index: int) -> set[int]:
    path = root / relative
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()
    ids: set[int] = set()
    for line in lines:
        fields = line.split(":")
        if len(fields) > field_index:
            try:
                ids.add(int(fields[field_index]))
            except ValueError:
                pass
    return ids


def _next_id(used: set[int], start: int = 1000) -> int:
    candidate = start
    while candidate in used:
        candidate += 1
    return candidate


def _check_host_assets(
    source_root: Path, payload_host: Path, *, check_host_assets: bool
) -> None:
    if not check_host_assets:
        return
    staged = source_root / "usr" / "share" / "znertia"
    required = (
        staged / "installer" / "disk" / "target_setup.py",
        staged / "installer" / "disk" / "target_system.py",
        staged / "bootstrap" / "upstream.toml",
        staged / "deploy" / "manifest.toml",
        staged / "deploy" / "system-manifest.toml",
        staged / "deploy" / "keys" / "release-signing-key.asc",
        staged / "system" / "polkit-1" / "actions" / "org.znertia.update.policy",
        staged / "system" / "systemd" / "znertia-rollback-verify.service",
        staged / "system" / "systemd" / "znertia-rollback-verify.timer",
        staged / "system" / "gtkgreet" / "gtkgreet-znertia",
        staged / "src" / "system-control" / "bin" / "znertia-update-helper",
        staged / "migrations" / "0001-update-state-directories.toml",
        payload_host / "repo" / "Packages",
        payload_host / "repo" / "Release",
        payload_host / "runtime",
    )
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise DiskInstallError(
            "installation assets are missing from the live environment: "
            + ", ".join(missing)
        )


def _blkid_uuid(executor: Executor, partition: str) -> str:
    result = executor.run(
        ["blkid", "-s", "UUID", "-o", "value", partition],
        action=f"read UUID for {partition}",
    )
    value = result.stdout.strip().splitlines()
    uuid = value[0].strip() if value else ""
    if not uuid:
        raise DiskInstallError(f"could not determine filesystem UUID for {partition}")
    return uuid


def _chroot_env(home: str, username: str | None = None, uid: int | None = None) -> list[str]:
    env = [
        "/usr/bin/env",
        f"HOME={home}",
        "LANG=C.UTF-8",
        "LC_ALL=C.UTF-8",
        f"PATH={CHROOT_PATH}",
    ]
    if username is not None:
        env.extend([f"USER={username}", f"LOGNAME={username}"])
    if uid is not None:
        env.extend(
            [
                f"XDG_CONFIG_HOME={home}/.config",
                f"XDG_DATA_HOME={home}/.local/share",
                f"XDG_STATE_HOME={home}/.local/state",
                f"XDG_CACHE_HOME={home}/.cache",
                f"XDG_RUNTIME_DIR=/run/user/{uid}",
            ]
        )
    return env


def _bind_efi_vars(
    executor: Executor,
    target_root: Path,
    mounted: list[str],
    *,
    efi_vars_host: Path = Path("/sys/firmware/efi/efivars"),
) -> None:
    """Expose host efivarfs in the chroot for grub-install NVRAM updates.

    A plain ``mount --bind /sys`` does not carry the efivarfs submount into
    the target chroot, which makes grub-install silently skip registering the
    firmware boot entry. Bind efivarfs explicitly when the live system was
    booted in UEFI mode.
    """

    target_efi_vars = target_root / "sys" / "firmware" / "efi" / "efivars"
    if not efi_vars_host.is_dir() or not target_efi_vars.is_dir():
        return
    executor.run(
        ["mount", "--bind", str(efi_vars_host), str(target_efi_vars)],
        timeout=60.0,
        action="bind-mount EFI variables",
    )
    mounted.append(str(target_efi_vars))


def _cleanup_mounts(
    executor: Executor, mounted: list[str], progress: Progress
) -> None:
    executor.run(["sync"], allow_failure=True, timeout=120.0, action="sync")
    while mounted:
        mountpoint = mounted.pop()
        result = executor.run(
            ["umount", mountpoint],
            allow_failure=True,
            timeout=120.0,
            action=f"unmount {mountpoint}",
        )
        if not result.ok:
            fallback = executor.run(
                ["umount", "-l", mountpoint],
                allow_failure=True,
                timeout=120.0,
                action=f"lazy unmount {mountpoint}",
            )
            if not fallback.ok:
                progress.warning(
                    f"could not unmount {mountpoint}: {fallback.first_error_line}"
                )


def run_disk_install(
    plan: InstallPlan,
    *,
    executor: Executor | None = None,
    progress: Progress | None = None,
    target_root: Path = DEFAULT_TARGET_ROOT,
    source_root: Path = DEFAULT_SOURCE_ROOT,
    payload_host: Path = DEFAULT_PAYLOAD_HOST,
    sys_block_root: Path = Path("/sys/block"),
    dev_root: Path = Path("/dev"),
    mountinfo_path: Path = Path("/proc/self/mountinfo"),
    swaps_path: Path = Path("/proc/swaps"),
    require_root: bool = True,
    check_host_assets: bool = True,
    verify_bootloader_files: bool = True,
    min_size_bytes: int = MIN_INSTALL_DISK_BYTES,
    uefi: bool | None = None,
    partition_probe=None,
) -> DiskInfo:
    """Validate and install ZNERTIA onto the explicitly confirmed target disk.

    Returns the re-validated target :class:`DiskInfo`. Raises
    :class:`DiskInstallError` or :class:`DiskError` before destructive work
    for invalid plans/targets, and cleans up mounts on failure after work has
    begun.
    """

    if require_root and os.geteuid() != 0:
        raise DiskInstallError("disk installation must run as root")
    progress = progress or Progress()
    executor = executor or Executor()

    if not plan.disk_path.startswith(str(dev_root) + "/"):
        raise DiskInstallError(
            f"target path is outside the expected device root: {plan.disk_path}"
        )

    try:
        disk = validate_plan(
            plan,
            sys_block_root=sys_block_root,
            dev_root=dev_root,
            mountinfo_path=mountinfo_path,
            swaps_path=swaps_path,
            min_size_bytes=min_size_bytes,
            partition_probe=partition_probe,
        )
    except DiskError as exc:
        raise DiskInstallError(str(exc)) from exc

    source_root = Path(source_root)
    payload_host = Path(payload_host)
    target_root = Path(target_root)
    _check_host_assets(
        source_root, payload_host, check_host_assets=check_host_assets
    )

    target_kind = getattr(plan, "target_kind", "disk")
    partition_mode = target_kind in {"partition", "resize"}
    resize_mode = target_kind == "resize"
    if partition_mode:
        if uefi is None:
            uefi = Path("/sys/firmware/efi").is_dir()
        if not uefi:
            raise DiskInstallError(
                "partition installation requires UEFI boot and an existing EFI "
                "System Partition; use whole-disk installation on BIOS systems"
            )
        if not plan.partition_path or not plan.esp_path:
            raise DiskInstallError(
                "partition installation plan is missing the target partition "
                "or EFI System Partition"
            )
        checked = [
            ("target partition", plan.partition_path),
            ("EFI System Partition", plan.esp_path),
        ]
        if resize_mode:
            checked.append(
                ("new partition", plan.resize_new_partition_path)
            )
        for label, path in checked:
            if not path.startswith(str(dev_root) + "/"):
                raise DiskInstallError(
                    f"{label} path is outside the expected device root: {path}"
                )
        paths = {
            "root": plan.resize_new_partition_path if resize_mode else plan.partition_path,
            "esp": plan.esp_path,
        }
    else:
        paths = partition_paths(disk)
    mounted: list[str] = []
    completed = False
    try:
        _perform_install(
            plan,
            disk,
            paths=paths,
            partition_mode=partition_mode,
            resize_mode=resize_mode,
            executor=executor,
            progress=progress,
            target_root=target_root,
            source_root=source_root,
            payload_host=payload_host,
            mounted=mounted,
            verify_bootloader_files=verify_bootloader_files,
        )
        progress.step("finish", "Syncing disks and unmounting target filesystem")
        _cleanup_mounts(executor, mounted, progress)
        executor.run(["sync"], allow_failure=True, timeout=120.0, action="final sync")
        progress.done("finish")
        completed = True
        return disk
    finally:
        if mounted:
            _cleanup_mounts(executor, mounted, progress)
        # Close the LUKS mapper / stop the md array only after every mount
        # on them is gone. Best-effort: the target stays valid if closing
        # fails (a reboot clears both anyway).
        if getattr(plan, "encryption", "none") == "luks":
            executor.run(
                ["cryptsetup", "close", LUKS_MAPPER_NAME],
                allow_failure=True,
                timeout=120.0,
                action="close LUKS root mapper",
            )
        if getattr(plan, "raid_level", "none") == "raid1":
            executor.run(
                ["mdadm", "--stop", MD_DEVICE],
                allow_failure=True,
                timeout=120.0,
                action="stop RAID array",
            )
        if not completed:
            progress.result(False, "installation failed; mounts cleaned up")


def _perform_install(
    plan: InstallPlan,
    disk: DiskInfo,
    *,
    paths: dict[str, str],
    partition_mode: bool = False,
    resize_mode: bool = False,
    executor: Executor,
    progress: Progress,
    target_root: Path,
    source_root: Path,
    payload_host: Path,
    mounted: list[str],
    verify_bootloader_files: bool,
) -> None:
    filesystem = getattr(plan, "root_filesystem", "btrfs")
    raid = getattr(plan, "raid_level", "none") == "raid1"
    use_luks = getattr(plan, "encryption", "none") == "luks"
    underlying_root = paths["root"]
    root_device = underlying_root
    luks_uuid = ""

    # -- partition ---------------------------------------------------------
    # Three schemes: destructive whole-disk (fast, erases the disk),
    # destructive single-partition (erases one partition), and
    # non-destructive resize (shrinks a partition, keeps its data).
    if resize_mode:
        progress.step(
            "partition",
            f"Shrinking {plan.partition_path} and creating {paths['root']} "
            "(existing data preserved)",
        )
        _resize_source_partition(
            executor, plan, disk, target_root=target_root, mounted=mounted
        )
        progress.done("partition")
    elif partition_mode:
        progress.step(
            "partition",
            f"Preparing existing partition {paths['root']} (other partitions preserved)",
        )
        progress.done("partition")
    else:
        progress.step("partition", f"Partitioning {disk.path} as GPT (BIOS boot + ESP + root)")
        member_paths = [disk.path]
        if raid:
            # Member disk paths derived from plan names revalidated by
            # validate_plan(); names map back via the same /dev convention.
            member_paths += [
                f"{Path(plan.disk_path).parent}/{name}"
                for name in plan.raid_disks[1:]
            ]
        for member_path in member_paths:
            executor.run(["wipefs", "-a", "-f", member_path], timeout=120.0, action="wipefs")
            executor.run(["sgdisk", "--zap-all", member_path], timeout=120.0, action="sgdisk zap")
            executor.run(
                [
                    *_sgdisk_layout_argv(member_path),
                    member_path,
                ],
                timeout=180.0,
                action="sgdisk create",
            )
            executor.run(["partprobe", member_path], timeout=60.0, action="partprobe")
        executor.run(["udevadm", "settle", "--timeout=30"], timeout=60.0, action="udevadm settle")
        if raid:
            progress.info(
                "RAID1 members partitioned: "
                + ", ".join(member_paths)
            )
        progress.done("partition")

    # -- format ------------------------------------------------------------
    # Layering (each optional wrap applies outside-in):
    #   partition(s) -> md RAID1 -> LUKS2 -> root filesystem
    format_esp = bool(getattr(plan, "format_esp", False))
    if partition_mode:
        if format_esp:
            progress.step(
                "format",
                f"Formatting new EFI system partition {paths['esp']} and "
                f"{paths['root']} as {filesystem}",
            )
            executor.run(
                ["mkfs.vfat", "-F", "32", "-n", "ZNERTIA_ESP", paths["esp"]],
                timeout=300.0,
                action="mkfs.vfat",
            )
        else:
            progress.step("format", f"Formatting {paths['root']} as {filesystem} on the selected partition")
    else:
        progress.step("format", "Formatting EFI system partition and root filesystem")
        executor.run(
            ["mkfs.vfat", "-F", "32", "-n", "ZNERTIA_ESP", paths["esp"]],
            timeout=300.0,
            action="mkfs.vfat",
        )
    if raid:
        member_roots = [paths["root"]] + [
            _member_partition_path(
                f"{Path(plan.disk_path).parent}/{name}", name, 3
            )
            for name in plan.raid_disks[1:]
        ]
        executor.run(
            [
                "mdadm",
                "--create",
                MD_DEVICE,
                f"--level=1",
                f"--raid-devices={len(member_roots)}",
                *member_roots,
            ],
            timeout=900.0,
            action="create RAID1 array",
        )
        underlying_root = MD_DEVICE
        root_device = MD_DEVICE
    if use_luks:
        executor.run(
            [
                "cryptsetup",
                "luksFormat",
                "--type",
                "luks2",
                "--batch",
                "--key-file",
                "-",
                underlying_root,
            ],
            input_text=f"{plan.luks_passphrase}\n",
            timeout=600.0,
            action="format LUKS root container",
        )
        luks_uuid = _blkid_uuid(executor, underlying_root)
        executor.run(
            [
                "cryptsetup",
                "open",
                "--key-file",
                "-",
                underlying_root,
                LUKS_MAPPER_NAME,
            ],
            input_text=f"{plan.luks_passphrase}\n",
            timeout=300.0,
            action="open LUKS root mapper",
        )
        root_device = LUKS_DEVICE
    executor.run(
        _mkfs_argv(filesystem, root_device),
        timeout=900.0,
        action=f"mkfs.{filesystem}",
    )
    progress.done("format")

    # -- mount target filesystems -----------------------------------------
    target_root.mkdir(parents=True, exist_ok=True)
    if filesystem == "btrfs":
        progress.step(
            "mount",
            f"Creating Btrfs subvolumes on {root_device} and mounting at {target_root}",
        )
        # Create the named subvolumes at the Btrfs top level (subvolid=5). The
        # default subvolume stays top-level (5): GRUB resolves kernel/initrd and
        # grub.cfg paths relative to the top level, and explicit rootflags=subvol=@
        # is what boots the active root. Snapshots live outside @ so a root
        # rollback never touches user home data.
        executor.run(
            ["mount", "-t", "btrfs", "-o", "subvolid=5", root_device, str(target_root)],
            timeout=120.0,
            action="mount new Btrfs top level",
        )
        for subvolume in (
            BTRFS_ROOT_SUBVOLUME,
            BTRFS_HOME_SUBVOLUME,
            BTRFS_SNAPSHOTS_SUBVOLUME,
        ):
            executor.run(
                ["btrfs", "subvolume", "create", str(target_root / subvolume)],
                timeout=120.0,
                action=f"create Btrfs subvolume {subvolume}",
            )
        executor.run(
            ["umount", str(target_root)],
            timeout=120.0,
            action="unmount Btrfs top level",
        )
        executor.run(
            [
                "mount",
                "-t",
                "btrfs",
                "-o",
                f"subvol={BTRFS_ROOT_SUBVOLUME},compress=zstd:3,noatime",
                root_device,
                str(target_root),
            ],
            timeout=120.0,
            action="mount root subvolume",
        )
        mounted.append(str(target_root))
        home_dir = target_root / "home"
        home_dir.mkdir(parents=True, exist_ok=True)
        executor.run(
            [
                "mount",
                "-t",
                "btrfs",
                "-o",
                f"subvol={BTRFS_HOME_SUBVOLUME},compress=zstd:3,noatime",
                root_device,
                str(home_dir),
            ],
            timeout=120.0,
            action="mount home subvolume",
        )
        mounted.append(str(home_dir))
        snapshots_dir = target_root / ".snapshots"
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        executor.run(
            [
                "mount",
                "-t",
                "btrfs",
                "-o",
                f"subvol={BTRFS_SNAPSHOTS_SUBVOLUME},compress=zstd:3,noatime",
                root_device,
                str(snapshots_dir),
            ],
            timeout=120.0,
            action="mount snapshots subvolume",
        )
        mounted.append(str(snapshots_dir))
    else:
        # Plain single-filesystem root: /home is a directory on it, and
        # there is no snapshot area (the updater branches on this).
        progress.step(
            "mount",
            f"Mounting {filesystem} root {root_device} at {target_root}",
        )
        executor.run(
            ["mount", "-t", filesystem, root_device, str(target_root)],
            timeout=120.0,
            action=f"mount {filesystem} root",
        )
        mounted.append(str(target_root))
        (target_root / "home").mkdir(parents=True, exist_ok=True)
        (target_root / ".snapshots").mkdir(parents=True, exist_ok=True)
    efi_dir = target_root / "boot" / "efi"
    efi_dir.mkdir(parents=True, exist_ok=True)
    executor.run(
        ["mount", "-t", "vfat", paths["esp"], str(efi_dir)],
        timeout=120.0,
        action="mount EFI system partition",
    )
    mounted.append(str(efi_dir))
    progress.done("mount")

    # -- copy live root filesystem ----------------------------------------
    progress.step("copy", "Copying ZNERTIA Debian base and desktop filesystem")
    rsync = [
        "rsync",
        "-aHAX",
        "--numeric-ids",
        "--one-file-system",
        "--quiet",
    ]
    for excluded in RSYNC_EXCLUDES:
        rsync.append(f"--exclude={excluded}")
    rsync.extend([source_root.as_posix().rstrip("/") + "/", target_root.as_posix().rstrip("/") + "/"])
    copy_result = executor.run(
        rsync,
        timeout=7200.0,
        allow_failure=True,
        action="copy live filesystem",
    )
    if copy_result.returncode == 24:
        progress.warning("rsync reported vanished live files (exit 24); continuing")
    elif not copy_result.ok:
        raise DiskInstallError(
            f"copy live filesystem failed (exit {copy_result.returncode}): "
            f"{copy_result.first_error_line}"
        )
    progress.done("copy")

    # -- target base configuration ----------------------------------------
    progress.step(
        "configure",
        "Configuring hostname, timezone, locale, keymap, and user/root accounts",
    )
    executor.run(["udevadm", "settle", "--timeout=30"], allow_failure=True, timeout=60.0, action="udevadm settle")
    # Root UUID is read from the device that actually carries the root
    # filesystem (LUKS mapper or md array when those wraps are enabled).
    root_uuid = _blkid_uuid(executor, root_device)
    esp_uuid = _blkid_uuid(executor, paths["esp"])
    groups = configure_target_system(
        target_root,
        plan,
        root_uuid=root_uuid,
        esp_uuid=esp_uuid,
        luks_uuid=luks_uuid,
    )
    # Bind mounts are required before any chroot command (useradd/chpasswd
    # need /dev; later setup/initramfs/GRUB need /proc, /sys, /dev/pts) and
    # are removed in reverse order by cleanup.
    payload_mount = target_root / "run" / "znertia-payload"
    payload_mount.mkdir(parents=True, exist_ok=True)
    executor.run(
        ["mount", "--bind", str(payload_host), str(payload_mount)],
        timeout=60.0,
        action="bind-mount offline payload",
    )
    mounted.append(str(payload_mount))
    for source, relative in (
        ("/dev", "dev"),
        ("/dev/pts", "dev/pts"),
        ("/proc", "proc"),
        ("/sys", "sys"),
    ):
        target = target_root / relative
        target.mkdir(parents=True, exist_ok=True)
        executor.run(
            ["mount", "--bind", source, str(target)],
            timeout=60.0,
            action=f"bind-mount {source}",
        )
        mounted.append(str(target))
    _bind_efi_vars(executor, target_root, mounted)
    uid = _next_id(_used_ids(target_root, "etc/passwd", 2))
    gid = _next_id(_used_ids(target_root, "etc/group", 2))
    target_user_home = f"/home/{plan.username}"
    chroot = ["chroot", str(target_root)]
    executor.run(
        [*chroot, "groupadd", "-g", str(gid), plan.username],
        timeout=60.0,
        action="create target group",
    )
    useradd = [
        *chroot,
        "useradd",
        "-m",
        "-u",
        str(uid),
        "-g",
        str(gid),
        "-s",
        "/bin/bash",
    ]
    if groups:
        useradd.extend(["-G", ",".join(groups)])
    useradd.extend(["-c", plan.full_name, plan.username])
    executor.run(useradd, timeout=120.0, action="create target user")
    executor.run(
        [*chroot, "usermod", "-c", plan.full_name, plan.username],
        timeout=60.0,
        allow_failure=True,
        action="set target full name",
    )
    executor.run(
        [*chroot, "chpasswd"],
        input_text=f"{plan.username}:{plan.password}\n",
        timeout=60.0,
        action="set target user password",
    )
    executor.run(
        [*chroot, "chpasswd"],
        input_text=f"root:{plan.root_password}\n",
        timeout=60.0,
        action="set target root password",
    )
    # Optional additional users (Additional features screen). Each gets a
    # private group/uid and the same supplementary groups as the primary
    # user; their ids are re-read from the just-written passwd/group files.
    extra_user_accounts: list[tuple[int, int, str]] = []
    for extra in plan.extra_users:
        extra_uid = _next_id(_used_ids(target_root, "etc/passwd", 2))
        extra_gid = _next_id(_used_ids(target_root, "etc/group", 2))
        executor.run(
            [*chroot, "groupadd", "-g", str(extra_gid), extra.username],
            timeout=60.0,
            action=f"create group for {extra.username}",
        )
        extra_useradd = [
            *chroot,
            "useradd",
            "-m",
            "-u",
            str(extra_uid),
            "-g",
            str(extra_gid),
            "-s",
            "/bin/bash",
        ]
        if groups:
            extra_useradd.extend(["-G", ",".join(groups)])
        extra_useradd.extend(["-c", extra.full_name, extra.username])
        executor.run(
            extra_useradd,
            timeout=120.0,
            action=f"create additional user {extra.username}",
        )
        executor.run(
            [*chroot, "chpasswd"],
            input_text=f"{extra.username}:{extra.password}\n",
            timeout=60.0,
            action=f"set password for {extra.username}",
        )
        extra_user_accounts.append(
            (extra_uid, extra_gid, f"/home/{extra.username}")
        )
    progress.done("configure")

    # -- deploy ZNERTIA into target user/session --------------------------
    progress.step("deploy", "Deploying ZNERTIA desktop configuration and installed login")
    executor.run(
        [*chroot, "systemd-machine-id-setup"],
        timeout=60.0,
        allow_failure=True,
        action="generate machine id",
    )
    executor.run(
        [*chroot, "locale-gen"],
        timeout=300.0,
        allow_failure=True,
        action="generate locale",
    )

    user_env = _chroot_env(target_user_home, plan.username, uid)
    update_channel = read_build_channel(
        Path(source_root) / "usr" / "share" / "znertia"
    )
    target_setup = [
        "chroot",
        f"--userspec={uid}:{gid}",
        str(target_root),
        *user_env,
        "/usr/bin/python3",
        "/usr/share/znertia/installer/disk/target_setup.py",
        "--repo-root",
        "/usr/share/znertia",
        "--home",
        target_user_home,
        "--payload",
        "/run/znertia-payload",
        "--session-id",
        plan.session_id,
        "--theme",
        plan.theme,
        "--locale",
        plan.locale,
        "--keyboard-layout",
        plan.keyboard_layout,
        "--channel",
        update_channel,
    ]
    executor.run(
        target_setup,
        timeout=1800.0,
        action="deploy target user desktop configuration",
    )

    # Additional users get the same desktop deployment as the primary user.
    for extra_uid, extra_gid, extra_home in extra_user_accounts:
        extra_username = Path(extra_home).name
        extra_setup = [
            "chroot",
            f"--userspec={extra_uid}:{extra_gid}",
            str(target_root),
            *_chroot_env(extra_home, extra_username, extra_uid),
            "/usr/bin/python3",
            "/usr/share/znertia/installer/disk/target_setup.py",
            "--repo-root",
            "/usr/share/znertia",
            "--home",
            extra_home,
            "--payload",
            "/run/znertia-payload",
            "--session-id",
            plan.session_id,
            "--theme",
            plan.theme,
            "--locale",
            plan.locale,
            "--keyboard-layout",
            plan.keyboard_layout,
            "--channel",
            update_channel,
        ]
        executor.run(
            extra_setup,
            timeout=1800.0,
            action=f"deploy desktop configuration for {extra_username}",
        )

    # Install the privileged update support files (helper, Polkit policy,
    # rollback verification unit, APT sources/policy) and the patched
    # one-form greeter from the staged source into the target root and seed
    # the drift-detection baseline. This runs before the graphical-login stage
    # so it selects the ZNERTIA greeter and only touches the mounted target
    # root, never the live system.
    try:
        install_update_support(
            target_root,
            repo_root=Path(source_root) / "usr" / "share" / "znertia",
        )
    except UpdateSupportError as exc:
        raise DiskInstallError(str(exc)) from exc

    target_system = [
        *chroot,
        *_chroot_env("/root"),
        "/usr/bin/python3",
        "/usr/share/znertia/installer/disk/target_system.py",
        "--repo-root",
        "/usr/share/znertia",
        "--home",
        target_user_home,
        "--theme",
        plan.theme,
        "--session-id",
        plan.session_id,
    ]
    executor.run(
        target_system,
        timeout=900.0,
        action="configure target graphical login",
    )
    progress.done("deploy")

    # Record installed-system identity for the privileged update helper. The
    # ISO build writes the tested source revision (when built from a Git
    # checkout); a tarball build records an empty revision and the updater
    # resolves the channel remotely on first check.
    revision_file = target_root / "usr" / "share" / "znertia" / ".znertia-revision"
    installed_revision = ""
    if revision_file.is_file():
        candidate = revision_file.read_text(encoding="utf-8", errors="replace").strip()
        if len(candidate) == 40 and all(ch in "0123456789abcdefABCDEF" for ch in candidate):
            installed_revision = candidate.lower()
    write_install_metadata(
        target_root,
        channel=update_channel,
        revision=installed_revision,
        filesystem=filesystem,
        encryption=getattr(plan, "encryption", "none"),
        raid_level=getattr(plan, "raid_level", "none"),
    )

    # -- bootloader and initramfs -----------------------------------------
    progress.step("bootloader", "Installing GRUB UEFI bootloader and regenerating initramfs")
    if raid:
        # initramfs-tools assembles md arrays at boot only when mdadm.conf
        # names them; write it before regenerating initramfs. LUKS-on-md is
        # handled the same way via the crypttab written during configure.
        scan = executor.run(
            ["mdadm", "--detail", "--scan"],
            timeout=120.0,
            action="scan RAID array configuration",
        )
        scan_text = (scan.stdout or "").strip()
        if scan_text:
            write_target_file(
                target_root,
                "etc/mdadm/mdadm.conf",
                "DEVICE partitions\n" + scan_text + "\n",
            )
    executor.run(
        [*chroot, "update-initramfs", "-u", "-k", "all"],
        timeout=1800.0,
        action="update target initramfs",
    )
    grub_prefix = (
        [*chroot, "env", "GRUB_ENABLE_CRYPTODISK=y"]
        if use_luks
        else list(chroot)
    )
    uefi_grub_base = [
        *grub_prefix,
        "grub-install",
        "--target=x86_64-efi",
        "--efi-directory=/boot/efi",
        "--recheck",
    ]
    nvram = executor.run(
        [*uefi_grub_base, "--bootloader-id=ZNERTIA"],
        timeout=300.0,
        allow_failure=True,
        action="install GRUB UEFI bootloader",
    )
    if not nvram.ok:
        progress.warning(
            "GRUB NVRAM installation failed; retrying without NVRAM update"
        )
        executor.run(
            [*uefi_grub_base, "--no-nvram", "--bootloader-id=ZNERTIA"],
            timeout=300.0,
            action="install GRUB UEFI bootloader (no NVRAM)",
        )
    if not partition_mode:
        removable = executor.run(
            [*uefi_grub_base, "--removable"],
            timeout=300.0,
            allow_failure=True,
            action="install GRUB removable fallback",
        )
        if not removable.ok:
            progress.warning(
                "GRUB removable fallback installation failed: "
                + removable.first_error_line
            )
        # Optional BIOS support: harmless warning if i386-pc modules are absent.
        bios = executor.run(
            [
                *grub_prefix,
                "grub-install",
                "--target=i386-pc",
                "--recheck",
                disk.path,
            ],
            timeout=300.0,
            allow_failure=True,
            action="install GRUB BIOS bootloader",
        )
        if not bios.ok:
            progress.warning(
                "GRUB BIOS bootloader not installed (UEFI remains available): "
                + bios.first_error_line
            )
    else:
        progress.info(
            "Partition installation: only the selected root partition was formatted; "
            "other partitions and existing boot entries were preserved."
            + (" New EFI System Partition was formatted." if format_esp else "")
        )
    executor.run(
        [*grub_prefix, "grub-mkconfig", "-o", "/boot/grub/grub.cfg"],
        timeout=300.0,
        action="generate GRUB configuration",
    )
    if verify_bootloader_files:
        efi_root = target_root / "boot" / "efi" / "EFI"
        if partition_mode:
            candidates = (efi_root / "ZNERTIA" / "grubx64.efi",)
        else:
            candidates = (
                efi_root / "ZNERTIA" / "grubx64.efi",
                efi_root / "BOOT" / "BOOTX64.EFI",
                efi_root / "BOOT" / "bootx64.efi",
            )
        if not any(path.is_file() for path in candidates):
            raise DiskInstallError(
                "GRUB reported success but no EFI bootloader was found on the ESP"
            )
        if not (target_root / "boot" / "grub" / "grub.cfg").is_file():
            raise DiskInstallError("GRUB configuration was not generated")
    progress.done("bootloader")


__all__ = [
    "DEFAULT_PAYLOAD_HOST",
    "DEFAULT_SOURCE_ROOT",
    "DEFAULT_TARGET_ROOT",
    "RSYNC_EXCLUDES",
    "_bind_efi_vars",
    "run_disk_install",
]
