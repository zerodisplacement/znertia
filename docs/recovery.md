# Recovery


> Status: Recovery behavior described here reflects implemented installer/deploy behavior where noted. VM-validated recovery procedures are still limited.
## Current build

Stages A-F are implemented. Preflight and validation are read-only; Stages B,
C, D, and E make changes, each idempotent and reversible at the deployment
layer. Inspect the journal and log after any failure:

```sh
cat ~/.local/state/znertia/install-state.json
tail -n 100 ~/.local/state/znertia/install.log
```

To inspect without changing anything:

```sh
sh install.sh --preflight-only --verbose
python3 -m installer --install --dry-run --verbose
```

## Paths

| Path | Contents |
|---|---|
| `~/.local/state/znertia/install.log` | Persistent installer log |
| `~/.local/state/znertia/install-state.json` | Install journal for the current run |
| `~/.local/state/znertia/install.lock` | Exclusive installer lock |
| `~/.local/state/znertia/deploy-state.json` | Ownership and hash state for deployed files |
| `~/.local/state/znertia/deploy.lock` | Exclusive deployment lock |
| `~/.local/state/znertia/backups/` | Per-deployment backups of changed files |

Override the installer paths with `--state-dir` and `--log-file`.

## Lock handling

The installer lock is an exclusive non-blocking `flock`. The kernel releases it
automatically when the owning process exits or crashes. The lock file itself is
left on disk intentionally; an empty or stale-looking file is not proof of an
active install.

If a lock error persists, confirm no installer or package operation is running
before removing anything. Never delete a lock while another process owns it.

## Exit codes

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

Stage mapping:

- Stage B failures -> `30`.
- Stage C unresolved checksums, bad downloads, or unsafe archives -> `40`.
- Stage D conflicts -> `50`; missing/unrenderable sources or malformed local
  profile -> `40`; generator/apply failures -> `70`; failed restoration -> `90`.
- Stage E unit enablement failures -> `60`.
- Stage F missing commands, drift, or theme validation failure -> `70`.

## What deployment rollback does

The deploy engine snapshots every file and symlink it is about to change under
`~/.local/state/znertia/backups/`. If an apply step fails, it restores that
backup set before returning. Rollback covers:

- user configuration files and symlinks it changed in this transaction;
- generated theme output that was replaced;
- user unit files it deployed.

It does **not** remove Debian packages (Stage B), user-local runtime
directories (Stage C), or font bundles. Those are additive and a rerun
converges them. Removing packages automatically can break a running system.

## Interrupted installs

Stages and the deploy engine are idempotent. Re-run the installer to converge:

```sh
sh install.sh --install
```

A rerun:

1. acquires the lock;
2. writes a fresh journal entry for the run;
3. re-checks installed packages and skips them;
4. reuses already-installed runtime versions and `current` links;
5. re-plans deployment, treating its own recorded files as owned and unknown
   files as conflicts;
6. re-enables user units idempotently;
7. re-validates commands, deployment, and theme output.

Only installer-owned staging paths (`*.znertia-new`, download cache) are
eligible for cleanup. A live directory is never deleted to force a clean state.

## Planned recovery commands

These are design placeholders and do not exist yet:

```sh
sh install.sh --resume       # continue an interrupted install
sh install.sh --repair       # revalidate completed stages, then continue
sh install.sh --rollback     # restore the last stand-alone deployment transaction
```

The deploy engine already performs automatic rollback on a failed apply; a
user-invoked `--rollback` command is not wired to the CLI.

## System update recovery and rollback

Whole-distro updates use a separate journal, state, and snapshot system from
the user installer above. They are implemented and unit-tested; the full QEMU
update/rollback lifecycle acceptance run is still pending (see
[`testing.md`](testing.md)).

| Path | Contents |
|---|---|
| `/var/lib/znertia/update-transaction.json` | Active phase-aware root update journal |
| `/var/lib/znertia/transactions/` | Archived/owned transaction journals and snapshots |
| `/var/lib/znertia/install.json` | Installed channel/revision metadata and filesystem layout |
| `/var/lib/znertia/system-state.json` | Baseline hashes for root-owned managed files |
| `/var/lib/znertia/overrides/` | Preserved direct edits to `override`-strategy system files |
| `/var/lib/znertia/conflicts/` | Preserved originals for blocked `structural` conflicts |
| `/var/lib/znertia/migrations.json` | Applied migration markers and checksums |
| `/var/lib/znertia/rollback-request.json` | Pending/verified boot rollback request |
| `/var/lib/znertia/rollback-history.json` | Verified rollback history |
| `/var/lib/znertia/staging/<revision>/` | Root-owned verified target revision checkout |
| `~/.local/state/znertia/update-state.json` | User-side update state, history, pending rollback |
| `~/.local/state/znertia/update-transaction.json` | Local user-snapshot recovery marker |
| `~/.local/state/znertia/backups/update-transactions/` | Pre-update user file snapshots |

Recovery behavior:

- `znertia-update --recover` (or the TUI recovery path) restores local user
  files from the interrupted transaction snapshot and asks the privileged
  helper to run phase-aware recovery.
- An interrupted package phase runs `dpkg --configure -a` and safe dependency
  repair, then checks `dpkg --audit`. APT changes are not atomic and installed
  package versions are not rolled back in-process.
- Interrupted system/migration phases restore captured system files; migration
  markers are retained and idempotent migrations retry on the next update.
- An unfinished/partial Btrfs snapshot is deleted only if it is owned by that
  interrupted transaction.
- If recovery fails, the transaction marker and snapshots are kept and state is
  `recovery-needed`; fix the reported cause and run recovery again before
  retrying the update.
- `znertia-update --check` reports that an update failed and whether a boot
  rollback snapshot is required; it never records the interrupted update as
  successful.

Boot rollback is deliberately two-stage:

1. Scheduling rollback (`znertia-update --rollback` or the TUI) clones the
   selected snapshot to an owned writable subvolume, installs a GRUB rollback
   entry/default, enables the verification timer, and reports
   `rollback-pending-reboot`. Reboot into that entry.
2. On the next boot, `znertia-rollback-verify.timer` runs after boot completion
   and invokes `znertia-update-helper verify-boot`. Verification requires the
   running kernel command line and `/etc/fstab` to use the rollback clone and
   the system state to be `running`. Only then is the rollback marked verified
   in state/history. If you boot the wrong entry or the system is degraded,
   rollback remains pending and is not reported as successful.

`znertia-update --check` can also be run after rebooting to trigger/retrieve
verification status. `znertia-update-helper status` shows the helper journal,
Btrfs availability, snapshots, and rollback request without root changes when
called through the normal privileged path.

## Reporting a failure

Include:

- the installer exit code;
- the last lines of `~/.local/state/znertia/install.log`;
- `~/.local/state/znertia/install-state.json`, if present;
- the preflight report (`--json` is useful);
- the Debian version and architecture;
- whether another desktop environment was installed.

Do not include passwords, tokens, or private keys.
