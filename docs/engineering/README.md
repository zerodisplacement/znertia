# Engineering documentation

This directory contains implementation, testing, release, and architecture documentation for ZNERTIA engineers and maintainers. User-facing guides live in [`docs/`](../).

## Current release

- **Release:** ZNERTIA 1.0 (`v1.0.0`)
- **Stable branch:** `main`
- **Development branch:** `develop`
- **Final 1.0 ISO source revision:** `2663203` (the 1.0 release commit on `main` includes the same source plus release documentation and metadata updates)
- **ISO:** built from the 1.0 release source via GitHub Actions ISO workflow; distributed from the official website, not attached to GitHub Releases
- **Validation:** automated test suite passing; final ISO installed and exercised on physical amd64 hardware by maintainers; installer smoke flows verified under QEMU/OVMF and QEMU/SeaBIOS (see [Testing](testing.md))

## Documents

| Document | Contents |
| --- | --- |
| [ARCHITECTURE](architecture.md) | System layers, component ownership, dependency direction, path policy |
| [DEPLOYMENT](deployment.md) | Deployment contract, rendering, overrides, backups, system layer |
| [INSTALLER ARCHITECTURE](installer-architecture.md) | Installer stages, bootstrap, offline ISO installer, disk backend |
| [UPDATE SYSTEM](deployment.md#system-updates-and-rollback) | Update transactions, migrations, signed releases, snapshots |
| [RECOVERY](recovery.md) | Installer/update journals, recovery commands, rollback internals |
| [TESTING](testing.md) | Automated test suite, static gates, ISO/VM validation matrix |
| [RELEASES](releases.md) | Promotion workflow, signing, release automation, key custody |
| [BOOTSTRAP](bootstrap.md) | Developer source bootstrap on Debian 13 |
| [RELEASE CHECKLIST](release-checklist.md) | Pre-release verification checklist for future releases |
| [MIGRATION](migration.md) | Historical record of the source import and cutover plan |
| [OWNERSHIP](OWNERSHIP.md) | Path ownership classes and component classification |
| [SOURCE TREE](source-tree.md) | Repository source layout and contribution rules |
| [BRANDING](branding.md) | Wordmark, Plymouth theme and branding assets |
| [LOGIN](login.md) | greetd, cage and the patched one-form gtkgreet |
| [ICONS](icons.md) | Icon registry, renderer and license provenance |
| [ZNERTIA SOFTWARE](znertia-installer.md) | Package manager TUI architecture |

## Contributing

See [CONTRIBUTING.md](../../CONTRIBUTING.md). Pull requests target `develop`; `main` is updated only for releases.

## User documentation

- [README](../../README.md)
- [Installation guide](../install.md)
- [Keybinds and desktop guide](../keybindings.md)
- [Configuration and Setup](../configuration.md)
- [Updates and rollback](../updates.md)
- [Recovery and troubleshooting](../recovery.md)
- [Releases and update channels](../releases.md)
