# Central Desktop Icon System

A small, user-local icon subsystem for functional interface icons. It is owned
by `theme-system`, so the active palette remains the single source of truth for
colour. It is **not** an application-icon provider: Walker's native
`desktopapplications` artwork is untouched.

## Architecture

```text
~/.local/share/znertia/theme-system/icons/
├── README.md                     this document
├── LICENSES/
│   ├── lucide-ISC.txt            upstream Lucide notice (verbatim)
│   ├── feather-MIT.txt           Feather-derived icon notice
│   └── hyprland-logo-NOTICE.txt  Hyprland logo source/trademark notice
├── assets/lucide/
│   ├── system/                   network, audio, battery, CPU, memory, ...
│   ├── actions/                  power, install, remove, update, setup files, ...
│   └── menus/                    apps, trigger, style, setup, learn, ...
├── assets/brand/
│   └── hyprland.svg              official Hyprland logo mark (theme-tinted)
├── registry/icons.toml           semantic IDs -> official assets + roles
├── adapters/
│   ├── waybar/waybar-icon        stateful Waybar image-module adapter
│   ├── walker/
│   │   ├── menu-map.toml         Elephant menu/entry -> semantic ID
│   │   └── apply-menu-icons      rewrites menu icon fields atomically
│   └── utilities/icon-path       general resolver for scripts
├── bin/
│   ├── iconctl                   public CLI
│   └── icon_renderer.py          library used by iconctl and theme-engine.py
└── backups/<timestamp>/          original Elephant menus before rewriting

~/.local/share/znertia/theme-system/generated/icons/
├── nord/<semantic-id>.png
├── everforest/<semantic-id>.png
├── manifest.json                 digests per theme
└── current -> nord|everforest    stable path consumed by components
```

Most source assets are unmodified official Lucide SVGs. Brand marks such as the
Hyprland logo are vendored as monochrome `currentColor` SVGs and tinted from the
active palette like interface icons. Generated PNGs are disposable, theme-tinted
24×24 RGBA adapters with transparent backgrounds.

## Provenance and licence

- Family: **Lucide** — <https://lucide.dev/icons/>
- Source: <https://github.com/lucide-icons/lucide>
- Version: **1.80.0**
- Commit: `164efbaf879fb29f55d88047efd49fc7725f53ab`
- Licence: **ISC**, Copyright (c) 2026 Lucide Icons and Contributors
- Derived icons: several Lucide icons come from Feather; the MIT notice for
  Copyright (c) 2013-present Cole Bemis is retained in `LICENSES/feather-MIT.txt`.
- Brand mark: `assets/brand/hyprland.svg` is derived from the Hyprland logo in
  `hyprwm/Hyprland` (`assets/logo/header.svg`); upstream logo files are ARR and
  subject to the Hyprland trademark usage policy, retained in
  `LICENSES/hyprland-logo-NOTICE.txt`.

Only the icons actually used by this desktop were vendored (63 Lucide SVGs and
one brand SVG). The full collection was not downloaded. Official Lucide SVGs
use `viewBox="0 0 24 24"`, `fill="none"`, `stroke="currentColor"`,
`stroke-width="2"` and remain the geometry baseline. Brand SVGs use a 24×24
viewBox and `fill="currentColor"`. Generated files add a provenance/licence XML
comment and replace `currentColor` with a palette colour; geometry is not
changed.

## Registry

`registry/icons.toml` is the public contract. Consumers reference stable IDs,
never asset filenames.

```toml
[icons."waybar.network"]
asset = "system/wifi.svg"
role = "foreground"
states = {
  wifi = "waybar.network.wifi",
  ethernet = "waybar.network.ethernet",
  disconnected = "waybar.network.disconnected"
}

[icons."menu.apps"]
asset = "menus/layout-grid.svg"
role = "accent"

[icons."menu.hyprland"]
family = "brand"
asset = "hyprland.svg"
role = "accent"
```

- `asset`: path relative to `assets/lucide/` (`assets/brand/` when `family = "brand"`).
- `role`: `foreground`, `accent`, `muted`, `success`, `warning`, `error`, `info`.
  Each role maps to an existing theme-system palette key; no new palette schema.
- `states`: optional map from semantic state to another registry ID.
- `[aliases]`: legacy freedesktop names fall back to a sensible semantic ID.

