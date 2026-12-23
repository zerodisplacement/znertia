# Testing

## Current automated tests

Run from the repository root:

```sh
python3 -m unittest discover -s tests -t . -v
```

The current suite contains **676 tests** (verified on 2026-12-23 with
`python3 -m unittest discover -s tests -t .`). It uses only the Python standard
library (tests that inspect a throwaway ISO, verify PGP tags, or exercise the
real APT solver skip when the optional tool is unavailable). It does not
require root, does not install real packages, and does not touch the live
desktop. Installer tests create temporary homes, payload fixtures, and fake
runners.

Covered:

- installer profile parsing and rejection of invalid profiles;
- OS-release, memory, architecture, session, GPU, backlight, battery, package
  activity, lock, and network detection against fixtures;
- target-user and sudo detection, including root-without-`SUDO_USER` rejection;
- safe argument-vector command execution;
- atomic file and JSON writes;
- install journal atomicity and stage tracking;
- exclusive install lock behavior;
- preflight pass and failure paths;
- CLI parsing, channel validation, `--install` wiring, and stage-plan
  reporting;
- deploy and upstream manifest schema/invariant validation;
- manifest-driven planning, rendering, links, conflicts, and unknown-file
  preservation;
- override policy loading, path mapping, Hyprland append composition with
  marker blocks, JSON structural merge, TOML/text replacement, UTF-8 and NUL
  validation, empty-override rejection, symlink and traversal rejection,
  unknown-override preservation, plan-time failure, upgrade survival, and
  detection of out-of-band edits to managed files;
- Setup index schema, path containment, duplicate/ordering rules, unsafe and
  generated-path rejection, merge-strategy validation, menu generation
  determinism, menu icon coverage, Walker navigation bindings, and exact
  editor target resolution including explicit no-clobber override creation,
  inspection without creation, existing-override-only opening, preservation of
  user edits, repeated/concurrent creation attempts, upgrade survival, and
  rejection of symlinked override roots and components;
- one shared XDG configuration-home contract covering unset, empty, explicit,
  invalid/relative, existing-override, Setup/deployment agreement, and isolated
  deployment-plan generation; canonical cross-consumer index semantics;
  traversal, symlink, dangling-symlink, nested dangling-symlink, atomicity, and
  no-outside-modification checks;
- deployment apply, backups, ownership state, verification, idempotency, and
  rollback on injected failure;
- Stage B package simulation, narrow sudo vectors, backports source handling,
  and installed-package verification;
- Stage C verified download, checksum failure, traversal-safe extraction,
  single-binary renaming and executable mode, provider `.so` installation,
  font-bundle extraction and `fc-cache`, fail-closed unresolved entries, and
  rerun idempotency;
- Stage D conflict/integrity/validation/rollback exit mapping;
- Stage E unit discovery, enablement, and dry-run behavior;
- Stage F required/optional command checks, deploy drift detection, and theme
  validation failure;
- orchestrator A-F ordering, journal states, lock handling, dry-run, and
  failure paths;
- `install.sh` POSIX syntax and argument handling;
- ISO foundation configuration/branding/hooks/live scripts;
- offline installer mode: payload inspection, preflight network skip, isolated
  flat-repo APT staging, no `-t` target release on the flat repo, offline
  runtime verification/all-or-nothing checksum handling, CLI/orchestrator
  forwarding, and dry-run/no-sudo behavior;
- `render-package-lists.py`, `fetch-runtime-payload.py` caching/checksum
  failure, `verify-iso.py` checksum/structure checks on a throwaway xorriso
  image, and `build.sh` prerequisite/path/clean safety;
- target-disk/partition installer: read-only disk and partition discovery,
  mounted/read-only/held/small and live-installation-medium rejection, ESP
  detection, whole-disk and existing-partition plan and confirmation
  validation, target config generation (hostname, timezone, locale, keyboard),
  user and root password secret handling, EFI-variable bind mount for UEFI
  NVRAM boot entries, command sequence and mount cleanup on failure, backend
  CLI and borderless responsive TUI rendering/target selection/pickers,
  partition-mode preservation of other partitions and existing ESP, chroot
  target deployment and locale/keyboard render tokens;
- hybrid USB boot verification: BIOS GRUB and UEFI El Torito entries plus
  MBR/GPT EFI System Partition boot layout in `verify-iso.py`;
- target-disk Btrfs layout (`@`, `@home`, `@snapshots`), installed update
  support assets (regular helper executable, Polkit policy, rollback
  verification service/timer, pinned release key, system manifest, migration,
  seeded `system-state.json`), and target `fstab`/install metadata;
- whole-distro update foundation: phase-aware transaction journal and
  recovery plans, package policy (declared-only installs, no remove/downgrade,
  conffile preservation, dpkg reconciliation), declarative idempotent
  migrations, system-layer override/structural-conflict/package-tree
  strategies, signed annotated release-tag verification with a pinned public
  key, Btrfs snapshot lifecycle and boot-verified rollback scheduling,
  exact-revision root staging/fetch verification, and privileged helper
  `pkexec`/`sudo` client behavior;
