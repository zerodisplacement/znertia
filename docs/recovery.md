# Recovery and troubleshooting

Most ZNERTIA problems are recoverable without reinstalling. Start by checking the logs below, then use the matching recovery path.

## Logs and state

| Path | Purpose |
| --- | --- |
| `~/.local/state/znertia/install.log` | Installer/bootstrap log |
| `~/.local/state/znertia/install-state.json` | Installer journal for the current run |
| `~/.local/state/znertia/deploy-state.json` | Deployed file ownership and hashes |
| `~/.local/state/znertia/backups/` | Deployment and update backups |
| `~/.local/state/znertia/update-state.json` | Update channel, installed revision, history, pending rollback |
| `/var/log/znertia-install.log` | Install log copied onto the installed system |
| `/var/lib/znertia/` | Root-owned update state, journals, staging, and rollback metadata |
| `/etc/znertia/` | System update configuration |

Logs never contain your passwords. Do not paste secrets, tokens, or private keys into public issues.

## The installer failed or was interrupted

The installer is idempotent. Fix the reported problem and run it again:

```sh
sh install.sh --install
```

A rerun re-checks installed packages, reuses already-verified runtimes, re-plans deployment with conflict protection, and re-validates the result. It never deletes a live directory to force a clean state. On the live ISO, `znertia-live-setup` can be re-run as the live user to retry the runtime and deployment stages.

For the bootstrap path, check the log and state paths printed by the script. If an install lock looks stale, confirm no installer or package operation is running before removing anything; the kernel releases its lock automatically when the process exits.

## Deployment conflicts

If a ZNERTIA deployment or update stops because a managed file was edited or conflicts with your configuration, your file is preserved. The update reports the affected path and does not overwrite it silently.

- Move or merge your edit into `~/.config` or an override under `~/.config/znertia/overrides/`, depending on the file.
- Re-run the installer or update.
- Preserved originals for structural conflicts are kept under `/var/lib/znertia/conflicts/`.
- Preserved system-layer overrides are kept under `/var/lib/znertia/overrides/`.

Do not delete the entire configuration directory as a first step.

## An update failed or was interrupted

Run recovery:

```sh
znertia-update --recover
```

Then check status without changing anything:

```sh
znertia-update --check
```

Recovery restores local user/runtime files from the interrupted transaction snapshot and asks the privileged update helper to run phase-aware recovery. Package-manager state is repaired with safe `dpkg` reconciliation. APT is not atomic, so package versions are not rolled back in-process; the completed update is not marked successful unless it actually finished.

If recovery reports that it still needs attention, fix the reported cause and run `znertia-update --recover` again before retrying the update. The original transaction markers and snapshots are kept until recovery succeeds.

## Rollback on Btrfs

On Btrfs installations, ZNERTIA snapshots the root before an update. To return to the pre-update snapshot:

```sh
znertia-update --rollback
```

This schedules a rollback and adds a GRUB rollback entry. The interface reports **Rollback pending**. Now:

1. Reboot and select the ZNERTIA rollback entry in GRUB (or let the scheduled default boot it).
2. After the system boots, the rollback verification service confirms that the rollback clone is running.
3. Run `znertia-update --check` to see the verified rollback status.

Rollback is not reported as successful if you boot the wrong entry or the system is degraded. `/home` is a separate subvolume; user files are restored from the local update snapshot. Rollback requires a Btrfs root. It is refused on LUKS-encrypted or RAID roots where GRUB cannot read the root directly.

## The system will not boot or reach the desktop

1. Remove the installer USB drive. Check the boot order in your firmware and boot the installed disk in **UEFI** mode.
2. If the screen is black after boot, wait briefly for Plymouth and the greeter, then switch to a TTY with `Ctrl+Alt+F2` and sign in.
3. Check failed services:

   ```sh
   systemctl --failed --user
   systemctl --failed
   ```

4. Check the session display manager service (`greetd`) and the user session units:

   ```sh
   systemctl status greetd
   systemctl --user status walker elephant
   ```

5. For Btrfs snapshot restore, use the rollback path above. If the boot entry itself is broken, boot the ZNERTIA live ISO and use its recovery tools to inspect or repair the installed root.

## Wi-Fi, Bluetooth, audio, or display issues

- **Wi-Fi:** open **Walker → Wi-Fi** (`nmrs-tui`, falling back to `nmtui`) or run `nmcli device wifi list`. Ethernet connections are handled automatically by NetworkManager.
- **Bluetooth:** open **Walker → Bluetooth** (`bluetui`, falling back to `bluetoothctl`).
- **Audio:** open **Walker → Audio** (`pavucontrol`) or click the volume indicator in Waybar.
- **Displays:** use **Walker → Setup → Monitors** or run `hyprctl monitors`.
- **Input:** use **Walker → Setup → Input** for keyboard and pointer settings.

## Reset a single configuration file

Your configuration lives under `~/.config`. If a custom edit breaks behaviour:

1. Move the file aside (for example `mv ~/.config/waybar/config.jsonc ~/.config/waybar/config.jsonc.bak`).
2. Re-run `sh bootstrap.sh` from your checkout or `znertia-config` to re-seed the missing default.
3. Re-apply only the parts of your edit you still want.

Generated theme files are regenerated by the theme engine; edit the source palette or font registry instead of the generated output.

## Getting help

When reporting an issue, include:

- ZNERTIA version or release tag and update channel (`main` or `develop`)
- Debian version and architecture
- whether you installed from the ISO or bootstrap path
- relevant log lines and commands run
- storage/filesystem details if the issue involves install, update, or rollback

Open bug reports and support questions through [GitHub Issues](https://github.com/zerodisplacement/znertia/issues). Report security issues privately as described in [SECURITY.md](../SECURITY.md). See [SUPPORT.md](../SUPPORT.md) for the full support guide.
