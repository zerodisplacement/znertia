<p align="center">
  <img src="src/branding/znertia-wordmark.png" alt="ZNERTIA wordmark" width="720">
</p>

<h3 align="center">A Debian-based Linux desktop built around Hyprland.</h3>

<p align="center">
  <strong>Everything you need. One cohesive environment. No unnecessary friction.</strong>
</p>

<p align="center">
  <sub>Created by <strong>Daniel Feynman</strong> &nbsp;·&nbsp; CEO &amp; Co-Founder of <strong>ZERO DISPLACEMENT</strong></sub>
</p>

<p align="center">
  <a href="docs/install.md"><strong>Installation guide</strong></a> &nbsp;·&nbsp;
  <a href="docs/keybindings.md"><strong>Keybinds</strong></a> &nbsp;·&nbsp;
  <a href="docs/updates.md"><strong>Updates</strong></a> &nbsp;·&nbsp;
  <a href="docs/configuration.md"><strong>Customisation</strong></a>
</p>

<p align="center">
  <img src="docs/assets/desktop.png" alt="ZNERTIA desktop with Waybar and wallpaper" width="900">
</p>

---

## What is ZNERTIA?

**ZNERTIA** is a complete Linux desktop system by **ZERO DISPLACEMENT**, created by **Daniel Feynman**. It brings a Debian 13 base, the Hyprland Wayland compositor, and a carefully chosen set of desktop components, themes, services, and tools into one cohesive environment.

It is not a pile of dotfiles or unrelated tweaks. The desktop, themes, menus, installer, and updater are designed together so the system feels complete from the first login.

## What's inside

- **Hyprland desktop** — Fast Wayland tiling, keyboard-driven workspaces, window rules, animations, automatic display handling, and Hyprlock.
- **Walker + Elephant** — One fast launcher for apps, files, settings, and **System Control**: Wi-Fi, Bluetooth, audio, power profiles, packages, updates, screenshots, themes, and wallpapers.
- **One theme for everything** — Nord and Everforest palettes colour Hyprland, Waybar, Walker, foot, Neovim, btop, SwayOSD, GTK/Nautilus, Hyprlock, and notifications together. Change the theme once and the desktop follows.
- **Your config stays yours** — ZNERTIA's core lives in `~/.local/share/znertia`; your files live in `~/.config`. Missing defaults are seeded once, and your edits survive updates. **Setup** opens the real config files for you.
- **Ready to use** — LazyVim-powered Neovim with theme sync, ZNERTIA Software, LocalSend, imv image viewer, fastfetch, btop, terminals, browsers, and everyday utilities.
- **A complete offline installer** — Install without a network connection. Use an entire disk or create your own partition with cfdisk. Btrfs/ext4/XFS/f2fs and other root filesystems, optional LUKS2 encryption, RAID1, extra users, and automatic ZRAM swap are built in.
- **Safe, recoverable updates** — Whole-system updates apply Debian packages, ZNERTIA files, and your desktop config in one verified transaction. Watch them live in the terminal. On Btrfs, roll back through the boot menu after a reboot.

## How it fits together

<p align="center">
  <img src="docs/assets/architecture.svg" alt="How ZNERTIA fits together: desktop, ZNERTIA layer, and Debian base" width="100%">
</p>

<p align="center"><sub>Hyprland and your apps sit on top of ZNERTIA's theme, setup, control, and update layers — all on a Debian 13 foundation.</sub></p>

## Install ZNERTIA 1.0

> **Download placeholder:** the ZNERTIA 1.0 ISO will be available from the official ZNERTIA website.
> <!-- PLACEHOLDER: replace with the official website ISO download URL. -->

The installable ISO is distributed through the official ZNERTIA website. A plain-language, illustrated version of this guide will also live on the website (link coming soon).

<p align="center">
  <img src="docs/assets/installer-modes.svg" alt="Two ways to install ZNERTIA: entire disk or partition with cfdisk" width="100%">
</p>

### What you need

- 64-bit x86 (`amd64`) computer with UEFI firmware
- 12 GiB or more free disk space for ZNERTIA
- 2 GiB RAM minimum (4 GiB or more recommended)
- An 8 GB or larger USB drive
- **Back up anything important first.** Installing an operating system can erase disks and partitions.

### Install in five steps

1. **Download the ISO** — get `Znertia-1.0.iso` from the official website.
2. **Write it to a USB drive** — use Rufus, balenaEtcher, or `dd`. This erases the USB drive.
3. **Boot the USB in UEFI mode** — choose the USB drive from your computer's boot menu.
4. **Run the ZNERTIA installer** — choose how to install:
   - **Entire disk** — erases the selected disk and creates an automatic GPT layout (EFI + root). Best for a spare disk or a clean wipe.
   - **Partition with cfdisk** — create, resize, or choose your own Linux partition (12 GiB+) while keeping other partitions. Requires UEFI boot.
5. **Reboot and sign in** — remove the USB drive, choose **Reboot now**, then log in with the account you created.

📖 **[Full installation guide](docs/install.md)** — every screen, partitioning step, optional encryption, and first boot.

### After installing: update your system

Open **Walker → Updates** with `Super + Space`, or run `znertia-update`. Press **Update ZNERTIA** to check and apply the latest Debian packages, ZNERTIA updates, and desktop improvements in one verified transaction. On Btrfs installs you can roll back to a pre-update snapshot from the boot menu if needed.

<p align="center">
  <img src="docs/assets/update-manager.png" alt="ZNERTIA System Update" width="760">
</p>

📖 **[Updates and rollback](docs/updates.md)**

## Keybinds

`Super` is the Windows / Command key. Here are the essentials — see the full desktop guide for every menu and shortcut.

<p align="center">
  <img src="docs/assets/keybindings.svg" alt="ZNERTIA keybinds cheat sheet" width="100%">
</p>

📖 **[Keybinds and desktop guide](docs/keybindings.md)**

## Documentation

- [Installation guide](docs/install.md)
- [Keybinds and desktop guide](docs/keybindings.md)
- [Configuration and Setup](docs/configuration.md)
- [Updates and rollback](docs/updates.md)
- [Recovery and troubleshooting](docs/recovery.md)
- [Releases and update channels](docs/releases.md)

## Project

- [Contributing](CONTRIBUTING.md)
- [Support](SUPPORT.md)
- [Security policy](SECURITY.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Changelog](CHANGELOG.md)
- [Third-party notices](third_party/NOTICE.md)
- [Branding and trademark policy](TRADEMARK.md)
- [Engineering documentation](docs/engineering/README.md)

`main` is the stable release branch. `develop` is where new work is integrated; contributions are welcome — start with [CONTRIBUTING.md](CONTRIBUTING.md).

## License and acknowledgements

ZNERTIA's original source code and documentation are licensed under the [MIT License](LICENSE). The MIT License applies only to original ZNERTIA work and does not override or relicense third-party software.

ZNERTIA is built on Debian GNU/Linux and integrates upstream software including Hyprland, Waybar, Walker, Elephant, Neovim, fonts, icons, and other components. Those components remain under their respective licenses and copyright notices. See [third_party/NOTICE.md](third_party/NOTICE.md) and the [third-party licence records](third_party/licenses/).

The ZNERTIA and ZERO DISPLACEMENT names and the ZNERTIA wordmark are covered by the [branding and trademark policy](TRADEMARK.md).

---

<p align="center"><sub>Built with intent. Engineered with care.<br><strong>ZERO DISPLACEMENT</strong></sub></p>
