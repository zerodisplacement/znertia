# Install ZNERTIA on Debian 13

This guide installs the current public **development** version of ZNERTIA on a
fresh minimal **Debian GNU/Linux 13 (trixie)** computer. The installer provisions
packages, verified user-local runtimes, desktop configuration, themes, services,
and graphical login, then validates the result.

> **Validation status:** the installer and bootstrap are covered by isolated
> automated tests. A complete blank-VM install and reboot acceptance run is
> still required before ZNERTIA is declared release-ready. The signed stable
> release channel is separate and has not been published.

## Supported system

- Debian GNU/Linux **13** (`amd64`), not another distribution or Debian release.
- Select **Standard system utilities only** in the Debian installer. Do not
  install another desktop environment.
- A normal, non-root user with a home directory and working `sudo` access.
- Network access to Debian repositories and GitHub.
- At least 10 GiB free disk space and 2048 MiB RAM.

Bootstrap does not partition disks, create users, remove desktop environments,
or modify an existing desktop installation. The canonical preflight rejects
conflicting desktops rather than uninstalling them.

## One-command development install

Log in as your normal user and paste:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/develop/bootstrap.sh | ZNERTIA_GIT_REF=develop sh
```

`wget` belongs to Debian's standard utilities. If curl is installed, the
equivalent command is:

```sh
curl -fsSL https://raw.githubusercontent.com/zerodisplacement/znertia/develop/bootstrap.sh | ZNERTIA_GIT_REF=develop sh
```

No GitHub account, personal access token, or GitHub CLI is required. The script
uses the public source repository. `ZNERTIA_GIT_REF=develop` is required for the
current development install because the stable `main` release has not yet been
published.

## What happens

1. **Host checks** verify Debian 13, a non-root user, and working `sudo`.
2. **Prerequisites** installs only missing bootstrap tools (`git`, `curl`,
   `ca-certificates`, and `python3`) through `sudo apt-get`. `sudo` itself must
   already work; it may ask for your login password.
3. **Source checkout** clones `develop` into `~/.local/share/znertia`, or uses
   `ZNERTIA_SOURCE_DIR` when you set it explicitly.
4. **ZNERTIA installer** prints the ZNERTIA wordmark and runs six stages:
   - **A — Preflight:** OS, architecture, user, sudo, package health, network,
     disk, memory, and desktop-conflict checks.
   - **B — System preparation:** curated Debian packages, including Hyprland,
     desktop services, essential applications, and backports where required.
   - **C — Runtime installation:** SHA-256-verified Walker, Elephant, provider,
     LocalSend, and CaskaydiaCove and JetBrainsMono Nerd Font artifacts.
   - **D — Deployment:** managed configuration, generated themes/icons,
     wallpaper, wrappers, and service files with conflict detection and
     backups.
   - **E — Login preparation:** enables user services and configures greetd,
     cage, and gtkgreet without autologin.
   - **F — Validation:** checks required commands, deployment state, and theme
     output.
5. **Completion verification** confirms that the installer journal reports
   `complete` and prints the diagnostic log location.

## First graphical login

Reboot after the installer succeeds. The configured graphical greeter starts;
sign in as your normal user. No autologin is configured.

A one-shot `znertia-first-login.service` then:

- creates standard XDG user directories without forcing or renaming anything;
- adds only missing Firefox, Nautilus, Evince, and File Roller MIME defaults,
  plus imv as the default browser-free image viewer for PNG, JPEG, GIF, WebP,
  SVG, BMP, TIFF, AVIF, HEIF and other imv-supported image types; existing
  associations and comments are preserved, and the pass reruns on every login
  so existing installs still receive newly added defaults; imv stays hidden
  from Walker because its desktop entry has `NoDisplay=true`;
- applies the initial Nord theme only when no theme was previously selected;
- writes `~/.local/state/znertia/first-login.json` so later logins do no work.

Waybar network and Bluetooth actions use Debian's `nmtui` and `bluetoothctl`.
**Packages** opens the ZNERTIA Software TUI; **Updates** opens ZNERTIA's separate source
update tool. Volume, mute, brightness, and Caps/Num/Scroll Lock changes display the
theme-matched SwayOSD overlay; media keys use `swayosd-client`, and brightness still
uses the logind helper.

## Existing checkout and reruns

From a complete checkout:

```sh
cd /path/to/znertia
./bootstrap.sh
```

An existing checkout is used directly; bootstrap does not silently switch its
branch. A standalone rerun clones or updates only with `git pull --ff-only`.
Before updating it checks the remote, branch, and working tree. Local or
untracked changes are preserved and block the update; bootstrap never resets,
cleans, stashes, force-updates, or discards them.

Development users can select a branch explicitly for a standalone checkout:

```sh
ZNERTIA_GIT_REF=develop sh bootstrap.sh
```

`main` remains the official stable branch. Normal stable installs will use it
only after the stable release is published. There are no permanent feature,
release, or replacement branches.

## Private-repository compatibility mode

Public installation is the default. If a private fork is ever required, an
administrator can opt into the legacy authenticated path with:

```sh
ZNERTIA_PRIVATE=1 ZNERTIA_GIT_REF=develop sh bootstrap.sh
```

That mode additionally requires GitHub CLI authentication (`gh auth login`).
Do not use it for the normal public repository and do not paste tokens into the
script or its arguments.

## What bootstrap does not do

- No disk partitioning, user creation, or desktop-environment removal.
- No global Git identity, credential, SSH-key, or shell-startup changes.
- No `git reset`, `git clean`, `git stash`, rebase, force update, or branch
  switching in an existing checkout.
- No silent replacement of unrelated configuration. Deployment reports
  conflicts and uses backups/rollback for owned writes.
- No automatic reboot, logout, or restart of a running desktop.
- No second installer: bootstrap always calls `sh install.sh --install` from the
  complete checkout.

## ZNERTIA offline installer ISO

The repository also contains a Debian 13 `live-build` ISO in
[`iso/`](../iso/README.md) with the ZNERTIA kiosk disk installer: it discovers
disks read-only, creates a GPT ESP/root layout after explicit
`ERASE <device>` confirmation, installs the complete Debian/ZNERTIA base and
desktop offline, creates the user account, configures graphical login, and
installs GRUB UEFI. See the
[installation guide](install.md#4-znertia-offline-installer-iso).

## Logs and recovery

Default paths:

```text
~/.local/state/znertia/install.log
~/.local/state/znertia/install-state.json
~/.local/state/znertia/install.lock
```

When `XDG_STATE_HOME` is set, the same files are created below that directory.
A failed bootstrap prints the failing step and these locations. Correct the
reported problem and rerun; do not delete a checkout or configuration as a first
recovery step. Deployment conflicts are intentional safety stops, not permission
to force-overwrite user files.

See also:

- [Installation guide](install.md)
- [Installer architecture](installer-architecture.md)
- [Recovery and troubleshooting](recovery.md)
- [Testing and validation](testing.md)
