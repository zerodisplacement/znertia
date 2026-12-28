# Testing and validation

## Automated test suite

Run from the repository root:

```sh
python3 -m unittest discover -s tests -t . -v
```

The suite uses only the Python standard library. Tests that inspect a throwaway ISO, verify PGP tags, or exercise the real APT solver skip when optional tools are unavailable. The suite does not require root, does not install real packages, and does not touch the running desktop. Installer tests create temporary homes, payload fixtures, and fake command runners.

### What the suite covers

- **Installer core:** profile parsing, OS/memory/architecture/session/GPU/backlight/battery/package-activity/lock/network detection against fixtures, target-user and sudo checks, safe argument-vector execution, atomic file and JSON writes, install journaling, exclusive install locks, preflight pass/fail paths, CLI wiring, stage plans, deploy and upstream manifest invariants.
- **Deployment:** manifest planning, rendering tokens, copy/link strategies, conflict detection, backups, ownership state, apply/idempotency/verify/rollback, override policy, path mapping, Hyprland append blocks, JSON merge, TOML/text replacement, UTF-8/NUL validation, empty-override rejection, symlink/traversal rejection, upgrade survival, out-of-band edit detection.
- **Configuration and Setup:** canonical XDG configuration-home resolution, Setup index schema and containment, duplicate/ordering validation, unsafe and generated-path rejection, merge-strategy validation, deterministic menu generation, icon coverage, Walker navigation bindings, exact editor target resolution, no-clobber override creation, inspection without creation, preservation of user edits, concurrent creation safety, rejection of symlinked override roots.
- **Installer stages A–F:** package simulation and narrow sudo vectors; backports handling; installed-package verification; verified runtime download and checksum failure; traversal-safe extraction; single-binary rename; provider `.so` installation; font extraction and cache refresh; fail-closed unresolved entries; rerun idempotency; unit enablement; required/optional command checks; deployment drift and theme validation; orchestrator ordering, journals, locks, dry-run, and failure paths.
- **Shell entrypoints:** `install.sh` and `bootstrap.sh` POSIX syntax and argument handling, existing-checkout behavior, branch selection, and public vs private repository modes.
- **ISO tooling:** live-build configuration and branding; live hooks and live user scripts; offline payload inspection; preflight network skip; isolated flat-repo APT staging; offline runtime checksum verification and all-or-nothing failure; CLI/orchestrator forwarding; package list rendering; runtime payload caching/checksum failure; `verify-iso.py` on a throwaway xorriso image; `build.sh` prerequisite and path safety.
- **Disk installer:** read-only disk and partition discovery; mounted/read-only/held/small and live-medium rejection; ESP detection; whole-disk, existing-partition, and cfdisk-editor flows; target config rendering (hostname, timezone, locale, keyboard); user/root/additional-user password secrecy; UEFI variable bind mount and mount cleanup on failure; backend CLI and responsive TUI rendering, selection, pickers, disk charts, confirmation phrase; partition-mode preservation of other partitions; chroot target deployment; locale/keyboard token rendering.
- **Hybrid boot and payload:** BIOS GRUB and UEFI El Torito entries; MBR/GPT EFI System Partition layout; target Btrfs layout (`@`, `@home`, `@snapshots`); installed update-support assets (regular helper executable, Polkit policy, rollback verification service/timer, pinned release key, system manifest, migrations, seeded state); target fstab/install metadata.
- **Update foundation:** phase-aware transaction journal and recovery plans; declared-only package policy; no remove/downgrade; conffile preservation; dpkg reconciliation; declarative idempotent migrations; system-layer override/structural-conflict/package-tree strategies; signed annotated release-tag verification with a pinned public key; Btrfs snapshot lifecycle and boot-verified rollback scheduling; exact-revision root staging and fetch verification; privileged helper authorization paths.
- **Update engine:** helper orchestration, phase ordering, injectable privileged backend, runtime/user phases, local snapshot restore on failure, conflict reporting before changes, interrupted-transaction recovery, rollback scheduling, pending-boot verification gating, up-to-date repeats, rollback-pending state handling.
- **Desktop integrations:** theme engine palettes/templates/fonts/wallpapers/icons; GTK/Nautilus rendering; SwayOSD; wallpaper service; Neovim LazyVim defaults and theme sync; first-login XDG directories and MIME associations (including imv); screenshot flow; monitor/input configuration; Walkers menus and origin-aware Escape; System Control actions.

