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

**ZNERTIA** is a complete Linux desktop by **ZERO DISPLACEMENT**, created by **Daniel Feynman**. It combines Debian 13, the Hyprland Wayland compositor, and a chosen set of desktop tools, themes, and services into one system that is designed to work together.

It is not a folder of dotfiles or a pile of unrelated tweaks. The desktop, menus, themes, installer, and updater are built as one product, so the first login already feels finished.

## What's inside

- **Hyprland desktop** — fast Wayland tiling, keyboard-driven workspaces, sensible window rules and animations, a clean Waybar, and Hyprlock.
- **Walker + Elephant** — one quick launcher and a native **System Control** menu for everyday actions.
- **One theme for everything** — Nord, Everforest, and Darknight palettes keep Hyprland, Waybar, Walker, Foot, Neovim, btop, SwayOSD, GTK apps, Nautilus, Hyprlock, and notifications in step. Each theme has its own wallpapers.
- **Fonts built in** — CaskaydiaCove Nerd Font and JetBrainsMono Nerd Font, selectable from the desktop, with Waybar sizes tuned so both keep the same bar height.
- **Neovim ready to go** — LazyVim with ZNERTIA theme sync, normal sequential line numbers, a proper desktop launcher icon, and a first-run setup that recovers cleanly if interrupted.
- **Everyday tools** — Foot, Nautilus, Firefox ESR, ZNERTIA Software, LocalSend, imv, btop, fastfetch, eza, and a clean app launcher.
- **System Control** — Wi-Fi, Bluetooth, audio, Night Light, screenshots, themes, fonts, wallpapers, packages, updates, setup files, power profiles, lock, suspend, restart, and shutdown.
- **Security where it should be** — Hyprlock, plus Hypridle locking the screen before sleep and on wake. The installer supports optional LUKS2 encryption and automatic ZRAM swap.
- **Your config stays yours** — ZNERTIA's core lives in `~/.local/share/znertia`; your files live in `~/.config`. Defaults are seeded once and your edits survive updates. **Setup** opens the real config files for you.
- **Offline installer** — install with no internet connection on an entire disk or a chosen partition. ZNERTIA uses Btrfs for the root filesystem, with snapshots and rollback built in.
- **System updates** — **System Control → Updates** updates Debian packages and ZNERTIA together while keeping your files and overrides.

## What's new in 1.1

- Darknight theme, plus a theme selector where the active item glows instead of printing `- active`.
- Font picker with CaskaydiaCove and JetBrainsMono, and matching Waybar heights for both.
- Live palette updates in Foot, OpenCode, and Nautilus; Evince, Disks, and Iotas stay on the stock system theme.
- `Super + K` keybindings reference, aligned workspace rows, and a cleaner keybindings menu.
- Night Light is now a clean on/off toggle with an active glow.
- Brightness keys show the same SwayOSD progress bar as volume.
- Hypridle locks the screen before suspend and when waking the laptop.
- Refreshed greeter: Username and Password fields with icons, sharp corners, a transparent layout, and no stray session-command popup. Hyprland's startup banner is silenced.
- Black-and-grey GRUB boot theme instead of the default blue menu.
- Neovim uses absolute line numbers and a Neovim launcher icon; duplicate Foot Client/Server launchers are hidden.
- eza is the default interactive `ls`, and the installer TUI has been reworked into a simpler offline flow.
- Shipped documentation is reduced to two clean user guides: **Themes, fonts and wallpaper** and **System Control and shortcuts**.

## How it fits together

<p align="center">
  <img src="docs/assets/architecture.svg" alt="How ZNERTIA fits together: desktop, ZNERTIA layer, and Debian base" width="100%">
</p>

<p align="center"><sub>Hyprland and your apps sit on top of ZNERTIA's theme, setup, control, and update layers — all on a Debian 13 foundation.</sub></p>

## Install ZNERTIA

Download ZNERTIA 1.1 from the official [ZNERTIA website](https://znertia.zerodisplacement.workers.dev/) or the [Internet Archive](https://archive.org/details/znertia-1.1). ZNERTIA 1.0 remains archived at [archive.org/details/znertia-1.0](https://archive.org/details/znertia-1.0).

<p align="center">
  <img src="docs/assets/installer-modes.svg" alt="Two ways to install ZNERTIA: entire disk or partition with cfdisk" width="100%">
</p>

### What you need

- 64-bit x86 (`amd64`) computer that can boot from USB in UEFI mode
- 12 GB or more free disk space for ZNERTIA
- 2 GB RAM minimum, 4 GB recommended
- An 8 GB or larger USB drive
- About 6–7 minutes to install

### Install in five steps

1. **Download the ISO** — get the current ISO from the official website. The file name matches the release you download.
2. **Write it to a USB drive** — use Rufus, balenaEtcher, or `dd`. This erases everything on the USB drive.
3. **Boot the USB in UEFI mode** — choose the USB drive from your computer's boot menu.
4. **Run the ZNERTIA installer** — the installer works fully offline:
   - **Erases entire disk** — erases the selected disk and creates an automatic GPT layout (EFI + root). Best for a spare disk or a clean wipe.
   - **Shrink a partition** — opens cfdisk to prepare a partition (12 GiB or more) while keeping other partitions. Requires UEFI boot.
5. **Reboot and sign in** — remove the USB drive, choose **Reboot**, then sign in with the account you created.

📖 **[Full installation guide](docs/install.md)** — every screen, partitioning step, encryption, and first boot.

### After installing: update your system

Open **System Control** with `Super + Alt + Space`, choose **Updates**, and press **Update ZNERTIA**. It checks for and applies Debian package updates, ZNERTIA source updates, and desktop improvements together. Your files in `~/.config` stay yours.

<p align="center">
  <img src="docs/assets/update-manager.png" alt="ZNERTIA System Update" width="760">
</p>

📖 **[Updates](docs/updates.md)**

## Keybinds

`Super` is the Windows / Command key. Here are the essentials — `Super + K` opens the full shortcut list on the desktop.

<p align="center">
  <img src="docs/assets/keybindings.svg" alt="ZNERTIA keybinds cheat sheet" width="100%">
</p>

📖 **[Keybinds and desktop guide](docs/keybindings.md)**

## Documentation

- [Installation guide](docs/install.md)
- [Keybinds and desktop guide](docs/keybindings.md)
- [Configuration and Setup](docs/configuration.md)
- [Updates](docs/updates.md)
- [Recovery and troubleshooting](docs/recovery.md)
- [Releases and update channels](docs/releases.md)

## Project

- [Contributing](CONTRIBUTING.md)
- [Support](SUPPORT.md)
- [Security policy](SECURITY.md)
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
