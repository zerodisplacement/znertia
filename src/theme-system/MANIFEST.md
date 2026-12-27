# Theme system — complete manifest

This manifest inventories the runtime theme system at `~/.local/share/znertia/theme-system/`.

The implementation is lightweight: one Python standard-library engine, one compatibility theme-selector wrapper, generated output files, state files, backups, and documentation. Walker is the active menu frontend; Wofi files are retained only as rollback artifacts. Walker and Elephant are user-local upstream release binaries with user systemd services; there is no system package install, no external theme manager, no custom daemon, and no root/system-wide change.

## Created directory tree

```text
~/.local/share/znertia/theme-system/
├── themes/
│   ├── nord/
│   │   ├── colors.toml
│   │   └── wallpapers/{Mountains.jpeg,Lake.png,Earth.png}
│   ├── everforest/
│   │   ├── colors.toml
│   │   └── wallpapers/{Silent-Hill-2.jpg,Tree-Tops.jpg}
│   └── darknight/
│       ├── colors.toml
│       └── wallpapers/{The Creation of Adam.jpg,The Dark Water.jpeg}
├── templates/
│   ├── elephant/wallpaper-selector.toml.template
│   ├── hyprland/colors.conf.template
│   ├── hyprlock/hyprlock.conf.template
│   ├── waybar/style.css.template
│   ├── walker/style.css.template
│   ├── swayosd/style.css.template
│   ├── wofi/style.css.template
│   ├── wofi/selector-config.template
│   ├── foot/foot.ini.template
│   ├── mako/config.template
│   ├── nvim/theme-system.lua.template
│   └── gtk/
│       ├── gtk-3.css.template
│       ├── gtk-4.css.template
│       ├── gtk-user-3.css.template
│       ├── gtk-user-4.css.template
│       ├── settings.ini.template
│       └── nautilus-integration.md
├── generated/
│   ├── elephant/wallpaper-selector.toml
│   ├── wallpaper/current -> themes/<active>/wallpapers/<choice>
│   ├── hyprland/colors.conf
│   ├── hyprlock/hyprlock.conf
│   ├── waybar/style.css
│   ├── walker/style.css
│   ├── swayosd/style.css
│   ├── wofi/style.css
│   ├── wofi/selector-config
│   ├── foot/foot.ini
│   ├── mako/config
│   ├── nvim/theme-system.lua
│   ├── icons/
│   │   ├── nord/<semantic-id>.png
│   │   ├── everforest/<semantic-id>.png
│   │   ├── darknight/<semantic-id>.png
│   │   ├── manifest.json
│   │   └── current -> nord|everforest|darknight
│   └── gtk/
│       ├── gtk-3.css
│       ├── gtk-4.css
│       ├── gtk-user-3.css
│       ├── gtk-user-4.css
│       └── settings.ini
├── icons/
│   ├── assets/lucide/{system,actions,menus}/
│   ├── registry/icons.toml
│   ├── adapters/{waybar,walker,utilities}/
│   ├── bin/{iconctl,icon_renderer.py}
│   ├── LICENSES/
│   ├── backups/<timestamp>/
│   └── README.md
├── bin/
│   ├── theme-engine.py
│   └── theme-selector
├── state/
│   ├── current-theme
│   ├── last-apply.json
│   ├── wallpaper.json
│   └── wallpapers.json
├── backups/
│   ├── pre-runtime-20261122-162441/
│   ├── pre-runtime-apply-20261122-162813/
│   ├── pre-silenthill-20261122-164640/
│   └── <timestamp>/                 # one per recorded apply
├── CHECKSUMS.sha256
├── MANIFEST.md
└── README.md
```

## Static project files

