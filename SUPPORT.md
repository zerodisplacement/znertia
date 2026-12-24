# Support

## Where to get help

ZNERTIA 1.0 is a stable release. Support and bug reports use [GitHub Issues](https://github.com/zerodisplacement/znertia/issues).

Before opening an issue, check the documentation:

- [Installation guide](docs/install.md)
- [Bootstrap on Debian 13](docs/bootstrap.md)
- [Configuration and Setup](docs/configuration.md)
- [Updates and rollback](docs/updates.md)
- [Recovery and troubleshooting](docs/recovery.md)

## Reporting a bug

Please include:

- ZNERTIA release version or tag, and update channel (`main` or `develop`)
- Debian version (`cat /etc/os-release`) and architecture (`uname -m`)
- Whether you installed from the ISO or the bootstrap path
- Steps to reproduce the problem
- Relevant logs:
  - `~/.local/state/znertia/install.log`
  - `~/.local/state/znertia/update-state.json` (redact anything sensitive)
  - `systemctl --failed` and `systemctl --user --failed` output for session issues
- Redact passwords, tokens, private keys, and personal data.

Use the bug report issue template so the required details are included.

## Feature requests

Open an issue describing the problem you want solved, the behaviour you expect, which part of the desktop it affects, and any alternatives you considered.

## Security issues

Do **not** report vulnerabilities in public issues. Follow the private process in [SECURITY.md](SECURITY.md).

## What support cannot cover

- Non-Debian or non-amd64 systems (ZNERTIA targets Debian 13 `trixie` `amd64`)
- Third-party modifications that break the deployment contract or replace ZNERTIA's managed core
- Recovering data that was erased without a backup
- Hardware-specific firmware or kernel issues outside the ZNERTIA desktop stack

## Contributing fixes

Pull requests against `develop` are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
