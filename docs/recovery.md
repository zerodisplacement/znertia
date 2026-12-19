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

## Reporting a failure

Include:

- the installer exit code;
- the last lines of `~/.local/state/znertia/install.log`;
- `~/.local/state/znertia/install-state.json`, if present;
- the preflight report (`--json` is useful);
- the Debian version and architecture;
- whether another desktop environment was installed.

Do not include passwords, tokens, or private keys.