| Path | Type | Purpose |
|---|---|---|
| `themes/nord/colors.toml` | source palette | Official Nord dark/default semantic palette and theme-relative wallpaper metadata. |
| `themes/nord/wallpapers/` | source assets | Nord-owned curated images (`Mountains.jpeg`, `Lake.png`, `Earth.png`). |
| `themes/everforest/colors.toml` | source palette | Everforest dark/medium palette by sainnhe (MIT License) mapped to the shared semantic schema, with theme-relative wallpaper metadata. |
| `themes/everforest/wallpapers/` | source assets | Bundled theme wallpaper images (`Silent-Hill-2.jpg`, `Tree-Tops.jpg`); provenance and redistribution licences are not established by this repository. |
| `themes/darknight/colors.toml` | source palette | Darknight Vantablack monochrome palette by Bjarne Oeverli (MIT License) mapped to the shared semantic schema, with theme-relative wallpaper metadata. |
| `themes/darknight/wallpapers/` | source assets | Bundled Darknight wallpaper images (`The Creation of Adam.jpg`, `The Dark Water.jpeg`). |
| `templates/hyprland/colors.conf.template` | template | Focused colour-only include for Hyprland; avoids replacing the main config. |
| `templates/hyprlock/hyprlock.conf.template` | template | Hyprlock 0.9.6 lock screen, palette/wallpaper/font driven. |
| `templates/waybar/style.css.template` | template | Waybar GTK CSS for background, text, workspaces, modules, borders and tooltips. |
| `templates/walker/style.css.template` | template | Dark GTK4 CSS for Walker using only palette-derived colours and clear selected states. |
| `templates/swayosd/style.css.template` | template | Sharp-cornered GTK4 CSS for the SwayOSD volume, brightness and lock-key overlay. |
| `templates/wofi/style.css.template` | template | Legacy Wofi stylesheet retained for rollback only. |
| `templates/wofi/selector-config.template` | template | Compact 380×150 Wofi config for the theme selector. |
| `templates/foot/foot.ini.template` | template | Foot `[colors]`, `[cursor]` and `[csd]` values. |
| `templates/mako/config.template` | template | Mako background, text and accent border colours. |
| `templates/nvim/theme-system.lua.template` | template | Neovim/LazyVim colorscheme (core, treesitter, LSP, UI and terminal colours) driven by the shared palette. |
| `templates/elephant/wallpaper-selector.toml.template` | template | Walker wallpaper menu generated from the curated theme-owned images. |
| `templates/gtk/gtk-3.css.template` | template | GTK 3 palette layer wrapped into generated named themes with the Adwaita base import. |
| `templates/gtk/gtk-4.css.template` | template | Window-scoped libadwaita variables, palette-derived `color-mix()` surface tints, explicit Nautilus surface rules and GTK3-compatible aliases; wrapped into generated named themes with GTK Default and Adwaita base imports. |
| `templates/gtk/gtk-user-3.css.template` | template | Palette-free user CSS linked from `~/.config/gtk-3.0/gtk.css` so it cannot mask live named themes. |
| `templates/gtk/gtk-user-4.css.template` | template | Palette-free user CSS linked from `~/.config/gtk-4.0/gtk.css` so it cannot mask live named themes. |
| `templates/gtk/settings.ini.template` | template | Non-colour GTK settings only; theme name and dark preference are driven live through gsettings. |
| `templates/gtk/nautilus-integration.md` | documentation | Nautilus/GTK integration points and limitations. |
| `icons/registry/icons.toml` | registry | Stable semantic icon IDs, Lucide asset mapping, roles and legacy aliases. |
| `icons/assets/lucide/{system,actions,menus}/` | vendored assets | 63 unmodified official Lucide SVGs at pinned version/commit. |
| `icons/assets/brand/` | vendored assets | Monochrome brand marks (Hyprland logo) tinted from the active palette. |
| `icons/adapters/walker/menu-map.toml` | adapter config | Elephant menu/entry to semantic icon ID mappings. |
| `icons/adapters/{waybar,walker,utilities}/` | adapters | Stateful Waybar resolver, Elephant menu rewriter and general icon path resolver. |
| `icons/bin/iconctl` | runtime | Public CLI for validation, rendering, resolution and menu application. |
| `icons/bin/icon_renderer.py` | runtime | Palette-driven SVG tinting, PNG rasterization, atomic writes and manifest handling. |
| `icons/LICENSES/` | documentation | Upstream ISC, Feather MIT, and Hyprland logo notices. |
| `icons/README.md` | documentation | Architecture, provenance, registry contract, consumers, theming and validation. |
| `bin/theme-engine.py` | runtime | Renderer, validator, atomic writer, state manager, backup/rollback manager, app reload coordinator, static menu refresh, wallpaper controller, icon orchestration hook. |
| `bin/theme-selector` | runtime | Compatibility wrapper delegating to Walker's native theme-selector menu. |
| `README.md` | documentation | Architecture, usage, palette sources, integration status, wallpaper, rollback and limitations. |
| `MANIFEST.md` | documentation | This inventory. |
| `CHECKSUMS.sha256` | documentation | SHA-256 hashes for all project files except itself. |

