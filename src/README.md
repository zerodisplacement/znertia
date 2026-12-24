# Source tree

This directory contains ZNERTIA-owned source assets and configuration templates.

## Layout

```text
src/
├── branding/             ZNERTIA wordmark and Plymouth theme source
├── hypr/                 Hyprland config templates and utilities
├── waybar/               Waybar config templates and scripts
├── walker/               Walker configuration
├── elephant/             Elephant provider config and menus
├── system-control/       System Control scripts and menu actions
├── theme-system/         Theme engine, palettes, templates, fonts, icons
├── znertia-installer/    ZNERTIA Software package manager TUI (APT + Flatpak)
├── nvim/                 ZNERTIA Neovim integration
├── btop/                 btop configuration (uses generated theme-system theme)
├── fastfetch/            fastfetch dashboard configuration
├── environment.d/        Session environment defaults (editor)
├── systemd/user/         User service units
├── znertia/config/       Canonical editable config + Setup index
└── bin/                  Launcher wrapper templates
```

## Rules

- Portable templates use tokens such as `{{HOME}}` and `{{CONFIG_HOME}}` where needed.
- Generated theme output is never stored here.
- Setup menus under `elephant/menus/control-setup*.toml` are generated from
  `znertia/config/index.json` and committed as deterministic, reviewable source.
- Third-party binaries and fonts are never stored here. (The only vendored
  binary is the custom one-form greeter under `../system/gtkgreet/`.)
- Machine-specific values are supplied at deploy time (local overrides/rendering).
- Ownership/classification rules are defined in [`../docs/engineering/OWNERSHIP.md`](../docs/engineering/OWNERSHIP.md).
