# ZNERTIA ISO and installer

This directory contains the Debian 13 (trixie) amd64 live USB/ISO image built
with Debian `live-build`, the ZNERTIA full-screen offline installer, and the
offline payload used to install a complete independent ZNERTIA system.

The machine-readable capability and limitation manifest is
[`manifest.toml`](manifest.toml); it is the source of truth for what this
build does and does not do.

This file documents the ISO build and installer internals for engineers. For
end-user installation steps, see [Installation guide](../docs/install.md).
The ZNERTIA 1.0 ISO is distributed from the official website; it is not
attached to GitHub Releases.

## What works

- Debian 13 (trixie) amd64 hybrid live ISO built with `live-build`
  (`iso-hybrid` with BIOS GRUB, UEFI shim/GRUB El Torito and an embedded
  GPT EFI System Partition for USB boot, Plymouth `znertia` splash, ZNERTIA
  GRUB theme).
- Live user `znertia` (default live-config password `live`). On boot,
  `greetd` starts a kiosk `cage` + `foot` session running the monochrome
  ZNERTIA installer UI. "Try live desktop" hands off to the Hyprland live
  session.
- A boot-time oneshot (`znertia-live-setup.service`) runs before `greetd` as
  the live user and invokes the existing installer stages:
  - Stage C `run_runtime` installs SHA-256 verified Walker, Elephant,
    providers, and the CaskaydiaCove and JetBrainsMono Nerd Fonts from the ISO
    payload;
  - Stage D `run_deploy` renders and deploys the ZNERTIA Hyprland desktop from
    `/usr/share/znertia`.
  It enables the deployed user units for `default.target` without requiring a
  user systemd bus. If setup fails, the session wrapper falls back to a
  minimal static Hyprland configuration.
- An offline payload at `/opt/znertia/payload`:
  - `repo/`: flat APT repository built from the live image's own APT cache
    (all resolved runtime packages, including backports, plus `Packages` and
    `Release` metadata from the chroot hook);
  - `runtime/`: pre-fetched, SHA-256 verified runtime/font archives from
    `bootstrap/upstream.toml`.
- The existing installer accepts `--offline` and `--payload-path`:
  - offline preflight skips the network probe and validates the payload;
  - offline system preparation uses an isolated temporary APT configuration
    whose only source is the local `file:` flat repository — it does not edit
    `/etc/apt/sources.list.d` or refresh host package lists;
  - offline runtime installation verifies every pending local archive against
    its pinned SHA-256 before extracting anything and never downloads.
- `/usr/local/bin/znertia-install-live` is the direct offline CLI installer
  path for the Debian base system from the live desktop. The kiosk installer
  handles target-disk installation.

## Installer

- **Kiosk installer UI** (`installer/tui.py`): full-screen monochrome curses
  interface with ANSI Shadow wordmark. Screens: Welcome, Hardware &
  compatibility checks, explicit target disk selection (model, capacity,
  device, removable/ineligible reasons), target selection (entire disk or
  cfdisk manual partitioning), system/account settings (full name, username,
  hostname, timezone picker, keyboard-layout picker, locale picker, theme,
  root filesystem), user and root password setup, optional features (LUKS2,
  RAID1, additional users), disk-layout chart and final confirmation requiring
  the exact phrase `ERASE <device>`, live progress, completion/reboot, and
  live-desktop fallback.
- **Privileged disk backend** (`installer/disk/`): read-only whole-disk
  discovery refuses mounted, read-only, swap/held, changed, or undersized
  (< 12 GiB) disks before any command. After confirmation it creates a GPT
  disk with 1 MiB BIOS boot, 512 MiB FAT32 EFI System partition, and the chosen
  root filesystem (Btrfs gets `@`, `@home`, `@snapshots` subvolumes; other
  filesystems get a plain root; optional LUKS2/RAID1 wraps are layered
  outside-in: partitions → md → LUKS → filesystem), copies the complete live
  Debian/ZNERTIA filesystem, writes fstab,
  hostname, hosts, locale, keymap, timezone, and accounts (all passwords —
  user, root, extra-user, LUKS — are sent via stdin only), cleans live-only units, deploys ZNERTIA
  runtime/assets and graphical login using the existing installer stages in
  a chroot, applies the update-support system manifest (privileged helper,
  Polkit policy, rollback verification service/timer, APT sources/preferences,
  pinned release key, `/usr/share/znertia`, and seeded `system-state.json`),
  regenerates initramfs, installs GRUB UEFI (with no-NVRAM and removable
  fallbacks and best-effort BIOS), generates grub.cfg, syncs, and unmounts all
  mounts even on failure.
