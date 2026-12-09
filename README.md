# ZNERTIA

Cool, Fun & Agentic Debian + Hyprland based Linux.

## Status

This repository is the source of truth for the ZNERTIA desktop implementation.

**Desktop source:** the theme system, Hyprland, Waybar, Walker, Elephant,
System Control, systemd user units, wallpapers, and app integrations are
imported under `src/` with machine-specific values templated. Generated state,
caches, backups, and upstream binaries are not committed.

**Installer stage:** Stages A-F are implemented behind the existing
orchestrator: preflight, Debian package preparation, verified user-local
runtime installation, manifest-driven deployment, user-service enablement, and
read-only validation. The deploy engine supports planning, conflicts, backups,
atomic writes, ownership state, idempotency, verification, and automatic
transaction rollback.

**Not yet release-ready:** the full install has not been run on a disposable
Debian 13 VM in this environment, and no display manager or autologin is
configured yet. A fresh system is expected to boot to a TTY and start Hyprland
manually. Do not present this as a bootable product until the VM acceptance
test in [`docs/testing.md`](docs/testing.md) passes. See
[`docs/installer-architecture.md`](docs/installer-architecture.md).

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

## Platform baseline

- Debian GNU/Linux 13 (trixie), `amd64`
- Hyprland from Debian (backports; currently 0.55.2)
- Wayland session, no display manager assumed
- Python 3.13 for the theme engine and installer
- Debian packages for Waybar, foot, mako, swaybg, and Neovim
- User-local Walker, Elephant, Elephant providers, and CaskaydiaCove Nerd Font

Versions and installation channels are tracked in
[`bootstrap/upstream.toml`](bootstrap/upstream.toml). Runtime artifacts are
declared and verified, not vendored.


## Repository layout

```text
.
├── README.md
├── OWNERSHIP.md
├── install.sh          public bootstrap entry point (local checkout mode)
├── installer/          modular Python installer (Stages A-F)
├── .gitignore
├── bootstrap/          upstream runtimes, APT/Flatpak dependencies
├── deploy/             manifest-driven deployment engine and tooling
├── docs/               architecture, installer, deployment, and migration docs
├── src/                ZNERTIA-owned desktop source and templates
├── tests/              validation and regression tests
└── third_party/        notices and license records for upstream software
```

`src/` holds portable desktop source. Machine-specific values are rendered from
tokens (`{{HOME}}`, `{{LOCALE}}`, `{{KEYBOARD_LAYOUT}}`) at deploy time, so the
repository never contains a live home path.

## Safety rules

- Git is the source of truth, but generated output, state, caches, backups, logs,
  secrets, third-party binaries, and machine-specific configuration are never
  committed.
- Live desktop paths remain unchanged. Deployment renders portable source into
  the existing `~/.config` and `~/.local` locations.
- Files owned by ZNERTIA are deployed as managed copies or managed symlinks.
  Unknown files and user modifications are preserved, not overwritten.
- Deployment must be preflighted, backed up, and reversible.
- System-level infrastructure is out of scope for the initial migration.

See [`OWNERSHIP.md`](OWNERSHIP.md) for the classification rules and
[`deploy/manifest.toml`](deploy/manifest.toml) for the intended path mappings.

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — component model and path policy
- [`docs/installer-architecture.md`](docs/installer-architecture.md) — installer modules, stages, privileges
- [`docs/install.md`](docs/install.md) — current status and target user journey
- [`docs/deployment.md`](docs/deployment.md) — clean install, upgrades, preservation
- [`docs/migration.md`](docs/migration.md) — phased import and cutover plan
- [`docs/releases.md`](docs/releases.md) — channels, signing, and public artifacts
- [`docs/recovery.md`](docs/recovery.md) — journals, logs, exit codes, rollback
- [`docs/testing.md`](docs/testing.md) — automated gates and VM acceptance plan
- [`third_party/NOTICE.md`](third_party/NOTICE.md) — upstream software notices

## License

MIT. See [`LICENSE`](LICENSE).
