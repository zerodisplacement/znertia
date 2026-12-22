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
from .plan import InstallPlan, layout_for, partition_paths, validate_plan
from .system_config import (
    BTRFS_HOME_SUBVOLUME,
    BTRFS_ROOT_SUBVOLUME,
    BTRFS_SNAPSHOTS_SUBVOLUME,
    configure_target_system,
    read_build_channel,
    write_install_metadata,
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

    partition_mode = getattr(plan, "target_kind", "disk") == "partition"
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
        for label, path in (
            ("target partition", plan.partition_path),
            ("EFI System Partition", plan.esp_path),
        ):
            if not path.startswith(str(dev_root) + "/"):
                raise DiskInstallError(
                    f"{label} path is outside the expected device root: {path}"
                )
        paths = {
            "root": plan.partition_path,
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
        if not completed:
            progress.result(False, "installation failed; mounts cleaned up")


def _perform_install(
    plan: InstallPlan,
    disk: DiskInfo,
    *,
    paths: dict[str, str],
    partition_mode: bool,
    executor: Executor,
    progress: Progress,
    target_root: Path,
    source_root: Path,
    payload_host: Path,
    mounted: list[str],
    verify_bootloader_files: bool,
) -> None:
    # -- partition ---------------------------------------------------------
    if partition_mode:
        progress.step(
            "partition",
            f"Preparing existing partition {paths['root']} (other partitions preserved)",
        )
        progress.done("partition")
    else:
        progress.step("partition", f"Partitioning {disk.path} as GPT (BIOS boot + ESP + root)")
        executor.run(["wipefs", "-a", "-f", disk.path], timeout=120.0, action="wipefs")
        executor.run(["sgdisk", "--zap-all", disk.path], timeout=120.0, action="sgdisk zap")
        executor.run(
            [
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
                disk.path,
            ],
            timeout=180.0,
            action="sgdisk create",
        )
        executor.run(["partprobe", disk.path], timeout=60.0, action="partprobe")
        executor.run(["udevadm", "settle", "--timeout=30"], timeout=60.0, action="udevadm settle")
        progress.done("partition")

    # -- format ------------------------------------------------------------
    if partition_mode:
        progress.step("format", f"Formatting {paths['root']} as Btrfs (subvolumes on the selected partition)")
        executor.run(
            ["mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", paths["root"]],
            timeout=900.0,
            action="mkfs.btrfs",
        )
        progress.done("format")
    else:
        progress.step("format", "Formatting EFI system partition and root filesystem")
        executor.run(
            ["mkfs.vfat", "-F", "32", "-n", "ZNERTIA_ESP", paths["esp"]],
            timeout=300.0,
            action="mkfs.vfat",
        )
        executor.run(
            ["mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", paths["root"]],
            timeout=900.0,
            action="mkfs.btrfs",
        )
        progress.done("format")

    # -- mount target filesystems -----------------------------------------
    progress.step(
        "mount",
        f"Creating Btrfs subvolumes on {paths['root']} and mounting at {target_root}",
    )
    target_root.mkdir(parents=True, exist_ok=True)
    # Create the named subvolumes at the Btrfs top level (subvolid=5). The
    # default subvolume stays top-level (5): GRUB resolves kernel/initrd and
    # grub.cfg paths relative to the top level, and explicit rootflags=subvol=@
    # is what boots the active root. Snapshots live outside @ so a root
    # rollback never touches user home data.
    executor.run(
        ["mount", "-t", "btrfs", "-o", "subvolid=5", paths["root"], str(target_root)],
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
            paths["root"],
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
            paths["root"],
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
            paths["root"],
            str(snapshots_dir),
        ],
        timeout=120.0,
        action="mount snapshots subvolume",
    )
    mounted.append(str(snapshots_dir))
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
    root_uuid = _blkid_uuid(executor, paths["root"])
    esp_uuid = _blkid_uuid(executor, paths["esp"])
    groups = configure_target_system(
        target_root, plan, root_uuid=root_uuid, esp_uuid=esp_uuid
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
    )

    # -- bootloader and initramfs -----------------------------------------
    progress.step("bootloader", "Installing GRUB UEFI bootloader and regenerating initramfs")
    executor.run(
        [*chroot, "update-initramfs", "-u", "-k", "all"],
        timeout=1800.0,
        action="update target initramfs",
    )
    uefi_grub_base = [
        *chroot,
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
            [*chroot, "grub-install", "--target=i386-pc", "--recheck", disk.path],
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
            "Partition installation: existing partition table, EFI System Partition, "
            "and any other operating systems were preserved."
        )
    executor.run(
        [*chroot, "grub-mkconfig", "-o", "/boot/grub/grub.cfg"],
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
