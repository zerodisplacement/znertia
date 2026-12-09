# Configuration and Setup

ZNERTIA keeps editable desktop configuration in one canonical tree and exposes
it through a single Walker path:

```text
Walker -> Setup -> Category -> Configuration file
```

Setup never runs a generated file and never accepts a path from menu data.
Category menus pass only an opaque ID (`config-file:<id>`). Categories with one
real file open that file directly; categories with multiple files use a
submenu.

## Authoritative configuration-home resolution

Every ZNERTIA configuration consumer uses one shared resolver,
`znertia_config_core.config_home_dir`. The resolved directory is called
`<config-home>` below.

1. If `XDG_CONFIG_HOME` is **unset** or set to the **empty string**, use
   `$HOME/.config` (normally `~/.config`).
2. If `XDG_CONFIG_HOME` is set to a non-empty value, it must be an absolute,
   NUL-free path. Use that directory exactly after lexical normalization; do not
   append `.config` or `znertia`.
3. A relative, `~`-prefixed, or otherwise invalid value is rejected with an
   actionable error. It is not replaced with `~/.config`. The XDG Base Directory
   convention that relative values are invalid is made explicit here.
4. An explicitly supplied `--config-home` for `znertia-config` is an explicit
   CLI choice and does not require `XDG_CONFIG_HOME`; otherwise the same
   `XDG_CONFIG_HOME`/`~/.config` rules apply.
5. Configuration-home resolution itself does not create a directory, migrate
   data, read a legacy `~/.config` tree, or copy an existing override. Override
   consumers separately reject symlinked components before reading or creating
   anything beneath the override root.

The canonical live paths are therefore `<config-home>/znertia/config`,
`<config-home>/znertia/overrides`, and `<config-home>/znertia/local.toml`.
Existing overrides at the resolved location remain discoverable. Nothing is
merged from both `~/.config` and `$XDG_CONFIG_HOME`, and nothing is silently
relocated. Deployment remaps `~/.config/...` entries in its versioned manifest
to `<config-home>/...`; it does not anchor ZNERTIA configuration independently
to `~/.config`. `~/...` destinations unrelated to `~/.config` still use `$HOME`.

Throughout the rest of this document, `~/.config` in an example denotes the
default `<config-home>`, not an additional path to check when `XDG_CONFIG_HOME`
is set.

## Three ownership layers

Every indexed configuration file has three distinct versions:

| Layer | Location | Owner | Deployment behaviour |
| --- | --- | --- | --- |
| `default` | `src/...` in the repository | ZNERTIA | Versioned, rendered with tokens, then composed with any override |
| `override` | `~/.config/znertia/overrides/...` | The user | Never written, deleted, or backed up by deployment |
| `effective` | The managed live path (`~/.config/...`) | ZNERTIA | Deterministic result of applying the override to the default |

The effective file is not stored twice. It is reconstructed on every plan from
the current default and the current override, so the result is reproducible
from the release plus the user's override tree.

Direct edits to the effective file are outside the contract. Once a file has
been deployed, a later deployment replaces it. A plan warns when it detects such
an out-of-band edit and names the override path to use instead.

## Canonical tree

Repository source and live paths line up directly:

| Repository source | Live path |
| --- | --- |
| `src/znertia/config/index.json` | `~/.config/znertia/config/index.json` |
| `src/znertia/config/hyprland/*.conf` | `~/.config/znertia/config/hyprland/*.conf` |
| `src/hypr/hyprland.conf.template` | `~/.config/hypr/hyprland.conf` |

The live `~/.config/hypr/hyprland.conf` is a small rendered shim. Hyprland
requires that filename, so the shim sources the canonical entrypoint and then
contains the theme-system managed colour block in the exact form the theme
engine expects. The real settings live in the modular files:

```text
~/.config/znertia/config/hyprland/
├── hyprland.conf       entrypoint; sources every module below
├── monitors.conf
├── programs.conf
├── autostart.conf
├── environment.conf
├── appearance.conf
├── animations.conf
├── layouts.conf
├── misc.conf
├── input.conf
├── windowrules.conf
└── keybindings.conf
```

Keep the entrypoint limited to `source` lines. Add new settings to the module
that owns them, then deploy and reload Hyprland. Do not move the managed colour
block out of `~/.config/hypr/hyprland.conf`; the theme engine replaces that block
when a theme is applied.

## Index registration

`~/.config/znertia/config/index.json` is the only list of files Setup can open.
It is validated before use. Every file entry has:

| Field | Meaning |
| --- | --- |
| `id` | Stable lowercase identifier used by menu values (`config-file:<id>`) |
| `label` | Text shown in Walker |
| `subtext` | Optional metadata (kept for tooling; Walker does not render it) |
| `path` | Path relative to the config home (`~/.config` by default) |
| `icon` | Icon ID from the theme-system registry |
| `keywords` | Optional search terms |
| `merge` | Override strategy; see below. Omitted or `none` means managed |

