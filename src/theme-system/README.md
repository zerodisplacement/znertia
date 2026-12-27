# Theme system runtime

A lightweight, reversible theme system for this Hyprland desktop. It renders three dark palettes into application-specific configs and wires them into the running desktop without a heavyweight theme manager.

Nord uses the official Nord palette. Everforest uses the Everforest palette by sainnhe (dark, medium contrast; MIT License). Darknight uses Bjarne Oeverli's Vantablack monochrome palette (MIT License) with the bundled Darknight wallpapers, mapped into the same semantic schema.

## Design

- **Source of truth:** `themes/<id>/colors.toml`, `themes/<id>/wallpapers/**`, `fonts/fonts.toml` and `templates/**`.
- **Derived output:** `generated/**`. Never edit these files by hand.
- **Live config links:** existing app config paths are symlinks into `generated/**`, or a small managed `source` line for Hyprland.
- **State:** `state/current-theme`, `state/font`, `state/last-apply.json`, `state/wallpaper.json`, `state/wallpapers.json` (per-theme wallpaper choices).
- **Engine:** `bin/theme-engine.py` (Python 3.13 standard library only).
- **Selector:** `bin/open-theme-selector` → Walker's native `menus:theme-selector` menu; `bin/theme-selector` is a compatibility wrapper.

No palette schema change was needed. All themes keep the original 19 semantic colour keys and identical metadata schema.

## Directory layout

```text
~/.local/share/znertia/theme-system/
├── themes/
│   ├── nord/
│   │   ├── colors.toml
│   │   └── wallpapers/            # theme-owned images, no external paths
│   ├── everforest/
│   │   ├── colors.toml
│   │   └── wallpapers/
│   └── darknight/
│       ├── colors.toml
│       └── wallpapers/
├── fonts/
│   └── fonts.toml                  # single authoritative font registry
├── templates/
│   ├── elephant/font-selector.toml.template
│   ├── elephant/wallpaper-selector.toml.template
│   ├── hyprland/colors.conf.template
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
│       ├── settings.ini.template
│       └── nautilus-integration.md
├── generated/
│   ├── elephant/font-selector.toml
│   ├── elephant/wallpaper-selector.toml
│   ├── wallpaper/current -> themes/<active>/wallpapers/<choice>
│   ├── hyprland/colors.conf
│   ├── waybar/style.css
│   ├── walker/style.css
│   ├── swayosd/style.css
│   ├── wofi/style.css
│   ├── wofi/selector-config
│   ├── foot/foot.ini
│   ├── mako/config
│   ├── nvim/theme-system.lua
│   └── gtk/{gtk-3.css,gtk-4.css,settings.ini}
├── bin/
│   ├── theme-engine.py
│   ├── nautilus-live-css.c
│   └── theme-selector
├── state/
│   ├── current-theme
│   ├── font
│   ├── last-apply.json
│   ├── wallpaper.json
│   └── wallpapers.json
├── backups/
│   ├── pre-runtime-<timestamp>/
│   ├── pre-runtime-apply-<timestamp>/
│   ├── pre-silenthill-<timestamp>/
│   └── <timestamp>/                 # one per apply
├── CHECKSUMS.sha256
├── MANIFEST.md
└── README.md
```

## Palette sources

| Theme | Source | Variant | Wallpaper |
|---|---|---|---|
| Nord | https://www.nordtheme.com/docs/colors-and-palettes | dark / default | `themes/nord/wallpapers/Mountains.jpeg` |
| Everforest | https://github.com/sainnhe/everforest (dark, medium; MIT) | dark | `themes/everforest/wallpapers/Silent-Hill-2.jpg` |
| Darknight | https://github.com/bjarneo/vantablack.nvim (Vantablack, MIT) | dark | `themes/darknight/wallpapers/The Dark Water.jpeg` |

Everforest mapping notes (upstream dark/medium palette identifiers):

