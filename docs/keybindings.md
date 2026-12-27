# Keybinds and desktop guide

Everything on the ZNERTIA desktop is reachable from the keyboard. `Super` is the Windows / Command key.

<p align="center">
  <img src="assets/keybindings.svg" alt="ZNERTIA keybinds cheat sheet" width="100%">
</p>

## Opening things

| Shortcut | What it does |
| --- | --- |
| `Super + Space` | Open the **Walker** app launcher (applications only) |
| `Super + Alt + Space` | Open the **main menu** (System Control Center) |
| `Super + Q` | Open the **foot** terminal |
| `Super + E` | Open the file manager (**Nautilus**) |
| `Super + Ctrl + T` | Open the **theme selector** (Nord / Everforest / Darknight) |
| `Super + Ctrl + Shift + T` | Open the **wallpaper selector** for the active theme |

## Windows and workspaces

| Shortcut | What it does |
| --- | --- |
| `Super + C` | Close the active window |
| `Super + M` | Exit the desktop session |
| `Super + V` | Toggle the active window between tiled and floating |
| `Super + F` | Toggle fullscreen |
| `Super + J` | Toggle the Dwindle layout split |
| `Super + Arrow keys` | Move focus left, right, up, or down |
| `Super + 1` … `Super + 0` | Switch to workspace 1–10 |
| `Super + Shift + 1` … `Super + Shift + 0` | Move the active window to workspace 1–10 |
| `Super + S` | Toggle the scratchpad workspace |
| `Super + Shift + S` | Move the active window to the scratchpad |
| `Super + scroll wheel` | Switch to the next / previous workspace |
| `Super + left-drag` | Move a window |
| `Super + right-drag` | Resize a window |

## Screen, audio, and screenshots

| Shortcut | What it does |
| --- | --- |
| `Super + L` | Lock the screen with Hyprlock |
| `Print` or `Ctrl + Shift + S` | Take a screenshot of a selected region |
| `Shift + Print` | Take a screenshot of every display |
| Brightness keys | Brightness up / down with on-screen display |
| Volume keys | Volume up / down and mute with on-screen display |

Screenshots are saved to `~/Pictures/Screenshots/` and copied to the clipboard, with a notification.

## Walker and System Control

**Walker** is the launcher and menu system.

- `Super + Space` opens the app launcher only. Press `Esc` to close it immediately.
- `Super + Alt + Space` opens the **main menu** (System Control Center).
- If you open **Apps** from inside System Control, pressing `Esc` returns you to System Control.
- Inside System Control menus, `Esc` closes the menu cleanly.
- Use the arrow keys to move and `Enter` to select.

System Control includes:

- **Apps** — the application launcher
- **Setup** — open the real ZNERTIA configuration files under `~/.config` in your editor
- **Style** — themes, fonts, and wallpapers
- **Packages** — ZNERTIA Software (APT and Flatpak packages)
- **Updates** — check and apply ZNERTIA system updates
- **Trigger** — Night Light, screenshots, Wi-Fi, Bluetooth, and audio
- **System** — lock, suspend, restart, and shut down
- **Learn** — local guides and upstream documentation
- **About** — desktop identity, theme state, and system information

The **battery icon** in Waybar opens **Power Profiles**: Performance, Balanced, or Power Saver.

## Everyday tasks

- **Change the theme:** `Super + Ctrl + T`, choose Nord, Everforest, or Darknight. The whole desktop changes together.
- **Change the wallpaper:** `Super + Ctrl + Shift + T`, or use **System Control → Style → Wallpapers**.
- **Connect Wi-Fi:** **System Control → Trigger → Wi-Fi** (or click the network icon in Waybar).
- **Use Bluetooth:** **System Control → Trigger → Bluetooth**.
- **Change audio devices:** **System Control → Trigger → Audio** or click the volume icon in Waybar.
- **Edit settings:** **System Control → Setup**. Files are opened in your editor; existing edits are always kept.
- **Install or remove software:** **System Control → Packages**.
- **Keep the system current:** open the main menu with `Super + Alt + Space`, choose **Updates**, press **Update ZNERTIA**, and wait for the live update stream to finish.

## Theme-aware desktop

ZNERTIA's theme engine paints the same palette across Hyprland, Waybar, Walker, Elephant menus, foot, mako notifications, SwayOSD, btop, Neovim, GTK/Nautilus, Hyprlock, and the wallpaper selector. Your settings live in `~/.config`; ZNERTIA's core lives in `~/.local/share/znertia`. Updates never overwrite your files.

See [Configuration and Setup](configuration.md) and [Updates](updates.md) for more details.
