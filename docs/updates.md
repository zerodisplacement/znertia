# Updates and rollback

ZNERTIA updates the whole system as one verified, staged transaction: Debian packages, ZNERTIA system files, user-local runtimes, and desktop configuration move together.

## Open the update manager

From the desktop, open **Walker → Updates** or **System Control → Updates**. You can also run:

```sh
znertia-update
```

The update screen shows your current branch and the **Update ZNERTIA** action. Press **Enter** or click **Update ZNERTIA** to hand off to the live update stream. Press **C** to switch between the update branches, **?** for help, and **Q** or **Esc** to quit.

The live stream shows:

- update reconnaissance and what will change
- live privileged helper and package-manager output
- a phase-by-phase progress rail
- package, file, validation, and snapshot statistics
- a persistent transcript log at the end

`znertia-update --tui` opens the framed dashboard view. `znertia-update --check` (and `--json`) performs a read-only check without changing anything.

## Update channels

| Channel | What it tracks | Trust requirement |
| --- | --- | --- |
| `main` | Stable ZNERTIA releases (default) | Exact commit plus a signed annotated `v*` release tag verified with ZNERTIA's pinned release key |
| `develop` | Latest development integration | Allowlisted HTTPS origin and exact commit |

Switching a channel only changes which branch you track. It does not install anything until you run an update. On a fresh 1.0 installation, the selected channel is shown in the update screen.

## What an update does

1. **Checks the channel** and resolves the exact candidate revision.
2. **Stages the source** in a root-owned directory so a mid-update branch change or transient network loss cannot corrupt an already verified update.
3. **Runs declared package changes** through APT. ZNERTIA installs only newly declared packages, never auto-removes your packages or downgrades them, and preserves existing conffiles.
4. **Updates the ZNERTIA system layer** — privileged helper, Polkit policy, update support files, and system configuration tracked in the system manifest.
5. **Updates user-local runtimes and deployed user files** using checked archives and size/checksum verification.
6. **Preserves your files** — your edits under `~/.config`, your overrides under `/overrides/`, themes, wallpapers, fonts, and state are kept. If a change would conflict structurally with a file you edited, the update stops and reports the conflict instead of silently discarding your file.
7. **Runs migrations** — idempotent, versioned repairs to state directories and layout.
8. **Validates the result** — required commands, deployed files, and theme generation must pass before the transaction is finalized.

If a transaction fails or is interrupted, the helper records a phase journal and restores the affected files from the pre-update backup. `znertia-update --recover` retries recovery safely without claiming a failed update succeeded.

## Rollback on Btrfs

On Btrfs installations the installer creates the `@`, `@home`, and `@snapshots` subvolumes so the updater can snapshot the root before an update.

```sh
znertia-update --rollback
```

This schedules a boot into the pre-update snapshot and adds a rollback entry to GRUB. ZNERTIA reports **Rollback pending** until you reboot and the rollback verification service confirms that the restored system booted successfully.

- `/home` is a separate subvolume and user files are restored from the local update snapshot.
- Rollback requires a Btrfs root. Other filesystems use file-level update recovery instead and do not get whole-root package rollback.
- Rollback is refused on encrypted (LUKS) or RAID roots when GRUB cannot read that root directly.

## State and logs

| Path | Contents |
| --- | --- |
| `~/.local/state/znertia/update-state.json` | Selected channel, installed revision, update history, pending rollback |
| `~/.local/state/znertia/backups/update-transactions/` | Local user/runtime file backups |
| `/var/lib/znertia/` | Root-owned update state, staging, transactions, snapshots metadata |
| `/etc/znertia/` | System update configuration |

## Recovery

If an update is interrupted or fails validation, the original files are restored and the next run can continue safely.

```sh
znertia-update --recover
znertia-update --check --json
```

See [Recovery and troubleshooting](recovery.md) for boot and installer recovery. For implementation details, see the [engineering documentation](engineering/README.md).