- The password is never passed in argv, logged, or included in public plan
  serialization; destructive commands run only in the root backend, never in
  the TUI process.
- `/usr/local/bin/znertia-install-live` remains available for direct offline
  installer CLI use from the live desktop.

## Additional features (optional, all off by default)

Reached as step 05 after passwords. Nothing here changes the default install:

- **Root filesystem**: Btrfs (default), ext4, ext3, ext2, XFS, or f2fs
  (picker on the Account screen). vfat is ESP-only and cannot be a root.
  Snapshot rollback exists only on Btrfs; the updater reads the recorded
  filesystem in `/var/lib/znertia/install.json` and degrades to file-level
  recovery elsewhere.
- **ZRAM swap** is automatic on every install: `systemd-zram-generator`
  creates a zstd-compressed zram swap device sized at twice physical RAM
  (8 GiB RAM → 16 GiB zram, 16 GiB RAM → 32 GiB zram, priority 100). No swap
  partition is created.
- **LUKS2 encryption** of the root (passphrase prompt; unlocked at boot via
  initramfs + `crypttab`; GRUB cryptodisk support is enabled). Composes with
  RAID1 (encrypts the array).
- **RAID1 mirror** across all eligible disks (whole-disk installs only,
  near-equal disks; ESP stays on the primary disk).
- **Additional users**: add/delete extra login accounts, created offline
  with the same desktop deployment as the primary user.
- **Network (optional)** on the welcome screen: connect the live
  environment via NetworkManager (`nmcli`) Wi-Fi/Ethernet. Installation
  itself never needs the network.

## Partitioning modes

- **Entire disk**: erase the selected disk and create a fixed automatic GPT
  layout (1 MiB BIOS boot + 512 MiB EFI System FAT32 + root). Swap is always
  ZRAM, not a disk partition.
- **Partitioning with cfdisk**: launch cfdisk on the selected unmounted disk
  to create, resize, or delete partitions, then review a monochrome disk-layout
  chart and choose the Linux root partition. Partition installs require UEFI
  boot, preserve other partitions, and format the selected root plus a
  newly created/unformatted EFI System Partition when needed. The final
  confirmation repeats the layout chart and system summary before the exact
  `ERASE <device>` phrase is accepted.

## Limitations

- The installer can erase a selected whole disk with a fixed automatic GPT
  layout, or use cfdisk to create/resize/delete partitions and install into a
  selected Linux root partition on a UEFI system with an existing or newly
  formatted EFI System Partition while preserving other partitions. Every
  target requires an explicit `ERASE <device>` confirmation. LVM roots and
  RAID levels other than RAID1 are not implemented.
- UEFI boot is the supported installed boot path; a BIOS `grub-install` is
  attempted when i386-pc modules are available but not treated as verified.
- Secure Boot uses Debian-signed GRUB/shim packages on the target where
  available; no ZNERTIA signing key is implemented.
- The ZNERTIA 1.0 ISO was validated by maintainers on physical amd64 UEFI
  hardware and in QEMU/OVMF and QEMU/SeaBIOS virtual machines. See
  [Testing and validation](../docs/engineering/testing.md) for the release
  validation record and limits.
- The Btrfs subvolume layout and seeded update/rollback support are included in
  the 1.0 ISO. Rollback requires a Btrfs root.
- Build and tests never open a real block device for writing. Never run the
  installer against disks containing valuable data.

