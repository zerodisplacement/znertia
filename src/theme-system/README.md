# Themes, fonts and wallpaper

ZNERTIA uses one palette to keep the desktop consistent. Changing the theme
updates Hyprland, Waybar, Walker, Foot, Mako, Neovim, SwayOSD, GTK apps and
Hyprlock together.

## Changing the look

Open **Style** from System Control (`Super + Alt + Space`), or use the direct
shortcuts:

| What | Shortcut |
| --- | --- |
| Theme picker | `Super + Ctrl + T` |
| Wallpaper picker | `Super + Ctrl + Shift + T` |
| Font picker | `Super + Alt + Space` → **Style** → **Font** |

The active choice in each picker is highlighted. Enter applies it and Escape
closes the menu without changing anything.

## Themes

There are three themes:

- **Nord** — cool blue-grey, the default.
- **Everforest** — soft, muted greens.
- **Darknight** — black and grey monochrome.

Each theme brings its own palette and a set of wallpapers. Wallpaper choices
are remembered per theme, so switching away and back keeps the wallpaper you
picked for that theme.

## Fonts

Two fonts are registered:

- **CaskaydiaCove Nerd Font** (default)
- **JetBrainsMono Nerd Font**

Changing the font updates the terminal, editor, bar, launcher, login screen,
lock screen and other desktop components. Waybar's icon sizes are adjusted
slightly for JetBrainsMono so the bar stays the same height.

## What updates live

Theme changes apply immediately to the desktop, Waybar, Walker, Foot, OpenCode
and Nautilus. Most other GTK apps keep their current look until you reopen
them.

Evince, GNOME Disks and Iotas are intentionally left on the stock system theme.

## How it works

The theme engine lives at:

```text
~/.local/share/znertia/theme-system/bin/theme-engine.py
```

It reads `themes/`, `fonts/fonts.toml` and `templates/`, then renders the result
into `generated/`. App configs point at those generated files and should not be
edited by hand. Before a change, the previous files are saved in:

```text
~/.local/state/znertia/theme/backups/
```

You can keep personal overrides under `~/.config/theme-system/`, including a
theme palette or `fonts/fonts.toml`. Missing files fall back to the defaults in
`~/.local/share/znertia/theme-system/`.

## Useful commands

```sh
theme-engine.py current
theme-engine.py set everforest
theme-engine.py font-set jetbrains-mono
theme-engine.py rollback
theme-engine.py validate
```

Use the full path if `theme-engine.py` is not on your `PATH`:

```text
~/.local/share/znertia/theme-system/bin/theme-engine.py
```
