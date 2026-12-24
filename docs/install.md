# Installation guide

This guide covers installing ZNERTIA from the live ISO. For installing ZNERTIA on top of an existing Debian 13 system, see the [bootstrap guide](bootstrap.md).

> **Download placeholder:** the ZNERTIA 1.0 ISO will be available from the official ZNERTIA website.
> <!-- PLACEHOLDER: replace with the official ISO download URL and published SHA-256 checksum. -->

## Requirements

- **Architecture:** `amd64` (64-bit x86)
- **Firmware:** UEFI recommended. UEFI is required for partition-mode installation.
- **Disk:** at least 12 GiB for the ZNERTIA installation
- **Memory:** at least 2 GiB (4 GiB or more recommended for a comfortable Hyprland session)
- **USB drive:** 8 GB or larger for the live installer
- **Network:** not required during installation. The ISO contains the complete offline package and runtime payload.

> **Warning:** installing an operating system can erase entire disks or partitions. Back up anything important before booting the ZNERTIA installer. If you use whole-disk encryption elsewhere (for example BitLocker), keep your recovery keys available and shut down other systems fully before repartitioning.

## 1. Download and verify the ISO

Download the ZNERTIA 1.0 ISO and its SHA-256 checksum from the official ZNERTIA website (link placeholder above). Then verify the download:

```sh
sha256sum -c Znertia-1.0.iso.sha256
```

The command must report `Znertia-1.0.iso: OK`. If it does not, download the ISO again before writing it to a USB drive.

## 2. Write the ISO to a USB drive

Use any image writer you trust. With `dd`, replace `/dev/sdX` with the **whole USB device**, not a partition such as `/dev/sdX1`:

