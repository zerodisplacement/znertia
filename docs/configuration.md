# Configuration and Setup

ZNERTIA separates its managed core from your personal configuration so that updates can improve the desktop without overwriting your choices.

| Location | Owner | What happens on update |
| --- | --- | --- |
| `~/.local/share/znertia/` | ZNERTIA | Updated by deployments and the update manager. Contains core scripts, templates, bundled themes, icons, defaults, and generated theme output. |
| `~/.config/` | You | Seeded once from defaults when files are missing. Existing files are never overwritten by deployments or updates. |
| `~/.local/state/znertia/` | ZNERTIA / state | Active theme state, backups, deployment state, and logs. Preserved across updates. |

ZNERTIA honours `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME` when they are set to absolute paths. The defaults are the standard `~/.local/share`, `~/.config`, and `~/.local/state`.

## What lives where

```text
~/.local/share/znertia/
├── system-control/           # System Control scripts and libraries
├── theme-system/
│   ├── bin/                  # theme engine and helpers
│   ├── templates/            # rendered theme templates
│   ├── themes/               # bundled Nord, Everforest, and Darknight themes and wallpapers
│   ├── icons/                # icon registry, assets, and renderer
│   ├── fonts/                # bundled font registry
│   └── generated/            # generated CSS, app configs, icons, wallpaper link
├── znertia-installer/        # ZNERTIA Software package manager
├── config/index.json         # validated Setup file index
├── defaults/                 # seed defaults for ~/.config
└── bin/                      # wrapper commands linked into ~/.local/bin
```

Your configuration is seeded into `~/.config` only when a destination does not already exist:

- `~/.config/hypr/` — Hyprland entrypoint and modules
- `~/.config/waybar/` — status bar configuration and scripts
- `~/.config/walker/` — launcher configuration
- `~/.config/elephant/` — application rules and menus
- `~/.config/fastfetch/` and `~/.config/btop/` — dashboard and system monitor
- `~/.config/swayosd/` and `~/.config/environment.d/` — on-screen display and session environment
- `~/.config/nvim/` — LazyVim starter with the ZNERTIA theme-sync plugin
- `~/.config/theme-system/` — user-editable palettes and font registry
- `~/.config/systemd/user/` — user services

Theme-generated outputs are symlinked into `~/.config` from the core generated tree, for example Waybar's `style.css`, `foot/foot.ini`, `mako/config`, GTK CSS, and generated selector menus. If you replace a generated symlink with your own regular file, deployment treats it as your file and leaves it alone.

## Setup menu

Open the launcher and go to **System Control → Setup**. Setup is generated from `~/.local/share/znertia/config/index.json` and opens the actual file under `~/.config` in your configured editor.

- Missing files are seeded from ZNERTIA's defaults when you choose to edit them.
- Existing edits are preserved.
- You can inspect a file without changing it.
- Setup never writes into or deletes the override tree without an explicit action.

On a dynamic setup (Hyprland, Waybar, Walker, Elephant, themes, fonts, wallpapers, scripts, input, and monitors), edit the user files directly under `~/.config`. No legacy config root is used.

## Overrides and upgrades

Per-file overrides live under `~/.config/znertia/overrides/`. They are composed with rendered ZNERTIA defaults when configuration is deployed, so they survive upgrades. Create an override explicitly through Setup; inspection alone never creates one.

User state — active theme, font, wallpaper, backups, and logs — lives under `~/.local/state/znertia/` and is preserved across updates. Direct edits to generated files are not preserved; change the source configuration or override instead.

## Themes, fonts, wallpapers, and icons

Use **System Control** or the theme engine to switch themes, fonts, wallpapers, and icon accents. ZNERTIA ships Nord, Everforest, and Darknight palettes. A theme change regenerates outputs across Hyprland, Waybar, Walker, foot, mako, Neovim, btop, SwayOSD, GTK, Hyprlock, and Waybar scripts so the whole desktop stays consistent.

## Updating and maintenance

Open the **main menu** with `Super + Alt + Space`, choose **Updates**, and press **Update ZNERTIA**. Updates keep your files in `~/.config` and your customisations.

See [Updates](updates.md) for what is updated and what is preserved. For deeper implementation details, see the [engineering documentation](engineering/README.md).
