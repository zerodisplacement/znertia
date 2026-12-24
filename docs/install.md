# Installation guide

This guide walks you through installing ZNERTIA 1.0 from the live ISO. Take it slowly — every screen is explained below.

<p align="center">
  <img src="assets/desktop.png" alt="ZNERTIA desktop with Waybar and Everforest wallpaper" width="820">
</p>

> **Download placeholder:** the ZNERTIA 1.0 ISO will be available from the official ZNERTIA website.
> <!-- PLACEHOLDER: replace with the official ISO download URL. -->

## What you need

- **Computer:** 64-bit x86 (`amd64`) with UEFI firmware
- **Disk:** at least 12 GiB free for ZNERTIA
- **Memory:** 2 GiB minimum, 4 GiB or more recommended
- **USB drive:** 8 GB or larger
- **Time:** 15–30 minutes
- **Backup:** save anything important before you start. Installing an operating system can erase disks and partitions.

The ISO includes everything needed to install offline. You do not need an internet connection to install ZNERTIA.

## 1. Download the ISO

Download **ZNERTIA 1.0** (`Znertia-1.0.iso`) and its checksum (`Znertia-1.0.iso.sha256`) from the official website.

Verify the download before writing it to USB:

```sh
sha256sum -c Znertia-1.0.iso.sha256
```

You should see `Znertia-1.0.iso: OK`.

## 2. Write the ISO to a USB drive

Use any image writer you trust:

