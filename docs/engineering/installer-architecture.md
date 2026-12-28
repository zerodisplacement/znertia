# Installer architecture

## Status

| Layer | State |
|---|---|
| `bootstrap.sh` public source bootstrap | Implemented on `main` and `develop`; clones public source without GitHub authentication |
| `install.sh` local/private-release bootstrap | Implemented for local checkouts; private release retrieval fails closed |
| Installer core (CLI, logging, runner, privileges, journal, lock) | Implemented |
| Stage A - preflight | Implemented with unit tests |
| Stage B - system preparation | Implemented (APT simulation, narrow `sudo`, backports) |
| Stage C - runtime installation | Implemented (verified download or verified local offline archives; extraction; versioned runtimes) |
| Stage D - ZNERTIA deployment | Implemented (planning, conflicts, backups, rollback) |
| Stage E - first-login/session preparation | Implemented (enable user units; graphical login config path exists in code) |
| Stage F - validation and completion | Implemented (commands, plan, drift, theme validate) |
| Public release channel and signing | Implemented: stable `main` releases require signed annotated `v*` tags; v1.0.0 and v1.1.0 releases shipped with pinned key verification |
| Graphical login (greetd + cage + gtkgreet) | Implemented; no autologin |
| ISO installer (`iso/`, `installer/tui.py`, `installer/disk/`) | Implemented and validated: final 1.0 ISO built in CI, verified in QEMU/OVMF and QEMU/SeaBIOS, and installed on physical amd64 UEFI hardware |
| Offline payload mode (`--offline`, `--payload-path`) | Implemented and tested |
| Target-disk install (GPT, cfdisk partition target, user, chroot deploy, GRUB UEFI) | Implemented and tested; validated on physical amd64 UEFI hardware and in QEMU/OVMF |
| Whole-distro update/rollback lifecycle | Implemented; transaction, migration, recovery, and signing paths covered by unit/integration tests; update flow exercised on installed systems. Btrfs rollback boot verification requires a Btrfs root |
| Disposable blank Debian 13 VM acceptance (Stage A-F) | Validated during 1.0 release validation |

## Entry point

`bootstrap.sh` is the public bare-Debian entry point. It installs missing
prerequisites, clones the public source repository without GitHub
authentication, and invokes `sh install.sh --install` from the complete
checkout. `main` is the default; `ZNERTIA_GIT_REF=develop` selects the
development branch; `ZNERTIA_PRIVATE=1` retains the optional authenticated
private-repository path.

`install.sh` is a small POSIX shell bootstrap:

1. Rejects root execution.
2. Checks for `python3` 3.11 or newer.
3. Accepts `--channel stable|devs` (and forwards installer options).
4. Runs the Python installer from a local checkout when `installer/__main__.py` is present.
5. Supports a private, authenticated GitHub release download path for internal/pre-release use (requires `gh` auth/token, release asset, and SHA-256 verification before execution).
6. Fails closed for private release downloads without authenticated access or a valid SHA-256 artifact.

