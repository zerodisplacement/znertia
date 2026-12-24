# Ownership model

Every path touched by ZNERTIA belongs to exactly one ownership class. The classification determines whether it is versioned, generated, preserved, or never touched. The class definitions and path mappings are declared in [`deploy/manifest.toml`](../../deploy/manifest.toml).

`<config-home>` below is the authoritative directory returned by the shared XDG configuration-home resolver: non-empty valid `XDG_CONFIG_HOME`, otherwise `~/.config`. `XDG_CONFIG_HOME=""` means unset. Non-empty relative or invalid values are rejected, not relocated; no legacy tree is merged or migrated. Existing overrides stay at `<config-home>/znertia/overrides`. See [Configuration and Setup](../configuration.md).

## Ownership world

| Tree | Owner | Update behaviour |
| --- | --- | --- |
| `~/.local/share/znertia/` | ZNERTIA | Core scripts, defaults, templates, index, installer, wrappers, and generated theme output; updated by deployments and updates. |
| `<config-home>/` (`~/.config`) | User | Seeded once from ZNERTIA defaults when missing; existing user files are never overwritten. |
| `~/.local/state/znertia/` | ZNERTIA / state | Theme state, deployment state, update state, backups, and logs; preserved across updates. |
| `~/.local/bin/` | Link targets | Symlinks to ZNERTIA wrapper commands in `~/.local/share/znertia/bin/`. |
| Runtime trees under `~/.local/share/` | Runtime | Versioned upstream runtimes fetched with pinned checksums. |

## Classes

| Class | Versioned | Meaning | Deployment behaviour |
| --- | --- | --- | --- |
| `source` | Yes | Hand-maintained ZNERTIA code, templates, defaults, or generated-at-deploy core files | Render/copy atomically; compose declared user overrides into effective files where supported |
| `default` | No (generated from source) | User-owned configuration seeded into `~/.config` | Seed only when target is missing; never overwrite or delete existing user files |
| `generated` | No | Theme output produced by the theme engine | Regenerate; never edit by hand; never commit |
| `link` | No | Symlinks from `~/.config` or `~/.local/bin` into core/generated targets | Create or repair only after the target is verified |
| `state` | No | Active theme, font, wallpaper, logs, caches, update state | Preserve across upgrades; never commit |
| `runtime` | No | Upstream binaries, fonts, providers, runtime trees | Fetch from pinned sources with checksums; never commit |
| `local` | No | Machine-specific render tokens and user overrides | Preserve; ignore in Git; compose overrides with default precedence |
| `ignore` | No | Unrelated application data, system files, secrets, browser data, keyrings, Trash | Never inspect, copy, or modify during deployment |

## Component mapping (summary)