- Everforest `bg0` (`#2D353B`) → `background.primary`
- Everforest `bg1` (`#343F44`) → `background.secondary` and `surface.primary`
- Everforest `bg2` (`#3D484D`) → `background.tertiary`, `selection.background` and `surface.secondary`
- Everforest `bg3` (`#475258`) → `border.inactive`
- Everforest `bg4` (`#4F585E`) → `surface.elevated`
- Everforest `fg` (`#D3C6AA`) → `foreground.primary` and `selection.foreground`
- Everforest `grey2` (`#9DA9A0`) → `foreground.secondary` and `foreground.muted` for readable secondary text
- Everforest `blue` (`#7FBBB3`) → `accent.primary`, `status.info`, `border.active`
- Everforest `aqua` (`#83C092`) → `accent.secondary`
- Everforest `green`, `yellow`, `red` → `status.success`, `status.warning`, `status.error`

All palette values come from sainnhe's Everforest palette (MIT License, https://github.com/sainnhe/everforest). No colours were invented by ZNERTIA. See `third_party/licenses/everforest-MIT.txt`.

Darknight mapping notes (Vantablack palette identifiers):

- Vantablack `#0D0D0D` → `background.primary`
- Vantablack `#111111` → `background.secondary` and `surface.primary`
- Vantablack `#1A1A1A` → `background.tertiary` and `surface.secondary`
- Vantablack `#222222` → `selection.background` and `surface.elevated`
- Vantablack T7 `#E0E0E0` → `foreground.primary`, T6 `#C8C8C8` → `foreground.secondary`, T2 `#7A7A7A` → `foreground.muted`
- Vantablack `#FFFFFF` → `accent.primary` and `selection.foreground`, T5 `#B0B0B0` → `accent.secondary`
- Vantablack luminance tiers → monochrome `status.*` and `border.*` values

Darknight uses Vantablack palette values by Bjarne Oeverli (MIT License). See `third_party/licenses/vantablack-MIT.txt`.

## Semantic schema

All palettes use the same 19 keys:

```text
background.primary/secondary/tertiary
foreground.primary/secondary/muted
accent.primary/secondary
status.success/warning/error/info
border.active/inactive
selection.background/foreground
surface.primary/secondary/elevated
```

All values are `#RRGGBB`. Metadata is validated too: `id`, `name`, `variant`, `contrast`, `source`, `wallpaper`, `notes`.

## Placeholder convention

Templates use only these token forms:

```text
{{ palette.<group>.<key> }}
{{ palette.<group>.<key>.rgb }}        -> RRGGBB without '#'
{{ palette.<group>.<key>.rgba(0.88) }} -> rgba(r, g, b, 0.88)
```

The renderer resolves tokens by explicit lookup. It never uses `eval` or executes template content. Any unresolved or malformed placeholder aborts rendering.

## Keyboard shortcuts and menu frontend

```text
SUPER + SPACE       application launcher (Walker desktopapplications)
SUPER + ALT + SPACE System Control Center (Walker menus:control-center)
SUPER + K           keybindings reference (Walker dmenu)
SUPER + CTRL + T    theme selector (Walker menus:theme-selector)
SUPER + L           lock screen (Hyprlock)
BATTERY ICON        power profile menu (Walker menus:control-power-profiles)
ESCAPE (launcher)   System Control Center; otherwise passed through normally
```

The battery icon opens a compact Walker menu for **Performance**, **Balanced** and **Power Saver** with text aligned to the left. It is intentionally not listed in `System Control`. The menu delegates to `~/.local/share/znertia/system-control/bin/power-profile`, which drives `power-profiles-daemon`; the active profile is marked by its async status. The picker does not change the theme palette.

The theme selector is a native Elephant menu displayed by Walker. `bin/theme-selector` remains as a compatibility wrapper and delegates to `~/.local/share/znertia/system-control/bin/open-theme-selector`; it no longer invokes Wofi. The active theme is marked `active` by a read-only status command, Enter applies the highlighted theme, and Escape closes without applying anything.

