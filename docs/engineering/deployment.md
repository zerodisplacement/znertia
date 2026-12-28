# Deployment architecture

## Configuration-home resolution

Deployment uses `znertia_config_core.config_home_dir`, the same resolver as
Setup, validation, override discovery/composition, and override creation. An
unset or empty `XDG_CONFIG_HOME` selects `~/.config`. A non-empty value must be
an absolute, NUL-free path; relative or invalid values fail closed. No legacy
tree is checked, merged, or migrated. See
[`configuration.md`](../configuration.md#authoritative-configuration-home-resolution).

The shared result is `<config-home>`. In `deploy/manifest.toml`, `~/.config`
and `~/.config/...` destinations map to `<config-home>` and
`<config-home>/...`. `{{CONFIG_HOME}}` render tokens receive the same resolved
value. Overrides are read only from `<config-home>/znertia/overrides`; machine
tokens come from `<config-home>/znertia/local.toml` unless `--local-path` or
the caller explicitly supplies another location. `~/...` destinations outside
`~/.config` remain relative to `$HOME`. No deployment operation creates,
writes, deletes, backs up, or rolls back the override tree.

## Principles

1. **Preserve the working desktop.** A failed deploy must be recoverable without
   reinstalling the OS.
2. **Own only what is declared.** The manifest defines owned paths and classes.
   Unknown files are conflicts.
3. **Generate before linking.** Theme output must exist and validate before any
   live symlink is created or repaired.
4. **Never overwrite user state.** Theme, font, wallpaper, caches, logs, and
   backups survive upgrades.
5. **Keep runtime artifacts out of Git.** Upstream binaries and fonts are
   fetched, checksummed, and licensed separately.
6. **Dry-run first.** Every destructive operation has a preflight and a
   reversible backup.

Editable configuration is deployed into the canonical tree at
`<config-home>/znertia/config`. The live `<config-home>/hypr/hyprland.conf` is
a rendered shim over the modular Hyprland entrypoint, and the Walker `Setup`
menus are generated from the validated
`<config-home>/znertia/config/index.json`. See
[`configuration.md`](../configuration.md) before adding indexed files.

## Ownership classes at deploy time

| Class | Operation |
| --- | --- |
| `source` | Render tokens, compose the user override, copy atomically |
| `generated` | Run the owning generator; never copy from Git |
| `link` | Verify target, then create or repair symlink |
| `state` | Preserve in place; never delete on upgrade |
| `runtime` | Fetch versioned artifact, verify checksum, switch `current` symlink |
| `local` | Preserve in place; per-file overrides are composed into `source` files, never deployed themselves |
| `ignore` | Do not inspect, copy, or modify |

The full mapping is in [`../deploy/manifest.toml`](../../deploy/manifest.toml).

## Copy versus symlink

| Component type | Strategy | Reason |
| --- | --- | --- |
| Theme-generated CSS/config | Symlink into `generated/` | Regeneration is picked up by running applications |
| Generated Elephant menus | Symlink into `generated/` | Menus are derived from registries |
| `hyprland.conf`, `waybar/config.jsonc`, `walker/config.toml` | Rendered managed copy | Avoid making the live desktop depend on a checkout path |
| Handwritten menus and System Control scripts | Managed copy | Preserve actions, submenus, and local edits |
| Installer and theme engine source | Managed copy | Code must be versioned, not symlinked to a working tree |
| Upstream binaries, fonts, provider `.so` | Versioned runtime with `current` link | Atomic upgrades and clear provenance |
| State, logs, caches, backups | Preserve in place | Rollback and user continuity |

## Clean install

1. Verify GitHub authentication and repository privacy.
2. Clone the repository.
3. Load machine-local render tokens from `<config-home>/znertia/local.toml`.
4. Resolve dependencies from [`../bootstrap/upstream.toml`](../../bootstrap/upstream.toml).
5. Fetch missing runtime artifacts into versioned directories and verify
   checksums.
6. Render portable templates into a temporary staging directory.
7. Compose user overrides from `<config-home>/znertia/overrides/` using the
   strategy declared in the validated Setup index.
8. Run preflight:
   - confirm required commands exist;
   - confirm destination ownership;
   - detect unknown conflicts;
   - reject malformed overrides;
   - confirm symlink targets will exist.
9. Back up every file that will change.
10. Deploy source-managed files atomically.
11. Run the theme generator.
12. Create or repair live symlinks.
13. Install wrappers and user units.
14. `systemctl --user daemon-reload`.
15. Enable required units (no live starts during a TTY install).
16. Restart only affected units when re-running in a live session.
17. Run the verification suite.

## Upgrade

1. Fetch and check out the target revision.
2. Compare the previous deploy manifest with the new manifest.
3. Preflight ownership and conflicts.
4. Validate overrides and compose defaults plus overrides.
5. Back up changed files.
6. Preserve state, local overlays, user themes, and user wallpapers.
7. Deploy changed source files only.
8. Regenerate derived output.
9. Repair symlinks.
10. Restart affected services.
11. Verify.
12. Roll back automatically on failure where possible.

### Configuration upgrades

Repository defaults may change on each release. An existing user override is
not rewritten or removed. For `hyprland-append`, current shipped defaults are
composed with the unchanged appended fragment on every plan; for `json-merge`,
the unchanged user object continues to merge; for `toml-replace` and
`text-replace`, an existing whole-file user override continues to replace the
shipped file. With no override, changed shipped defaults flow through. Unknown
files, invalid overrides for known files, and user data outside ZNERTIA's owned
live paths are preserved. Invalid known overrides or unsafe symlinks block
unsafe deployment rather than being repaired or discarded. Repeated plans and
upgrades are deterministic for the same defaults, overrides, render tokens, and
ownership state.

### Rollback safety

A failed run restores only live paths this run changed, from backups taken
before those changes, and restores prior deployment state. Paths created by
this run are removed only when they were absent before it. No user override or
unknown file is backed up, overwritten, restored, deleted, or chmodded.
Rollback never touches the override tree. It cannot undo independent user edits
or data the user changed separately; a rollback failure is reported rather than
deleting anything to force convergence.

## Dependency handling

- APT runtime packages and user-local runtimes are declared separately in
  `bootstrap/upstream.toml`.
- Build/test-only packages are not runtime dependencies.
- Waybar, foot, mako, and swaybg come from Debian packages on a clean system;
  Walker, Elephant, Elephant providers, Neovim, LocalSend runtime, Satty,
  bluetui, nmrs-tui, and the CaskaydiaCove and JetBrainsMono Nerd Fonts are
  user-local pinned runtimes. Neovim is not installed from Debian at all: the
  managed `~/.local/bin/nvim` wrapper shadows any system copy and resolves to
  the verified runtime (currently 0.13.0).
- User-local runtimes are versioned in place:
  `~/.local/share/walker-runtime/<version>`,
  `~/.local/share/elephant/<version>`, and
  `~/.config/elephant/providers/*.so`, each with the declared `current` link
  where applicable. Stage C installs them; Stage D never fetches.
- The installer must not run as root. Privileged package operations use a
  separate, narrow `sudo` argument vector.

## User customisation

- Machine render tokens live in `<config-home>/znertia/local.toml` and are
  ignored by Git.
- Per-file configuration overrides live in `<config-home>/znertia/overrides/`
  and are composed with versioned defaults at plan time. Deployment never
  writes, deletes, or backs up this tree. Malformed overrides, invalid or
  dangling symlinks, symlinked components, unsafe paths, and symlinked roots
  abort the deploy before any file is written. Unknown regular user files are
  preserved. See [`configuration.md`](../configuration.md).
- User overlays live under `~/.local/share/znertia/overlays/`.
- User-added themes and wallpapers under the theme tree are preserved.
- Custom utilities in `~/.local/bin` are detected as unowned conflicts and are
  never overwritten silently.
- Font and icon registry additions are merged rather than replaced.

## Verification gates

A deploy is not complete until:

- `theme-engine.py validate` succeeds;
- generated output exists;
- every expected symlink points to an existing target;
- required commands resolve;
- user services are active or explicitly reported as optional;
- no unowned path was overwritten;
- the pre-deploy backup set is recorded.

## Desktop deployment rollback

Desktop deployment rollback consists of:

1. Restoring the pre-deploy backup set.
2. Running `theme-engine.py rollback` where applicable.
3. Restoring the previous runtime `current` links.
4. Re-enabling and restarting the affected user services.
5. Re-running validation.

The deploy tool must never delete a backup before the post-deploy verification
passes.

## Desktop deployment rollback versus system update rollback

The automatic per-file rollback above protects relative to one desktop
deployment transaction. It does not roll back Debian packages, Python/helper
updates, or a whole-distro update. Whole-distro updates use the phased
transaction, privileged helper, and (on Btrfs installs) boot-integrated
snapshot rollback described below.

## Whole-distro system updates

`deploy/update.py` (`UpdateEngine`) implements the user-facing update manager
used by `znertia-update` and the System Control **Updates** entry. On an
installed system (`/var/lib/znertia/install.json` present) it coordinates with
the privileged helper; the local-file-only path remains available for explicit
legacy/local tests and checkouts without installed metadata.

Interactive `znertia-update` defaults to the terminal-native live stream
(`znertia_update_live.py`): framed reconnaissance summary and confirmation,
theme-palette phase rail, live helper/APT/dpkg output streamed through
`HelperClient`, final package/file/validation/snapshot statistics, and a plain
transcript under `~/.local/state/znertia/logs/update-<stamp>.log`. Foot-launched
updates set `ZNERTIA_UPDATE_HOLD=1` so the terminal waits for Enter before
closing. `--tui` selects the framed curses dashboard, which also shows the
newest progress lines live. The helper keeps stdout reserved for one JSON
document; progress flows as `PROGRESS|...` lines on stderr, read by the client
while the helper runs.

Update phases always run in this order:

1. **preflight** — resolve the target revision and compute the system-layer
   plan before changing anything; structural conflicts and invalid overrides
   stop here.
2. **confirmation** — explicit user confirmation.
3. **authorization** — Polkit `pkexec` preferred, non-interactive then terminal
   `sudo` fallback.
4. **snapshot** — read-only Btrfs root snapshot when available, plus local user
   file/state snapshots before user writes.
5. **packages** — declared Debian package reconciliation and APT refresh.
6. **system** — update helper, Polkit policy, systemd units, APT sources/policy,
   and the versioned `/usr/share/znertia` tree.
7. **runtime** — verified user-local runtime/font artifacts from the target
   revision.
8. **user** — managed desktop files, generated output, and symlinks through the
   existing deploy engine, preserving user overrides and conflicts.
9. **migrations** — declarative, versioned, idempotent system migrations.
10. **validation** — helper-side system validation plus existing desktop
    validation.
11. **services** — restart only services affected by changed system files and
    present in the plan.
12. **finalize** — archive the transaction journal and record the installed
    revision in `/var/lib/znertia/install.json` and update history.

`develop` updates are verified by HTTPS origin plus exact commit SHA. `main`
updates additionally require a signed annotated `v*` release tag verified with
the pinned key in `deploy/keys/release-signing-key.asc` (see
[`releases.md`](releases.md)).

## Privileged helper trust boundary

The update helper is `/usr/libexec/znertia-update-helper` (installed as a
regular root-owned executable from `src/system-control/bin/znertia-update-helper`
via the system manifest) and exposes fixed verbs only: `status`, `snapshot`,
`packages`, `system`, `begin-phase`, `complete-phase`, `migrate`, `validate`,
`services`, `finalize`, `rollback`, `recover`, and `verify-boot`. It requires
root (exit `77` otherwise) and is invoked through Polkit or terminal `sudo`
(with an explicit visible credential refresh before captured JSON calls); it
returns JSON on stdout and `PROGRESS|...` lines on stderr. The helper is a
regular file rather than a symlink so pkexec's canonical path matches the
Polkit `org.freedesktop.policykit.exec.path` annotation exactly.

- The helper never executes commands or migration scripts from the target
  checkout. Migrations are declarative TOML with a fixed action set.
- It resolves and fetches the exact target revision into root-owned staging
  under `/var/lib/znertia/staging/<revision>`, verifies the commit and channel
  policy, strips VCS metadata/caches, and works only from that verified tree.
- A user-writable checkout is never trusted for root-side operations.
- The local `znertia-update` process owns user/runtime phases and local user
  snapshots; `begin-phase`/`complete-phase` record those boundaries in the
  root journal so recovery knows what to restore.

## System-layer ownership and conflicts

`deploy/system-manifest.toml` declares the root-owned files and trees managed by
the updater. The previous deployed hashes are stored in
`/var/lib/znertia/system-state.json` and seeded at install time so the first
update can distinguish user edits from upstream changes.

| Strategy | Direct-edit behavior |
|---|---|
| `override` | Preserve the edited file under `/var/lib/znertia/overrides/<path>` as an override, report it, then update the managed file |
| `structural` | Treat a direct edit as a conflict: preserve the original, save a copy under `/var/lib/znertia/conflicts/<timestamp>/`, write nothing, and stop the update before packages/system changes |
| `package` | Back up differing managed package-tree files under `/var/lib/znertia/backups/system/<timestamp>/`, then update them with every change reported |

No force mode exists. Every conflict is reported with the live path, reason, and
saved copy path.

## Debian package policy

`deploy/packages.py` enforces a conservative, non-destructive APT policy:

- only packages newly declared in the target revision's
  `bootstrap/upstream.toml` (`[apt] runtime` and `[apt.backports]`) are
  installed; optional packages remain opt-in and are never installed
  automatically;
- user-installed packages are never removed: no `autoremove`, no
  `dist-upgrade`, no remove/purge verbs, `--no-remove`, and
  `APT::Get::Remove=false`;
- packages are never downgraded on channel switches
  (`APT::Get::allow-downgrades=false`, no `--allow-downgrades`);
- conffile prompts keep existing configuration files (`--force-confdef`,
  `--force-confold`) in noninteractive mode;
- security/updates are refreshed with `apt-get update` and `apt-get upgrade`;
- packages declared under `[apt.backports]` are installed only with an explicit
  `-t trixie-backports`.

APT/dpkg are **not** atomic. If the package phase fails or is interrupted,
recovery runs `dpkg --configure -a` and a safe dependency repair (`apt-get -f
install -y --no-install-recommends --no-remove ...`) without removing packages,
then audits dpkg again. Installed package versions are not silently rolled back
in-process; a full package-version rollback uses the Btrfs boot rollback flow
and is reported successful only after boot verification.

## Transaction journal and interrupted-update recovery

The root journal is `/var/lib/znertia/update-transaction.json`; every phase
transition is written atomically and fsynced before phase work starts. Finished
or failed journals are archived under `/var/lib/znertia/transactions/`. The
local updater keeps user state and history in
`~/.local/state/znertia/update-state.json` and a local recovery marker in
`~/.local/state/znertia/update-transaction.json`.

Recovery is phase-aware (`deploy/transaction.py: recovery_plan`):

- an entered but incomplete snapshot deletes the partial Btrfs snapshot;
- any entered package phase triggers explicit dpkg/APT reconciliation and marks
  that complete package rollback requires the boot-rollback snapshot;
- an entered system/migration phase restores captured system-file snapshots;
  idempotent migration markers are kept and unfinished migrations retry;
- an entered runtime/user/validation/services phase restores the local user
  snapshot before retrying;
- the transaction is marked recovered and never reported as a successful
  update.

The update manager runs recovery automatically before checking or applying, and
`znertia-update --recover` runs it explicitly. If recovery itself fails, the
journal and snapshots are retained and the state reports `recovery-needed` so
the user can fix the cause and retry rather than losing the record.

## Declarative migrations

Migrations live under `migrations/` in the target revision as versioned TOML
files. The helper supports only `ensure_dir`, `write_file`, and `ensure_symlink`
actions with safe absolute/relative path checks. Each migration has a checksum;
successful application records its marker in
`/var/lib/znertia/migrations.json`. Migrations are idempotent, applied in order,
and an already-applied migration whose definition/checksum changed is rejected
(history is immutable; add a new migration id instead).

## Boot-integrated Btrfs rollback

ZNERTIA installs use a Btrfs root with `@`, `@home`, and `@snapshots`
subvolumes; `/etc/fstab` mounts each explicitly. Other selectable root
Backend plan support for other filesystems (ext4/ext3/ext2/XFS/f2fs) uses a
plain root without snapshot subvolumes; the current kiosk installer always
selects Btrfs. The installer records the root filesystem, encryption mode, and
RAID level in `/var/lib/znertia/install.json`; the updater requires a Btrfs
root for snapshot/boot rollback and reports a clear unsupported-filesystem
error on other roots while retaining config-level snapshots, user-file
restore, and transaction recovery. Each Btrfs update takes a read-only
snapshot of the root subvolume under `/.snapshots/` before package/system
changes. Swap is ZRAM-only (twice physical RAM, zstd, priority 100); no swap
partition is created.

Scheduling a rollback (`znertia-update --rollback` or helper `rollback`) is not
a completed rollback:

1. It clones the selected read-only snapshot to a writable subvolume
   `@snapshots/znertia-rollback-<id>` and rewrites the clone's `/etc/fstab` root
   entry to point at that clone.
2. It installs a GRUB menu entry and drop-in default selecting the clone, and
   enables `znertia-rollback-verify.timer` for the next boot.
3. It records a `pending` request in `/var/lib/znertia/rollback-request.json` and
   reports `rollback-pending-reboot`; the restored system is **not** reported as
   successful yet.
4. After the next boot, the timer triggers
   `znertia-rollback-verify.service` once boot has completed (rather than
   blocking the boot transaction while systemd is still `starting`).
5. `verify_boot()` requires `/proc/cmdline` to use the rollback clone subvolume,
   the running `/etc/fstab` to match it, the clone directory to exist, and
   `systemctl is-system-running` to report `running`. Only then is the request
   marked `verified`, recorded in `/var/lib/znertia/rollback-history.json`, and
   reported as a successful rollback. The verified clone stays the default boot
   entry; the old root subvolume is left intact as an archive.

If the wrong entry boots, fstab does not match, or the system is degraded,
verification fails, the request remains pending, and the update manager reports
`rollback_pending` rather than success. User files restored from the pre-update
snapshot are handled by the local updater; `/home` is a separate Btrfs subvolume
and is not included in the root rollback snapshot.