```sh
lsblk
sudo dd if=Znertia-1.0.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Graphical tools such as Rufus, balenaEtcher, or GNOME Disks work as well. Writing the ISO erases everything on the selected USB drive.

## 3. Boot the installer

1. Insert the USB drive and open your computer's boot menu (often `F12`, `F11`, `F9`, or `Esc` during power-on).
2. Select the USB drive in **UEFI** mode.
3. If the USB drive does not boot, check that Secure Boot and legacy/CSM settings are compatible with your firmware. UEFI boot is the supported and tested path for installing ZNERTIA.

The live image boots into the ZNERTIA installer, a monochrome full-screen kiosk interface. No network connection is needed to install.

## 4. Installer walkthrough

### Welcome

Choose **Install ZNERTIA** to begin. The welcome screen also offers:

- **Run compatibility checks** — inspect memory, firmware mode, disk availability, and other readiness checks before installing.
- **Try the live desktop** — start a ZNERTIA Hyprland session without installing anything.
- **Network (optional)** — connect Wi-Fi with `nmcli` from the live environment. Installation itself never needs the network.
- **Reboot** — leave the installer.

### Checks

The installer reviews the machine and reports any issues before any disk is modified. Continue to target selection when the checks pass.

### Target selection

Choose how ZNERTIA should use your storage:

- **ENTIRE DISK** — erases the selected whole disk and creates an automatic GPT layout: a small BIOS boot partition, a 512 MiB FAT32 EFI System Partition, and a root partition using your chosen filesystem.
- **PARTITIONING (cfdisk)** — opens cfdisk on the selected disk so you can create, resize, or delete partitions yourself. When you return, choose the Linux root partition to install ZNERTIA into. Partition installs require UEFI boot, use the disk's existing or newly created EFI System Partition, and leave your other partitions intact.

Inside cfdisk, a typical fresh layout is:

1. Set the partition table type to **GPT** if the disk is empty.
2. Create a 512 MiB or larger **EFI System** partition.
3. Create a **Linux filesystem** root partition of at least 12 GiB.
4. Choose **Write**, confirm with `yes`, then **Quit**.

Partition-table edits apply immediately. Do not touch partitions containing data you want to keep.

### Account and system settings

Fill in:

- full name and username
- hostname
- timezone
- keyboard layout
- locale
- preferred theme
- root filesystem: **Btrfs** (default; required for snapshot rollback), **ext4**, **ext3**, **ext2**, **XFS**, or **f2fs**

The account screen also lets you choose the root filesystem. Btrfs is the default and the only filesystem with built-in update snapshots and rollback.

### Passwords

Set the password for your user account and the root account. Passwords are entered hidden, never passed on command lines, and never written to installer logs.

### Additional features (optional)

Everything on this screen is optional and off by default:

- **Disk encryption (LUKS2)** — encrypts the root partition. You unlock it at boot with the passphrase you set. GRUB cryptodisk support is configured automatically.
- **RAID1 mirror** — mirrors the root across two or more eligible disks. Available for whole-disk installs only; the EFI System Partition stays on the primary disk.
- **Additional users** — create extra login accounts with the same desktop deployment as the primary user. Accounts can be added, edited, or removed here.

ZRAM swap is automatic on every install: a zstd-compressed swap device sized at twice physical RAM (8 GiB RAM → 16 GiB swap, 16 GiB RAM → 32 GiB swap). No swap partition is created.

### Confirmation

Review the disk-layout chart and summary carefully. Type the exact confirmation phrase shown on screen (for example `ERASE /dev/sdX`) to allow the installer to modify the selected target. Nothing is written before this step.

### Progress and completion

The installer copies the complete base system and ZNERTIA desktop to the target, configures boot, users, and services, and verifies the deployment. A fixed checklist shows completed steps against the total. When installation finishes, remove the USB drive and choose **Reboot now**.

## First boot

After reboot, the ZNERTIA graphical login greeter appears. Sign in with your user account.

On first login, ZNERTIA:

- creates your standard XDG folders (Downloads, Documents, Pictures, and so on);
- applies your default application associations, including `imv` for images;
- applies the Nord theme if you have not chosen another;
- enables the ZNERTIA user services for the launcher, status bar, notifications, and wallpaper.

## Updating ZNERTIA

After installation, open **Walker → System Update** or run `znertia-update` to see the update screen. Updates are verified, staged, and applied as a transaction. On Btrfs installs, `znertia-update --rollback` schedules a boot into the pre-update snapshot. See the [updates guide](updates.md).

## Installing on an existing Debian 13 system

If you already run Debian 13 (trixie) with a minimal installation, you can install ZNERTIA's desktop without booting the ISO:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/main/bootstrap.sh | sh
```

The bootstrap installs prerequisites, fetches the ZNERTIA source, and runs the staged installer. It requires Debian 13, a normal user with `sudo`, and network access. See the [bootstrap guide](bootstrap.md) for details.

## Building ZNERTIA from source

The full source is available in this repository and in every GitHub release. You can:

- install ZNERTIA onto Debian 13 with `sh bootstrap.sh` or `sh install.sh --install`;
- build your own live ISO from Debian 13 using [`iso/scripts/build.sh`](../iso/README.md);
- run the automated test suite with `python3 -m unittest discover -s tests -t .`.

The installer and ISO build target Debian 13 (trixie) `amd64`; other distributions and architectures are not supported.

## Limitations

- UEFI is the supported installed boot path. A BIOS `grub-install` is attempted when the required GRUB modules are present, but UEFI is the verified path.
- Partition-mode installs require booting the live ISO in UEFI mode.
- LVM roots and RAID levels other than RAID1 are not supported.
- Snapshot rollback is available only on Btrfs roots. Other filesystems use file-level update recovery.
- Secure Boot uses Debian-signed shim/GRUB packages where available; no ZNERTIA-specific Secure Boot signing key is implemented.
- `--resume` and `--repair` installer commands are not implemented. Re-running the installer is the intended convergence path.

## Troubleshooting

- Installer logs on the live system: `~/.local/state/znertia/installer-ui.log`
- Install log on the installed system: `/var/log/znertia-install.log`
- Recovery procedures: [Recovery and troubleshooting](recovery.md)
- Support and bug reports: [SUPPORT.md](../SUPPORT.md)
- Security reports: [SECURITY.md](../SECURITY.md)
