<p align="center">
  <img src="src/branding/znertia-wordmark.png" alt="ZNERTIA wordmark" width="720">
</p>

<h3 align="center">A Debian-based Linux desktop built around Hyprland.</h3>

<p align="center">
  Everything you need. One cohesive environment. No unnecessary friction.
</p>

<p align="center">
  <sub>Developed by <strong>ZERO DISPLACEMENT</strong></sub>
</p>

---

## What is ZNERTIA?

**ZNERTIA** is a Linux desktop project by **ZERO DISPLACEMENT**. It brings together a Debian base, the Hyprland Wayland compositor, and a curated set of desktop components, configuration, services, themes, and tooling into one coherent environment.

ZNERTIA is not a generic dotfiles collection. It has its own installer, deployment engine, theme system, desktop integration layer, branding, and documentation. The goal is a desktop that feels intentional: consistent visuals, predictable behavior, and practical workflows without unnecessary setup friction.

### Philosophy

> **Everything you need. One cohesive environment. No unnecessary friction.**

ZNERTIA aims to make the desktop feel assembled as a system, not patched together after installation.

## Branch and download model

ZNERTIA has exactly two permanent Git branches:

- **`main`** — the official stable product. Normal downloads and installations
  use `main`.
- **`develop`** — the only development and integration branch. Contributions,
  fixes, testing, and engineering work happen here.