## Palette source mapping

| Theme | Source | Wallpaper |
|---|---|---|
| Nord | Official Nord colours | `themes/nord/wallpapers/Mountains.jpeg` |
| Everforest | Everforest dark/medium palette by sainnhe (MIT License), https://github.com/sainnhe/everforest | `themes/everforest/wallpapers/Silent-Hill-2.jpg` |
| Darknight | Vantablack monochrome palette by Bjarne Oeverli (MIT License), https://github.com/bjarneo/vantablack.nvim | `themes/darknight/wallpapers/The Dark Water.jpeg` |

Everforest uses the upstream dark/medium palette values: `#2D353B` background, `#D3C6AA` foreground, `#7FBBB3` blue accent, `#3D484D` selection, `#475258` inactive border, and the Everforest red/yellow/green/aqua status colours. No colours were invented by ZNERTIA; see `third_party/licenses/everforest-MIT.txt`.

## Generated files

These are derived and must never be edited by hand. Each is rendered from its matching template using the selected palette.

| Path | Source template | Live use |
|---|---|---|
| `generated/hyprland/colors.conf` | `templates/hyprland/colors.conf.template` | Sourced by `hyprland.conf`. |
| `generated/elephant/wallpaper-selector.toml` | `templates/elephant/wallpaper-selector.toml.template` | Linked from `~/.config/elephant/menus/theme-system-wallpapers.toml`; a theme switch that rewrites it schedules an Elephant restart after the action exits while swaybg stays owned by `theme-wallpaper.service`. |
| `generated/wallpaper/current` | wallpaper selection state | Stable symlink consumed by swaybg, GNOME background URIs and Hyprlock. |
| `generated/hyprlock/hyprlock.conf` | `templates/hyprlock/hyprlock.conf.template` | Linked from `~/.config/hypr/hyprlock.conf`. |
| `generated/waybar/style.css` | `templates/waybar/style.css.template` | Linked from `~/.config/waybar/style.css`. |
| `generated/walker/style.css` | `templates/walker/style.css.template` | Linked from `~/.config/walker/themes/theme-system/style.css`. |
| `generated/swayosd/style.css` | `templates/swayosd/style.css.template` | Linked from `~/.config/swayosd/style.css`; theme/font switches restart `swayosd-server.service`. |
| `generated/wofi/style.css` | `templates/wofi/style.css.template` | Legacy artifact linked from `~/.config/wofi/style.css`; not used by active menus. |
| `generated/wofi/selector-config` | `templates/wofi/selector-config.template` | Legacy artifact; not used by active menus. |
| `generated/foot/foot.ini` | `templates/foot/foot.ini.template` | Linked from `~/.config/foot/foot.ini`. |
| `generated/mako/config` | `templates/mako/config.template` | Linked from `~/.config/mako/config`. |
| `generated/nvim/theme-system.lua` | `templates/nvim/theme-system.lua.template` | Linked from `~/.config/nvim/colors/theme-system.lua`; re-sourced by the Neovim sync watcher. |
| `generated/icons/<theme>/<id>.png` | `icons/assets/lucide/**` + `themes/<theme>/colors.toml` | Palette-tinted 24×24 PNGs for Waybar and Walker. |
| `generated/icons/manifest.json` | icon renderer | Per-theme SHA-256 digests and provenance. |
| `generated/icons/current` | icon renderer | Stable symlink consumed by Waybar config and Elephant menu files. |
| `generated/gtk/gtk-3.css` | `templates/gtk/gtk-3.css.template` | Wrapped with the Adwaita base import and written into active/inactive generated named themes (`~/.local/share/themes/Znertia-Dark-{A,B}/gtk-3.0/gtk.css` and `gtk-dark.css`). |
| `generated/gtk/gtk-4.css` | `templates/gtk/gtk-4.css.template` | Wrapped with GTK Default/Adwaita base imports and written into active/inactive generated named themes (`gtk-4.0/gtk.css` and `gtk-dark.css`). |
| `generated/gtk/gtk-user-3.css` | `templates/gtk/gtk-user-3.css.template` | Linked from `~/.config/gtk-3.0/gtk.css`; intentionally palette-free. |
| `generated/gtk/gtk-user-4.css` | `templates/gtk/gtk-user-4.css.template` | Linked from `~/.config/gtk-4.0/gtk.css`; intentionally palette-free. |
| `generated/gtk/settings.ini` | `templates/gtk/settings.ini.template` | Linked from `~/.config/gtk-3.0/settings.ini` and `~/.config/gtk-4.0/settings.ini`. |