Categories have the same fields without `path`/`subtext`, plus a description.
Category and file order in the index is the order Walker displays. Walker shows
only the main text for each entry; descriptions are metadata and are not drawn
under the label.

Validation rejects:

- absolute paths, `~`, backslashes, empty components, `.`, `..`, and hidden
  path components;
- duplicate category or file IDs;
- missing files and paths that resolve outside the config home, including
  symlink escapes;
- generated, state, and backup trees such as `theme-system/generated`,
  `theme-system/state`, and `znertia/backups`;
- unsupported schema versions, invalid icon IDs, and unknown merge strategies.

To add a file:

1. Add the real file to the canonical tree (or another owned config path). Keep
   application-required names and extensions.
2. Register the file in `src/znertia/config/index.json` with a new unique ID, a
   path relative to `~/.config`, and an explicit `merge` strategy.
3. Add the file to `deploy/manifest.toml` if it is not already covered by an
   existing source mapping.
4. Regenerate the Setup menus from the index.
5. Run the validator and the test suite.

```sh
# Live index and live menus (after the file is deployed):
~/.config/system-control/bin/znertia-config validate
~/.config/system-control/bin/znertia-config menus --output "$HOME/.config/elephant/menus"

# Validate a repository index against the live config tree, then write source
# menus with portable icon paths:
python3 src/system-control/bin/znertia-config \
  --index src/znertia/config/index.json \
  --config-home "$HOME/.config" \
  menus --output src/elephant/menus --home-template '{{HOME}}'

python3 -m unittest discover -s tests -t . -v
```

The source menu files `src/elephant/menus/control-setup*.toml` are generated and
committed so deployment and review are deterministic. Multi-file categories get
a `control-setup-<category>.toml` submenu; a single-file category is rendered as
a direct `config-file:<id>` action in `control-setup.toml`. Do not hand-edit the
generated menus; change the index and regenerate.

## Override strategies

The `merge` field selects an explicit, format-aware strategy. There is no
generic text merge: each strategy either operates on the file's real structure
or replaces the whole file after validation.

| `merge` | Behaviour | Used by |
| --- | --- | --- |
| `hyprland-append` | Append the override after the rendered default inside a marked comment block. Later Hyprland directives win. | Hyprland modules and entrypoint |
| `json-merge` | Parse both documents as JSON objects and merge recursively. Nested objects merge; any non-object value (including arrays) from the override replaces the default. | Reserved for structured JSON configuration |
| `toml-replace` | Validate both documents with `tomllib`, then use the override whole. TOML has no include mechanism, so a partial structural merge would silently reorder arrays of tables. | Walker, Elephant menus, theme palettes and fonts |
| `text-replace` | Validate UTF-8 and reject NUL bytes, then use the override whole. | Waybar `config.jsonc` (JSONC comments make a JSON merge unsafe) and the network status script |
| `none` | The file is managed by ZNERTIA and is not overridable. Setup opens the live path. | System Control scripts and the configuration tool |

Strategy-specific validation:

- `hyprland-append` rejects unbalanced braces and unterminated strings. Braces
  inside comments and quoted strings are ignored. An empty or comment-only
  override is a no-op, so seeding an override does not change behaviour.
- `json-merge` rejects invalid JSON and requires both documents to be objects.
- `toml-replace` and `text-replace` reject an empty override, so a stray blank
  file cannot erase a working configuration.
- Every strategy rejects NUL bytes and invalid UTF-8.

## Override paths

Overrides mirror the config home, with one shortening rule: files under the
canonical `~/.config/znertia/config/` tree drop the `znertia/config/` prefix so
the override tree stays readable.

| Live path | Override path |
| --- | --- |
| `~/.config/znertia/config/hyprland/input.conf` | `~/.config/znertia/overrides/hyprland/input.conf` |
| `~/.config/walker/config.toml` | `~/.config/znertia/overrides/walker/config.toml` |
| `~/.config/waybar/config.jsonc` | `~/.config/znertia/overrides/waybar/config.jsonc` |

Additional safety rules:

- override paths are derived from the validated index, never from menu data;
- `..`, `.`, empty components, absolute paths, `~`, backslash traversal,
  lexical escapes, and resolved symlink escapes are rejected;
- an override target must be a regular file; symlinked target files and
  dangling symlinks are rejected and are never replaced;
- the override root and **every existing path component**, including ancestors,
  intermediate directories, nested components, and the target, are checked;
  symlinks are rejected, not followed;
- a symlinked or otherwise invalid root is an error, while a truly missing
  root is allowed only when explicitly creating an override. A dangling
  symlink is not a missing directory. Setup inspection/validation, override
  creation, planning, composition, and deployment apply the same rule;
- safe directory creation checks each component; `mkdir(parents=True)` is not
  used for override trees;
- unknown regular files under the override tree are preserved and reported as
  warnings, so a typo does not silently do nothing; unknown user data is never
  deleted or overwritten;
- deployment never creates, rewrites, deletes, or backs up the override tree.

## Inspecting, opening, and explicitly creating overrides

