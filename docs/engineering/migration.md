# Migration plan (historical record)

> **Historical document:** this records the original plan for importing the ZNERTIA desktop into Git. Paths and commands below describe the migration-era layout; current runtime paths are documented in [Architecture](architecture.md), [Deployment](deployment.md), and [Configuration and Setup](../configuration.md).

## Scope

This migration moves the ZNERTIA-owned desktop implementation into Git without
breaking a working desktop. It does not move third-party runtimes, generated
output, state, backups, secrets, or machine-specific system configuration.

## Boundaries

### In scope

- Hyprland configuration and custom utilities.
- Waybar config, style source, and network status script.
- Walker configuration and theme link contract.
- Elephant custom menus and provider configuration.
- System Control scripts.
- Theme engine, palettes, templates, font registry, icon subsystem.
- ZNERTIA installer source.
- Neovim theme integration.
- User systemd units.
- Launcher wrapper templates.

### Out of scope

- Upstream binaries, provider `.so`, application archives, font binaries.
- Generated theme output and generated menus.
- Theme/installer/waybar backups and test results.
- Caches, logs, `__pycache__`.
- Browser profiles, keyrings, Flatpak data, Trash.
- NetworkManager connections, `/etc/fstab`, `/etc/network/interfaces`.
- ZRAM and other system-level infrastructure (the installer owns the ZRAM
  drop-in separately).
- Display-manager/autologin changes.

## Import order

1. **Foundation** — repository structure, ownership model, ignore rules,
   deployment manifest, upstream manifest, notices, architecture docs.
2. **Theme system** — `bin`, `themes`, `templates`, `fonts/fonts.toml`, `icons`,
   sanitized docs. Exclude generated, state, backups.
3. **Installer** — `bin`, `lib`, `tests`, README. Exclude `.backups`, caches,
   logs, pycache.
4. **Desktop shell** — Hyprland, Waybar, Walker, Elephant menus, System Control,
   user units, wrappers, Neovim integration.
5. **Runtime manifests** — versions, URLs, checksums, licenses. No binaries.
6. **Deploy tooling** — preflight, render, backup, symlink repair, service
   reload, rollback.
7. **Clean-install validation** — disposable home or temporary user.
8. **Reference-machine cutover** — backups, staged deploy, verification on a controlled machine.
9. **System infrastructure** — separate approved phase, not part of Beta source
   migration.

## Path handling

Portable source uses tokens:

```text
{{HOME}}
{{CONFIG_HOME}}
{{DATA_HOME}}
{{STATE_HOME}}
{{CACHE_HOME}}
{{RUNTIME_DIR}}
{{USER}}
{{BACKLIGHT_DEVICE}}
{{LOCALE}}
```

Formats that cannot reliably expand environment variables receive absolute
rendered paths at deploy time. Live paths are not relocated.

## Exclusions

Never import:

- `**/generated/**`, `**/state/**`, `**/backups/**`, `**/.backups/**`
- `**/backup/**`, `**/test-results/**`
- `**/__pycache__/**`, `*.pyc`, caches, logs
- `*.so`, provider libraries, upstream runtimes, archives
- `*.ttf`, `*.otf`, font bundles
- `.env`, keys, tokens, credentials, `.netrc`, auth files
- browser profiles, keyrings, Flatpak data, Trash
- NetworkManager connection files
- machine-specific host, storage, network, locale, keyboard, backlight values

## Verification before cutover

```bash
git ls-files | grep -E '(generated|state|backups|__pycache__|\.log$)'   # empty
grep -RInE '/home/[a-z]' src deploy docs                                # no unintended hits
python3 -m compileall -q src
sh -n src/system-control/bin/* src/bin/* src/hypr/brightness-control.sh
```

Theme-system checks once imported:

```bash
python3 src/theme-system/bin/theme-engine.py validate
python3 src/theme-system/bin/theme-engine.py dry-run
python3 src/theme-system/bin/theme-engine.py font-list
python3 src/theme-system/bin/theme-engine.py wallpapers
```

## Cutover verification (reference machine)

```bash
hyprctl reload
systemctl --user daemon-reload
systemctl --user restart elephant.service walker.service theme-wallpaper.service
systemctl --user status elephant.service walker.service theme-wallpaper.service
python3 ~/.config/theme-system/bin/theme-engine.py validate
python3 ~/.config/theme-system/bin/theme-engine.py current
python3 ~/.config/theme-system/bin/theme-engine.py font-current
python3 ~/.config/theme-system/bin/theme-engine.py wallpaper-current
pgrep -a -f 'waybar|mako|walker|elephant|swaybg'
ls -l ~/.config/waybar/style.css ~/.config/hypr/hyprlock.conf \
      ~/.config/foot/foot.ini ~/.config/mako/config
gsettings get org.gnome.desktop.background picture-uri
journalctl --user -u walker.service -u elephant.service \
           -u theme-wallpaper.service --since '10 min ago'
```

## Rollback

1. Restore the pre-deploy backup set.
2. Run `theme-engine.py rollback` if the theme state was changed.
3. Restore previous runtime `current` links.
4. Restart affected user services.
5. Re-run validation.

Existing rollback references remain in place during migration:

- `~/.config/theme-system/backups/`
- `~/.config/znertia-installer/.backups/`
- `~/.config/waybar/backup/`

These are state, not source, and must not be committed.

## Known risks

| Risk | Mitigation |
| --- | --- |
| Hardcoded `/home/<user>` paths | Tokenise; CI grep |
| Generated output deleted before symlink repair | Generate and validate first |
| Waybar version skew | Pin user-local runtime and wrapper order |
| User edits overwritten | Manifest ownership, preflight, backups |
| Secrets or machine data committed | Ignore rules, review, secret scan |
| Service restart races | Ordered restart and status checks |
| State reset on upgrade | Preserve state and local overlays |
| Unknown session launch path | Do not change display-manager/login during migration |
