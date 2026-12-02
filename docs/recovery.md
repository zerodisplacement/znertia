# Recovery

## Current build

The current build is read-only. Recovery consists of inspecting the preflight
report and log; no system state can be damaged by running it.

```sh
sh install.sh --preflight-only --verbose
```

## Paths

| Path | Contents |
|---|---|
| `~/.local/state/znertia/install.log` | Persistent installer log |
| `~/.local/state/znertia/install-state.json` | Install journal (created by future stages) |
| `~/.local/state/znertia/install.lock` | Exclusive installer lock |
| `/var/log/znertia/install.log` | Future root-side log |
| `/var/lib/znertia/install-state.json` | Future root-side journal |
| `/var/backups/znertia/<install-id>/` | Future root-side backups |

Override the user paths with `--state-dir` and `--log-file`.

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

## Planned recovery commands

These are design placeholders and do not work in this build:

```sh
sh install.sh --resume       # continue an interrupted install
sh install.sh --repair       # revalidate completed stages, then continue
sh install.sh --rollback     # restore the last deployment transaction
sh install.sh --preflight-only
```

## What rollback will and will not do

Rollback will cover:

- user configuration files and symlinks;
- runtime `current` links;
- user and system unit files;
- login/session files;
- theme state through `theme-engine.py rollback`;
- generated theme output where it is safe to regenerate.

Rollback will **not** automatically remove Debian packages. Removing packages
can break a running system. The installer will record the package delta and
print a reviewed removal command instead.

## Interrupted installs

Future stages must be idempotent. A rerun will:

1. acquire the lock;
2. load the journal;
3. verify each completed stage;
4. resume at the first incomplete or failed stage;
5. never delete a live directory to force a clean state.

Only installer-owned staging directories are eligible for cleanup.

## Reporting a failure

Include:

- the installer exit code;
- the last lines of `~/.local/state/znertia/install.log`;
- the journal, if present;
- the preflight report (`--json` is useful);
- the Debian version and architecture;
- whether another desktop environment was installed.

Do not include passwords, tokens, or private keys.
