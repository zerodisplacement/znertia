<p align="center">
  <img src="src/branding/znertia-wordmark.png" alt="ZNERTIA wordmark" width="720">
</p>

<h3 align="center">A Debian-based Linux desktop built around Hyprland.</h3>

<p align="center">
  <strong>Everything you need. One cohesive environment. No unnecessary friction.</strong>
</p>

<p align="center">
  <sub>Version 1.0 &nbsp;·&nbsp; Debian 13 base &nbsp;·&nbsp; Hyprland / Wayland &nbsp;·&nbsp; MIT License</sub>
</p>

<p align="center">
  <sub>Created by <strong>Daniel Feynman</strong> &nbsp;·&nbsp; CEO &amp; Co-Founder of <strong>ZERO DISPLACEMENT</strong></sub>
</p>

---

## What is ZNERTIA?

**ZNERTIA** is a complete Linux desktop system by **ZERO DISPLACEMENT**. Created by **Daniel Feynman**, CEO & Co-Founder of Zero Displacement, the project brings a Debian base, the Hyprland Wayland compositor, a curated set of desktop components, its own theme engine, installer, update manager, and configuration system into one intentional environment.

ZNERTIA is not a dotfiles collection or a pile of unrelated tweaks. The desktop, the installer, the themes, the menus, and the updater are designed together so that the system feels assembled, not patched together after the fact.

## Our philosophy

> **Everything you need. One cohesive environment. No unnecessary friction.**

- **Cohesive by design.** Your compositor, bar, launcher, terminal, editor, notifications, lock screen, and file manager all share one visual language and one set of behaviours.
- **Yours to shape.** ZNERTIA's core lives in `~/.local/share/znertia`. Your configuration lives in `~/.config`. Themes, fonts, wallpapers, keybindings, and application choices are yours to change, and updates never overwrite your files.
- **Powerful without the noise.** Hyprland's speed and keyboard-first workflow, wrapped in menus and defaults that make sense from the first login.
- **Safe to change.** Updates are verified, staged, and recoverable. Btrfs installs can snapshot before an update and roll back after a reboot.

## A closer look

<p align="center">
  <img src="docs/assets/update-manager.png" alt="ZNERTIA System Update" width="760">
</p>

<p align="center"><sub>ZNERTIA System Update — check, stream, and apply whole-system updates from one place.</sub></p>

## What you get

- **Hyprland desktop foundation** — A tuned Wayland session with workspace navigation, keybindings, window rules, animations, Hyprlock integration, and automatic display handling.
- **Walker + Elephant launcher** — A fast keyboard-first launcher with applications, System Control, Setup, system actions, status providers, and dedicated menus for Wi-Fi, Bluetooth, packages, updates, themes, wallpapers, fonts, screenshots, and power profiles.
- **A theme system that reaches everywhere** — Nord and Everforest palettes render consistent colours across Hyprland, Waybar, Walker, foot, mako, Neovim, btop, SwayOSD, GTK/Nautilus, Hyprlock, and more. Change the theme once and the whole desktop follows.
- **Setup without hunting for files** — Walker's Setup menu opens your real configuration files under `~/.config` in your editor. Missing files are seeded from ZNERTIA's defaults; files you edit are preserved across updates.
- **A desktop ready to work in** — LazyVim-powered Neovim with automatic theme sync, ZNERTIA Software package manager, LocalSend, imv image viewer, fastfetch, btop, terminals, browsers, utilities, and everyday applications.
- **An offline installer that respects your disk** — Boot the live ISO and install without a network connection. Choose an entire disk with an automatic GPT layout, or open cfdisk-style partitioning to create, resize, and select your own Linux partition. Pick Btrfs, ext4, ext3, ext2, XFS, or f2fs; add optional LUKS2 encryption, RAID1, and extra users. Swap is automatic ZRAM sized to twice your RAM.
- **Updates you can trust** — Whole-system updates apply Debian packages, ZNERTIA system files, and your desktop configuration as one verified, recoverable transaction. Watch it happen in a live terminal stream. On Btrfs installs, roll back to a pre-update snapshot through the boot menu and verify it after reboot.