## State files

| Path | Purpose |
|---|---|
| `state/current-theme` | Currently selected theme id. |
| `state/last-apply.json` | Last successful apply, backup id, generated files, live links, gsettings and wallpaper. |
| `state/wallpaper.json` | Managed swaybg PID, stable wallpaper path, resolved image name and theme. |
| `state/wallpapers.json` | Per-theme wallpaper choices; one remembered image for each of Nord, Everforest, and Darknight. |

## Backups

| Location | Contents |
|---|---|
| `backups/pre-runtime-20261122-162441/` | Foundation files before runtime code was added. |
| `backups/pre-runtime-apply-20261122-162813/` | Original `hyprland.conf`, Waybar CSS, Wofi CSS and gsettings snapshot before first runtime apply. |
| `backups/pre-silenthill-20261122-164640/` | Project files before the Everforest palette, Silent Hill wallpaper and Wofi redesign. |
| `backups/pre-walker-migration-*/` | Files changed by the Walker migration, including `hyprland.conf`, the theme engine and selector. |
| `backups/<timestamp>/` | Per-apply backups of all changed live files, generated files, state files, managed gsettings values and wallpaper state. |

## Modified existing files

| Path | Change |
|---|---|
| `~/.config/hypr/hyprland.conf` | Added the managed `source` directive for generated Hyprland colours; menu bindings now point to Walker entry points; `Super + L` launches Hyprlock. |
| `~/.config/hypr/hyprlock.conf` | New symlink to `generated/hyprlock/hyprlock.conf`. |
| `~/.config/walker/themes/theme-system/style.css` | New managed symlink to `generated/walker/style.css`. |
| `~/.config/waybar/style.css` | Replaced by symlink to `generated/waybar/style.css`; original backed up. |
| `~/.config/waybar/config.jsonc` | Utility glyphs replaced by Lucide `image` modules; native module behaviour and click/scroll actions preserved. |
| `~/.config/elephant/menus/*.toml` | Custom-menu `icon = ...` fields rewritten to stable generated `current` paths; submenus, actions and keywords untouched. |
| `~/.config/wofi/style.css` | Replaced by symlink to `generated/wofi/style.css`; original backed up. |
| `~/.config/foot/foot.ini` | New symlink to `generated/foot/foot.ini` (no prior user config). |
| `~/.config/mako/config` | New symlink to `generated/mako/config` (no prior user config). |
| `~/.config/nvim/colors/theme-system.lua` | New symlink to `generated/nvim/theme-system.lua`; LazyVim selects `theme-system`. |
| `~/.config/gtk-3.0/gtk.css` | New symlink to palette-free `generated/gtk/gtk-user-3.css`. |
| `~/.config/gtk-4.0/gtk.css` | New symlink to palette-free `generated/gtk/gtk-user-4.css`. |
| `~/.config/gtk-3.0/settings.ini` | New symlink to `generated/gtk/settings.ini`. |
| `~/.config/gtk-4.0/settings.ini` | New symlink to `generated/gtk/settings.ini`. |
| gsettings `org.gnome.desktop.interface gtk-theme` | Alternates between generated named themes `Znertia-Dark-A` / `Znertia-Dark-B` for live GTK reloads. |
| `~/.local/share/themes/Znertia-Dark-{A,B}/` | Generated named GTK 3/4 theme bundles; inactive name is rewritten before the gsettings switch. |
| gsettings `org.gnome.desktop.interface color-scheme` | `default` → `prefer-dark`. |
| gsettings `org.gnome.desktop.background picture-uri` | Set to the stable `generated/wallpaper/current` symlink. |
| gsettings `org.gnome.desktop.background picture-uri-dark` | Set to the stable `generated/wallpaper/current` symlink. |
| `fonts/fonts.toml` | New single authoritative font registry; registers CaskaydiaCove Nerd Font and JetBrainsMono Nerd Font, extensible without menu edits. |
| `templates/**` | All font declarations replaced by registry tokens; new `elephant/font-selector.toml.template`, Foot `[main] font`. |
| `~/.config/elephant/menus/font-selector.toml` | New managed symlink to `generated/elephant/font-selector.toml`. |
| gsettings `org.gnome.desktop.interface font-name` / `document-font-name` / `monospace-font-name` | Set from the active font registry and included in backups/rollback. |
| `~/.config/elephant/menus/theme-system-wallpapers.toml` | New managed symlink to `generated/elephant/wallpaper-selector.toml`. |
| `~/.config/elephant/menus/control-style.toml` | Style entries have no subtext descriptions; Wallpaper opens the generated active-theme wallpaper selector. |
| `~/.config/walker/config.toml` | Added Escape-to-back binding for `menus:theme-system-wallpapers`. |
| `~/.local/share/znertia/system-control/bin/control-center-action` | Added `wallpaper:<theme>:<file>` dispatch to `theme-engine.py wallpaper-set`. |
| `~/.local/share/znertia/system-control/bin/control-center-status` | Added wallpaper-entry active status; `theme-state` now reports the resolved image name. |
| `icons/adapters/walker/menu-map.toml` | Style entry label updated from `Wallpaper` to `Wallpapers`. |

