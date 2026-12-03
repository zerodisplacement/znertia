# Deployment architecture

## Principles

1. **Preserve the working desktop.** A failed deploy must be recoverable without
   reinstalling the OS.
2. **Own only what is declared.** The manifest defines owned paths and classes.
   Unknown files are conflicts.
3. **Generate before linking.** Theme output must exist and validate before any
   live symlink is created or repaired.
4. **Never overwrite user state.** Theme, font, wallpaper, caches, logs, and
   backups survive upgrades.
5. **Keep runtime artifacts out of Git.** Upstream binaries and fonts are
   fetched, checksummed, and licensed separately.
6. **Dry-run first.** Every destructive operation has a preflight and a
   reversible backup.

## Ownership classes at deploy time

| Class | Operation |
| --- | --- |
| `source` | Render tokens, copy atomically, preserve user patch if supported |
| `generated` | Run the owning generator; never copy from Git |
| `link` | Verify target, then create or repair symlink |
| `state` | Preserve in place; never delete on upgrade |
| `runtime` | Fetch versioned artifact, verify checksum, switch `current` symlink |
| `local` | Preserve and merge with precedence |
| `ignore` | Do not inspect, copy, or modify |

The full mapping is in [`../deploy/manifest.toml`](../deploy/manifest.toml).

## Copy versus symlink

| Component type | Strategy | Reason |
| --- | --- | --- |
| Theme-generated CSS/config | Symlink into `generated/` | Regeneration is picked up by running applications |
| Generated Elephant menus | Symlink into `generated/` | Menus are derived from registries |
| `hyprland.conf`, `waybar/config.jsonc`, `walker/config.toml` | Rendered managed copy | Avoid making the live desktop depend on a checkout path |
| Handwritten menus and System Control scripts | Managed copy | Preserve actions, submenus, and local edits |
| Installer and theme engine source | Managed copy | Code must be versioned, not symlinked to a working tree |
| Upstream binaries, fonts, provider `.so` | Versioned runtime with `current` link | Atomic upgrades and clear provenance |
| State, logs, caches, backups | Preserve in place | Rollback and user continuity |

## Clean install

1. Verify GitHub authentication and repository privacy.
2. Clone the repository.
3. Load machine-local overrides from `~/.config/znertia/local.toml`.
4. Resolve dependencies from [`../bootstrap/upstream.toml`](../bootstrap/upstream.toml).
5. Fetch missing runtime artifacts into versioned directories and verify
   checksums.
6. Render portable templates into a temporary staging directory.
7. Run preflight:
   - confirm required commands exist;
   - confirm destination ownership;
   - detect unknown conflicts;
   - confirm symlink targets will exist.
8. Back up every file that will change.
9. Deploy source-managed files atomically.
10. Run the theme generator.
11. Create or repair live symlinks.
12. Install wrappers and user units.
13. `systemctl --user daemon-reload`.
14. Enable required units (no live starts during a TTY install).
15. Restart only affected units when re-running in a live session.
16. Run the verification suite.

## Upgrade

1. Fetch and check out the target revision.
2. Compare the previous deploy manifest with the new manifest.
3. Preflight ownership and conflicts.
4. Back up changed files.
5. Preserve state, local overlays, user themes, and user wallpapers.
6. Deploy changed source files only.
7. Regenerate derived output.
8. Repair symlinks.
9. Restart affected services.
10. Verify.
11. Roll back automatically on failure where possible.

## Dependency handling

- APT runtime packages and user-local runtimes are declared separately in
  `bootstrap/upstream.toml`.
- Build/test-only packages are not runtime dependencies.
- Waybar, foot, mako, swaybg, and Neovim come from Debian packages on a clean
  system; Walker, Elephant, Elephant providers, and CaskaydiaCove are
  user-local.
- User-local runtimes are versioned in place:
  `~/.local/share/walker-runtime/<version>`,
  `~/.local/share/elephant/<version>`, and
  `~/.config/elephant/providers/*.so`, each with the declared `current` link
  where applicable. Stage C installs them; Stage D never fetches.
- The installer must not run as root. Privileged package operations use a
  separate, narrow `sudo` argument vector.

## User customisation

- Machine overrides live in `~/.config/znertia/local.toml` and are ignored by Git.
- User overlays live under `~/.local/share/znertia/overlays/`.
- User-added themes and wallpapers under the theme tree are preserved.
- Custom utilities in `~/.local/bin` are detected as unowned conflicts and are
  never overwritten silently.
- Font and icon registry additions are merged rather than replaced.

## Verification gates

A deploy is not complete until:

- `theme-engine.py validate` succeeds;
- generated output exists;
- every expected symlink points to an existing target;
- required commands resolve;
- user services are active or explicitly reported as optional;
- no unowned path was overwritten;
- the pre-deploy backup set is recorded.

## Rollback

Rollback consists of:

1. Restoring the pre-deploy backup set.
2. Running `theme-engine.py rollback` where applicable.
3. Restoring the previous runtime `current` links.
4. Re-enabling and restarting the affected user services.
5. Re-running validation.

The deploy tool must never delete a backup before the post-deploy verification
passes.
