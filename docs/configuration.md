# Configuration and Setup

ZNERTIA keeps its own files separate from yours. That way updates can improve the desktop without touching the settings you changed.

| Location | Owner | What happens on update |
| --- | --- | --- |
| `~/.local/share/znertia/` | ZNERTIA | Core scripts, templates, bundled themes, icons, defaults, and generated theme output. |
| `~/.config/` | You | Seeded from defaults when files are missing. Your edits are preserved. |
| `~/.local/state/znertia/` | ZNERTIA / state | Active theme, font, wallpaper, backups, deployment state, and logs. Preserved across updates. |

ZNERTIA honours `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME` when they are set to absolute paths. The defaults are `~/.local/share`, `~/.config`, and `~/.local/state`.

## What lives where

```text
~/.local/share/znertia/
├── system-control/           # System Control scripts and helpers
├── theme-system/
│   ├── README.md             # Themes, fonts and wallpaper guide
│   ├── bin/                  # theme engine and helpers
│   ├── templates/            # rendered theme templates
│   ├── themes/               # Nord, Everforest, Darknight and wallpapers
│   ├── icons/                # icon registry, assets, and renderer
│   ├── fonts/                # font registry
│   └── generated/            # generated CSS, configs, icons, wallpaper link
├── znertia-installer/        # ZNERTIA Software package manager
├── config/index.json         # Setup file index
├── defaults/                 # seed defaults for ~/.config
└── bin/                      # wrapper commands linked into ~/.local/bin
```

Your settings are seeded into `~/.config` when the destination does not already exist:

- `~/.config/hypr/` — Hyprland modules, keybindings, and Hypridle
- `~/.config/waybar/` — status bar config and scripts
- `~/.config/walker/` — launcher config and theme files
- `~/.config/elephant/` — application rules and menus
- `~/.config/foot/`, `~/.config/mako/`, `~/.config/swayosd/` — terminal, notifications, and on-screen display
- `~/.config/fastfetch/`, `~/.config/btop/`, `~/.config/nvim/` — dashboard, system monitor, and editor
- `~/.config/theme-system/` — personal theme palettes and font registry overrides
- `~/.config/systemd/user/` — user services

Generated theme files are linked into `~/.config` from the generated tree, for example Waybar's `style.css`, `foot/foot.ini`, `mako/config`, GTK CSS, and selector menus. If you replace one of those links with your own file, ZNERTIA treats it as yours and leaves it alone.

## Setup menu

Open **System Control → Setup**. Setup reads `~/.local/share/znertia/config/index.json` and opens the real file under `~/.config` in your editor.

- Missing files are seeded from ZNERTIA's defaults when you open them.
- Existing edits are preserved.
- You can look at a file without creating anything.
- Overrides live under `~/.config/znertia/overrides/` and survive updates.

Use **Setup** for Hyprland, Waybar, Walker, Elephant, themes, fonts, wallpapers, input, and monitor settings. You can also edit `~/.config` directly.

## Themes, fonts, wallpapers, and icons

Open **System Control → Style**, use the shortcuts `Super + Ctrl + T` (themes) and `Super + Ctrl + Shift + T` (wallpapers), or read the local guide under **System Control → Learn → Theme system guide**.

ZNERTIA ships three themes:

- **Nord** — cool blue-grey, the default
- **Everforest** — soft greens
- **Darknight** — black and grey monochrome

Each theme has its own wallpapers and remembers your choice. Fonts are CaskaydiaCove Nerd Font (default) and JetBrainsMono Nerd Font; Waybar's icon sizes are tuned for each so the bar stays the same height.

Theme changes update Hyprland, Waybar, Walker, Foot, Mako, SwayOSD, btop, Neovim, GTK/Nautilus, Hyprlock, and the generated icons together. Foot, OpenCode, and Nautilus refresh live; other GTK apps update when reopened. Evince, GNOME Disks, and Iotas stay on the stock system theme.

## Sleep and locking

Hypridle runs as a user service. Before suspend or lid close it calls Hyprlock, and on wake it makes sure the lock screen is visible before turning the display back on. `Super + L` locks manually.

## Updating and maintenance

Open **System Control** with `Super + Alt + Space`, choose **Updates**, and press **Update ZNERTIA**. Updates keep your files in `~/.config` and your overrides.

See [Updates](updates.md) for what updates do and what is preserved, or [Recovery and troubleshooting](recovery.md) if something goes wrong.