## Static gates

```sh
sh -n install.sh
sh -n bootstrap.sh
sh -n iso/scripts/build.sh
sh -n iso/live/config/hooks/normal/*.chroot
sh -n iso/live/config/includes.chroot/usr/local/bin/znertia-installer-session \
      iso/live/config/includes.chroot/usr/local/bin/znertia-install-live
python3 -m compileall -q installer deploy tests iso/scripts
python3 -m unittest discover -s tests -t .
git diff --check
```

Optional when installed:

```sh
shellcheck install.sh bootstrap.sh
```

## Mocked system tests

Installer stage tests use fake `dpkg-query`, `apt-get`, `systemctl`, `fc-cache`, and `theme-engine.py` through test fakes. They assert:

- `dpkg-query` and `apt-get -s` run before any real install;
- privileged commands use an explicit `sudo` argument vector;
- no root command runs outside the allowlist;
- no download happens when a runtime entry is unverifiable;
- a checksum mismatch aborts before extraction;
- failure injection at each stage maps to the documented exit code;
- no live `$HOME` is written and no secret is printed.

Runtime archive digests are pinned in `bootstrap/upstream.toml` and verified during Stage C and during ISO payload build. Unit tests for the downloader use local fixtures and checksum failures rather than fetching the internet.

## Validation status

| Check | Result |
| --- | --- |
| Automated test suite | Passing on `develop`; 1.0 release tree also passed |
| Static gates (`sh -n`, compileall, `git diff --check`) | Passing |
| GitHub Actions CI | Passing on `develop` |
| ISO build in privileged Debian 13 container | 1.0 release ISO built from release source; checksum, hybrid BIOS/UEFI layout, and SquashFS verified |
| Live ISO boot into installer UI | Verified in QEMU/OVMF and QEMU/SeaBIOS virtual machines |
| Complete offline target-disk install (whole disk) | Verified in QEMU/OVMF and on physical amd64 UEFI hardware |
| Manual partition install (cfdisk flow) | Implemented and covered by automated disk/TUI tests; UEFI partition flow verified on physical amd64 hardware during 1.0 validation |
| First boot, greeter login, Hyprland desktop | Verified after offline installation on physical amd64 hardware |
| Desktop services and applications | Verified during 1.0 validation (Waybar, Walker, Elephant, System Control, themes, wallpaper, terminal, browser, image viewer, LocalSend, Neovim) |
| Update manager check/apply flow | Verified on installed systems during 1.0 development; transaction/recovery paths covered by automated tests |
| Btrfs rollback scheduling and boot verification | Covered by automated tests; requires Btrfs root |
| LUKS2, ZRAM, Btrfs root | Covered by automated tests; the kiosk installer exposes optional LUKS2 and always uses Btrfs. Backend non-Btrfs roots, RAID1, and additional-user plan support remain covered by disk tests. |

Physical-hardware validation is performed on dedicated test hardware or a disposable machine with backups; it is not performed on a production workstation with valuable data.

## Acceptance test for future releases

1. Build the release ISO from the tagged `main` commit in a Debian 13 environment (CI or local container) and verify checksum, hybrid boot layout, and SquashFS contents with `iso/scripts/verify-iso.py`.
2. Boot the ISO in UEFI mode in a virtual machine (QEMU/OVMF) and on physical test hardware.
3. Perform an offline install with the default whole-disk flow, and one install using cfdisk manual partitioning on a spare disk or disposable VM.
4. Reboot into the installed system and verify greetd login, Hyprland session, Waybar, Walker/Elephant, wallpaper, themes, keybindings, and theme switching.
5. Verify bundled applications open, Wi-Fi/Bluetooth tools launch, audio works, screenshots work, and `imv` opens image files.
6. Run `znertia-update --check` and confirm the system reports up to date against the release channel (`main` requires the signed tag).
7. Apply a verified update, confirm user edits under `~/.config` survive, check logs/state, and on Btrfs confirm rollback scheduling and post-reboot verification.
8. Record the release tag, ISO checksum, firmware, and results with the release checklist.

## Safety

- Never run installer or disk tests against a drive containing valuable data.
- Never remove packages or directories to “reset” an installation; rerun the installer to converge.
- Never commit generated output, state, backups, logs, binaries, fonts, or machine-specific profiles.
- Use temporary directories and disposable virtual disks for destructive tests.
