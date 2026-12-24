# Updates

Keep ZNERTIA up to date from the desktop — no terminal commands are needed.

## Update your system

1. Press `Super + Alt + Space` to open the **main menu** (System Control).
2. Choose **Updates**.
3. Press **Update ZNERTIA** (or **Enter**) and let the update finish.

The update screen shows what is happening live as it checks for changes and updates the system.

## What an update does

- Checks for a newer version of ZNERTIA on your selected branch.
- Updates Debian packages, ZNERTIA system files, and desktop improvements together.
- Keeps your files in `~/.config` and your customisations. Missing defaults refresh, but your edits are never overwritten.
- Reports conflicts instead of silently replacing your work.
- Finishes with a summary of what changed.

## Update branches

| Branch | What it tracks |
| --- | --- |
| `main` | Stable releases — recommended for normal use |
| `develop` | Latest development updates — for testing new changes |

You can switch branches with `C` on the update screen. Switching only changes which branch you follow; it does not install anything until you press **Update ZNERTIA**.

## If an update has a problem

- Look for a message naming a file or conflict; your file was preserved. Merge or change it, then try **Updates** again.
- If an update was interrupted, open **Updates** again and press **Update ZNERTIA** to continue.

For more help, see [Recovery and troubleshooting](recovery.md) or open an issue on GitHub.