- **Windows / macOS / Linux:** [balenaEtcher](https://etcher.balena.io/) or Rufus (Windows)
- **Linux command line:**

```sh
lsblk
sudo dd if=Znertia-1.0.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Replace `/dev/sdX` with the **whole USB device** (not a partition like `/dev/sdX1`). Writing the ISO erases everything on that USB drive.

## 3. Boot in UEFI mode

1. Shut down the computer.
2. Insert the USB drive.
3. Power on and open the boot menu — usually `F12`, `F11`, `F9`, or `Esc` depending on the brand.
4. Select the USB drive under **UEFI** (not Legacy/CSM).

The ZNERTIA installer opens as a full-screen monochrome interface. If the USB drive does not appear, check that it was written correctly and that your firmware is set to UEFI mode.

## 4. Install ZNERTIA

<p align="center">
  <img src="assets/installer-modes.svg" alt="Two ways to install ZNERTIA: entire disk or partition with cfdisk" width="100%">
</p>

### Welcome

Choose **Install ZNERTIA**. The welcome screen also lets you:

- **Run compatibility checks** — check the system before changing anything
- **Try the live desktop** — test ZNERTIA without installing
- **Network (optional)** — connect Wi-Fi from the live session (not needed for installing)
- **Reboot** — exit the installer

### Checks

The installer inspects the computer and reports anything that could get in the way. Continue when the checks pass.

### Target selection — two ways to install

#### Option A — Entire disk (automatic)

Best for a spare disk, a new computer, or a clean wipe.

1. Choose an **ENTIRE DISK** entry.
2. The installer creates an automatic GPT layout: 1 MiB BIOS boot, a 512 MiB EFI System Partition, and the rest for ZNERTIA.
3. Choose the root filesystem during setup: **Btrfs (recommended)**, ext4, ext3, ext2, XFS, or f2fs.
4. Confirm the summary and type the exact **`ERASE /dev/…`** phrase.

> **Warning:** this replaces the entire selected disk. Every partition and file on it will be erased.

#### Option B — Partition with cfdisk (keep other systems or partitions)

Use this to dual-boot with Windows, keep a data partition, or install into a partition you already made. Partition installs require UEFI boot.

1. Choose the **PARTITIONING → cfdisk** entry for your disk.
2. In cfdisk:
   - Use **New** to create partitions from free space, **Resize** or **Delete** to edit existing ones.
   - Create or keep an **EFI System Partition** (512 MiB or more, type `EFI System`).
   - Create a **Linux filesystem** root partition of at least 12 GiB.
   - Do not touch partitions you want to keep (for example Windows, recovery, or an existing ESP).
   - Choose **Write**, confirm with `yes`, then **Quit**.
3. Back in the installer, review the disk-layout chart and select your **Linux root partition**.
4. The selected root is formatted; a new/unformatted EFI System Partition is formatted when needed. Other partitions stay intact.
5. Type the exact confirmation phrase shown on screen.

> **Caution:** list the partitions carefully before deleting or resizing anything. Partition changes apply immediately when you choose Write in cfdisk.

### Account and system settings

Fill in:

- Full name, username, and hostname
- Timezone, keyboard layout, and locale
- Theme: Nord or Everforest
- Root filesystem: Btrfs is the default; other choices are ext4, ext3, ext2, XFS, and f2fs

### Passwords

Set your user password and the root password. Passwords are hidden while typing and are never written to installer logs.

### Additional features (optional)

Everything here is optional and off by default:

- **Disk encryption (LUKS2)** — encrypts the root partition; you unlock it with a passphrase at boot
- **RAID1 mirror** — mirrors the root across two or more eligible disks (whole-disk installs only)
- **Additional users** — create extra login accounts with the same desktop

ZRAM swap is automatic on every install: 2× physical RAM, zstd-compressed. No swap partition is created.

### Confirmation and installation

Review the disk-layout chart and summary. Type the exact **`ERASE <device>`** phrase and press Enter.

The installer runs a fixed checklist and shows the live progress. Do not remove the USB drive or power off while it is working. When it finishes, choose **Reboot now**, remove the USB drive, and let the computer start from the installed disk.

## 5. First boot

The ZNERTIA greeter appears. Sign in with your user account.

On first login ZNERTIA:

- creates your standard folders (Downloads, Documents, Pictures, and so on)
- sets default application associations, including **imv** for images
- applies Nord if no theme was selected
- starts the desktop services

<p align="center">
  <img src="assets/desktop.png" alt="ZNERTIA desktop" width="820">
</p>

## 6. Update your system

After installing, keep ZNERTIA up to date.

Open the launcher with `Super + Space`, choose **Updates**, and press **Update ZNERTIA**. You can also run:

```sh
znertia-update
```

The live update stream shows what is changing and finishes with a summary. Updates keep your files in `~/.config` and your overrides; if a conflict is found, it is reported instead of overwriting your work.

<p align="center">
  <img src="assets/update-manager.png" alt="ZNERTIA System Update" width="720">
</p>

- On **Btrfs** installs, `znertia-update --rollback` schedules a boot-time rollback to the pre-update snapshot.
- If an update is interrupted, `znertia-update --recover` restores files and continues safely.

See [Updates and rollback](updates.md) for details.

## Operating ZNERTIA

- **Launcher:** `Super + Space` opens Walker for apps, files, menus, and System Control.
- **System Control:** `Super + Alt + Space` opens Wi-Fi, Bluetooth, audio, setup, packages, updates, themes, wallpapers, screenshots, power profiles, and session actions.
- **Setup:** inside System Control, **Setup** opens your real configuration files under `~/.config` in your editor.
- **Themes and wallpapers:** `Super + Ctrl + T` for themes and `Super + Ctrl + Shift + T` for wallpapers.

See [Keybinds and desktop guide](keybindings.md) for the complete shortcut list and menu guide.

## Limitations

- UEFI is the supported installed boot path; partition-mode installs require UEFI.
- LVM roots and RAID levels other than RAID1 are not supported.
- Snapshot rollback requires a Btrfs root.
- Secure Boot uses Debian-signed shim/GRUB packages when available; there is no ZNERTIA-specific Secure Boot signing key.
- Other distributions, other architectures, and booting NVRAM-less/legacy installs are outside the supported target. ZNERTIA targets Debian 13 `amd64`.

## Troubleshooting

- Installer log on the live system: `~/.local/state/znertia/installer-ui.log`
- Install log on the installed system: `/var/log/znertia-install.log`
- Recovery and rollback: [Recovery and troubleshooting](recovery.md)
- Support and bug reports: [SUPPORT.md](../SUPPORT.md)
- Security reports: [SECURITY.md](../SECURITY.md)