There are no permanent `public-launch-prep`, `feature/*`, `release/*`, or other
replacement branches. The bootstrap installer uses `main` by default; a
development user can explicitly select `develop`. See
[Bootstrap installation](docs/bootstrap.md#stable-and-development-downloads).

## Project status

**Current state: pre-release, under active development (public development repository).**

ZNERTIA is being prepared for its first public release. The repository contains implemented code and automated tests, but the full end-to-end installation path has not yet been validated on a disposable Debian 13 VM in this environment.

| Area | Status | Notes |
|---|---|---|
| Desktop source (`src/`) | Implemented | Hyprland, Waybar, Walker, Elephant, System Control, theme system, user services, branding, and integration assets are versioned in-repo. |
| Installer core (CLI/orchestrator/state/logging/privileges) | Implemented | Python installer with staged execution, lock, journal, and structured errors. |
| Stage A - Preflight | Implemented, unit-tested | Read-only host/target checks. No VM acceptance run recorded. |
| Stage B - System preparation | Implemented, unit-tested | APT package planning/install with narrow `sudo`; backports handling; Plymouth theme deployment hook. |
| Stage C - Runtime installation | Implemented, unit-tested | Verifies and installs user-local Walker/Elephant/provider/font artifacts from declared upstream sources. |
| Stage D - Deployment | Implemented, unit-tested | Manifest-driven planning/apply with conflict detection, backups, ownership state, and rollback. |
| Stage E - First-login/session preparation | Implemented, unit-tested | Enables user units and configures graphical login (greetd + cage + gtkgreet). |
| Stage F - Validation | Implemented, unit-tested | Command/deployment/theme validation checks. |
| Automated test suite | Passing locally | `665` tests pass (`python3 -m unittest discover -s tests -t .`) on 2026-12-23. |
| Whole-distro system updates | Implemented, unit-tested | Verified staged revisions, phased helper transactions, signed `main` release tags, exact-commit `develop`, declared-only APT policy, preserved overrides/conflicts, migrations, and crash recovery; QEMU lifecycle acceptance pending. |
| Btrfs snapshots and boot rollback | Implemented, unit-tested | New installs use Btrfs `@`/`@home`/`@snapshots`; rollback success requires reboot into the rollback subvolume and verification; QEMU acceptance pending on a new ISO. |
| ISO installer (`iso/`, `installer/tui.py`, `installer/disk/`) | Implemented; GitHub Actions ISO build and VM smoke verification | Debian 13 amd64 UEFI live-build image with a monochrome offline disk installer, automatic GPT partitioning, account creation, full rootfs deployment, GRUB UEFI bootloader, and offline payload. Physical hardware acceptance pending. |
| Fresh Debian 13 VM acceptance | Pending | Not run in this environment. Required before calling the installer release-ready. |
| Public development bootstrap | Implemented on `develop` | Public source clone with no GitHub account required; full fresh-VM acceptance is still pending. |
| Signed stable release channel | Verification/promotion implemented; not published | Pinned release public key, signed `main` tag verification, and fail-closed promotion workflow in `.github/workflows/promote.yml`; stable release still requires owner approval, CI secret, and QEMU acceptance. |

**Important:** ZNERTIA should not be described as production-ready, stable, or publicly installable until the VM acceptance matrix in [`docs/testing.md`](docs/testing.md) passes and the public release checklist in [`docs/public-launch-checklist.md`](docs/public-launch-checklist.md) is complete.

## What ZNERTIA includes

The features below reflect code and manifests present in this repository.

- **Hyprland desktop foundation** - Debian 13 / Wayland session configuration, keybindings, Hyprlock integration, and desktop startup wiring.
- **Curated shell components** - Waybar, Walker, Elephant, foot, mako, swaybg, and supporting desktop utilities declared in the project manifests.
- **Theme system** - Palette-driven theme engine with templates, generated outputs, font selection, wallpaper selection, icon rendering, and rollback-aware state.
- **Neovim** - LazyVim starter defaults seeded into `~/.config/nvim`, backed by a pinned Neovim 0.13.0 user-local runtime; the generated theme-system colorscheme loads automatically and follows desktop theme switches.
- **System Control** - Menu-driven control actions for common desktop tasks (theme/font/wallpaper/style, system actions, status, and utilities) exposed through Walker/Elephant menus. Direct launcher Escape closes immediately; a launcher opened from Walker returns to System Control, and provider switches are serialized in place to avoid stale menu state.
- **Managed deployment** - A deployment manifest maps source files to live user paths with render/copy/link strategies, conflict detection, backups, and idempotent apply behavior.
- **Clear core/config ownership** - ZNERTIA's versioned core, scripts, defaults, and generated theme output live under `~/.local/share/znertia/`. User configuration lives directly in `~/.config/` and is seeded once from the core defaults; existing user files are never overwritten by deployments or updates. Setup opens the actual user `.config` files. See [`docs/configuration.md`](docs/configuration.md).
- **Installer pipeline** - Local-checkout installer (`install.sh` / `python3 -m installer`) with preflight, dry-run, install, logging, state journal, and lock handling.
- **User-local runtime management** - Walker/Elephant/provider/font artifacts are pinned by version and SHA-256 in [`bootstrap/upstream.toml`](bootstrap/upstream.toml).
- **Branding assets** - ZNERTIA wordmark and Plymouth theme source under [`src/branding/`](src/branding/).
- **Whole-distro update system** - Phased transactional updates with verified root staging, signed stable release tags, conservative Debian package policy, system-layer overrides/conflicts, declarative migrations, crash recovery, and Btrfs snapshots with boot-verified rollback. Interactive updates default to a theme-coloured live terminal stream with reconnaissance summary, confirmation, live APT/helper output, phase rail, package/file stats, and a persistent transcript log (`--tui` keeps the framed dashboard). QEMU lifecycle acceptance is pending on a new ISO.
- **ZNERTIA installer ISO** - Debian 13 amd64 UEFI live-build configuration, cage/foot monochrome editorial kiosk installer (borderless canvas, progress rail, compact selection pills, underlined active fields), safe disk backend, selectable root filesystems (Btrfs/ext4/ext3/ext2/XFS/f2fs), non-destructive resize installs, optional LUKS2 root encryption/RAID1/additional users/live networking, automatic ZRAM-only swap (2x physical RAM, zstd), ZNERTIA Plymouth/GRUB branding, update support seeding, and a complete offline payload. See [`iso/README.md`](iso/README.md).

## Visual identity

The repository includes the ZNERTIA wordmark and branding source assets. Desktop screenshots are not included yet.

- Wordmark: [`src/branding/znertia-wordmark.png`](src/branding/znertia-wordmark.png)
- Branding source notes: [`src/branding/README.md`](src/branding/README.md)

> **Screenshots:** Pending. Real screenshots should be captured from a validated Debian 13 VM or reference machine before public launch. No mockup screenshots are used in this repository.

## Installation (current development path)

The public development bootstrap is implemented. A complete blank-VM install and reboot acceptance run is still required before declaring the installer release-ready.

### One-command development install (current)

On a fresh Debian 13 installation with **Standard system utilities only**, log in as your normal user and paste:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/develop/bootstrap.sh | ZNERTIA_GIT_REF=develop sh
```

The bootstrap installs missing prerequisites, clones the public `develop` checkout, shows the ZNERTIA installer, provisions the desktop and graphical login, and validates the result. No GitHub account, token, or GitHub CLI is required. Reboot when it finishes. `wget` is part of Debian's standard utilities; use the equivalent `curl -fsSL <url> | ZNERTIA_GIT_REF=develop sh` command if you prefer curl.

For the normal local-checkout method, see below. Official stable installs will use `main` after the stable release is published; do not use the current development command as a claim of stable-release validation.

### Supported target (design target)

- Debian GNU/Linux 13 (trixie)
- `amd64`
- Standard system utilities (no preinstalled desktop environment)
- A normal non-root user with `sudo`
- Network access during installation

### Local checkout install (current)

Run as a normal user (not root) from a local checkout:

```sh
cd /path/to/znertia
sh install.sh --preflight-only
```

Dry-run:

```sh
python3 -m installer --install --dry-run --verbose
```

Install:

```sh
sh install.sh --install
```

Useful commands:

```sh
sh install.sh --preflight-only --json
python3 -m installer --plan
python3 -m installer --install --verbose
python3 -m installer --install --dry-run --state-dir /tmp/znertia-install --log-file /tmp/znertia-install/install.log
```

For details and limitations, see [`docs/install.md`](docs/install.md).

### ZNERTIA offline installer ISO

The [`iso/`](iso/README.md) tree builds a Debian 13 amd64 UEFI live ISO that
boots directly into a black/white kiosk installer. The installer discovers
whole disks read-only, runs compatibility checks, requires explicit target
selection and an exact `ERASE <device>` confirmation, partitions the disk
automatically (GPT: BIOS boot + 512 MiB EFI System FAT32 + root partition; Btrfs is the default with `@`, `@home`, and `@snapshots` subvolumes, and other root filesystems are selectable), creates
the user account, copies the complete Debian/ZNERTIA base and desktop
filesystem, deploys the ZNERTIA desktop and graphical login offline, and
installs GRUB UEFI with removable fallback. Optional features include
non-destructive resize installs, LUKS2 root encryption, RAID1, additional
users, and live Wi-Fi setup. Swap is always ZRAM-only (twice physical RAM,
zstd, priority 100). No network is required during installation.

The existing installer also exposes direct offline mode:

```sh
python3 -m installer --offline --payload-path /opt/znertia/payload --preflight-only
python3 -m installer --offline --payload-path /opt/znertia/payload --install --dry-run
```

Local build and verification (requires Debian 13, root/`sudo`, and network
access during the build):

```sh
sh iso/scripts/build.sh --check
sh iso/scripts/build.sh --build-dir /tmp/znertia-iso-build --output-dir /tmp/znertia-iso-output
```

The [`.github/workflows/iso.yml`](.github/workflows/iso.yml) workflow builds
the same image in a privileged `debian:trixie` container and uploads the ISO
and SHA-256 checksum as workflow artifacts. It does not publish a release.

**Important limitation:** the installer can erase a selected whole disk using a
fixed automatic GPT layout, format one existing Linux partition on a UEFI
system using that disk's existing EFI System Partition while preserving the
other partitions, or perform a non-destructive resize install into freed space
on a shrinkable Btrfs/ext partition. Root filesystem, LUKS2 root encryption,
RAID1, additional users, and optional live networking are available from the
installer. LVM roots, RAID levels other than RAID1, manual partition sizing
beyond the resize split, and Secure Boot ZNERTIA key signing are not
implemented. Physical hardware boot/install acceptance is still required
before treating the image as release-ready.

### Stable release channel (not yet published)

The development bootstrap above uses the public source repository directly. It is separate from the signed stable release channel. Stable update checks require signed annotated `v*` tags verified with the pinned public key, and the manual promotion workflow is fail-closed. No stable release is published yet: before announcement, the project still needs the QEMU update/rollback acceptance run, owner-approved promotion, and release signing secret configuration. See [`docs/releases.md`](docs/releases.md).

## Documentation

### Getting started
- [Installation guide](docs/install.md)
- [ISO live foundation](iso/README.md)
- [Testing and validation](docs/testing.md)
- [Recovery and troubleshooting](docs/recovery.md)

### Architecture
- [Architecture overview](docs/architecture.md)
- [Configuration and Setup](docs/configuration.md)
- [Installer architecture](docs/installer-architecture.md)
- [Deployment model](docs/deployment.md)
- [Migration plan](docs/migration.md)

### Project operations
- [Releases and distribution model](docs/releases.md)
- [Public launch checklist](docs/public-launch-checklist.md)
- [Ownership model](OWNERSHIP.md)
- [Third-party notices](third_party/NOTICE.md)

### Component references
- [Source tree overview](src/README.md)
- [Theme system](src/theme-system/README.md)
- [System Control](src/system-control/README.md)
- [Branding assets](src/branding/README.md)

## Development

### Prerequisites

- Python 3.11+ (Debian 13 provides Python 3.13)
- `sh` / POSIX shell tools
- Git

### Quick checks

```sh
sh -n install.sh
python3 -m compileall -q installer deploy tests iso/scripts
python3 -m unittest discover -s tests -t . -v
git diff --check
```

### Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development workflow, validation expectations, and contribution guidance.

For security issues, see [SECURITY.md](SECURITY.md). For support and bug reporting, see [SUPPORT.md](SUPPORT.md).

## License and acknowledgements

ZNERTIA source code in this repository is licensed under the MIT License. See [LICENSE](LICENSE).

ZNERTIA depends on and integrates with upstream open-source projects (including Debian packages and third-party runtimes such as Hyprland ecosystem components, Walker, Elephant, and fonts/icons). Upstream software remains under its respective licenses.

- Notices: [third_party/NOTICE.md](third_party/NOTICE.md)
- License records: [third_party/licenses/](third_party/licenses/)

---

Built with intent. Engineered with care.<br>
**ZERO DISPLACEMENT**