The typography selector lives at `Walker → System Control → Style → Font`. Its Elephant menu is generated from `fonts/fonts.toml`, and selection delegates to `control-center-action font:<id>` → `theme-engine.py font-set <id>`. The menu contains no font configuration of its own.

The wallpaper selector lives at `Walker → System Control → Style → Wallpapers`. Its Elephant menu is regenerated on every theme switch and lists **only the active theme's** `themes/<id>/wallpapers/**`, so each theme shows only its own bundled images. Selection delegates to `control-center-action wallpaper:<theme>:<file>` → `theme-engine.py wallpaper-set <theme> <file>` and applies instantly. Switch theme first to browse that theme's images. The palette is never changed by this menu.

Walker uses `themes/theme-system/style.css`, a symlink into `generated/walker/style.css`. The stylesheet is rendered from the same palette and active font registry as every other integration. Walker 2.17 does not watch CSS files: `font-set` restarts only `walker.service` so the new typography is live on the next menu activation. A theme switch re-renders the stylesheet but does not restart Walker.

## Engine commands

```bash
~/.local/share/znertia/theme-system/bin/theme-engine.py validate
~/.local/share/znertia/theme-system/bin/theme-engine.py dry-run nord
~/.local/share/znertia/theme-system/bin/theme-engine.py dry-run everforest
~/.local/share/znertia/theme-system/bin/theme-engine.py current
~/.local/share/znertia/theme-system/bin/theme-engine.py set nord
~/.local/share/znertia/theme-system/bin/theme-engine.py set everforest
~/.local/share/znertia/theme-system/bin/theme-engine.py prepare everforest  # render only, no state change
~/.local/share/znertia/theme-system/bin/theme-engine.py rollback           # undo the last apply
~/.local/share/znertia/theme-system/bin/theme-engine.py font-list          # registered font ids/labels
~/.local/share/znertia/theme-system/bin/theme-engine.py font-current      # active font id
~/.local/share/znertia/theme-system/bin/theme-engine.py font-status caskaydia-cove
~/.local/share/znertia/theme-system/bin/theme-engine.py font-status jetbrains-mono
~/.local/share/znertia/theme-system/bin/theme-engine.py font-set caskaydia-cove
~/.local/share/znertia/theme-system/bin/theme-engine.py font-set jetbrains-mono
~/.local/share/znertia/theme-system/bin/theme-engine.py wallpapers              # list curated images (* = choice)
~/.local/share/znertia/theme-system/bin/theme-engine.py wallpaper-current       # resolved active image
~/.local/share/znertia/theme-system/bin/theme-engine.py wallpaper-set nord Lake.png
```

`set` uses an explicit allowlist, validates TOML/schema/hex values, renders all templates, rejects unresolved placeholders, writes generated files atomically, creates a timestamped backup, installs live links, applies settings, reloads supported apps, and saves state. If any step fails, it restores the backup and refreshes apps best-effort.

## Application integration

