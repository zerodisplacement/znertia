# Installation guide

This document describes the current installer behavior in this repository.

> **Status:** The installer pipeline is implemented and unit-tested, but a full fresh-install acceptance run on a disposable Debian 13 VM has not been completed in this environment. Do not treat this as a validated public install flow yet.

## Supported target (design target)

The intended first supported target is:

- Debian GNU/Linux 13 (trixie)
- `amd64`
- Debian installer selection: **Standard system utilities only** (no desktop environment)
- A normal non-root user with `sudo`
- Network access during installation (or the ISO offline payload with `--offline`)

Systems outside this target should be rejected by preflight or handled as unsupported.

## Branch and download model

ZNERTIA's permanent Git branches are **`main`** (official stable product) and
**`develop`** (all development and integration). There are no permanent
`public-launch-prep`, `feature/*`, `release/*`, or replacement branches.

The recommended Debian 13 bootstrap uses `main` by default. A development user
can explicitly choose `develop`. Details:
[`bootstrap.md`](bootstrap.md#stable-and-development-downloads).

## Current install methods

### 1. Public development one-command bootstrap (available on `develop`)

On a fresh Debian 13 system with **Standard system utilities only**, run as your normal user:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/develop/bootstrap.sh | ZNERTIA_GIT_REF=develop sh
```

This uses the public source repository, so no GitHub account or token is needed. The bootstrap installs missing prerequisites, clones `develop` into `~/.local/share/znertia`, and calls the canonical installer. Reboot after a successful run. The equivalent `curl -fsSL <url> | ZNERTIA_GIT_REF=develop sh` form is also supported when curl is installed.

This is the current development install path, not a claim of a signed stable release or completed blank-VM acceptance.

### 2. Local checkout

Use an existing checkout for development, preflight, or a local installation.

```sh
cd /path/to/znertia
sh install.sh --preflight-only
```

Run the full pipeline as a dry-run first:

```sh
python3 -m installer --install --dry-run --verbose
```

Run the actual installation:

```sh
sh install.sh --install
```

### 3. Private authenticated release bootstrap (internal/dev path)

`install.sh` and `bootstrap.sh` contain logic for downloading a verified source artifact from a **private** GitHub release using authenticated access (`gh auth login` or `GH_TOKEN`/`GITHUB_TOKEN` with appropriate repo scope).

This is **not** a public end-user install path. It depends on private repository access and release assets.

### 4. ZNERTIA offline installer ISO

The [`iso/`](../iso/README.md) tree builds a Debian 13 amd64 UEFI live image
that boots into the ZNERTIA monochrome installer UI. It supports welcome,
hardware/compatibility checks, explicit target disk selection, automatic GPT
partitioning, user account creation, final `ERASE <device>` confirmation,
installation progress, offline system/desktop deployment, GRUB UEFI
bootloader installation, and reboot.

The ISO carries the complete base/desktop filesystem, firmware, Debian
packages, ZNERTIA source/deployment assets, verified Walker/Elephant/font
runtime archives, and a flat offline package payload. Installation does not
require a network connection and does not depend on an existing Debian
installation.

The existing installer also accepts `--offline` and `--payload-path PATH`:

```sh
python3 -m installer --offline --payload-path /opt/znertia/payload --preflight-only
python3 -m installer --offline --payload-path /opt/znertia/payload --install --dry-run
```

**Targets:** the installer offers two storage modes. It can erase a selected
whole disk with a fixed GPT layout (1 MiB BIOS boot + 512 MiB EFI System FAT32
+ root; Btrfs is the default with `@`, `@home`, and `@snapshots` subvolumes,
and ext4/ext3/ext2/XFS/f2fs are selectable), or open a cfdisk-style partition
editor for a disk where you can create, resize, or delete partitions, then
review a disk-layout chart and choose the Linux root partition. Partition
installs require UEFI boot, preserve other partitions, and format the selected
root plus a newly created/unformatted EFI System Partition when needed. Every
target requires an exact `ERASE <device>` confirmation and shows the final
layout chart on the confirmation screen. Optional features include LUKS2 root
encryption, RAID1 across whole disks, additional login accounts, and live
Wi-Fi setup. Swap is automatic ZRAM (twice physical RAM, zstd, priority 100);
no swap partition is created. LVM roots, RAID levels other than 1, and Secure
Boot key signing are not implemented. Physical hardware acceptance remains
pending.

### 5. Signed stable release bootstrap (planned, not ready)

The public development bootstrap above is separate from the planned stable release channel. Signed manifests, immutable release artifacts, checksums/signatures, and a completed fresh-VM acceptance run are still required before publishing a stable install command.

## What the installer does (Stages A-F)

| Stage | Purpose | Typical behavior |
|---|---|---|
| A. Preflight | Validate host and target | Checks OS/arch/user/sudo/disk/network/conflicts; read-only. |
| B. System preparation | Install system packages | Uses narrow `sudo apt-get` commands; configures backports when required; deploys Plymouth theme assets when applicable. |
| C. Runtime installation | Install user-local runtimes | Verifies and installs declared runtime artifacts (Walker, Elephant, providers, Neovim, LocalSend, Satty, bluetui, nmrs-tui, fonts) from the network or ISO offline payload into user-local versioned directories. |
| D. Deployment | Apply ZNERTIA desktop config | Renders/copies/links managed files from `src/` using `deploy/manifest.toml`; backups and rollback on failure. |
| E. First-login/session preparation | Enable user services / login integration | Enables user units; configures graphical-login path (greetd + cage + gtkgreet) in code. |
| F. Validation | Verify result | Checks commands, deployment state/drift, and theme validation. |

## Useful commands

```sh
# Read-only checks
sh install.sh --preflight-only
sh install.sh --preflight-only --json

# Show planned stages
python3 -m installer --plan

# Simulate full install
python3 -m installer --install --dry-run --verbose

# Install (local checkout)
sh install.sh --install

# Keep state/logs out of the default user state dir (useful for testing)
python3 -m installer --install --dry-run \
  --state-dir /tmp/znertia-install \
  --log-file /tmp/znertia-install/install.log

# Offline payload mode (ISO / local payload directory)
python3 -m installer --offline --payload-path /opt/znertia/payload --preflight-only
```

Notes:

- `--preflight-only` and `--install` are mutually exclusive.
- The installer should be run as a normal user, not root.
- `--dry-run` is the safest way to inspect behavior before a real install.

## What gets installed / managed

### APT packages (system-level, via sudo)
Declared in [`bootstrap/upstream.toml`](../bootstrap/upstream.toml), including Hyprland stack, Waybar/foot/mako/swaybg, desktop utilities, and supporting runtime packages.

### User-local runtimes (verified)
Declared in [`bootstrap/upstream.toml`](../bootstrap/upstream.toml), including:
- Walker
- Elephant
- Elephant provider `.so` files
- CaskaydiaCove Nerd Font
- JetBrainsMono Nerd Font

### ZNERTIA-managed desktop files
Declared in [`deploy/manifest.toml`](../deploy/manifest.toml) and sourced from [`src/`](../src/).

### System-level installer configuration
The ISO installer writes target `/etc` configuration directly: filesystem-aware
`/etc/fstab`, `/etc/crypttab` when LUKS is enabled, `/etc/default/grub`
(including GRUB cryptodisk support for LUKS), `/etc/resolv.conf`, and the
ZRAM drop-in at `/etc/systemd/zram-generator.conf.d/10-znertia.conf`. ZRAM swap
is sized at twice physical RAM with zstd and priority 100; no swap partition is
created. User deployment never touches `/etc`.

## System updates and rollback

Installed ISO systems seed the privileged update helper, Polkit policy, system
manifest baseline, and Btrfs root subvolumes (`@`, `@home`, `@snapshots`) when
Btrfs is the chosen root filesystem. Other root filesystems record their
filesystem in `/var/lib/znertia/install.json`, skip Btrfs snapshots, and use
file-level update recovery. **Walker → Updates** / `znertia-update` can check
and apply verified updates:
- `main` (default) requires a signed annotated `v*` release tag verified with
  the pinned key in `/usr/share/znertia/deploy/keys/release-signing-key.asc`;
- `develop` verifies the allowlisted HTTPS origin and exact commit.

Updates run through phased helper transactions that install only newly declared
Debian packages (no auto-removal or downgrades), preserve direct edits as
overrides or stop with reported conflicts, run idempotent migrations, and
recover interrupted transactions without claiming a failed update succeeded.
`znertia-update --recover` retries recovery. On Btrfs installs,
`znertia-update --rollback` schedules a boot rollback; success is reported only
after the restored clone boots and passes verification. See
[`deployment.md`](deployment.md), [`recovery.md`](recovery.md), and
[`releases.md`](releases.md).

## Known limitations (current)

- Full VM acceptance (fresh install, ISO boot, reboot, graphical login/session validation) is **not completed** in this environment.
- Whole-disk installation uses a fixed automatic GPT layout; the second storage mode launches cfdisk to create/resize/delete partitions and installs into a selected Linux root partition on UEFI systems (other partitions are preserved; a new/unformatted EFI System Partition is formatted during install). Root filesystem selection, LUKS2 root encryption, RAID1, additional users, optional live networking, and ZRAM-only swap are implemented and unit-tested; LVM roots, RAID levels other than 1, and Secure Boot key signing are not implemented.
- Public stable release/bootstrap channel is **not published** (signed `main` release-tag verification and promotion workflow exist, but no signed stable release has been approved or published, and the QEMU update/rollback acceptance run is pending on a new ISO).
- Waybar, Walker, and the shipped desktop launch `nmrs-tui` and `bluetui` for Wi-Fi/Bluetooth configuration (falling back to `nmtui`/`bluetoothctl`), and include the bundled ZNERTIA Software package manager, fastfetch, and btop customizations.
- Desktop components not provided by Debian 13 (Walker, Elephant, Neovim, LocalSend, Satty, bluetui, nmrs-tui, Nerd Fonts) are pinned user-local runtimes; other desktop packages use the declared Debian runtime/backports set.
- `--resume` / `--repair` CLI commands are not implemented. Re-running the installer is the intended convergence path.

## Security and safety notes

- Do not run the installer as root.
- Review the source before running it, especially on a real machine.
- Use a disposable Debian 13 VM for first validation.
- The installer writes logs/state under `~/.local/state/znertia/` by default (or custom `--state-dir`).

## Troubleshooting and support

- Recovery/log locations: [`docs/recovery.md`](recovery.md)
- Test/validation commands: [`docs/testing.md`](testing.md)
- Bug reports and support process: [`../SUPPORT.md`](../SUPPORT.md)
- Security reports: [`../SECURITY.md`](../SECURITY.md)
