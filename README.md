# ZNERTIA

Cool, Fun & Agentic Debian + Hyprland based Linux.

## Status

This repository is the source of truth for the ZNERTIA desktop implementation.

**Foundation stage:** the repository structure, ownership model, deployment
manifest, and upstream runtime inventory are established here. No live desktop
configuration has been copied into this repository yet. The working desktop on
Dexter remains untouched and operational.

**Installer stage:** the installer bootstrap, core libraries, and Stage A
(read-only preflight) are implemented. Stages B-F, public release retrieval,
and signing are not implemented. The installer is not yet usable on a fresh
system. See [`docs/installer-architecture.md`](docs/installer-architecture.md).

## Platform baseline

- Debian GNU/Linux 13 (trixie)
- Hyprland 0.55.2
- Wayland session, no display manager assumed
- Python 3.13 for the theme engine and installer
- User-local upstream runtimes for Waybar, foot, mako, swaybg, Walker, and
  Elephant
- Neovim and CaskaydiaCove Nerd Font installed outside the repository

Versions and installation channels are tracked in
[`bootstrap/upstream.toml`](bootstrap/upstream.toml). They are declared, not
vendored.

## Repository layout

```text
.
├── README.md
├── OWNERSHIP.md
├── install.sh          public bootstrap entry point (local checkout mode)
├── installer/          modular Python installer and Stage A preflight
├── .gitignore
├── bootstrap/          upstream runtimes, APT/Flatpak dependencies
├── deploy/             manifest-driven deployment design and tooling
├── docs/               architecture, installer, deployment, and migration docs
├── src/                ZNERTIA-owned source, added in later import steps
├── tests/              validation and regression tests
└── third_party/        notices and license records for upstream software
```

`src/` is intentionally empty of desktop configurations at this stage. It will
receive source-only imports in later tasks, after path sanitisation and
ownership review.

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
