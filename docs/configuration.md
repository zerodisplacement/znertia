# Configuration, core, and Setup

ZNERTIA keeps a firm boundary between its own versioned core and the user's
configuration:

| Tree | Owner | Update behaviour |
| --- | --- | --- |
| `~/.local/share/znertia/` | ZNERTIA | Updated by deployments and the update manager. Core scripts, templates, bundled themes, icons, default configs, and generated theme output live here. |
| `~/.config/` | User | Seeded once from the defaults when missing; existing files are never overwritten by deployments or updates. |
| `~/.local/state/znertia/` | ZNERTIA / state | Theme state, rollback backups, deployment state, and logs. Preserved across updates. |

`XDG_DATA_HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME` are honoured when set
to absolute paths; invalid relative values are rejected. The default locations
are the standard `~/.local/share`, `~/.config`, and `~/.local/state`.

## Core layout

```text
~/.local/share/znertia/
├── system-control/           # System Control scripts and libraries
├── theme-system/
│   ├── bin/                  # theme-engine.py and helpers
│   ├── templates/            # rendered theme templates
│   ├── themes/               # bundled Nord/Everforest wallpapers and defaults
│   ├── icons/                # Lucide + brand icon registry, assets, renderer
│   ├── fonts/fonts.toml      # bundled font registry
│   └── generated/            # generated CSS, foot/mako config, icons, wallpaper link
├── znertia-installer/        # ZNERTIA Software package manager TUI
├── config/index.json         # validated Setup file index
├── defaults/                 # seed defaults for ~/.config
└── bin/                      # user-runnable wrapper commands
```

Wrapper links in `~/.local/bin/` point at the core `bin/` commands. Runtime
archives installed by Stage C remain under `~/.local/share/`.

## User configuration

On first deployment, defaults are copied into `~/.config` only when the
destination does not exist:

- `~/.config/hypr/` — Hyprland entrypoint and modules
- `~/.config/waybar/` — `config.jsonc` and scripts
- `~/.config/walker/config.toml`
- `~/.config/elephant/` — desktop-application rules and menus
- `~/.config/fastfetch/config.jsonc`, `~/.config/btop/btop.conf`
- `~/.config/swayosd/config.toml`, `~/.config/environment.d/10-editor.conf`
- `~/.config/nvim/` — LazyVim starter defaults (`init.lua`, `lua/config/*`,
  `lua/plugins/theme-system.lua`, `lazyvim.json`, `lazy-lock.json`). LazyVim
  loads the generated theme-system colorscheme and follows theme switches.
  LazyVim initializes its plugin manager on first launch.
- `~/.config/theme-system/` — user-editable palettes and font registry
- `~/.config/systemd/user/*.service`

Theme-generated outputs are symlinked into `~/.config` from the core generated
tree (for example `~/.config/waybar/style.css`,
`~/.config/foot/foot.ini`, `~/.config/mako/config`, GTK CSS/settings, and
generated Elephant selector menus). If a user replaces such a symlink with a
regular file, deployment preserves it as a user override.

A later deployment updates `~/.local/share/znertia` core files and generated
output but skips existing `~/.config` files. New files introduced by a release
are seeded only if absent.

## Setup menu

`~/.config/system-control` is no longer used. `Walker → Setup` is generated from
`~/.local/share/znertia/config/index.json`; each entry carries an opaque file ID
(`config-file:<id>`), never a path. `znertia-config open-edit <id>` resolves the
ID to the actual user file under `~/.config`, seeding a missing file from the core
defaults, and System Control opens that file in the configured terminal editor.