| Target | Mechanism | Live behaviour |
|---|---|---|
| Hyprland | Managed `source = .../generated/hyprland/colors.conf` appended once to `hyprland.conf`; `hyprctl reload config-only` | Active/inactive borders and shadow update immediately. All other settings remain in the main config. |
| Hyprlock | `~/.config/hypr/hyprlock.conf` symlink to `generated/hyprlock/hyprlock.conf`; rendered by theme-engine from active palette, the stable `generated/wallpaper/current` link and font | Lock screen uses the active wallpaper with a translucent blur, a compact frosted password block, "Enter Password" prompt, and palette-driven accent/fail/capslock states. Wallpaper swaps do not rewrite this config. |
| Waybar | `~/.config/waybar/style.css` symlink; config has `reload_style_on_change: true`; Waybar restarted safely | Background, text, workspaces, tooltips, borders and module states use the palette. `config.jsonc` now uses Lucide image modules for utility icons; native module behaviour is preserved. |
| Walker | `~/.config/walker/themes/theme-system/style.css` symlink; `config.toml` sets `theme = "theme-system"` | Launcher, control center, theme selector and the generated wallpaper selector use palette background, surface, foreground, selection, accent and border values. A thin, solid accent edge line and soft glow on the main box follow the active palette. CSS is reloaded on activation. |
| Wofi | `~/.config/wofi/style.css` symlink | Retained only as a rollback/legacy artifact; no active menu binding uses Wofi. |
| Foot | `~/.config/foot/foot.ini` symlink; existing terminals receive OSC 4/10/11/12/17/19 palette updates | New terminals use the generated config; running terminals recolour live. OpenCode's `system` theme receives `SIGUSR2` only when its TUI is attached to one of the detected terminal PTYs, causing it to re-query the updated palette. |
| Mako | `~/.config/mako/config` symlink; `makoctl reload` | Background, text and accent border update immediately. Notification behaviour is preserved. |
| SwayOSD | `~/.config/swayosd/style.css` symlink; `swayosd-server.service` restarts to reload | Sharp-cornered volume, brightness and lock-key OSD uses palette background, accent progress/icon and foreground label. Hyprland disables layer animation for the `swayosd` namespace. |
| GTK 3 / GTK 4 / libadwaita | `~/.config/gtk-{3,4}.0/gtk.css` symlinks to generated palette CSS; `gtk-theme=Adwaita-dark`, `color-scheme=prefer-dark` | Normal startup-only theming: a theme switch rewrites the generated CSS and other GTK apps show the new palette after restarting. Theme switching never force-closes them. |
| Nautilus | Explicit `window.nautilus-window` rules in `gtk-4.css.template`; user-local Nautilus launcher preloads `libnautilus-live-css.so` and DBus activation uses the same launcher | The scoped GTK4 CSS shim reloads `~/.config/gtk-4.0/gtk.css` when generated CSS changes, so Nautilus recolours live without restarting; the shim no-ops in every non-Nautilus process. |
| Evince / Disks / Iotas | User wrappers launch the stock `/usr/bin` apps with an isolated config home containing no themed `gtk.css`, sharing dconf (and GTK bookmarks for Evince/Disks); Disks D-Bus activation uses the same wrapper | Evince, Disks and Iotas stay on their stock system GTK/libadwaita default appearance and ignore ZNERTIA theme palettes. |
| Neovim | `~/.config/nvim/colors/theme-system.lua` symlink to `generated/nvim/theme-system.lua`; LazyVim sets `colorscheme = "theme-system"` | Core syntax, treesitter, LSP diagnostics and UI highlights use the active palette. A 1s watcher re-sources the generated colorscheme in running Neovim instances after a theme switch. |
| Icons | `icons/` registry + renderer; `generated/icons/current` symlink | Lucide interface icons and vendored brand marks (Hyprland logo) are tinted from the same palette during `set`/`prepare`/rollback. Native application artwork is not affected. See `icons/README.md`. |

### Typography

`fonts/fonts.toml` is the only place font families, CSS stacks and the shared size are defined. An optional `waybar_scale` keeps Waybar icon sizes height-normalized across fonts with different vertical metrics (JetBrainsMono uses `0.88` so its bar stays 31px like CaskaydiaCove). `theme-engine.py` resolves them into template tokens (`font.family`, `font.mono`, `font.css`, `font.mono-css`, `font.pango`, `font.mono-pango`, `font.foot`) so no component config hardcodes a family. The generated `font-selector` Elephant menu is also rendered from this registry; the active font entry carries `state = ["active"]` so Walker highlights it with the same accent glow as the theme, wallpaper and power-profile selectors, and adding a font requires one registry entry and `theme-engine.py prepare`, not menu edits.

