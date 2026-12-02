# Installing ZNERTIA

## Current status

ZNERTIA is **not yet installable on a fresh system**. This repository implements
the installer foundation and Stage A (read-only preflight). Stages B-F, the
public release channel, and the signing pipeline do not exist yet.

Do not advertise or publish installation instructions as a working product
until the Milestone M10 acceptance test passes in a disposable Debian 13 VM.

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

## Trying the current build from a checkout

Run as your normal user, not as root:

```sh
cd /path/to/znertia
sh install.sh --preflight-only
```

Useful forms:

```sh
sh install.sh --preflight-only --json       # machine-readable report
python3 -m installer --plan                 # show stage status
python3 -m installer --preflight-only --verbose
```

The preflight writes only its own log. Use `--state-dir` and `--log-file` to
keep even that out of your user state:

```sh
python3 -m installer --preflight-only \
  --state-dir /tmp/znertia-preflight \
  --log-file /tmp/znertia-preflight/install.log
```

## Expected user journey after release

1. Install Debian 13 with Standard system utilities only.
2. Reboot into the TTY and log in as your normal user.
3. Download `install.sh` from the public release host.
4. Inspect the script with `less install.sh`.
5. Run `sh install.sh` as your user.
6. Review the preflight summary and confirm.
7. Wait for the modular installer to complete and report success or failure.
8. Reboot.
9. Log in at the graphical login prompt and enter the ZNERTIA Hyprland session.

The future public bootstrap will verify a signed channel manifest and the
release artifact checksum before executing anything. It will never require a
GitHub account, GitHub token, or access to the private development repository.

## Channels

Only two channels are planned:

- `stable` — tested releases.
- `devs` — development releases.

There are no `beta`, `nightly`, or `edge` aliases.

## Recovery

See [`recovery.md`](recovery.md) for journals, logs, exit codes, and the planned
resume/rollback commands.

## Requirements for contributors

The installer must remain modular, idempotent, logged, reversible where
practical, and safe to rerun. See [`installer-architecture.md`](installer-architecture.md)
for the module boundaries and [`testing.md`](testing.md) for the required test
gates.