Public stable invocation:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/main/bootstrap.sh | sh
```

Development invocation:

```sh
wget -qO- https://raw.githubusercontent.com/zerodisplacement/znertia/develop/bootstrap.sh | ZNERTIA_GIT_REF=develop sh
```

The ISO is distributed from the official website; GitHub releases carry source
snapshots, checksums, signatures, and the public release key.

### Source branch model

`main` is the official stable source branch; `develop` is the only development
and integration branch. `bootstrap.sh` clones/updates `main` by default and
accepts `ZNERTIA_GIT_REF=develop` for explicit development. `install.sh` runs
whichever source checkout it is invoked from; it does not silently switch or
update Git branches. Canonical `--channel stable|devs` selects runtime release
channel and is independent of Git `main` / `develop`. No permanent
`public-launch-prep`, `feature/*`, `release/*`, or replacement branch exists.

## Package layout

```text
install.sh
installer/
├── __init__.py
├── __main__.py
├── cli.py                  arguments, profiles, logging setup
├── orchestrator.py         A-F stage execution, journal, lock, dry-run
├── state.py                install journal and exclusive lock
├── stages/
│   ├── __init__.py         stage registry for A-F
│   ├── preflight.py        Stage A checks and report
│   ├── system.py           Stage B package simulation/install/backports
│   ├── runtime.py          Stage C verified user-local runtimes and fonts
│   ├── deploy.py           Stage D adapter over the deploy engine
│   ├── login.py            Stage E user unit enablement
│   └── validate.py         Stage F commands, plan, drift, theme validation
├── lib/
│   ├── config.py           profile loading
│   ├── errors.py           typed failures and stable exit codes
│   ├── fs.py               atomic writes
│   ├── hardware.py         read-only host detection
│   ├── log.py              console and persistent log
│   ├── offline_apt.py      isolated temporary APT environment for the payload
│   ├── payload.py          offline payload discovery and validation
│   ├── privileges.py       target user and sudo detection
│   ├── runner.py           argument-vector subprocess execution
│   └── upstream.py         bootstrap/upstream.toml parsing and validation
└── profiles/
    └── default.toml        portable policy defaults

deploy/
├── manifest.py             deploy/manifest.toml parsing
├── render.py               token resolution and template rendering
├── plan.py                 planning, conflicts, runtime wildcards
├── engine.py               atomic apply, backups, ownership state, rollback
├── local.py                ~/.config/znertia/local.toml overrides
├── update.py               whole-distro update manager and helper orchestration
├── transaction.py          phase-aware journal and recovery planning
├── packages.py             declared-only APT/dpkg policy and reconciliation
├── system_layer.py         system-manifest drift/conflict/override engine
├── migrations.py           declarative versioned migrations with markers
├── signing.py              pinned-key signed release tag verification
├── fetch.py                verified exact-revision root staging
├── snapshots.py            Btrfs snapshots and boot-verified rollback
├── privileged.py           pkexec/sudo helper client and JSON boundary
├── helper.py               fixed-verb privileged update helper implementation
├── system-manifest.toml    root-owned system-layer file/tree declarations
└── keys/release-signing-key.asc  pinned public release verification key

system/
├── polkit-1/actions/org.znertia.update.policy
├── systemd/znertia-rollback-verify.service
├── systemd/znertia-rollback-verify.timer
├── apt/sources.list
├── apt/preferences.d/znertia-backports
└── znertia-update-policy.conf

migrations/
└── 0001-update-state-directories.toml
```

## Stage contract

Stages are plain modules with a `run_*` function that returns a typed report.
The orchestrator owns ordering, the lock, and the journal; stages do not start or
finish the journal themselves.

```python
run_preflight(...) -> PreflightReport
run_system(...)    -> SystemReport
run_runtime(...)   -> RuntimeReport
run_deploy(...)    -> DeployReport
run_login(...)     -> LoginReport
run_validation(...) -> ValidationReport
```

A stage is complete only after its work succeeds and its report is journaled
atomically. Stage A and Stage F are read-only. Stage D applies through the deploy
engine, which rolls the transaction back if any write fails.

Stage E currently enables deployed user units and also triggers a best-effort
graphical-login configuration helper (greetd + cage + gtkgreet) from the orchestrator.
That graphical-login path is implemented in code but must still be validated by
VM acceptance tests.

## Sequence and dependency graph

```text
install.sh
  └── A. Preflight (read-only)
        └── B. System preparation (root via narrow sudo)
              └── C. Runtime installation (user)
                    └── D. ZNERTIA deployment (user)
                          └── E. First-login preparation (user)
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

## Runtime installation model

`bootstrap/upstream.toml` is the single inventory. Stage B reads the `[apt]`
section; Stage C reads `[[runtime]]` and `[[font]]`.

- Every runtime or font entry must declare both a source URL and a SHA-256
  digest. Placeholder checksums are valid TOML but make the entry
  unverifiable.
- If any needed entry is unverifiable, Stage C fails closed **before any
  download**. It never fetches unverifiable code.
- Downloads are written to a `.part` file, hashed while streaming, and renamed
  only after the digest matches.
- Archives are extracted into a staging directory with path-traversal checks,
  then moved atomically into a versioned directory.
- `single-binary` runtimes are renamed to their command name and marked
  executable. `provider` artifacts are installed as `.so` files with mode
  `0644`. `binary-release` runtimes use `bin/<command>`.
- Font bundles are extracted under `~/.local/share/fonts` and `fc-cache -f`
  runs once.
- A rerun detects the installed version directory and `current` link and skips
  the download.

## Package preparation model

- Stage B checks each declared package with `dpkg-query` before doing anything.
- If a package is pending and `[apt.backports]` is declared, it installs one
  idempotent source file at `/etc/apt/sources.list.d/znertia-backports.list`
  using `sudo install -m 0644`. It refuses to rewrite an existing file that does
  not enable the required suite.
- Package metadata is refreshed, the install is simulated with
  `apt-get -s`, and only then is the real install run.
- Success is verified per package with `dpkg-query`; a claimed success with a
  missing package is a `PackageError`.

## Deployment model

Stage D resolves tokens from the target home, environment, and
`~/.config/znertia/local.toml`, then hands the plan to `deploy/engine.py`.

- Sources, generated output, links, and service operations are planned first.
- Unknown live files that would be overwritten are conflicts (exit `50`) unless
  the path is already owned in `deploy-state.json`.
- Every changed file is backed up under the state directory before it is
  replaced.
- Writes are atomic (temporary file in the same directory, then `os.replace`).
- Ownership state records what ZNERTIA created so a later upgrade can tell its
  own files from user files.
- If an apply fails, the engine restores the backup set and reports a rollback
  failure (exit `90`) if restoration also fails.

## Offline payload mode

`--offline` and `--payload-path PATH` let the existing installer use the
payload carried by the ZNERTIA ISO instead of the network. `--payload-path`
without `--offline` is a usage error (exit `2`); the default payload root is
`/opt/znertia/payload`.

```text
/opt/znertia/payload/
├── repo/       flat APT repository (Packages, Release, .deb archives)
└── runtime/    SHA-256 verified runtime/font archives
```

- **Preflight (Stage A):** skips the TCP network probe, reports `network` as
  skipped, and validates repo metadata, required manifest package names, and
  required runtime archive presence with an `offline-payload` check.
- **System preparation (Stage B):** validates the payload and uses a temporary
  isolated APT environment (`installer/lib/offline_apt.py`) whose only source
  is `deb [trusted=yes] file://<payload>/repo ./`. It does not edit
  `/etc/apt/sources.list.d` or refresh host package lists. A flat repository
  has no suite origin, so no `-t trixie-backports` target release is passed;
  package names are still limited to the pinned manifest. Dry-run never uses
  `sudo` and cleans up the temporary APT environment.
- **Runtime installation (Stage C):** verifies all pending local archives
  against their pinned SHA-256 before extracting any of them, and never
  downloads. Missing archives or checksum mismatches fail closed.
- **Live ISO integration:** a boot-time oneshot runs the existing
  `run_runtime` and `run_deploy` functions from the staged source at
  `/usr/share/znertia` as the live user before `greetd`, enabling deployed user
  units for `default.target` without requiring a user systemd bus.

The offline mode still provisions the running Debian 13 system only. It does
not add disk partitioning, base OS installation, or bootloader stages.

## Target-disk installer

The bootable ISO launches `installer/tui.py` in a `cage` + `foot` kiosk
terminal as the live user. The UI is pure black/white curses with the ANSI
Shadow wordmark and drives a separate privileged backend over stdin/stdout:

- `installer/disk/devices.py` — read-only sysfs/mountinfo/swap whole-disk and
  partition discovery with model, size, filesystem/partition type, device,
  removable/read-only state, ESP detection, mount/swap/holder detection and
  ineligibility reasons.
- `installer/disk/plan.py` — explicit disk/partition identity, fixed GPT
  whole-disk layout or UEFI partition target with existing/new ESP
  (`format_esp`), root filesystem validation (the current kiosk UI selects
  Btrfs only), optional LUKS2 root encryption, RAID1
  membership validation, extra-user validation, account validation, exact
  `ERASE <device>` confirmation, and plan serialization (secrets omitted from
  public dict/repr).
- `installer/disk/cli.py` — root backend (`znertia-disk-install`), with the
  plan/password read from stdin and progress emitted as structured lines.
- Installer presentation: a borderless monochrome editorial canvas. The header
  carries the current step and a thin filled progress rail; selection uses
  compact inverted pills where a menu needs a strong state and underlined
  active fields/inputs for editing; the welcome and completion screens center
  the wordmark with restrained rules and generous spacing. No decorative box
  borders or full-width white bars are drawn. Storage selection offers two
  modes: whole-disk automatic GPT, or a cfdisk editor (`fdisk` live package)
  followed by a disk-layout chart/review and root-partition choice; the final
  confirmation repeats the layout chart and system summary. The install
  progress screen uses the fixed eight-phase backend plan, so the numerator
  counts completed phases and the denominator stays constant instead of
  renumbering as steps arrive. All screens remain responsive down to the
  54×20 kiosk minimum and keep keyboard, mouse, and screen-reader free
  plain-text output.
- `installer/disk/install.py` — destructive whole-disk stages (`wipefs`,
  `sgdisk`, `partprobe`, FAT32 ESP + chosen root filesystem; Btrfs gets
  `@`/`@home`/`@snapshots`), partition-mode stages (format selected root and
  format a new/unformatted ESP when `format_esp` is set; existing ESPs are
  preserved), legacy explicit resize-plan stages
  (`e2fsck`/`resize2fs` or Btrfs resize then `parted`/`sgdisk`),
  optional MD RAID1 and LUKS2 layers, mount each filesystem explicitly, copy
  the live filesystem with `rsync`, write fstab/identity/locale/keymap/
  crypttab/zram config and accounts, run extra-user desktop deployments,
  bind-mount `/dev`, `/proc`, `/sys` and the offline payload, run the existing
  target-user runtime+deploy stages and Stage E graphical-login helper in a
  chroot, install update support files, regenerate initramfs, install GRUB UEFI
  (normal, no-NVRAM fallback, removable fallback, optional BIOS), run
  grub-mkconfig, sync and unmount. Mounts are cleaned up on failure.
- `installer/disk/system_config.py`, `installer/lib/zram.py`, and
  `target_setup.py`/`target_system.py` — target root configuration (including
  ZRAM-only swap at 2x physical RAM, zstd, priority 100), target identity
  metadata, and chroot deployment helpers.
- `installer/disk/update_support.py` — applies `deploy/system-manifest.toml` to
  the mounted target root (regular helper executable, Polkit policy, rollback
  service/timer, APT sources/policy, `/usr/share/znertia` tree) and seeds
  `/var/lib/znertia/system-state.json` so later updates can distinguish user
  edits from upstream changes. Only paths below the mounted target root are
  touched.

The backend refuses read-only, mounted, held, undersized, missing, or changed
disks and invalid/missing confirmations before running any destructive
command. Tests use injectable executors and synthetic sysfs/target trees; no
test touches a real block device.

## Update support and boot rollback installation

The target-disk backend requires the update-support assets in the live source
tree (`/usr/share/znertia`) and calls `install_update_support()` after the
chrooted user deployment. This installs:

- `/usr/libexec/znertia-update-helper` (regular executable copied from the
  verified revision's helper script so Polkit matches its exact exec path);
- `/usr/share/polkit-1/actions/org.znertia.update.policy`;
- `/etc/systemd/system/znertia-rollback-verify.service` and
  `znertia-rollback-verify.timer`;
- `/etc/apt/sources.list`, `/etc/apt/preferences.d/znertia-backports`, and
  `/etc/znertia/update-policy.conf`;
- `/usr/share/znertia` (the versioned deployment/update source tree);
- `/var/lib/znertia/system-state.json` baseline hashes and the initial
  declarative migration state directories.

Installed systems use Btrfs subvolumes `@`, `@home`, and `@snapshots`; the
backend still accepts other root filesystem names from explicit plans, which use a plain root and are
recorded in `/var/lib/znertia/install.json`, where the updater disables
snapshot/rollback and degrades to file-level recovery. Scheduled rollbacks on
Btrfs clone a read-only snapshot into `@snapshots/znertia-rollback-<id>`,
update the clone's fstab, add a GRUB entry, and enable
`znertia-rollback-verify.timer`. On the next boot the timer runs the
verification service after boot completion. Rollback success is only recorded
after `verify-boot` confirms the running subvolume and healthy system state.
See [`deployment.md`](deployment.md) and [`recovery.md`](recovery.md).

## Privilege model

The orchestrator runs as the invoking user. It never runs the whole install as
root.

| Operation | Identity | Mechanism |
|---|---|---|
| Preflight, prompts, release download | User | Normal process |
| APT update/install and dpkg repair | Root | Narrow `sudo` argument vectors (installer) or fixed helper verbs |
| Whole-distro update, snapshots, boot rollback | Root | `/usr/libexec/znertia-update-helper` via Polkit `pkexec` (or terminal `sudo` fallback) |
| Backports source file | Root | `sudo install -m 0644` |
| User config, runtimes, fonts, theme engine | Target user | User process |
| User unit enablement | Target user | `systemctl --user` |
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
~/.local/state/znertia/deploy-state.json
~/.local/state/znertia/deploy.lock
~/.local/state/znertia/backups/
```

The journal is written atomically with mode 0600 and records install ID,
channel, version, stage status, timestamps, warnings, and recovery text. The
lock is an exclusive non-blocking `flock`; it is released automatically if the
process dies. The lock file remains on disk after release to avoid an unlink
race.

`run_install` creates the journal, records each stage as `planned`, `complete`,
`failed`, or `skipped`, and finishes with an overall result. `--dry-run` journals
the plan without writing system or home files.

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
- Package operations only run after a simulation and use narrow `sudo` vectors.
- No unverifiable download is fetched or executed.
- No credential, token, MAC address, serial number, or telemetry is collected.
- Machine facts are kept out of Git. Local overrides live at
  `~/.config/znertia/local.toml` and are ignored.
- The private source repository is never exposed to end users.
