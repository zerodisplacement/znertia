# Changelog

All notable changes to this project should be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project aims to follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) for public releases.

## [Unreleased]

### Fixed
- Walker's bundled fallback action now has `menus:parent` explicitly unset so its built-in `Escape` binding no longer survives config merge and races async menu queries; pressing Escape in System Control now closes cleanly instead of mixing stale submenu results. Menu openers also detect a refreshed Walker config and restart the active `walker.service` once so existing sessions load the fix on the next menu open without logging out.
- LazyVim's first-run bootstrap now verifies that `lazy.nvim` is a complete checkout, repairs broken or partial clones left by interrupted or concurrent launches, and stages new clones atomically so Neovim always reaches LazyVim. Existing installs pick this up through the normal config-default refresh on update.

## [1.0.0] - 2026-12-24

ZNERTIA 1.0 is the first stable release: a cohesive Debian 13 + Hyprland desktop with an offline installer, a palette-driven theme system, user-owned configuration that survives updates, and verified, recoverable whole-system updates.

### Highlights
- Offline live installer with automatic GPT or cfdisk manual partitioning, selectable root filesystems, optional LUKS2 encryption, RAID1, extra users, and automatic ZRAM swap.
- Complete Hyprland desktop with Waybar, Walker/Elephant, System Control, Setup, LazyVim, LocalSend, imv, and theme-matched applications.
- Theme engine covering the whole desktop, with Nord and Everforest palettes, wallpapers, fonts, icons, and GTK/Nautilus styling.
- User configuration under `~/.config` is never overwritten by updates; ZNERTIA's core lives under `~/.local/share/znertia`.
- Whole-system update manager with live terminal stream, signed stable releases, transactional recovery, and Btrfs snapshot rollback.

### Added
- **imv is now the default image viewer** for PNG, JPEG, GIF, WebP, SVG, BMP, TIFF, AVIF, HEIF and other imv-supported image formats via a hidden (`NoDisplay=true`) user desktop entry and comprehensive MIME defaults; existing installs pick up new defaults on login while user-chosen associations remain untouched, and imv is not added to the Walker menu.
- LazyVim is now the default Neovim experience: the manifest seeds a complete LazyVim starter at `~/.config/nvim` with pinned `lazy-lock.json`; a bundled plugin loads the generated `theme-system` colorscheme and re-applies it when the desktop theme switches between Nord and Everforest.
- Installer visual refresh: borderless monochrome editorial layout with a thin progress rail in every step header, compact inverted selection pills, underlined active fields and input lines, a clean welcome composition, and a calmer completion screen while preserving every existing screen and keyboard/mouse workflow.
- Installer **Additional features** (all optional, off by default): root filesystem choice (Btrfs/ext4/ext3/ext2/XFS/f2fs — vfat remains ESP-only), LUKS2 root encryption, RAID1 mirror across eligible disks, and additional user accounts (add/delete in the installer).
- **Manual partitioning** replaces the old 50% resize split: installer storage now offers two modes — erase an entire disk with automatic GPT layout, or open a cfdisk-style editor to create/resize/delete partitions, then review a disk-layout chart and choose the root partition. New/unformatted EFI System Partitions selected in a partition install are formatted during installation while existing partitions are preserved.
- Optional live networking from the installer welcome screen (NetworkManager/`nmcli` Wi-Fi connect; installation itself remains fully offline).
- ZRAM-only swap on every install: zstd-compressed zram sized at twice physical RAM (8 GiB → 16 GiB, 16 GiB → 32 GiB), priority 100, no swap partition.
- Filesystem-aware updater behaviour: snapshot rollback exists only on Btrfs roots (recorded in `install.json`); other filesystems degrade to file-level recovery with an explicit message.
- ISO build speedups: parallel verified runtime downloads and runtime fetch overlapped with source staging.

- Public-launch documentation and repository/community metadata files (README overhaul, contributing/support/security/conduct/changelog/templates, CI workflow, launch checklist).
- Canonical configuration tree at `~/.config/znertia/config`, validated Setup index, and a single Walker `Setup` menu that opens editable override files (or the live path for managed files) in the configured editor.
- Modular Hyprland configuration with a stable live entrypoint shim and preserved theme-system managed colours.
- First-party configuration overrides: versioned defaults, a user-owned `~/.config/znertia/overrides/` tree, and deterministic effective files composed with explicit Hyprland-append, JSON-merge, TOML-replace, and text-replace strategies. Overrides survive upgrades and are never written or deleted by deployment.

