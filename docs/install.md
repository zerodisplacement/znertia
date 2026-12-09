# Installing ZNERTIA

## Current status

The installer pipeline is implemented end-to-end from a local checkout:

- **Stage A — Preflight:** read-only host and target validation.
- **Stage B — System preparation:** installs the declared Debian packages,
  enabling `trixie-backports` when Hyprland packages require it.
- **Stage C — Runtime installation:** downloads and SHA-256 verifies user-local
  Walker, Elephant, Elephant providers, and the CaskaydiaCove Nerd Font.
- **Stage D — ZNERTIA deployment:** plans and applies `deploy/manifest.toml`
  with conflict detection, backups, atomic writes, ownership state, and
  automatic rollback.
- **Stage E — First-login preparation:** enables deployed systemd user units
  without starting them in the TTY.
- **Stage F — Validation:** checks required commands, re-plans deployment,
  verifies deployed drift, and runs `theme-engine.py validate`.

This has **not** yet been run against a fresh Debian 13 VM in this environment,
and no display manager or autologin is configured. A clean system is expected to
boot to a TTY, where you start Hyprland manually:

```sh
Hyprland
```

Do not advertise this as a bootable, login-managed product until the VM
acceptance test in [`testing.md`](testing.md) passes. The public release channel
and signing pipeline are still design-only; only local-checkout installs are
wired up.

## Target system

The supported target for the first release is:

- Debian GNU/Linux 13 (trixie)
- `amd64`
- Debian installer software selection: **Standard system utilities only**
- No GNOME, KDE, XFCE, or other desktop environment
- A normal non-root user with `sudo`
- Network access during installation

Unsupported systems are rejected with an explanation rather than partially
modified.

## Branch and download model

ZNERTIA's permanent Git branches are **`main`** (official stable product) and
**`develop`** (all development and integration). There are no permanent
`public-launch-prep`, `feature/*`, `release/*`, or replacement branches.

The recommended Debian 13 bootstrap uses `main` by default. A development user
can explicitly choose `develop`. Details:
[`bootstrap.md`](bootstrap.md#stable-and-development-downloads).

## Trying the current build from a checkout

Run as your normal user, not as root. Preflight first:

```sh
cd /path/to/znertia
sh install.sh --preflight-only
```

Then dry-run the full pipeline (no writes):

```sh
python3 -m installer --install --dry-run --verbose
```

Then run the real installation:

```sh
sh install.sh --install
```

Useful forms:

```sh
sh install.sh --preflight-only --json       # machine-readable preflight
python3 -m installer --plan                 # show stage status
python3 -m installer --install --verbose
```

`--preflight-only` and `--install` are mutually exclusive and exit with code `2`
when combined. `--state-dir` and `--log-file` keep installer state and logs out
of your user state:

```sh
python3 -m installer --install --dry-run \
  --state-dir /tmp/znertia-install \
  --log-file /tmp/znertia-install/install.log
```

## What gets installed where

Debian packages (via narrow `sudo apt-get` calls):

- Hyprland, Hyprlock, Hyprsunset, Hyprland GUI utilities, Hyprpolkitagent from
  `trixie-backports`
- Waybar, foot, mako, swaybg, Neovim, and the supporting Wayland/desktop stack
  from Debian `trixie`

User-local, versioned, checksum-verified runtimes:

- `~/.local/share/walker-runtime/<version>` with a `current` symlink
- `~/.local/share/elephant/<version>` with a `current` symlink
- `~/.config/elephant/providers/*.so`
- `~/.local/share/fonts/CaskaydiaCove`
- `~/.local/bin/walker` and `~/.local/bin/elephant` launcher wrappers

Desktop configuration is rendered from `src/` into `~/.config` and `~/.local`.
Unknown files and user modifications are preserved rather than overwritten.

## Expected user journey after release

1. Install Debian 13 with Standard system utilities only.
2. Reboot into the TTY and log in as your normal user.
3. Download `install.sh` from the public release host.
4. Inspect the script with `less install.sh`.
5. Run `sh install.sh` as your user.
6. Review the preflight summary and confirm.
7. Wait for the modular installer to complete and report success or failure.
8. Reboot.
9. Start the session from the TTY with `Hyprland` (no display manager yet).

The future public bootstrap will verify a signed channel manifest and the
release artifact checksum before executing anything. It will never require a
GitHub account, GitHub token, or access to the private development repository.

## Known limitations

- No display manager or autologin: graphical login is not configured.
- VM integration, reboot, and graphical login have not been performed.
- `nmrs-tui` and `bluetui` are referenced by the audited desktop but are not
  installed by the manifest.
- Debian ships older Waybar, foot, mako, and swaybg than the audited desktop;
  the manifest records this version skew as a warning.
- An automated `--resume`/`--repair` command is not implemented. Re-run the
  installer to converge; it is idempotent and backs up before changing files.

## Channels

Only two channels are planned:

- `stable` — tested releases.
- `devs` — development releases.

There are no `beta`, `nightly`, or `edge` aliases.

## Recovery

See [`recovery.md`](recovery.md) for state paths, journals, logs, exit codes, and
what deployment rollback does and does not cover.

## Requirements for contributors

The installer must remain modular, idempotent, logged, reversible where
practical, and safe to rerun. See [`installer-architecture.md`](installer-architecture.md)
for the module boundaries and [`testing.md`](testing.md) for the required test
gates.
