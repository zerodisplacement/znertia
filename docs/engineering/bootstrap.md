# Developer bootstrap on Debian 13

> **Developer / contributor path.** Public ZNERTIA installations use the live ISO — see the [installation guide](../install.md). This guide installs ZNERTIA onto an existing Debian 13 system from source. The bootstrap installs missing prerequisites, fetches the ZNERTIA source, runs the installer, and verifies the result.

The ISO installs completely offline; the bootstrap path needs network access to Debian repositories and GitHub.

## Supported system

- Debian GNU/Linux **13** (`trixie`), `amd64`
- Select **Standard system utilities only** in the Debian installer — do not install another desktop environment
- A normal, non-root user with a home directory and working `sudo` access
- Network access to Debian repositories and GitHub
- At least 10 GiB free disk space and 2048 MiB RAM

The bootstrap does not partition disks, create users, remove desktop environments, or modify an existing desktop installation. Preflight rejects conflicting desktops rather than uninstalling them.

## One-command install

Log in as your normal user and run:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/main/bootstrap.sh | sh
```

`wget` is part of Debian's standard utilities. If `curl` is installed:

```sh
curl -fsSL https://raw.githubusercontent.com/zerodisplacement/znertia/main/bootstrap.sh | sh
```

No GitHub account, token, or GitHub CLI is required. The default branch is `main`.

To install the development branch instead:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/develop/bootstrap.sh | ZNERTIA_GIT_REF=develop sh
```

## What happens

1. **Host checks** verify Debian 13, a normal user, and working `sudo`.
2. **Prerequisites** installs only missing tools (`git`, `curl`, `ca-certificates`, and `python3`) through `sudo apt-get`.
3. **Source checkout** clones ZNERTIA into `~/.local/share/znertia`, or uses `ZNERTIA_SOURCE_DIR` when set.
4. **ZNERTIA installer** runs these stages:
   - **A — Preflight:** OS, architecture, user, sudo, package health, network, disk, memory, and conflicting-desktop checks.
   - **B — System preparation:** curated Debian packages including Hyprland, desktop services, essential applications, and backports where required.
   - **C — Runtime installation:** SHA-256-verified Walker, Elephant, provider, LocalSend, and CaskaydiaCove and JetBrainsMono Nerd Font artifacts.
   - **D — Deployment:** managed configuration, generated themes and icons, wallpapers, wrappers, and service files with conflict detection and backups.
   - **E — Login preparation:** enables user services and configures graphical login with greetd, cage, and gtkgreet. No autologin is configured.
   - **F — Validation:** checks required commands, deployment state, and theme output.
5. **Completion verification** confirms the installer journal reports `complete` and prints the log location.

## First graphical login

Reboot after the installer succeeds and sign in at the ZNERTIA greeter.

A first-login service then:

- creates standard XDG user directories without forcing or renaming existing folders;
- adds missing application associations for Firefox, Nautilus, Evince, File Roller, and `imv` for common image formats, preserving existing choices;
- applies the Nord theme only when no theme was selected previously;
- records completion in `~/.local/state/znertia/first-login.json`.

## Configuration and updates

Your desktop configuration lives under `~/.config`. ZNERTIA's managed core lives under `~/.local/share/znertia`. Existing user files are never overwritten by deployment or updates.

Open **Walker → System Update** or run `znertia-update` to check for and apply whole-system updates. See [Configuration and Setup](../configuration.md) and [Updates and rollback](../updates.md).

## Existing checkout and reruns

From a complete checkout:

```sh
cd /path/to/znertia
sh bootstrap.sh
```

An existing checkout is used directly; bootstrap does not silently switch its branch. A standalone rerun clones or updates only with `git pull --ff-only`. Before updating it checks the remote branch and working tree. Local or untracked changes are preserved and block the update — bootstrap never resets, cleans, stashes, force-updates, or discards them.

Select a branch explicitly for a standalone checkout:

```sh
ZNERTIA_GIT_REF=develop sh bootstrap.sh
```

## What bootstrap does not do

- No disk partitioning, user creation, or desktop-environment removal.
- No global Git identity, credential, SSH-key, or shell-startup changes.
- No `git reset`, `git clean`, `git stash`, rebase, force update, or branch switching in an existing checkout.
- No silent replacement of unrelated configuration. Deployment reports conflicts and uses backups and rollback for owned writes.
- No automatic reboot, logout, or restart of a running desktop.
- No second installer: bootstrap always calls `sh install.sh --install` from the complete checkout.

## Logs and recovery

Default paths:

```text
~/.local/state/znertia/install.log
~/.local/state/znertia/install-state.json
~/.local/state/znertia/install.lock
```

When `XDG_STATE_HOME` is set, the same files are created below that directory. A failed bootstrap prints the failing step and these locations. Correct the reported problem and rerun; do not delete a checkout or configuration as a first recovery step. Deployment conflicts are intentional safety stops, not permission to force-overwrite user files.

See also:

- [Installation guide](../install.md)
- [Configuration and Setup](../configuration.md)
- [Recovery and troubleshooting](../recovery.md)
- [Engineering documentation](README.md)