| Target | Source of font | Refresh on `font-set` |
|---|---|---|
| Foot | `[main] font={{ font.foot }}` (Mono variant, fontconfig pattern) | New windows only; foot 1.28 cannot change family in an existing window. |
| Waybar | `font.css` in generated CSS | Full Waybar restart in a transient user unit so Pango loads a fresh font map (CSS-only reload cannot discover a newly installed font bundle). |
| Walker | `font.mono-css` in generated CSS | `walker.service` restart (Walker 2.17 has no CSS file monitor). |
| GTK 3 / GTK 4 / Nautilus | `font.css`, `gtk-font-name={{ font.pango }}` and gsettings `font-name` / `document-font-name` / `monospace-font-name` | gsettings font keys update live; CSS-level font details are startup-only except Nautilus, whose scoped shim reloads its CSS file live. |
| Mako | `font={{ font.pango }}` | `makoctl reload`. |
| SwayOSD | `font.mono-css` in generated OSD stylesheet | `swayosd-server.service` restart. |
| Hyprlock | `font.mono` in generated config | New lock-screen process reads the updated config. |
| Greetd / gtkgreet | `font.mono` in generated `gtkgreet.css` | `font-set` refreshes the generated stylesheet; rerun the login stage to copy it to `/etc/greetd`. |
| Wofi | `font.mono-css` (legacy rollback artifact) | Not active. |

Current registered fonts are `caskaydia-cove` (CaskaydiaCove Nerd Font, default) and `jetbrains-mono` (JetBrainsMono Nerd Font). Font selection is stored in `state/font` and applied without touching theme, wallpaper, Hyprland or icon state. All themes render from the active font, so theme switching preserves it.

Preserved GNOME interface settings: `icon-theme`, `cursor-theme`, font antialiasing/hinting/rgba-order.

## Wallpaper

Backend: `swaybg 1.2.2` (user-local upstream build, selected via `~/.local/bin/swaybg`; Debian `1.2.1-1` retained for rollback). Each theme owns its images in `themes/<id>/wallpapers/`; `colors.toml` stores a **theme-relative** path, so moving or renaming files in `~/Downloads` can never break the system. Files in Downloads were copied, never removed.

| Theme | Curated images | Default |
|---|---|---|
| Nord | `Mountains.jpeg`, `Lake.png`, `Earth.png` | `Mountains.jpeg` |
| Everforest | `Silent-Hill-2.jpg`, `Tree-Tops.jpg` | `Silent-Hill-2.jpg` |
| Darknight | `The Creation of Adam.jpg`, `The Dark Water.jpeg` | `The Dark Water.jpeg` |

`state/wallpapers.json` remembers one choice per theme. Switching theme applies that theme's remembered image; `wallpaper-set` on the active theme applies instantly (~0.4s), while `wallpaper-set` on an inactive theme only records the preference.

All consumers use the stable `generated/wallpaper/current` symlink: swaybg, both GNOME background URI keys and Hyprlock. Flipping that symlink is the only wallpaper mutation, so generated configs stay byte-identical and theme switches remain sub-second. `state/wallpaper.json` records the resolved image separately for status output. swaybg is owned by `theme-wallpaper.service`, so it lives in its own cgroup and survives menu-provider restarts; the engine tracks that PID and only terminates processes launched with a curated image or the stable link. Historical `~/Downloads` paths are kept in a frozen legacy list solely to recognise pre-migration swaybg processes.

Elephant loads static TOML menus once at service startup, so a switch that changes the active-theme wallpaper selector schedules a short delayed restart of `elephant.service`. The restart happens after the menu action exits, preventing systemd from killing the action and its wallpaper process; Walker reconnects to the fresh provider automatically. The Wallpapers menu therefore shows the new theme's images instead of keeping the previous theme's entry list. Wallpaper-only selections do not trigger a menu restart.

The image itself is not recoloured: no image-processing dependency was installed. The Everforest look comes from the Everforest palette applied across the UI.

## Backups and rollback

Every apply creates `backups/<timestamp>/` containing exact copies/symlink targets of changed files, previous generated files and state, managed gsettings values, and previous wallpaper state. Font applies are included: `state/font` and the three managed font gsettings are backed up and restored. `font-set` also updates the rollback pointer, so `rollback` undoes the most recent theme **or** font apply. Named `backups/pre-font-integration-<timestamp>/` snapshots were taken before this font work.

Pre-runtime snapshots:

