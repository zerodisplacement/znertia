# Installation guide

This document describes the current installer behavior in this repository.

> **Status:** The installer pipeline is implemented and unit-tested, but a full fresh-install acceptance run on a disposable Debian 13 VM has not been completed in this environment. Do not treat this as a validated public install flow yet.

## Supported target (design target)

The intended first supported target is:

- Debian GNU/Linux 13 (trixie)
- `amd64`
- Debian installer selection: **Standard system utilities only** (no desktop environment)
- A normal non-root user with `sudo`
- Network access during installation

Systems outside this target should be rejected by preflight or handled as unsupported.

## Branch and download model

ZNERTIA's permanent Git branches are **`main`** (official stable product) and
**`develop`** (all development and integration). There are no permanent
`public-launch-prep`, `feature/*`, `release/*`, or replacement branches.

The recommended Debian 13 bootstrap uses `main` by default. A development user
can explicitly choose `develop`. Details:
[`bootstrap.md`](bootstrap.md#stable-and-development-downloads).

## Current install methods

### 1. Local checkout (available now)

This is the current working method from this repository.

```sh
cd /path/to/znertia
sh install.sh --preflight-only
```

Run the full pipeline as a dry-run first:

```sh
python3 -m installer --install --dry-run --verbose
```

Run the actual installation:

```sh
sh install.sh --install
```

### 2. Private authenticated release bootstrap (internal/dev path)

`install.sh` and `bootstrap.sh` contain logic for downloading a verified source artifact from a **private** GitHub release using authenticated access (`gh auth login` or `GH_TOKEN`/`GITHUB_TOKEN` with appropriate repo scope).

This is **not** a public end-user install path. It depends on private repository access and release assets.

### 3. Public bootstrap (planned, not ready)

A public, unauthenticated bootstrap is intentionally not enabled yet. Do not publish public install commands until the signed-manifest + checksum verification flow and release hosting are ready.

## What the installer does (Stages A-F)

| Stage | Purpose | Typical behavior |
|---|---|---|
| A. Preflight | Validate host and target | Checks OS/arch/user/sudo/disk/network/conflicts; read-only. |
| B. System preparation | Install system packages | Uses narrow `sudo apt-get` commands; configures backports when required; deploys Plymouth theme assets when applicable. |
| C. Runtime installation | Install user-local runtimes | Downloads/verifies declared runtime artifacts (Walker, Elephant, providers, fonts) into user-local versioned directories. |
| D. Deployment | Apply ZNERTIA desktop config | Renders/copies/links managed files from `src/` using `deploy/manifest.toml`; backups and rollback on failure. |
| E. First-login/session preparation | Enable user services / login integration | Enables user units; includes graphical-login configuration path (greetd + tuigreet) in code. |
| F. Validation | Verify result | Checks commands, deployment state/drift, and theme validation. |

## Useful commands

```sh
# Read-only checks
sh install.sh --preflight-only
sh install.sh --preflight-only --json

# Show planned stages
python3 -m installer --plan

# Simulate full install
python3 -m installer --install --dry-run --verbose

# Install (local checkout)
sh install.sh --install

# Keep state/logs out of the default user state dir (useful for testing)
python3 -m installer --install --dry-run \
  --state-dir /tmp/znertia-install \
  --log-file /tmp/znertia-install/install.log
```

Notes:

- `--preflight-only` and `--install` are mutually exclusive.
- The installer should be run as a normal user, not root.
- `--dry-run` is the safest way to inspect behavior before a real install.

## What gets installed / managed

### APT packages (system-level, via sudo)
Declared in [`bootstrap/upstream.toml`](../bootstrap/upstream.toml), including Hyprland stack, Waybar/foot/mako/swaybg, desktop utilities, and supporting runtime packages.

### User-local runtimes (verified)
Declared in [`bootstrap/upstream.toml`](../bootstrap/upstream.toml), including:
- Walker
- Elephant
- Elephant provider `.so` files
- CaskaydiaCove Nerd Font

### ZNERTIA-managed desktop files
Declared in [`deploy/manifest.toml`](../deploy/manifest.toml) and sourced from [`src/`](../src/).

## Known limitations (current)

- Full VM acceptance (fresh install, reboot, graphical login/session validation) is **not completed** in this environment.
- Public release/bootstrap channel is **not published** (no signed public manifests/release host).
- `nmrs-tui` and `bluetui` are referenced by desktop components but are not installed by the manifest (see upstream warnings).
- Debian package versions for some components may differ from the originally audited desktop versions.
- `--resume` / `--repair` CLI commands are not implemented. Re-running the installer is the intended convergence path.

## Security and safety notes

- Do not run the installer as root.
- Review the source before running it, especially on a real machine.
- Use a disposable Debian 13 VM for first validation.
- The installer writes logs/state under `~/.local/state/znertia/` by default (or custom `--state-dir`).

## Troubleshooting and support

- Recovery/log locations: [`docs/recovery.md`](recovery.md)
- Test/validation commands: [`docs/testing.md`](testing.md)
- Bug reports and support process: [`../SUPPORT.md`](../SUPPORT.md)
- Security reports: [`../SECURITY.md`](../SECURITY.md)
