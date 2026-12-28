# Updates

ZNERTIA can update itself from the desktop. You do not need to use a terminal.

## Update your system

1. Press `Super + Alt + Space` to open **System Control**.
2. Choose **Updates**.
3. Press **Update ZNERTIA** (or `Enter`) and let it finish.

The update screen shows what it is checking and changing as it goes.

## What an update does

- Checks your selected branch for a newer ZNERTIA revision.
- Updates Debian packages, ZNERTIA files, and desktop improvements together.
- Keeps your files in `~/.config` and your overrides. Seed defaults can be refreshed, but your edits are never overwritten.
- Reports conflicts instead of silently replacing your work.
- Finishes with a summary of what changed.

## Update branches

| Branch | What it tracks |
| --- | --- |
| `main` | Stable releases — recommended for normal use |
| `develop` | Latest development changes — for testing new work |

You can switch branches with `C` on the update screen. Changing the branch only changes which branch you follow; nothing is installed until you press **Update ZNERTIA**.

## Terminal commands

The updater also has a small command-line interface:

```sh
znertia-update --check          # read-only check
znertia-update --apply --confirmed
znertia-update --recover        # recover an interrupted update
znertia-update --rollback       # restore the last recorded snapshot (Btrfs)
```

## If an update has a problem

- Look for the message naming the file or conflict. Your file was preserved; merge or move your change, then run **Updates** again.
- If an update was interrupted, run **Updates** again or use `znertia-update --recover`.
- On Btrfs installs you can roll back to a pre-update snapshot from the boot menu or with `znertia-update --rollback`.

For more help, see [Recovery and troubleshooting](recovery.md) or open an issue on GitHub.