Configuration inspection and override creation are separate operations. The
CLI never silently creates an override merely because `resolve` or `inspect`
was called.

```sh
# Print the currently effective source path; create nothing.
znertia-config inspect <id>
znertia-config resolve <id>          # backwards-compatible inspection alias

# Print an existing user override; fail if none exists; create nothing.
znertia-config open <id>

# Explicitly create a seed if missing; return an existing override unchanged.
znertia-config create <id>
znertia-config resolve <id> --create # explicit compatibility form
```

For a managed file (`merge = "none"`), `inspect` returns the live path; `open`
and `create` report that no user override exists. `inspect` returns an existing
user override when one exists, otherwise it returns the currently effective
live/default source without changing it. Opening defaults for inspection
therefore does not freeze future upstream improvements.

`create` is side-effect free only in its no-clobber sense: it returns an
existing regular override byte-for-byte unchanged; it never replaces or
rewrites it. Repeated or concurrent creation attempts cannot clobber a user
file. Invalid or unknown IDs, unreadable defaults for a new override, and unsafe
override paths produce clear errors. No override is removed on failure.

For a newly created overridable file, the seed is:

| Strategy | Seed |
| --- | --- |
| `hyprland-append` | A comment header explaining precedence. It is a no-op until directives are added. |
| `json-merge` | `{}`, which merges to the default unchanged. |
| `toml-replace`, `text-replace` | A copy of the currently effective/live file, so creation does not change behaviour before the user edits it. |

Creation uses a checked temporary file in the target directory plus atomic
no-clobber hard-link publication. All existing path components are checked;
nothing is created through a symlink. Parent directories are created safely.
Temporary files are removed. The existing target is never opened for writing.

Once a replacement override exists, upgrades no longer change that file until
the override is edited or deleted. That is the documented trade-off of
`toml-replace` and `text-replace`: the user owns the whole file. `hyprland-append`
keeps default upgrades flowing because only the appended fragment is user-owned.
With no override, new shipped defaults continue to appear. Inspection alone
never creates an override that would block an upgrade.

## Opening files

Category menus pass only an opaque ID, for example
`config-file:hyprland-input`, to `control-center-action`. For an overridable
file, the currently `open-edit` compatibility operation calls `create`, which
creates an override only for this explicit editing request; it never replaces
an existing override. It returns the live path for managed files. Separate
`inspect`, `open`, and `create` CLI operations cover side-effect-free
inspection, existing-override-only opening, and explicit creation. The action
then launches the configured editor inside `foot`. Invalid or unknown IDs,
unreadable defaults, and unsafe override paths are logged and launch nothing.

The older `config:*` actions remain as compatibility aliases for scripts and
bookmarks, but the Setup menu uses only validated index IDs.

## Known follow-ups for subsequent work

This integration preserves currently verified implementation; it does not fix
the following known issue. With non-default `XDG_CONFIG_HOME`, planner targets
move to `<config-home>`, but some shipped rendered sources still contain
`{{HOME}}/.config` or `$HOME/.config` paths. Confirmed areas include:

- `src/hypr/hyprland.conf.template`;
- `src/znertia/config/hyprland/hyprland.conf`;
- `src/znertia/config/hyprland/programs.conf`;
- `src/znertia/config/hyprland/autostart.conf`;
- `src/znertia/config/hyprland/keybindings.conf`;
- generated Setup icon-path rendering.

A later task should route those source paths through `{{CONFIG_HOME}}` or the
appropriate generated config-home token and add a rendered-output regression
test. No XDG template changes are made in this publication-only mission.

## Failure behaviour

Overrides are validated during planning, before anything is written:

- a malformed override adds an `override_errors` entry and makes the plan fatal;
- deployment and validation refuse to continue while override errors exist;
- a missing or unrenderable default is reported separately as a missing source;
- an unknown override is a warning, not a failure, because it is user data.

The engine still backs up every effective file it changes and rolls back the
live files and deployment state if a later step fails. Overrides are outside
that transaction and are never modified, so rollback cannot destroy them.

Use a dry run to see the same diagnostics without writing:

```sh
./install.sh --dry-run
```

## Generated and user-owned files

- `~/.config/theme-system/generated/**` is derived output. Never edit it and
  never add it to the index.
- `~/.config/znertia/overrides/**` is user-owned per-file override input. It is
  not deployed, not indexed as an editable file, and not backed up.
- `~/.config/theme-system/state/**`, `~/.config/znertia/state/**`,
  `~/.config/znertia/backups/**`, and similar state/backup trees are not
  configuration and are excluded.
- User-added themes, wallpapers, local overrides, caches, logs, and backups stay
  user-owned. They are not deployed from Git and must not be added to the
  manifest or the Setup index unless they become an owned, editable source file.

`~/.config/znertia/local.toml` is a separate, older mechanism: it supplies
machine-level render tokens such as `BACKLIGHT_DEVICE`, `KEYBOARD_LAYOUT`, and
`LOCALE`. It does not customise individual files; use the override tree for
that.
