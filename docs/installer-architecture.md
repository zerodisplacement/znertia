# Installer architecture

## Status

| Layer | State |
|---|---|
| `install.sh` bootstrap | Implemented for local checkouts; public release retrieval fails closed |
| Installer core (CLI, logging, runner, privileges, journal, lock) | Implemented |
| Stage A - preflight | Implemented with unit tests |
| Stage B - system preparation | Not implemented |
| Stage C - runtime installation | Not implemented |
| Stage D - ZNERTIA deployment | Not implemented |
| Stage E - first-login preparation | Not implemented |
| Stage F - validation and completion | Not implemented |
| Public release channel and signing | Design only |

This build is deliberately read-only. It does not install packages, write system
files, deploy desktop configuration, or start services.

## Entry point

`install.sh` is a small POSIX shell bootstrap:

1. Rejects root execution.
2. Checks for `python3` 3.11 or newer.
3. Accepts `--channel stable|devs`.
4. Runs the Python installer from the checkout when `installer/__main__.py` is
   present.
5. Fails closed when no local installer is present. It does not download or
   execute anything until signed-manifest and checksum verification exist.

The end-user invocation will eventually be:

```sh
curl -fsSLO https://<public-release-host>/install.sh
less install.sh
sh install.sh
```

The download-and-inspect form is documented now so the public instructions are
reviewed before release. No public installer is published yet.

## Package layout

```text
install.sh
installer/
├── __init__.py
├── __main__.py
├── cli.py                  arguments, profiles, logging setup
├── orchestrator.py         stage registry and run boundary
├── state.py                install journal and exclusive lock
├── stages/
│   ├── __init__.py         stage registry; only Stage A is implemented
│   └── preflight.py        Stage A checks and report
├── lib/
│   ├── config.py           profile loading
│   ├── errors.py           typed failures and stable exit codes
│   ├── fs.py               atomic writes
│   ├── hardware.py         read-only host detection
│   ├── log.py              console and persistent log
│   ├── privileges.py       target user and sudo detection
│   └── runner.py           argument-vector subprocess execution
└── profiles/
    └── default.toml        portable policy defaults
```

Deployment tooling is intentionally absent from this milestone. Stage D will
live under `deploy/` and consume the existing `deploy/manifest.toml`.

## Stage contract

Every stage will expose four operations:

```python
class Stage:
    key: str
    requires: tuple[str, ...]

    def check(self, ctx) -> CheckResult: ...
    def plan(self, ctx) -> Plan: ...
    def apply(self, ctx, plan) -> StageResult: ...
    def verify(self, ctx) -> VerificationResult: ...
```

A stage is not complete until `verify()` succeeds and the journal is updated
atomically. Stage A implements `check` and `verify` as a single read-only
evaluation because it makes no changes.

## Sequence and dependency graph

```text
install.sh
  └── A. Preflight (read-only)
        └── B. System preparation (root via sudo)
              └── C. Runtime installation (user)
                    └── D. ZNERTIA deployment (user)
                          └── E. First-login preparation (root + user)
                                └── F. Validation (read-only)
```

Stage gates:

- **A** must pass before any package installation or persistent write.
- **B** must precede **C** because user runtimes need libraries and tools.
- **C** must precede **D** because wrappers, fonts, and icon rendering depend on
  runtime commands.
- **D** must precede **E** because session services refer to deployed units and
  scripts.
- **E** must precede **F**.
- **F** is read-only and produces the final first-login instructions.

`theme-engine.py prepare` is the headless theme operation. Session-dependent
activation (`theme-engine.py set`, `gsettings`, live service restarts) belongs
to a first-login user service, not to Stage D.

## Privilege model

The orchestrator runs as the invoking user. It never runs the whole install as
root.

| Operation | Identity | Mechanism |
|---|---|---|
| Preflight, prompts, release download | User | Normal process |
| APT update/install and dpkg repair | Root | Narrow `sudo` argument vectors |
| `/etc/greetd`, session entries | Root | Staged file plus `sudo install -D` |
| User config, runtimes, fonts, theme engine | Target user | User process |
| User unit enablement | Target user | `systemctl --user` or enablement symlinks |
| Logs and journals | Appropriate owner | Explicit paths only |

Rules:

1. Running as root is accepted only when `SUDO_USER` identifies a non-root
   target account.
2. `sudo` is probed with `sudo -n true`. Preflight never prompts for a password.
3. No root shell, `eval`, or interpolated command string is used.
4. No recursive `chown` of home directories.
5. No root-owned files in user configuration directories.

## Preflight checks

Stage A evaluates:

- target user, uid, home directory, and sudo availability;
- Debian ID and version against the profile;
- architecture against the profile;
- `dpkg --audit` health;
- active APT/dpkg processes and held package locks;
- TCP reachability to the configured Debian mirror;
- free disk and installed memory against policy thresholds;
- conflicting GNOME/KDE/Xfce/Sway/Wayfire/etc. session files;
- presence of a Hyprland Wayland session entry;
- an existing ZNERTIA install journal;
- GPU vendor, backlight devices, and battery presence;
- warnings from privilege detection.

Any `FAIL` makes the preflight fail. Warnings are reported but do not block.
Thresholds are policy values in `installer/profiles/default.toml`; they must be
calibrated in the disposable VM harness before release.

## Journal, lock, and exit codes

Default state paths:

```text
~/.local/state/znertia/install-state.json
~/.local/state/znertia/install.log
~/.local/state/znertia/install.lock
```

The journal is written atomically with mode 0600 and records install ID,
channel, version, stage status, timestamps, warnings, and recovery text. The
lock is an exclusive non-blocking `flock`; it is released automatically if the
process dies. The lock file remains on disk after release to avoid an unlink
race.

The current build does not create a journal because it makes no installation
changes. The journal implementation is present and tested for later stages.

Stable exit codes:

```text
0   success
2   usage error
10  unsupported system
20  preflight failure
30  package management failure
40  integrity or signature failure
50  deployment conflict
60  service or session failure
70  validation failure
80  interrupted
90  rollback failure
```

## Safety invariants

- Preflight is read-only outside the installer's own log.
- No package operation, system file write, or desktop deployment exists in this
  build.
- No downloaded code is executed.
- No credential, token, MAC address, serial number, or telemetry is collected.
- Machine facts are kept out of Git. A future local profile will live at
  `~/.config/znertia/local.toml` and is already ignored.
- The private source repository is never exposed to end users.