| Component | Live location | Class | Repo source |
| --- | --- | --- | --- |
| System Control | `~/.local/share/znertia/system-control/` | `source` | `src/system-control/` |
| Theme engine and assets | `~/.local/share/znertia/theme-system/{bin,themes,templates,icons}`, `fonts/fonts.toml` | `source` | `src/theme-system/` |
| Theme generated output | `~/.local/share/znertia/theme-system/generated/` | `generated` | never committed |
| Theme state and backups | `~/.local/state/znertia/theme/{state,backups}/` | `state` | — |
| Configuration index | `~/.local/share/znertia/config/index.json` | `source` | `src/znertia/config/index.json` |
| ZNERTIA Software | `~/.local/share/znertia/znertia-installer/` | `source` | `src/znertia-installer/` |
| Wrapper commands | `~/.local/share/znertia/bin/*`, symlinked into `~/.local/bin/*` | `source` + `link` | `src/bin/*.template` |
| Application desktop entries | `~/.local/share/znertia/applications/*.desktop` symlinked into `~/.local/share/applications/` | `source` + `link` | `src/applications/` |
| Default Hyprland config | `~/.local/share/znertia/defaults/hypr/*` seeded to `~/.config/hypr/*` | `source` → `default` | `src/znertia/config/hyprland/`, `src/hypr/` |
| Default Waybar config | `~/.local/share/znertia/defaults/waybar/*` seeded to `~/.config/waybar/*` | `source` → `default` | `src/waybar/` |
| Default Walker config | `~/.local/share/znertia/defaults/walker/config.toml` seeded to `~/.config/walker/config.toml` | `source` → `default` | `src/walker/config.toml` |
| Default Elephant config and menus | `~/.local/share/znertia/defaults/elephant/*` seeded to `~/.config/elephant/*` | `source` → `default` | `src/elephant/` |
| Default fastfetch/btop/swayosd/environment | `~/.local/share/znertia/defaults/*` seeded to matching `~/.config/*` | `source` → `default` | `src/fastfetch/`, `src/btop/`, `src/swayosd/`, `src/environment.d/` |
| Neovim (LazyVim starter) | `~/.local/share/znertia/defaults/nvim/` seeded to `~/.config/nvim/` | `source` → `default` | `src/nvim/` |
| Theme palettes/font registry | seeded to `~/.config/theme-system/{themes,fonts}/` | `default` | `src/theme-system/` |
| User services | `~/.local/share/znertia/defaults/systemd/user/` seeded to `~/.config/systemd/user/`; enablement links generated | `source` → `default` + `generated` | `src/systemd/user/` |
| Generated app configs | `~/.config/hypr/hyprlock.conf`, `waybar/style.css`, `swayosd/style.css`, `walker/themes/.../style.css`, `foot/foot.ini`, `mako/config`, GTK CSS/settings, btop theme, Neovim colors, wofi style, Elephant selector menus | `link` | into theme generated output |
| Elephant providers | `~/.config/elephant/providers/*.so` | `runtime` | fetched with checksums |
| Runtime trees | `~/.local/share/{nvim-runtime,walker-runtime,elephant,satty,bluetui,nmrs-tui,localsend}/`, `~/.local/share/fonts/{CaskaydiaCove,JetBrainsMono}/` | `runtime` | fetched with checksums |
| Local render tokens | `~/.config/znertia/local.toml` | `local` | never committed |
| User overrides | `<config-home>/znertia/overrides/` | `local` | never committed |
| Installer | repo checkout / ISO | `source` | `install.sh`, `bootstrap.sh`, `installer/`, `iso/` |
| Update infrastructure | repo + `/usr/libexec/znertia-update-helper`, `/var/lib/znertia/`, `/etc/znertia/` | `source` / system | `deploy/`, `system/`, `migrations/` |
| Debian applications | APT-managed paths | `runtime` | installed by Stage B, not deploy |
| ZRAM config | `/etc/systemd/zram-generator.conf.d/10-znertia.conf` | `ignore` in user deploy | installer-owned drop-in |
| Browser/keyring/Flatpak/Trash/caches | user data directories | `ignore` | never touched |
| `/etc/fstab`, `/etc/network/interfaces` | system | `ignore` in user deploy | installer-owned |

## Rules

1. `source` files must be portable. Host-specific values are rendered from local overrides at deploy time.
2. `default` files are user-owned once seeded. Deployment never overwrites, rewrites, or deletes an existing file in `~/.config`.
3. `generated` output is always disposable and reproducible from `source`.
4. `link` entries may only point into a verified generated or core target.
5. `state` must survive upgrades. Deployment must not reset the active theme, font, wallpaper, or user choices.
6. `runtime` artifacts are fetched, checksummed, and licensed. They are not source files and must not appear in Git history.
7. `local` takes precedence over repository defaults and is ignored by Git. Per-file overrides live under `<config-home>/znertia/overrides/` and are composed with the rendered default at plan time. Deployment never writes or deletes that tree. Override creation is a separate explicit Setup/CLI operation, not performed by inspection.
8. `ignore` paths are outside the deployment contract. They are not copied, scanned, or modified.
9. Editing an effective rendered file in place is outside the contract. Customise through the user file under `~/.config` or an override.
10. Rollback restores only live paths changed by the run from backups and restores prior deployment state. It never removes, rewrites, restores, truncates, or changes mode on user overrides or unknown user files. Files created by the run are removed only when they did not exist before it; directories are never a reason to remove user data.

## Never commit

- Generated theme output or generated menus.
- Theme, installer, Waybar, or update backups and test results.
- Caches, logs, `__pycache__`, compiled Python.
- Credentials, tokens, keys, `.netrc`, auth files, keyrings.
- Browser profiles, Flatpak data, Trash, NetworkManager connection files.
- Third-party binaries, provider `.so` files, font files, archives, and runtime assets. The single deliberate exception is the locally built greeter `system/gtkgreet/gtkgreet-znertia`, produced from `src/login/gtkgreet-onestep.patch`.
- Machine-specific host, network, storage, locale, backlight, or personal paths.
