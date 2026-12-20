# ZNERTIA ISO and installer

This directory contains the Debian 13 (trixie) amd64 live USB/ISO image built
with Debian `live-build`, the ZNERTIA full-screen offline installer, and the
offline payload used to install a complete independent ZNERTIA system.

The machine-readable capability and limitation manifest is
[`manifest.toml`](manifest.toml); it is the source of truth for what this
build does and does not do.

## What works

- Debian 13 (trixie) amd64 UEFI live ISO built with `live-build`
  (`iso-hybrid`, GRUB EFI, Plymouth `znertia` splash, ZNERTIA GRUB theme).
- Live user `znertia` (default live-config password `live`). On boot,
  `greetd` starts a kiosk `cage` + `foot` session running the monochrome
  ZNERTIA installer UI. "Try live desktop" hands off to the Hyprland live
  session.
- A boot-time oneshot (`znertia-live-setup.service`) runs before `greetd` as
  the live user and invokes the existing installer stages:
  - Stage C `run_runtime` installs SHA-256 verified Walker, Elephant,
    providers, and the CaskaydiaCove font from the ISO payload;
  - Stage D `run_deploy` renders and deploys the ZNERTIA Hyprland desktop from
    `/usr/share/znertia`.
  It enables the deployed user units for `default.target` without requiring a
  user systemd bus. If setup fails, the session wrapper falls back to a
  minimal static Hyprland configuration.
- An offline payload at `/opt/znertia/payload`:
  - `repo/`: flat APT repository built from the live image's own APT cache
    (all resolved runtime packages, including backports, plus `Packages` and
    `Release` metadata from the chroot hook);
  - `runtime/`: pre-fetched, SHA-256 verified runtime/font archives from
    `bootstrap/upstream.toml`.
- The existing installer accepts `--offline` and `--payload-path`:
  - offline preflight skips the network probe and validates the payload;
  - offline system preparation uses an isolated temporary APT configuration
    whose only source is the local `file:` flat repository — it does not edit
    `/etc/apt/sources.list.d` or refresh host package lists;
  - offline runtime installation verifies every pending local archive against
    its pinned SHA-256 before extracting anything and never downloads.
- `/usr/local/bin/znertia-install-live` invokes the existing installer with
  the offline payload. It runs a read-only preflight by default, never adds
  `--install` on its own, and states clearly that no target-disk installation
  exists.

## What this is not (current limitations)

- **It is not a disk installer.** The existing installer provisions the
  running Debian 13 system only. There is no target-disk selection,
  partitioning/formatting, base OS copy/installation, bootloader installation,
  Secure Boot key signing, or reboot-into-installed-system flow.
- `znertia-install-live --install` explicitly provisions the running live
  system (the overlay); a reboot discards it. It is not a disk install.
- No disk operations are performed by the build, live setup, or installer
  tests. Do not run installer tests against a machine with attached disks.
- Secure Boot support is live-build's best-effort shim/GRUB package path; no
  ZNERTIA signing key is implemented.
- A real ISO build, boot, and desktop acceptance run has not been performed in
  the local development environment that lacks `live-build`/root build tools.
  The GitHub Actions workflow builds and verifies the image manually; boot and
  installer acceptance still require a disposable UEFI VM.

## Layout

```text
iso/
├── manifest.toml                         capabilities/limitations manifest
├── live/
│   ├── auto/config                       live-build configuration
│   ├── packages-live.list                live-only package set
│   └── config/
│       ├── bootloaders/grub-pc/          ZNERTIA GRUB splash and theme
│       ├── hooks/normal/
│       │   ├── 0200-znertia-backports.chroot
│       │   ├── 0300-znertia-offline-payload.chroot
│       │   ├── 0400-znertia-live-branding.chroot
│       │   └── 0500-znertia-live-services.chroot
│       └── includes.chroot/
│           ├── etc/greetd/config.toml
│           ├── etc/live/config.conf.d/010-znertia.conf
│           ├── etc/systemd/system/znertia-live-setup.service
│           ├── usr/local/bin/znertia-installer-session
│           ├── usr/local/bin/znertia-live-setup
│           ├── usr/local/bin/znertia-live-session
│           ├── usr/local/bin/znertia-install-live
│           └── usr/share/znertia-live/hyprland-fallback.conf
└── scripts/
    ├── build.sh                          isolated local/CI build driver
    ├── render-package-lists.py           upstream manifest -> package list
    ├── fetch-runtime-payload.py          verified runtime archive fetch/cache
    └── verify-iso.py                     checksum + xorriso structure check
```

## Local build

Requirements: Debian 13 (trixie) amd64, root (or `sudo`), network access
during the build, `ca-certificates` (for HTTPS downloads), and the packages
reported by `--check`:

```sh
sh iso/scripts/build.sh --check
```

Build into external directories (never inside the source tree):

```sh
sh iso/scripts/build.sh \
  --build-dir /tmp/znertia-iso-build \
  --output-dir /tmp/znertia-iso-output
```

Artifacts:

```text
/tmp/znertia-iso-output/znertia-amd64.hybrid.iso
/tmp/znertia-iso-output/znertia-amd64.hybrid.iso.sha256
```

The build script refuses to use or clean non-empty directories outside the
source tree unless they carry its own sentinel, and `--clean` removes only the
managed external build/output directories:

```sh
sh iso/scripts/build.sh \
  --build-dir /tmp/znertia-iso-build \
  --output-dir /tmp/znertia-iso-output \
  --clean
```

`SOURCE_DATE_EPOCH` defaults to the checked-out commit timestamp for
reproducible timestamps; set it explicitly to override.

## GitHub Actions

[`.github/workflows/iso.yml`](../.github/workflows/iso.yml) is manually
triggered (`workflow_dispatch`). It runs in a `debian:trixie` container,
installs matching build prerequisites, runs the same `iso/scripts/build.sh`
used locally, verifies the ISO and SHA-256 checksum, and uploads both as
workflow artifacts. It never publishes a release or pushes to `main`.

## Live use and recovery

Boot the ISO in UEFI mode. The ZNERTIA installer appears in a black/white
kiosk terminal. Follow Welcome -> Checks -> Target disk -> Account -> final
`ERASE <device>` confirmation -> progress -> completion/reboot. Select "Try
ZNERTIA live desktop" to enter Hyprland without installing.

Installer logs are written on the live system under
`~/.local/state/znertia/installer-ui.log`; the installed target also gets
`/var/log/znertia-install.log`. Log out of the live session to reach the
`agreety` recovery login on the live console. Re-running `znertia-live-setup`
as the live user retries the runtime/deploy stages after a transient failure.

For direct offline CLI checks on the live system:

```sh
znertia-install-live --preflight-only
znertia-install-live --preflight-only --json
```

## Safety

- Never partition, format, or modify attached disks during build or tests.
- The ISO never auto-installs onto a host or target disk.
- Preserve the existing `bootstrap.sh` path and installer stages; the ISO
  embeds the existing installer rather than a second framework.
