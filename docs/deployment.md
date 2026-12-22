# Deployment architecture

## Configuration-home resolution

Deployment uses `znertia_config_core.config_home_dir`, the same resolver as
Setup, validation, override discovery/composition, and override creation. An
unset or empty `XDG_CONFIG_HOME` selects `~/.config`. A non-empty value must be
an absolute, NUL-free path; relative or invalid values fail closed. No legacy
tree is checked, merged, or migrated. See
[`configuration.md`](configuration.md#authoritative-configuration-home-resolution).

The shared result is `<config-home>`. In `deploy/manifest.toml`, `~/.config`
and `~/.config/...` destinations map to `<config-home>` and
`<config-home>/...`. `{{CONFIG_HOME}}` render tokens receive the same resolved
value. Overrides are read only from `<config-home>/znertia/overrides`; machine
tokens come from `<config-home>/znertia/local.toml` unless `--local-path` or
the caller explicitly supplies another location. `~/...` destinations outside
`~/.config` remain relative to `$HOME`. No deployment operation creates,
writes, deletes, backs up, or rolls back the override tree.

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

Editable configuration is deployed into the canonical tree at
`<config-home>/znertia/config`. The live `<config-home>/hypr/hyprland.conf` is
a rendered shim over the modular Hyprland entrypoint, and the Walker `Setup`
menus are generated from the validated
`<config-home>/znertia/config/index.json`. See
[`configuration.md`](configuration.md) before adding indexed files.

## Ownership classes at deploy time

| Class | Operation |
| --- | --- |
| `source` | Render tokens, compose the user override, copy atomically |
| `generated` | Run the owning generator; never copy from Git |
| `link` | Verify target, then create or repair symlink |
| `state` | Preserve in place; never delete on upgrade |
| `runtime` | Fetch versioned artifact, verify checksum, switch `current` symlink |
| `local` | Preserve in place; per-file overrides are composed into `source` files, never deployed themselves |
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
3. Load machine-local render tokens from `<config-home>/znertia/local.toml`.
4. Resolve dependencies from [`../bootstrap/upstream.toml`](../bootstrap/upstream.toml).
5. Fetch missing runtime artifacts into versioned directories and verify
   checksums.
6. Render portable templates into a temporary staging directory.
7. Compose user overrides from `<config-home>/znertia/overrides/` using the
   strategy declared in the validated Setup index.
8. Run preflight:
   - confirm required commands exist;
   - confirm destination ownership;
   - detect unknown conflicts;
   - reject malformed overrides;
   - confirm symlink targets will exist.
9. Back up every file that will change.
10. Deploy source-managed files atomically.
11. Run the theme generator.
12. Create or repair live symlinks.
13. Install wrappers and user units.
14. `systemctl --user daemon-reload`.
15. Enable required units (no live starts during a TTY install).
16. Restart only affected units when re-running in a live session.
17. Run the verification suite.

## Upgrade

1. Fetch and check out the target revision.
2. Compare the previous deploy manifest with the new manifest.
3. Preflight ownership and conflicts.
4. Validate overrides and compose defaults plus overrides.
5. Back up changed files.
6. Preserve state, local overlays, user themes, and user wallpapers.
7. Deploy changed source files only.
8. Regenerate derived output.
9. Repair symlinks.
10. Restart affected services.
11. Verify.
12. Roll back automatically on failure where possible.

### Configuration upgrades

Repository defaults may change on each release. An existing user override is
not rewritten or removed. For `hyprland-append`, current shipped defaults are
composed with the unchanged appended fragment on every plan; for `json-merge`,
the unchanged user object continues to merge; for `toml-replace` and
`text-replace`, an existing whole-file user override continues to replace the
shipped file. With no override, changed shipped defaults flow through. Unknown
files, invalid overrides for known files, and user data outside ZNERTIA's owned
live paths are preserved. Invalid known overrides or unsafe symlinks block
unsafe deployment rather than being repaired or discarded. Repeated plans and
upgrades are deterministic for the same defaults, overrides, render tokens, and
ownership state.

### Rollback safety

A failed run restores only live paths this run changed, from backups taken
before those changes, and restores prior deployment state. Paths created by
this run are removed only when they were absent before it. No user override or
unknown file is backed up, overwritten, restored, deleted, or chmodded.
Rollback never touches the override tree. It cannot undo independent user edits
or data the user changed separately; a rollback failure is reported rather than
deleting anything to force convergence.

## Dependency handling

- APT runtime packages and user-local runtimes are declared separately in
  `bootstrap/upstream.toml`.
- Build/test-only packages are not runtime dependencies.
- Waybar, foot, mako, swaybg, and Neovim come from Debian packages on a clean
  system; Walker, Elephant, Elephant providers, and the CaskaydiaCove and
  JetBrainsMono Nerd Fonts are user-local.
- User-local runtimes are versioned in place:
  `~/.local/share/walker-runtime/<version>`,
  `~/.local/share/elephant/<version>`, and
  `~/.config/elephant/providers/*.so`, each with the declared `current` link
  where applicable. Stage C installs them; Stage D never fetches.
- The installer must not run as root. Privileged package operations use a
  separate, narrow `sudo` argument vector.

## User customisation

- Machine render tokens live in `<config-home>/znertia/local.toml` and are
  ignored by Git.
- Per-file configuration overrides live in `<config-home>/znertia/overrides/`
  and are composed with versioned defaults at plan time. Deployment never
  writes, deletes, or backs up this tree. Malformed overrides, invalid or
  dangling symlinks, symlinked components, unsafe paths, and symlinked roots
  abort the deploy before any file is written. Unknown regular user files are
  preserved. See [`configuration.md`](configuration.md).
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