- update engine helper orchestration: phase ordering, injectable privileged
  backend, runtime/user phases, local user/runtime snapshot restore on failure,
  conflict reporting before changes, interrupted-transaction recovery,
  rollback scheduling, pending-boot verification gating, up-to-date repeats,
  and rollback-pending TUI/CLI state handling;
- active theme-state resolution for update regeneration (canonical new path
  plus legacy fallback), regular helper installation and Polkit path matching,
  and visible terminal-sudo authentication fallback;
- LazyVim default Neovim starter and theme-system sync timer, plus installer
  progress-rail/welcome/compact-selection rendering checks and clean Walker
  origin-aware launcher-escape behavior (direct Super+Space closes immediately; menu-origin returns in place to System Control with synchronous provider activation).

## Static gates

```sh
sh -n install.sh
sh -n iso/scripts/build.sh
sh -n iso/live/config/hooks/normal/*.chroot
sh -n iso/live/config/includes.chroot/usr/local/bin/znertia-live-session \
  iso/live/config/includes.chroot/usr/local/bin/znertia-install-live
python3 -m compileall -q installer deploy tests iso/scripts
python3 -m unittest discover -s tests -t . -v
git diff --check
```

Optional when available:

```sh
shellcheck install.sh
```

## Mocked system tests

Installer stage tests use a fake `dpkg-query`, `apt-get`, `systemctl`,
`fc-cache`, and `theme-engine.py` through `tests/installer/fakes.py`. They
assert:

- `dpkg-query` and `apt-get -s` run before any real install;
- privileged commands use an explicit `sudo` argument vector;
- no root command runs outside the allowlist;
- no download happens when a runtime entry is unverifiable;
- a checksum mismatch aborts before extraction;
- failure injection at each stage maps to the documented exit code;
- no live `$HOME` is written and no secret is printed.

The real runtime assets (Walker, Elephant, providers, CaskaydiaCove and
JetBrainsMono Nerd Fonts) were downloaded during development and their SHA-256
digests confirmed against `bootstrap/upstream.toml`. That verification is not
part of the offline unit suite.

## Disposable Debian 13 VM matrix

Real installations must happen in a disposable VM or dedicated spare hardware,
never on the development desktop. The target-disk ISO installer was verified
on 2026-12-20 in QEMU against a disposable 20 GiB virtio disk, booting the ISO
from a hybrid USB mass-storage device under both OVMF UEFI and legacy BIOS
firmware (no physical hardware or host disk was modified). The Stage A-F
`install.sh` matrix below has still not been run in a clean VM. The ISO build
requires Debian 13 host prerequisites and root/`sudo` that are unavailable on
the development desktop, so builds run through the `iso.yml` workflow in a
privileged `debian:trixie` container. Physical-hardware boot and installation
acceptance remains pending on ANTON.

| Case | Expectation | Status |
|---|---|---|
| Debian 13, standard utilities only, no desktop | Install succeeds; reboot reaches a usable Hyprland session | Not run |
| Existing GNOME/KDE/XFCE desktop | Preflight rejects with a clear explanation | Unit-tested only |
| Existing ZNERTIA install | Rerun converges without destructive changes | Unit-tested only |
| Bad signature | Abort before extraction | Public channel not implemented |
| Bad checksum | Abort before extraction | Unit-tested |
| Network lost during download | Abort with a recoverable message | Unit-tested via fakes |
| Rerun after success | No destructive changes, empty package plan | Unit-tested |
| Reboot and graphical login | greetd + gtkgreet, Hyprland, Waybar, Mako, Walker, Elephant, wallpaper, theme, keybindings | Verified in QEMU/OVMF target-disk install for greetd/gtkgreet login, Hyprland, Waybar, and Nord wallpaper, plus configured hostname/timezone/locale and root-password `su` check on tty2; remaining app/keybinding checks and physical hardware pending |
| ISO build in Debian 13 container | `iso/scripts/build.sh` produces non-empty hybrid ISO and SHA-256; `verify-iso.py --check-squashfs` passes | Verified in GitHub Actions run `50620785930` (privileged `debian:trixie` container): MBR/GPT EFI System Partition plus BIOS and UEFI El Torito entries |
| ISO USB boot into installer UI (UEFI + BIOS) | Hybrid USB image boots through both UEFI and legacy BIOS firmware into cage+foot kiosk TUI | Verified in QEMU 2026-12-20 as a USB mass-storage device under OVMF and SeaBIOS: GRUB auto-boot, Plymouth, pure-black TUI, all hardware/offline-payload checks OK; physical hardware pending on ANTON |
| New Btrfs ISO install | Target disk uses `@`, `@home`, `@snapshots`; update helper/policy/timer/state seeded; installed system boots standalone | Implementation/unit-tested; not yet rebuilt into ISO or verified in QEMU (pending final implementation batch) |
| Whole-distro update lifecycle | Fresh ISO install → signed/dev verified update → package/runtime changes → preserved user edit/override → interrupted update recovery → rollback → reboot verification → second check up-to-date | Implemented and unit-tested with fakes/local repos; QEMU acceptance pending on the new ISO. Rollback success must not be reported until boot verification passes |
| Complete offline target-disk install | Explicit disk selection + confirmation installs base/desktop/user/root password/timezone/locale/bootloader and boots independently | Verified in QEMU/OVMF 2026-12-20 on 20 GiB `/dev/vda` from a USB-storage ISO: timezone/keyboard/locale pickers, hostname, full name, user and root password setup, `ERASE /dev/vda` confirmation, install completion, and automatic installed-disk UEFI boot to greetd login and Hyprland desktop; physical hardware pending on ANTON |
| Root filesystem/LUKS/RAID/partitioning/ZRAM | Implemented and unit-tested: root filesystem choice (Btrfs/ext4/ext3/ext2/XFS/f2fs), LUKS2 root encryption, RAID1, cfdisk-style manual partitioning with disk chart/new-ESP formatting, extra users, optional live networking, automatic 2x-RAM zstd ZRAM swap | LVM roots, RAID levels other than 1, and physical-hardware/QEMU boot acceptance for the new features pending |

