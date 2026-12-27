# Nautilus / GTK integration notes

Nautilus 48 is a GTK 4 application linked against `libadwaita-1`. It does not consume a palette TOML file directly, so this project applies colour through generated named themes and live gsettings switching:

1. `generated/gtk/gtk-3.css` and `generated/gtk/gtk-4.css` are wrapped with each toolkit's base stylesheet imports and written into two alternating named themes: `~/.local/share/themes/Znertia-Dark-A` and `~/.local/share/themes/Znertia-Dark-B`.
2. `theme-engine.py` writes the complete inactive named theme, then sets:
   - `org.gnome.desktop.interface gtk-theme` → the inactive `Znertia-Dark-*` name
   - `org.gnome.desktop.interface color-scheme` → `prefer-dark`
3. `~/.config/gtk-3.0/gtk.css` and `~/.config/gtk-4.0/gtk.css` link to palette-free generated user CSS (`gtk-user-3.css` / `gtk-user-4.css`). They must not contain palette declarations because user CSS has higher priority than the named theme and would mask live reloads.
4. Session environment carries empty `GTK_THEME` (Hyprland `environment.conf`, systemd/D-Bus propagation in `autostart.conf`). GTK treats empty `GTK_THEME` as unset and reads gsettings; libadwaita treats the variable as present and skips its fixed `Adwaita-empty` provider, allowing the named theme to style it and reload live.

`generated/gtk/settings.ini` is linked to both `~/.config/gtk-3.0/settings.ini` and `~/.config/gtk-4.0/settings.ini` for non-colour interface values only; it no longer pins `gtk-theme-name` or `gtk-application-prefer-dark-theme`.

## Why the GTK4 stylesheet is explicit

Libadwaita renders Nautilus surfaces using CSS custom properties such as `--window-bg-color`, `--headerbar-bg-color`, `--sidebar-bg-color` and `--accent-bg-color`. On this GTK 4.18 / libadwaita 1.7 stack, relying only on `@define-color` aliases was not enough to produce a visible palette change.

`templates/gtk/gtk-4.css.template` therefore does three things:

1. Declares libadwaita colour names with literal palette values.
2. Redeclares the CSS custom properties on both `:root` and `window`, using literal values and palette-derived `color-mix()` tints.
3. Adds explicit `window.nautilus-window` rules for the window, header bar, sidebar, file view, rows, selection, buttons, entries, popovers, dialogs and tooltips.

The `color-mix()` tints are derived only from existing semantic palette tokens. No new colour values are invented. They give each theme a distinct surface family:

| Surface | Nord | Everforest | Darknight |
|---|---|---|---|
| Window | `#3E4A54` slate blue | `#3B4B49` earthy green | `#0E0E0E` near-black |
| Header bar | `#4C5A67` steel blue | `#445954` forest green | `#0E0E0E` near-black |
| Sidebar | `#4A5B6B` deep blue | `#43585A` muted teal | `#111111` ink |
| Accent | `#88C0D0` frost blue | `#7FBBB3` Everforest teal | `#FFFFFF` pure white |

No palette schema change was needed. All themes keep the same 19 semantic keys; Nautilus is regenerated from the active palette on every theme switch like every other themed application.

## Visual language (borderless, single-surface)

`gtk-4.css.template` uses layout and tonal hierarchy instead of outlines:

- No grid lines: header-bar bottom borders, sidebar dividers, list cell/row
  separators, sidebar separators and split-button seams are removed. Regions
  are separated by their palette-derived surface tones only.
- One soft light-grey surface per hover/selection state, never nested boxes:
  `--hover-bg` (6% foreground) for hover and `--selected-bg` (11% foreground,
  14% when hovered) for selection. Sidebar rows, path-bar current location,
  list rows and grid cards all share this neutral language; selected sidebar
  icons and the current path crumb use the accent colour as a restrained cue.
- Grid cards: hover paints the inner `#NautilusViewCell` only; selection paints
  the outer `gridview > child` only and forces the inner cell transparent, so
  there can never be a box inside a box.
- List view: rigid cell-grid lines are removed; rows remain aligned to their
  columns and use a single rounded fill on hover/selection.
- Soft geometry: `--radius-xs: 4px` (menu rows, scrollbar thumbs),
  `--radius: 6px` (sidebar/list rows, header controls, entries, path crumbs)
  and `--radius-lg: 8px` (grid cards, popovers, dialogs, floating status pill).
- Header controls keep native compact sizing; no oversized padding, margins or
  button boxes. Popovers, tooltips, dialogs and the floating status bar are
  borderless elevated surfaces with a soft shadow.
- Header row alignment: Nautilus 48 renders the sidebar `AdwHeaderBar` at 46px
  while the content toolbar is 48px. The sidebar headerbar is pinned to 48px
  with zero vertical padding/margin so the `Files` title, search button and
  breadcrumb/navigation controls share one horizontal line.

## Preserved settings

The following interface values are intentionally left unchanged:

- `icon-theme`
- `cursor-theme`
- font antialiasing / hinting / rgba-order

They are recorded in each apply backup for audit and rollback. The `font-name`, `document-font-name` and `monospace-font-name` keys are managed from the central `fonts/fonts.toml` registry (via `theme-engine.py font-set`), not preserved as-is; their previous values are still captured in every backup. `gtk-theme` now alternates between the generated named themes and `color-scheme` stays `prefer-dark` because all palettes are dark.

## Live vs next-launch behaviour

- `theme-engine.py` writes the inactive generated named theme before changing `org.gnome.desktop.interface gtk-theme`; running GTK 3, GTK 4 and libadwaita apps reload the complete named theme when the name changes. Nautilus, Iotas, Disks and Evince were verified recolouring live on this stack.
- Existing user CSS in `~/.config/gtk-{3,4}.0/gtk.css` is palette-free so it cannot override the live named theme. `settings.ini` no longer pins the theme name.
- Empty `GTK_THEME` must be present when a GTK app starts; the Hyprland environment and autostart propagation set it for session services and D-Bus activation, and `theme-engine.py` refreshes them on apply. An app already running from before the first deployment of this environment must be relaunched once; later theme switches are live without closing apps.
- Foot terminals recolour live via OSC palette updates; only CSS-level typography changes still use the next freshly launched terminal.

## libadwaita limitations

GTK 4/libadwaita can ignore experimental or non-standard CSS. This stylesheet uses documented custom properties and ordinary GTK CSS properties only. Icon and cursor appearance come from the selected icon/cursor themes, not from the palette TOML values.