Multiple IDs may share one asset (for example `menu.apps` and
`waybar.launcher` both use `layout-grid.svg`) without duplicating the asset.
Validation rejects missing assets, unknown roles, bad state targets, invalid
SVGs, unknown menu mappings and unavailable palette keys.

## Component consumption

### Waybar

`~/.config/waybar/config.jsonc` uses native `image` modules for icons and keeps
the existing utility modules and their click/scroll behaviour. Stateful icons
call `adapters/waybar/waybar-icon`, which reads the same system state as the
native modules (`network-status.sh`, `wpctl`, `/sys/class/power_supply/BAT1`).

Static paths point at `generated/icons/current/<id>.png`, so a theme switch
does not require rewriting Waybar config. Workspaces keep their Unicode
indicators because text formatting is appropriate there. No Nerd Font is
required.

### Walker / Elephant

`adapters/walker/menu-map.toml` maps every custom menu and entry to a semantic
ID. `apply-menu-icons` rewrites only the `icon = ...` fields in
`~/.config/elephant/menus/*.toml` to absolute `current` paths, with a timestamped
backup. Actions, submenus, keywords, async commands and keybindings are not
changed.

The `desktopapplications` provider is not touched: application artwork still
comes from `.desktop` `Icon=` values and the system icon theme (Adwaita).

### System Control Center

All control-center menus consume the same registry through `menu-map.toml`.

### Scripts and future components

```sh
# Absolute path to the active theme's icon:
~/.local/share/znertia/theme-system/icons/adapters/utilities/icon-path menu.apps

# State-aware resolution:
~/.local/share/znertia/theme-system/icons/bin/iconctl resolve waybar.network --state wifi

# Waybar image-module adapter output (path, optional tooltip):
~/.local/share/znertia/theme-system/icons/adapters/waybar/waybar-icon battery
```

Record a new semantic ID in the registry, then call `iconctl resolve <id>`.

## Theme integration

`theme-engine.py` remains the only component that applies themes. It calls
`icon_renderer.render_theme(theme)` during `set`, `prepare` and rollback, and
`icon_renderer.validate_all()` during `validate`. The renderer reads the same
`themes/<id>/colors.toml` palettes as the CSS templates, writes both theme
directories atomically, then atomically repoints `generated/icons/current`.

No palette keys were added or renamed. Walker's `.item-image` CSS already uses
the accent colour, which is why menu icons use the `accent` role. Waybar icons
use `foreground`/status roles to match the bar text language.

## Adding an icon

1. Download only the needed official SVG at the pinned commit:
   `https://raw.githubusercontent.com/lucide-icons/lucide/164efbaf879fb29f55d88047efd49fc7725f53ab/icons/<name>.svg`
2. Save it under `assets/lucide/{system,actions,menus}/<name>.svg`.
   Brand marks go under `assets/brand/<name>.svg` with `family = "brand"`,
   a 24×24 viewBox, `currentColor` paint, and an upstream notice in `LICENSES/`.
3. Add a stable `[icons."<id>"]` entry to `registry/icons.toml`.
4. For Walker, add or update the matching entry in `adapters/walker/menu-map.toml`.
5. Run `iconctl validate && iconctl render nord && iconctl render everforest`.
6. Run `adapters/walker/apply-menu-icons` if a menu changed, then
   `systemctl --user restart elephant.service`.

## Validation

```sh
~/.local/share/znertia/theme-system/icons/bin/iconctl validate --generated
~/.local/share/znertia/theme-system/bin/theme-engine.py validate

# Waybar renders image modules:
timeout 12s waybar -c ~/.config/waybar/config.jsonc \
  -s ~/.local/share/znertia/theme-system/generated/waybar/style.css -l debug

# Walker custom menus return the new paths:
elephant query --json 'menus:control-center;;10'

# Native application icons are unchanged:
elephant query --json 'desktopapplications;;3'
```

Theme switching was verified with `theme-engine.py set everforest` and
`theme-engine.py set nord`; `current` followed the active theme while every
menu path stayed stable.

## Limitations

- Waybar 0.12 custom modules cannot load SVG glyphs directly, and Walker loads
  image bytes through `GdkTexture`, which is reliable for PNG but not SVG.
  PNG adapters are therefore generated for both renderers.
- Global GTK icon theme is deliberately unchanged, so app artwork is untouched.
- Stateful Waybar icons depend on the existing network script, `wpctl` and
  `/sys/class/power_supply/BAT1`; missing inputs fall back to a default icon.
- Generated icons are derived files. Never edit them by hand.