### Changed
- Installer progress now tracks a fixed eight-phase denominator (completed phases / total phases) with a stable checklist instead of renumbering 2/3, 3/4, 4/5 as backend steps arrive; the final confirmation and partition review display proportional monochrome disk-layout charts with target/ESP/free-space roles.
- Installation, testing, release, and user documentation aligned with the current repository implementation.
- Installed update helper is now a regular executable at `/usr/libexec/znertia-update-helper` (not a symlink), so Polkit resolves the exact annotated path; terminal `sudo` fallback authenticates visibly before capturing helper JSON; update regeneration reads active theme state from the canonical `~/.local/state/znertia/theme/state/current-theme` path with a legacy fallback.
- Launcher Escape now closes Walker and waits for its layer to disappear before opening System Control Center; removed the obsolete pending-switch watcher.
- Tests expanded for LazyVim defaults, installer visual layout, helper authorization fallback, and active theme state resolution.

### Fixed
- Nautilus visual polish: borderless modern chrome with no grid lines or nested boxes, unified soft geometry (`4px/6px/8px`), one neutral light-grey hover/selection surface per item, compact flat header controls without split-button seams, accent-tinted selected sidebar icons/path crumb, clean column-aligned list rows, and borderless elevated menus/popovers/floating status bar.
- Launcher Escape is now origin-aware: a direct `Super + Space` launcher closes immediately via Walker's native Escape, while a launcher opened from `System Control -> Apps` returns in place to System Control using the synchronous provider opener (no async `menus:parent`, serialized escape lock).
- Setup and its category menus use meaningful icons: the Setup entry is now a gear; Hyprland uses the official Hyprland logo mark (new theme-tinted brand asset) in both the Setup list and Hyprland submenu; Waybar, Walker, Elephant, monitors, mouse/input, autostart, environment, appearance, animations, layouts, window rules, keybindings, and scripts each have their own semantic icons.
- Removed redundant Back/Cancel rows from every System Control submenu and generated selector menu (confirmation dialogs keep their explicit Cancel); Escape continues to use Walker's clean top-level close without async `menus:parent` transitions.
- Runtime freshness audit: removed Debian `neovim` 0.10 from the apt install set, made `~/.local/bin` the first PATH entry, and updated verified pinned stable runtimes to Neovim 0.13.0, Satty 0.23.1, and nmrs-tui 0.2.0 (Walker, Elephant, bluetui, LocalSend, and Nerd Fonts were already latest stable).
- Update manager restored the clean, opinionated landing screen (`ZNERTIA UPDATE`, Stay sharp card, `Update ZNERTIA` action); pressing/clicking it exits curses and hands off to the live terminal transaction stream, with `--terminal` for direct live mode and `--tui` for the framed dashboard.
- Live terminal update UI refined with a framed futuristic header, clean phase rules, boxed reconnaissance/summary panels, and theme-palette colours only; Foot-launched updates now wait for Enter so results/failures remain readable instead of the window closing.
- Update channel discovery now infers the single recorded channel from legacy `installed_revisions` state when no flat channel key exists, preventing old installs from probing `main` by mistake.
- Update manager now has a ZNERTIA-native live terminal experience: reconnaissance summary + confirmation, theme-palette phase rail and bitstream header, live streamed helper progress and APT/dpkg output, per-phase completion markers, final package/file/validation/snapshot stats, and a timestamped transcript log. `--tui` keeps the framed dashboard with multi-line live progress.
- Privileged update helper progress is forwarded line-by-line while commands run (no longer delivered as a post-exit burst); APT/dpkg output streams live with full output retained in records.
- Fixed fresh-install root filesystem staying read-only: removed the ext4-only `errors=remount-ro` option from Btrfs `/etc/fstab` root entries.
- Fixed update-manager migration crashes on fresh installs by skipping idempotent `ensure_dir` migration targets when snapshotting file/symlink restore paths.
- Fixed update validation on Debian 13 by checking the real `imv-wayland` command (the package remains `imv`).
- Added complete Walker icon mappings for every static menu entry (including `Back -> action.cancel` and the legacy wallpaper menu) so theme/icon validation succeeds.
- Fixed LazyVim startup errors: restored the missing `local lazypath` declaration, moved the libuv theme-sync timer out of `vim.g`, set leader keys, and pinned Neovim 0.12.6 as a verified user-local runtime because Debian 13 ships 0.10.x while the pinned LazyVim starter requires >=0.11.2.
- Fixed LocalSend received files disappearing into Flatpak's private home: added an XDG user-directory helper that creates `~/.config/user-dirs.dirs` and standard directories, now invoked by first-login, installer/live setup, and the LocalSend launcher.
- Fixed scrambled Walker rendering after pressing Escape in the application launcher by removing async parent updates and serializing in-place provider switches.
- Removed async `menus:parent` from Escape entirely (Escape now always closes Walker cleanly); every submenu exposes an explicit Back/Cancel entry, and Walker launcher transitions are serialized with file locks to survive rapid key repeats.
- Fixed menu-launched GUI tools (update manager, Wi-Fi/Bluetooth TUIs, btop, fastfetch) failing to open with `failed to connect to wayland`: `graphical-env` now resolves the active Hyprland instance and socket via `hyprctl instances`, every user-triggered action refreshes that environment, and Hyprland restarts the resident Elephant/Walker services once the real compositor is up.
- Fixed installed-system update manager crash (`PermissionError` on `/var/lib/znertia/install.json`) when unprivileged TUI probed the root-owned 0700 state directory; permission denial now selects the privileged helper path.
- Fixed update manager showing a phantom update right after ISO install: the build now records `.znertia-revision` from `GITHUB_SHA`/git and deployment/live setup seed `update-state.json` with channel + revision; locale-dependent default rendering was made stable.
- Pristine seeded default files (Walker configs, menus, etc.) now refresh automatically when shipped defaults change, while user-edited defaults remain untouched; this lets the update manager deliver future menu/config fixes without reinstalling.
- Network: NetworkManager now uses `plugins=keyfile`, `dhcp=internal` and `rc-manager=file` so DHCP DNS replaces the installer fallback `/etc/resolv.conf` (previously the regular fallback file blocked NM's symlink manager); loopback is explicit, live ISO Bluetooth is enabled, and `firmware-mediatek` / `wireless-regdb` are declared.
- Removed provider subtext descriptions from Walker app rows and menu entries with clean per-provider item layouts (icons and names only).
- Installer Reboot now retries with `systemctl <action> -i` if a live/installer inhibitor blocks the normal request.
- Fixed installed-system update manager failure paths: Polkit policy matching, terminal sudo credential prompting, and stale theme-state lookup.
- Kept LazyVim's generated theme-system colorscheme synced on theme changes while anchoring its timer handle safely.
- Update helper phases now reuse the already verified root-owned staged checkout for packages, system files, migrations, and validation instead of re-resolving the remote branch: a `develop` push or transient network loss mid-update no longer breaks a healthy transaction, while a tampered staging directory is rejected and re-fetched.
- Boot rollback is refused with an explicit reason on encrypted and RAID roots (GRUB cannot read those roots directly), `verify-boot` records the restored snapshot revision in `/var/lib/znertia/install.json`, and `finalize` persists the installed revision before archiving journal success so a metadata write failure remains recoverable.
- Generated font and wallpaper selector Back entries now navigate to their parent submenu directly rather than invoking a no-op default action; the system payload tree excludes build-only `iso` files and test caches.
- Walker provider openers release the transition lock before `exec` so a foreground fallback Walker can never hold the lock for the whole session.

### Performance
- Walker menus now switch providers **in place** instead of closing and relaunching the service: menu → Apps and Apps → System Control complete in a single ~57 ms Walker activation; same-provider activation still toggles closed.
- Added `layerrule = no_anim on, match:namespace walker`, eliminating Hyprland's ~700 ms layer fade (the main source of perceived lag on open/close/Escape).
- Graphical environment validation is a pure-shell stat fast path when already attached to live Hyprland; transition/escape locks serialize rapid inputs; submap watching polls at 20 ms; Apps menu actions launch `open-launcher` directly.

### Notes
- This is the first stable ZNERTIA release. Earlier `alpha-0.1.0` pre-release builds are superseded.
- Previous commits remain in Git history; this changelog begins formal release tracking at this stage.
