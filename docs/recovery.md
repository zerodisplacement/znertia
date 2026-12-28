# Recovery and troubleshooting

Most ZNERTIA problems can be fixed without reinstalling. Start with the logs below, then follow the matching section.

## Logs and state

| Path | Purpose |
| --- | --- |
| `~/.local/state/znertia/install.log` | Installer log |
| `~/.local/state/znertia/install-state.json` | Installer journal for the current run |
| `~/.local/state/znertia/deploy-state.json` | Deployed file ownership and hashes |
| `~/.local/state/znertia/update-state.json` | Update branch and history |
| `/var/log/znertia-install.log` | Install log copied onto the installed system |
| `/var/lib/znertia/` | Root-owned update state and journals |
| `/etc/znertia/` | System update configuration |

Logs never contain your passwords. Do not paste secrets, tokens, or private keys into public issues.

## The installer failed or was interrupted

The installer is safe to rerun. Fix the problem it reported, boot the ZNERTIA USB installer again, and run the install again. A rerun re-checks packages, reuses already verified runtimes, re-plans the deployment, and validates the result. It does not wipe a live directory to force a clean state.

If a lock looks stale, make sure no installer or package operation is still running. The kernel releases its lock when the process exits.

## Deployment or update conflicts

If ZNERTIA stops because one of its managed files conflicts with your edit, your file is preserved. The message names the path.

- Move or merge your edit into `~/.config` or an override under `~/.config/znertia/overrides/`.
- Run the installer or update again.
- Preserved originals for structural conflicts are kept under `/var/lib/znertia/conflicts/`.
- Preserved system-layer overrides are kept under `/var/lib/znertia/overrides/`.

Do not delete your whole configuration directory as a first step.

## If an update has a problem

Open **System Control** with `Super + Alt + Space`, choose **Updates**, and run **Update ZNERTIA** again.

- If a file conflict stopped the update, your file was kept. Merge or move your change into `~/.config`, then try again.
- If the update was interrupted, run it again to finish or recover.

## The system will not boot or reach the desktop

1. Remove the installer USB drive. Check the boot order in your firmware and boot the installed disk in **UEFI** mode.
2. If the screen is black after boot, wait a few seconds for Plymouth and the greeter, then switch to a TTY with `Ctrl + Alt + F2` and sign in.
3. Check for failed services:

   ```sh
   systemctl --failed --user
   systemctl --failed
   ```

4. Check the login manager and session services:

   ```sh
   systemctl status greetd
   systemctl --user status walker elephant hypridle
   ```

5. If the boot entry is broken, boot the ZNERTIA USB installer and inspect or repair the installed root from there.

## Wi-Fi, Bluetooth, audio, or display issues

- **Wi-Fi:** open **System Control → Trigger → Wi-Fi**, or click the network icon in Waybar.
- **Bluetooth:** open **System Control → Trigger → Bluetooth**.
- **Audio:** open **System Control → Trigger → Audio**, or click the volume indicator in Waybar.
- **Displays:** open **System Control → Setup → Hyprland → Monitors**.
- **Input devices:** open **System Control → Setup → Hyprland → Input**.

## Reset one configuration file

Your configuration lives under `~/.config`. If an edit breaks something:

1. Move the file aside, for example:

   ```sh
   mv ~/.config/waybar/config.jsonc ~/.config/waybar/config.jsonc.bak
   ```

2. Open **System Control → Setup** and choose that setting again to seed the default.
3. Add back only the parts of your edit you still want.

Generated theme files are rebuilt by the theme engine. Edit the source palette or font registry instead of the generated output.

## Getting help

When reporting an issue, include:

- ZNERTIA version or release tag and update branch (`main` or `develop`)
- Debian version and architecture
- how you installed ZNERTIA
- relevant log lines and commands you ran
- storage/filesystem details if the issue involves installation or updates

Open bug reports and support questions on [GitHub Issues](https://github.com/zerodisplacement/znertia/issues). Report security issues privately as described in [SECURITY.md](../SECURITY.md). See [SUPPORT.md](../SUPPORT.md) for the full support guide.