## Acceptance test

1. Create a fresh Debian 13 VM with Standard system utilities only.
2. Create a normal user with `sudo`.
3. Clone the repository (or, after release, download the public `install.sh`),
   inspect it, and run it as the user.
4. Confirm the preflight summary.
5. Let the installer finish and show a success summary.
6. Reboot.
7. Start the session from the TTY (`Hyprland`) until a display manager is
   configured.
8. Verify Hyprland, Waybar, Mako, Walker, Elephant, wallpaper, theme, and
   keybindings.
9. Run the installer again and compare file hashes, symlink targets, unit
   enablement, package plan, runtime links, theme state, logs, and backups.
10. Confirm the validator reports no missing required dependency.

This Stage A-F `install.sh` acceptance test has **not** been run yet. The
target-disk ISO installer has passed the QEMU live-boot (UEFI and BIOS via
hybrid USB storage), full offline install with user-selected system settings,
and installed-disk automatic boot/login test recorded above, but it has not
been tested on physical hardware (ANTON). Until both acceptance paths are
verified, the product must not be described as physically validated, and the
Stage A-F installer must not be described as fully VM-tested.

## Whole-distro update QEMU acceptance (pending new ISO)

This lifecycle must be run only on a disposable QEMU VM with a disposable
virtual disk, using an ISO built from the approved implementation batch. It
does not touch the host or existing USB media. The current baseline ISO and USB
predate the update filesystem changes and must not be treated as passing this
matrix.

1. Build the ISO from the approved `develop` commit in CI or the Debian 13
   container and verify checksum/ISO structure with `verify-iso.py`.
2. Boot the ISO in QEMU under OVMF (and BIOS smoke where available), perform a
   fresh offline target-disk install, and boot the installed disk standalone.
3. Confirm `/etc/fstab` mounts the `@`, `@home`, and `@snapshots` Btrfs
   subvolumes, `/var/lib/znertia/install.json` records `btrfs`, the ZRAM
   drop-in `/etc/systemd/zram-generator.conf.d/10-znertia.conf` sets
   `zram-size = ram * 2` with zstd/priority 100, and the update
   helper, Polkit policy, rollback verification service/timer, pinned release
   key, seeded `system-state.json`, and migration state are present.
4. From the installed system, run `znertia-update --check` and apply a verified
   update from a test remote/channel that changes declared Debian packages,
   user-local runtime artifacts, and managed user configuration. Confirm the
   helper phases/journal complete and the new revision is recorded.
5. Make a direct edit to a managed override-strategy user file and to a
   system override-strategy file; run another update and confirm both edits are
   preserved as overrides and reported without being silently discarded.
6. Trigger an interrupted update (kill/interrupt during a mutating phase or
   simulate an unfinished journal/partial snapshot) and run recovery. Confirm
   the transaction is marked recovered (not updated), user/system files are
   restored, dpkg is reconciled, and partial snapshots are cleaned up.
7. Apply a further successful update, schedule rollback with
   `znertia-update --rollback`, confirm `rollback-pending-reboot` is reported
   (not success), reboot into the ZNERTIA rollback GRUB entry, and confirm the
   verification timer/service marks the rollback verified only after the clone
   is running. Confirm wrong-entry/degraded boot does not verify.
8. Run `znertia-update --check` again and confirm the rollback state resolves
   and a subsequent check against an unchanged remote revision reports
   `up_to_date` without reapplying changes.
9. Record exact ISO commit, QEMU firmware, kernel/system state, and results in
   this document before proposing promotion of `develop` to `main`.

## Safety

- Never run installer tests against the live desktop.
- Never remove packages or directories to "reset" a test.
- Never commit generated output, state, backups, logs, binaries, fonts, or
  machine-specific profiles.
