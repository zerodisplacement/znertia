# Support

## Project status

ZNERTIA is pre-release. Support channels may change as the project approaches public launch.

## Where to get help

### Installation / usage questions
- Open a GitHub issue (once public issue tracking is enabled for the repository) with clear reproduction details.
- Include logs and system information (see below), but redact secrets.

### Bug reports
Please include:

- ZNERTIA commit/branch (`git rev-parse --short HEAD`)
- Debian version (`/etc/os-release`)
- Architecture (`uname -m`)
- Install command used
- Relevant logs from `~/.local/state/znertia/install.log`
- Relevant state from `~/.local/state/znertia/install-state.json` (redact sensitive paths if needed)

### Feature requests
Open a feature request describing:

- The problem you are trying to solve
- Proposed behavior
- Why it fits ZNERTIA's scope
- Alternatives considered

### Security issues
Do **not** use public issues for vulnerabilities. See [SECURITY.md](SECURITY.md).

## What this project cannot support

- Unsupported operating systems or non-Debian 13 targets (until officially supported)
- Custom forks with undocumented installer/deploy modifications
- Running pre-release installers on production machines

## Maintainer note

Before public launch, maintainers should confirm which GitHub features (Issues/Discussions) are enabled and update this document with the canonical support path.
