# System Control and shortcuts

System Control is the quick menu for everyday desktop actions. Open it with
`Super + Alt + Space`, or press `Super + Space` for the application launcher.
`Super + K` shows the shortcut list at any time.

## Menus

- **Apps** — opens the application launcher.
- **Trigger** — Wi-Fi, Bluetooth, audio, Night Light and screenshots.
  - **Night Light** turns the warm screen filter on or off.
  - **Screenshot** lets you capture the full screen or select a region.
- **Style** — theme, font and wallpaper pickers.
- **Packages** — opens ZNERTIA Software for installing and removing APT and
  Flatpak packages.
- **Updates** — checks for ZNERTIA and Debian updates and installs them in one
  step. Your own files in `~/.config` are kept.
- **Setup** — opens the desktop's configuration files in your editor.
- **About** — shows desktop info, the current theme and wallpaper, and the
  fastfetch summary.
- **System** — lock screen, suspend, restart and shut down.

The Waybar battery icon opens the power profile picker (Performance, Balanced,
Power Saver).

Sleeping or closing the lid locks the screen first. Waking the machine brings
you back to Hyprlock before the desktop appears.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Super + Space` | Application launcher |
| `Super + Alt + Space` | System Control |
| `Super + K` | Shortcut list |
| `Super + Ctrl + T` | Theme picker |
| `Super + Ctrl + Shift + T` | Wallpaper picker |
| `Super + Q` | Open Foot terminal |
| `Super + E` | Open file manager |
| `Super + C` | Close active window |
| `Super + M` | Exit Hyprland session |
| `Super + V` | Toggle floating window |
| `Super + F` | Toggle fullscreen |
| `Super + L` | Lock screen |
| `Super + J` | Toggle Dwindle split |
| `Super + Arrow keys` | Move focus between windows |
| `Super + 1 … 0` | Switch to workspace 1–10 |
| `Super + Shift + 1 … 0` | Move window to workspace 1–10 |
| `Super + S` | Toggle scratchpad |
| `Super + Shift + S` | Move window to scratchpad |
| `Super + Scroll wheel` | Switch workspaces |
| `Super + Left drag` | Move window |
| `Super + Right drag` | Resize window |
| `Print` or `Ctrl + Shift + S` | Screenshot a region |
| `Shift + Print` | Screenshot the full screen |
| Brightness keys | Brightness, in 5% steps |
| Volume keys | Volume, in 5% steps |

## Updates

Open **System Control → Updates** to launch the updater. Choose `main` for
stable releases or `develop` for development builds, then select **Update
ZNERTIA**. It updates Debian packages and ZNERTIA files together and reports
when everything is already current.

## Configuration

Your settings live under `~/.config`. ZNERTIA's own files live under
`~/.local/share/znertia`. Defaults are copied into `~/.config` when missing and
your edits are left alone during updates. Use **Setup** to open the active
config files directly.