## Layout

```text
iso/
├── manifest.toml                         capabilities/limitations manifest
├── live/
│   ├── auto/config                       live-build configuration
│   ├── packages-live.list                live-only package set
│   └── config/
│       ├── bootloaders/grub-pc/          ZNERTIA GRUB splash and theme
│       ├── hooks/normal/
│       │   ├── 0200-znertia-backports.chroot
│       │   ├── 0300-znertia-offline-payload.chroot
│       │   ├── 0400-znertia-live-branding.chroot
│       │   └── 0500-znertia-live-services.chroot
│       └── includes.chroot/
│           ├── etc/greetd/config.toml
│           ├── etc/live/config.conf.d/010-znertia.conf
│           ├── etc/systemd/system/znertia-live-setup.service
│           ├── usr/local/bin/znertia-installer-session
│           ├── usr/local/bin/znertia-live-setup
│           ├── usr/local/bin/znertia-live-session
│           ├── usr/local/bin/znertia-install-live
│           └── usr/share/znertia-live/hyprland-fallback.conf
├── installer/tui.py                      kiosk installer UI
├── installer/disk/                       disk discovery/plan/backend/chroot helpers
└── scripts/
    ├── build.sh                          isolated local/CI build driver
    ├── render-package-lists.py           upstream manifest -> package list
    ├── fetch-runtime-payload.py          verified runtime archive fetch/cache
    └── verify-iso.py                     checksum + xorriso structure check
```

## Local build

Requirements: Debian 13 (trixie) amd64, root (or `sudo`), network access
during the build, `ca-certificates` (for HTTPS downloads), and the packages
reported by `--check`:

```sh
sh iso/scripts/build.sh --check
```

Build into external directories (never inside the source tree):

```sh
sh iso/scripts/build.sh \
  --build-dir /tmp/znertia-iso-build \
  --output-dir /tmp/znertia-iso-output
```

Artifacts:

```text
/tmp/znertia-iso-output/znertia-amd64.hybrid.iso
/tmp/znertia-iso-output/znertia-amd64.hybrid.iso.sha256
```

The build script refuses to use or clean non-empty directories outside the
source tree unless they carry its own sentinel, and `--clean` removes only the
managed external build/output directories:

```sh
sh iso/scripts/build.sh \
  --build-dir /tmp/znertia-iso-build \
  --output-dir /tmp/znertia-iso-output \
  --clean
```

`SOURCE_DATE_EPOCH` defaults to the checked-out commit timestamp for
reproducible timestamps; set it explicitly to override.

## GitHub Actions

[`.github/workflows/iso.yml`](../.github/workflows/iso.yml) runs on manual
`workflow_dispatch` and on pushes to `develop`. It runs in a privileged
`debian:trixie` container,
installs matching build prerequisites, runs the same `iso/scripts/build.sh`
used locally, verifies the ISO and SHA-256 checksum, and uploads both as
workflow artifacts. It never publishes a release or pushes to `main`.

## Live use and recovery

Boot the ISO in UEFI mode. The ZNERTIA installer appears in a black/white
kiosk terminal. Follow Welcome -> Checks -> Target disk -> Account -> final
`ERASE <device>` confirmation -> progress -> completion/reboot. Select "Try
ZNERTIA live desktop" to enter Hyprland without installing.

Installer logs are written on the live system under
`~/.local/state/znertia/installer-ui.log`; the installed target also gets
`/var/log/znertia-install.log`. Log out of the live session to reach the
`agreety` recovery login on the live console. Re-running `znertia-live-setup`
as the live user retries the runtime/deploy stages after a transient failure.

For direct offline CLI checks on the live system:

```sh
znertia-install-live --preflight-only
znertia-install-live --preflight-only --json
```

## Safety

- Never partition, format, or modify attached disks during build or tests.
- The ISO never auto-installs onto a host or target disk.
- Preserve the existing `bootstrap.sh` path and installer stages; the ISO
  embeds the existing installer rather than a second framework.
