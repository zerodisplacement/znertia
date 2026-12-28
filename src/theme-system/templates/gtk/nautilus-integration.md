# Nautilus / GTK integration notes

Nautilus 48 is a GTK 4 application linked against `libadwaita-1`. It does not consume a palette TOML file directly, so this project applies colour through three mechanisms:

1. `generated/gtk/gtk-3.css` → `~/.config/gtk-3.0/gtk.css`
2. `generated/gtk/gtk-4.css` → `~/.config/gtk-4.0/gtk.css`
3. gsettings:
   - `org.gnome.desktop.interface gtk-theme` → `Adwaita-dark`
   - `org.gnome.desktop.interface color-scheme` → `prefer-dark`

`generated/gtk/settings.ini` is also linked to `~/.config/gtk-3.0/settings.ini` for GTK 3 applications that read it at startup.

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

They are recorded in each apply backup for audit and rollback. The `font-name`, `document-font-name` and `monospace-font-name` keys are now managed from the central `fonts/fonts.toml` registry (via `theme-engine.py font-set`), not preserved as-is; their previous values are still captured in every backup. `gtk-theme` and `color-scheme` are intentionally identical for both themes because all palettes are dark; libadwaita ignores `gtk-theme` for palette purposes and `color-scheme` only controls light/dark mode.

## Live vs next-launch behaviour

- gsettings dark-mode and font keys are normally picked up by libadwaita applications without a restart.
- GTK 4 user CSS is read when a GTK 4 process starts. Nautilus is the only non-terminal app with live palette sync: the user-local Nautilus launcher builds (when missing or stale) and preloads `~/.local/lib/znertia/libnautilus-live-css.so` from the deployed `bin/nautilus-live-css.c`, which keeps a GTK CSS provider at priority 801 and reloads `~/.config/gtk-4.0/gtk.css` when the theme engine updates it. The shim exits immediately in every process whose comm is not `nautilus`.
- `~/.local/share/dbus-1/services/org.gnome.Nautilus.service` points DBus activation at the same user-local launcher, so Nautilus started from the desktop or D-Bus also gets live reload.
- Every other GTK app keeps normal startup-only user CSS: a theme switch rewrites the files, and those apps must be restarted before they show the new palette. They are never force-closed. Evince, Disks and Iotas are intentionally excluded and launch with an isolated config home that has no themed `gtk.css`, so they stay on their stock system GTK/libadwaita default appearance. Disks' user D-Bus service points at the same wrapper.
- Foot/terminal windows still recolour live via OSC palette updates.

## libadwaita limitations

GTK 4/libadwaita can ignore experimental or non-standard CSS. This stylesheet uses documented custom properties and ordinary GTK CSS properties only. Icon and cursor appearance come from the selected icon/cursor themes, not from the palette TOML values.