Unchanged and verified:

- `~/.config/wofi/config`
- `~/.config/hypr/brightness-control.sh`
- `icon-theme`, `cursor-theme`, font antialiasing/hinting/rgba-order
- original wallpaper image files in `~/Downloads`, including `Silent Hill 2.jpg`; theme folders contain copies only

## Keyboard shortcuts

```text
SUPER + SPACE       Walker application launcher
SUPER + ALT + SPACE Walker System Control Center
SUPER + CTRL + T    Walker theme selector
SUPER + L           Hyprlock
```

Hyprland bindings use the small entry points in `~/.local/share/znertia/system-control/bin/`. `theme-system/bin/theme-selector` remains as a compatibility wrapper.

## Validation and runtime tests performed

- Both TOML palettes parse; metadata and palette schemas are identical.
- 10 templates, including `walker/style.css`, render for both themes with zero unresolved placeholders.
- Everforest uses the Everforest dark/medium palette and Silent Hill 2 wallpaper.
- Foot generated config passes `foot -C`.
- GTK4 template renders window-scoped libadwaita variables, palette-derived `color-mix()` tints and explicit Nautilus surface rules for both palettes; both render with zero unresolved placeholders.
- Hyprland reports no config errors after apply.
- Mako reload succeeds.
- Waybar restarts successfully.
- Walker's generated stylesheet is symlinked into `~/.config/walker/themes/theme-system/`.
- `SUPER + SPACE`, `SUPER + ALT + SPACE` and `SUPER + CTRL + T` are registered in `hyprctl binds`.
- Nord → Everforest → Nord → Everforest switching succeeded.
- The managed swaybg registry recognises historical wallpaper paths; switch testing leaves exactly one managed swaybg process.
- Historical selector tests used a stubbed Wofi binary; the active selector now uses Walker's native Elephant menu.
- Rollback restore path was tested in isolation and the explicit `rollback` command was executed successfully.
- A real Mako config failure during development was automatically rolled back before being fixed.
- Lucide registry validates 49 semantic IDs, 43 unmodified SVGs, 30 aliases and both palettes; generated digests match both themes.
- Every Elephant custom menu/entry is mapped in file order to a registry ID and all menu icon fields use the stable `current` path.
- Generated PNGs were decoded and their dominant opaque pixels match the expected Nord/Everforest role colours.
- `elephant query --json 'menus:control-center;;10'` returns generated icon paths; `desktopapplications` still returns native app icons.
- Waybar parses the icon-enabled JSONC and renders all image modules; launcher click still delegates to `open-launcher`.

## Schema decision

No schema change was proposed or made. The existing 19-key semantic palette schema was preserved because it was sufficient for every supported application.

## Rollback

See `README.md` for exact commands. The short form is:

```bash
~/.local/share/znertia/theme-system/bin/theme-engine.py rollback
```

Full removal is documented in `README.md` under “Full removal back to the original pre-runtime state”.