## Download ZNERTIA 1.0

> **Download placeholder:** the ZNERTIA 1.0 ISO will be available from the official ZNERTIA website.
> <!-- PLACEHOLDER: replace this block with the official website ISO download link and checksum. -->

The installable ISO is distributed through the ZNERTIA website. The full source code is available here on GitHub and in the [latest release](https://github.com/zerodisplacement/znertia/releases/latest), so you can inspect it, build the project yourself, or create your own ISO.

### Before you install

- 64-bit x86 (`amd64`) computer with UEFI firmware (recommended; partition-mode installs require UEFI)
- At least 12 GiB of disk space for the installation
- At least 2 GiB of RAM (4 GiB or more recommended for Hyprland)
- An 8 GB or larger USB drive for the live installer
- **Back up your data first.** Installing an operating system can erase disks and partitions.

### Install in four steps

1. **Download** the ZNERTIA 1.0 ISO from the official website (link coming soon).
2. **Write it to a USB drive** with your favourite image writer (`dd`, Rufus, balenaEtcher, or similar).
3. **Boot the USB drive in UEFI mode** and work through the ZNERTIA installer.
4. **Reboot into your new desktop.**

Read the full [installation guide](docs/install.md) for partitioning, encryption, and troubleshooting.

### Build or install from source

ZNERTIA targets **Debian 13 (trixie) amd64** with `sudo` and network access. On a fresh Debian 13 system with Standard system utilities only:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/main/bootstrap.sh | sh
```

Or clone the repository and run the installer from your checkout:

```sh
git clone https://github.com/zerodisplacement/znertia.git
cd znertia
sh bootstrap.sh
```

See the [bootstrap guide](docs/bootstrap.md) for details, logs, and reruns.

## Documentation

### Using ZNERTIA
- [Installation guide](docs/install.md)
- [Installing on Debian 13 with bootstrap](docs/bootstrap.md)
- [Configuration and Setup](docs/configuration.md)
- [Updates and rollback](docs/updates.md)
- [Recovery and troubleshooting](docs/recovery.md)
- [Releases and update channels](docs/releases.md)

### Project
- [Contributing](CONTRIBUTING.md)
- [Support](SUPPORT.md)
- [Security policy](SECURITY.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Changelog](CHANGELOG.md)
- [Third-party notices](third_party/NOTICE.md)
- [Branding and trademark policy](TRADEMARK.md)

### Engineering
- [Engineering documentation](docs/engineering/README.md)
- [Repository source tree](src/README.md)

## Development

- **`main`** — stable releases. Normal installations and the stable update channel use this branch.
- **`develop`** — active development. New work, fixes, and integration happen here and are promoted to `main` when ready.

Contributions are welcome. Start with the [contributing guide](CONTRIBUTING.md) and the [engineering documentation](docs/engineering/README.md), and open pull requests against `develop`.

---

## License and acknowledgements

ZNERTIA's original source code and documentation are licensed under the [MIT License](LICENSE). The MIT License applies only to original ZNERTIA work and does not override or relicense third-party software.

ZNERTIA is built on Debian GNU/Linux and integrates upstream software including Hyprland, Waybar, Walker, Elephant, Neovim, fonts, icons, and other components. Those components remain under their respective licenses and copyright notices. See [third_party/NOTICE.md](third_party/NOTICE.md) and the [third-party licence records](third_party/licenses/).

The ZNERTIA and ZERO DISPLACEMENT names and the ZNERTIA wordmark are covered by the [branding and trademark policy](TRADEMARK.md).

---

<p align="center"><sub>Built with intent. Engineered with care.<br><strong>ZERO DISPLACEMENT</strong></sub></p>