- `backups/pre-runtime-<timestamp>/` — foundation before runtime code was added.
- `backups/pre-runtime-apply-<timestamp>/` — live configs and gsettings before the first apply.
- `backups/pre-silenthill-<timestamp>/` — project files before the Everforest/Silent Hill visual changes.

### Undo the last apply

```bash
~/.local/share/znertia/theme-system/bin/theme-engine.py rollback
```

### Return to either theme at any time

Press `SUPER + CTRL + T`, or run `theme-engine.py set nord|everforest|darknight`.

### Full removal back to the original pre-runtime state

Run these from a Hyprland session:

```bash
# Undo every recorded apply, newest first.
while ~/.local/share/znertia/theme-system/bin/theme-engine.py current >/dev/null 2>&1; do
    ~/.local/share/znertia/theme-system/bin/theme-engine.py rollback
done

# Restore the pre-runtime live snapshot (adjust timestamp if needed).
SNAP="$HOME/.local/state/znertia/theme/backups/pre-runtime-apply-20261122-162813"
cp -a "$SNAP/files/hyprland.conf" "$HOME/.config/hypr/hyprland.conf"
cp -a "$SNAP/files/waybar-style.css" "$HOME/.config/waybar/style.css"
cp -a "$SNAP/files/wofi-style.css" "$HOME/.config/wofi/style.css"

# Restore managed gsettings values.
gsettings set org.gnome.desktop.interface gtk-theme 'Adwaita'
gsettings set org.gnome.desktop.interface color-scheme 'default'
gsettings set org.gnome.desktop.background picture-uri 'file:///usr/share/backgrounds/gnome/adwaita-l.jpg'
gsettings set org.gnome.desktop.background picture-uri-dark 'file:///usr/share/backgrounds/gnome/adwaita-d.jpg'

# Reload affected services.
hyprctl reload config-only
makoctl reload
pkill -x waybar
setsid waybar >/dev/null 2>&1 &

# Remove the project.
rm -rf "{{CORE_HOME}}/theme-system"
```

No other application configuration needs restoration. Do not use the older `hyprland.conf.bak.*` files; they belong to unrelated earlier changes.

## Known limitations

- GTK 4/libadwaita can still ignore experimental CSS; this project uses documented custom properties and ordinary GTK CSS only.
- Live palette sync is intentionally limited to terminal/Foot (OSC) and Nautilus (scoped GTK4 CSS shim). Other GTK apps keep startup-only user CSS and must be restarted to show a theme change.
- Evince, Disks and Iotas are intentionally excluded from ZNERTIA theming and remain on their stock system GTK/libadwaita default appearance. Their wrappers isolate `XDG_CONFIG_HOME` away from the themed `gtk.css` files while preserving dconf settings.
- The Nautilus shim is compiled from `bin/nautilus-live-css.c` into `~/.local/lib/znertia/libnautilus-live-css.so`; the user-local Nautilus launcher builds it automatically on first launch (or when stale) using the base `gcc`/`libc6-dev` packages, and loads it only into Nautilus.
- Existing Foot windows recolour live through OSC updates; the font family still needs a new terminal (foot has no live family switch).
- GTK gsettings font keys and named-theme CSS reload live for apps launched with the live environment.
- Walker 2.17 has no CSS file monitor; `font-set` restarts `walker.service`, which closes any open Walker window.
- Elephant loads static TOML menus once at service startup. After deploying content changes to an existing menu such as `font-selector.toml` or the active-theme wallpaper selector, restart `elephant.service` once so the new entries are loaded (the theme engine schedules this automatically only for the wallpaper selector it rewrites on theme switches).
- The selectors mark the active value with a plain-text status suffix; selected values remain plain ids.
- Screenshots were captured from the running session; pixel-level visual comparison is not automated in this environment.
- The Silent Hill 2 image is displayed unmodified; no recolouring was applied.

## Checksums

`CHECKSUMS.sha256` lists SHA-256 hashes for all project files except itself. `MANIFEST.md` has the complete inventory.
