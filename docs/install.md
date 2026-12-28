# Installation guide

This guide walks you through installing ZNERTIA from the live USB installer. The installer runs completely offline, so you do not need Wi-Fi or an internet connection to install the system.

<p align="center">
  <img src="assets/desktop.png" alt="ZNERTIA desktop with Waybar and a dark wallpaper" width="820">
</p>

## What you need

- **Computer:** 64-bit x86 (`amd64`) with UEFI firmware
- **Disk:** 12 GB or more free for ZNERTIA
- **Memory:** 2 GB minimum, 4 GB recommended
- **USB drive:** 8 GB or larger
- **Time:** about 10 minutes

## 1. Download the ISO

Download the current ZNERTIA ISO from the official website and keep it in your Downloads folder. The file name matches the release you downloaded, for example `znertia-1.0.iso`.

## 2. Write the ISO to a USB drive

Use any image writer you trust:

- **Windows / macOS / Linux:** [balenaEtcher](https://etcher.balena.io/) or Rufus (Windows)
- **Linux command line:**

```sh
lsblk
sudo dd if=znertia-1.0.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Replace `/dev/sdX` with the **whole USB device** (for example `/dev/sdb`, not `/dev/sdb1`). Writing the ISO erases everything on that USB drive.

## 3. Boot in UEFI mode

1. Shut down the computer, plug in the USB drive, and turn it on.
2. Open the boot menu — usually `F12`, `F11`, `F9`, or `Esc` depending on the brand.
3. Select the USB drive under **UEFI** (not Legacy or CSM).

The installer opens as a full-screen black-and-white interface. It is installer-only; there is no live desktop to try first. Booting the USB does not touch your internal disks until you confirm the install.

If the USB does not appear, check that it was written correctly and that your firmware is set to UEFI mode.

## 4. Install ZNERTIA

<p align="center">
  <img src="assets/installer-modes.svg" alt="Two ways to install ZNERTIA: entire disk or partition with cfdisk" width="100%">
</p>

### Welcome and checks

The welcome screen shows the ZNERTIA wordmark and one **Install Znertia** button. Press **Enter**. The installer then checks the machine and shows what it found; continue when the checks are ready.

### Choose what to install on

There are two ways to install:

#### Option A — Erases entire disk (automatic)

Best for a spare disk, a new computer, or a clean wipe.

1. Choose an **Erases entire disk** entry for the disk you want to use.
2. The installer creates an automatic GPT layout: a 1 MiB BIOS boot partition, a 512 MiB EFI System Partition, and the rest for ZNERTIA.
3. On the account screen, choose the root filesystem: **Btrfs** (default, supports snapshots and rollback), ext4, ext3, ext2, XFS, or f2fs.
4. Review the summary and type the exact **`ERASE /dev/…`** phrase.

> **Warning:** this replaces the entire selected disk. Every partition and file on it will be erased.

#### Option B — Shrink a partition / use cfdisk (keep other systems)

Use this to dual-boot with Windows or another system, keep a data partition, or install into a partition you prepared. Partition installs require UEFI boot.

1. Choose the **Shrink a partition** entry for your disk.
2. Use cfdisk to create, resize, or delete partitions:
   - Create or keep an **EFI System Partition** (512 MiB or more, type `EFI System`).
   - Create or shrink a **Linux filesystem** root partition of at least 12 GB.
   - Leave partitions you want to keep alone — Windows, recovery, and existing data partitions.
   - Choose **Write**, confirm with `yes`, then **Quit**.
3. Back in the installer, review the disk-layout chart and select your **Linux root partition**.
4. The selected root is formatted; a new or unformatted EFI System Partition is formatted when needed. Other partitions stay intact.
5. Type the exact **`ERASE /dev/…`** phrase shown on screen.

> **Caution:** partition changes apply immediately when you choose Write in cfdisk. Check the list before confirming.

### Account and system settings

Fill in:

- Full name, username, and hostname
- Timezone, keyboard layout, and locale
- Root filesystem: Btrfs is the default; ext4, ext3, ext2, XFS, and f2fs are also available

### Passwords

Set your user password and the root password. Passwords stay hidden while typing and are never written to the installer log.

### Additional security

Encryption is optional and off by default:

- **Disk encryption (LUKS2)** — encrypts the root filesystem; you unlock it with a passphrase at boot

ZRAM swap is automatic on every install: 2× physical RAM, zstd-compressed. No swap partition is created.

### Confirmation and installation

Review the disk-layout chart and summary. Type the exact **`ERASE <device>`** phrase and press Enter.

The progress screen shows the current step while ZNERTIA copies the system and sets everything up. Do not remove the USB drive or power off during installation. When it finishes, choose **Reboot**, remove the USB drive, and let the computer start from the installed disk.

## 5. First boot

ZNERTIA starts at a clean login screen with **Username** and **Password** fields. Sign in with the account you created.

On first login ZNERTIA:

- creates your standard folders (Downloads, Documents, Pictures, and so on)
- sets default application associations, including **imv** for images
- applies the default Nord theme
- starts the desktop services

<p align="center">
  <img src="assets/desktop.png" alt="ZNERTIA desktop" width="820">
</p>

## 6. Update your system

Keep ZNERTIA up to date:

Open **System Control** with `Super + Alt + Space`, choose **Updates**, and press **Update ZNERTIA**. No terminal commands are needed.

The update screen shows what is happening live and finishes with a summary. It updates Debian packages, ZNERTIA files, and desktop improvements together. Your files in `~/.config` stay yours; if a conflict is found, it is reported instead of overwriting your work.

<p align="center">
  <img src="assets/update-manager.png" alt="ZNERTIA System Update" width="720">
</p>

See [Updates](updates.md) for details.

## Using ZNERTIA

- **App launcher:** `Super + Space` opens Walker.
- **System Control:** `Super + Alt + Space` opens System Control for Wi-Fi, Bluetooth, audio, setup, packages, updates, themes, fonts, wallpapers, screenshots, Night Light, and session actions.
- **Shortcut list:** `Super + K` shows the keybindings reference.
- **Setup:** inside System Control, **Setup** opens your real configuration files under `~/.config` in your editor.
- **Themes and wallpapers:** `Super + Ctrl + T` for themes and `Super + Ctrl + Shift + T` for wallpapers.
- **Sleep:** closing the lid or suspending locks the screen. Waking returns to Hyprlock before the desktop.

See [Keybinds and desktop guide](keybindings.md) for the complete shortcut list and menu guide.

## Limitations

- UEFI is the supported installed boot path; partition-mode installs require UEFI.
- LVM roots and RAID setups are not supported in the installer.
- Secure Boot uses Debian-signed shim/GRUB packages when available; there is no ZNERTIA-specific Secure Boot signing key.
- ZNERTIA targets Debian 13 `amd64`; other distributions, architectures, and legacy/CSM installs are outside the supported target.

## Troubleshooting

- Installer log on the live system: `~/.local/state/znertia/installer-ui.log`
- Install log on the installed system: `/var/log/znertia-install.log`
- Recovery and troubleshooting: [Recovery and troubleshooting](recovery.md)
- Support and bug reports: [SUPPORT.md](../SUPPORT.md)
- Security reports: [SECURITY.md](../SECURITY.md)
