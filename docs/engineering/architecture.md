# ZNERTIA architecture

## Purpose

ZNERTIA is a Debian 13 + Hyprland desktop project by ZERO DISPLACEMENT. This
repository contains the portable desktop source, installer, deployment contract,
update infrastructure, and upstream/runtime inventory. Installed systems are
the runtime instances.

ZNERTIA separates its managed core from user configuration. Core scripts,
defaults, themes, templates, and generated output live under
`~/.local/share/znertia` (with state under `~/.local/state/znertia`). Editable
user configuration is seeded once into `~/.config` and is never overwritten by
deployments or updates.

## Source-of-truth layers

Let `<config-home>` be the single directory returned by
`znertia_config_core.config_home_dir`: `$XDG_CONFIG_HOME` when it is non-empty
and valid, otherwise `~/.config`. A non-empty XDG value must be absolute;
invalid values are rejected rather than silently relocated. No legacy tree is
migrated. See [`configuration.md`](../configuration.md#authoritative-configuration-home-resolution).

```text
Git source (defaults)
  └── render / copy / fetch
        ├── ZNERTIA core              (~/.local/share/znertia: scripts, defaults, templates)
        ├── user configuration        (<config-home>: seeded once, never overwritten)
        ├── generated theme output    (~/.local/share/znertia/theme-system/generated)
        ├── runtime artifacts         (~/.local/share: versioned upstream runtimes)
        └── user/system state         (~/.local/state, ~/.cache)

User override tree (<config-home>/znertia/overrides)
  └── compose with rendered defaults
        └── effective live configuration
```

- **Git owns** portable source, documentation, templates, manifests, and tests.
- **The theme engine owns** generated output and the live symlinks into it.
- **The deploy tool owns** conflict detection, override composition, backups,
  atomic writes, and service reload ordering.
- **The user owns** the override tree, render-token profile, added
  themes/wallpapers, and state.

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
  └── grim, slurp, wl-copy, notify-send, satty, foot, nvim
```

## Path policy

1. Live paths stay unchanged apart from remapping `~/.config` destinations in
   the versioned manifest to `<config-home>`; no second config root is used.
2. Portable source uses tokens such as `{{HOME}}`, `{{CONFIG_HOME}}`,
   `{{BACKLIGHT_DEVICE}}`, and `{{LOCALE}}`.
3. Shell actions may use `$HOME`.
4. Formats that do not reliably expand environment variables receive rendered
   absolute paths at deploy time.
5. Generated targets must exist before dependent symlinks are created or
   repaired.
6. A destination that is not owned by the manifest is a conflict, not a file to
   overwrite.

Rendered `{{HOME}}/.config` paths in the canonical Hyprland sources and
generated Elephant Setup icons are not reintroduced; config-owned paths use
`{{CONFIG_HOME}}`. See
[`configuration.md` XDG rendering verification](../configuration.md#xdg-rendering-verification).

## Canonical configuration

Editable user configuration lives under the canonical tree
`<config-home>/znertia/config`, deployed from `src/znertia/config`. Hyprland
keeps its required entrypoint at `<config-home>/hypr/hyprland.conf`, but that
file is a rendered shim: it sources the canonical modular entrypoint and
retains the theme-system managed colour block. Settings are split by concern
(monitors, input, keybindings, appearance, and so on) instead of one monolithic
file.

`<config-home>/znertia/config/index.json` is the validated allowlist for the
single Walker `Setup` menu. Menu values carry stable file IDs only; System
Control resolves an ID through the canonical validated index. Separate `inspect`
(no creation), `open` (existing override only), and `create` (explicit safe
seed) operations share the user-owned override root at
`<config-home>/znertia/overrides`. The backwards-compatible Setup editing route
(`open-edit`) explicitly dispatches managed files in place and creates an
override only for an overridable editing request; it never replaces an existing
override. The editor opens the returned path. Deployment composes any existing
override with the rendered default using the strategy declared in the index, so
upgrades change defaults without discarding user customisation; already-created
replacement overrides retain the documented user-ownership trade-off.
Single-file categories open directly; multi-file categories use submenus.
Generated output, state, and backups are rejected by validation and are never
exposed through Setup.

See [`configuration.md`](../configuration.md) for the layout, index schema,
extension steps, and generated-file rules.

## Runtime boundaries

- Upstream binaries, fonts, provider `.so` files, and application archives are
  runtime artifacts. They are fetched from pinned sources with checksums.
- State, caches, logs, and backups are never versioned.
- System-level infrastructure, including NetworkManager connection files and
  installer-owned ZRAM/system disk configuration, is outside the user config
  deployment tree; the installer writes `/etc` directly where required.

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
