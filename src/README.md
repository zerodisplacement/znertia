# Source tree

This directory will contain ZNERTIA-owned source only. No live desktop
configuration has been copied here yet.

Intended layout:

```text
src/
├── branding/             ZNERTIA wordmark + Plymouth theme source
├── hypr/                 Hyprland config and custom utilities
├── waybar/               Waybar config and scripts
├── walker/               Walker configuration
├── elephant/             provider config and handwritten menus
├── system-control/       control-center scripts
├── theme-system/         engine, themes, templates, fonts registry, icons
├── installer/            ZNERTIA software installer
├── nvim/                 ZNERTIA Neovim integration only
├── systemd/user/         user service units
└── bin/                  launcher wrapper templates
```

Rules:

- Portable templates use `{{HOME}}`, `{{CONFIG_HOME}}`, and related tokens.
- Generated output is never stored here.
- Third-party binaries and fonts are never stored here.
- Machine-specific values are supplied by local overrides at deploy time.
- Each import must preserve ownership boundaries from `../OWNERSHIP.md`.
