# ZNERTIA architecture

## Purpose

ZNERTIA is a Debian 13 + Hyprland desktop implementation. This repository owns
the portable source for the desktop, the deployment contract, and the upstream
inventory. The live desktop remains the runtime instance.

The initial repository does not contain live configuration. Source imports are
separate, reviewable steps so the working desktop on Dexter is never placed at
risk by an unreviewed mass copy.

## Source-of-truth layers

```text
Git source
  └── render / copy / fetch
        ├── live user configuration   (~/.config, ~/.local/bin)
        ├── generated theme output    (~/.config/theme-system/generated)
        ├── runtime artifacts         (~/.local/share)
        └── user/system state         (~/.local/state, ~/.cache)
```

- **Git owns** portable source, documentation, templates, manifests, and tests.
- **The theme engine owns** generated output and the live symlinks into it.
- **The deploy tool owns** conflict detection, backups, atomic writes, and
  service reload ordering.
- **The user owns** local overrides, added themes/wallpapers, and state.

## Components

| Component | Responsibility | Source ownership |
| --- | --- | --- |
| Hyprland | Compositor, keybindings, workspace rules | `source` |
| Waybar | Status bar layout, modules, click actions | `source` + generated style |
| Walker | Launcher frontend and provider selection | `source` + generated theme |
| Elephant | Providers and keyboard-driven menus | `source` menus + runtime providers |
| System Control | Launcher/control-center actions and status | `source` |
| Theme system | Palettes, templates, icon registry, font registry, rendering | `source` |
| Installer | Curated APT/Flatpak software management TUI | `source` |
| Neovim integration | Theme sync plugin | `source` integration only |
| User services | Walker, Elephant, wallpaper lifecycle | `source` units |

## Dependency direction

```text
theme-system (palettes, templates, icons, fonts)
  ├── Hyprland generated colours
  ├── Waybar style
  ├── Walker theme
  ├── foot, mako, GTK, Neovim, hyprlock, btop, wofi
  └── Elephant generated menus

system-control
  ├── Walker / Elephant
  ├── Hyprland (hyprctl)
  ├── theme-system engine
  ├── PipeWire / power-profiles-daemon / D-Bus
  └── grim, slurp, wl-copy, foot, nvim
```

## Path policy

1. Live paths stay unchanged.
2. Portable source uses tokens such as `{{HOME}}`, `{{CONFIG_HOME}}`,
   `{{BACKLIGHT_DEVICE}}`, and `{{LOCALE}}`.
3. Shell actions may use `$HOME`.
4. Formats that do not reliably expand environment variables receive rendered
   absolute paths at deploy time.
5. Generated targets must exist before dependent symlinks are created or
   repaired.
6. A destination that is not owned by the manifest is a conflict, not a file to
   overwrite.

## Runtime boundaries

- Upstream binaries, fonts, provider `.so` files, and application archives are
  runtime artifacts. They are fetched from pinned sources with checksums.
- State, caches, logs, and backups are never versioned.
- System-level infrastructure, including ZRAM and NetworkManager connection
  files, is outside the initial source migration.

## Installer boundary

The fresh-system installer is a separate component from the desktop source:

- `install.sh` is a small public bootstrap that verifies and starts a release.
- `installer/` orchestrates independent stages A-F and owns the journal and lock.
- `deploy/` renders, plans, verifies, and applies the deployment manifest during
  Stage D, with backups and automatic rollback.
- `src/` remains the only source for ZNERTIA-owned desktop files.

The installer does not duplicate the deployment contract. It consumes
`deploy/manifest.toml` and `bootstrap/upstream.toml`. See
[`installer-architecture.md`](installer-architecture.md).

See [`deployment.md`](deployment.md) and [`migration.md`](migration.md).
