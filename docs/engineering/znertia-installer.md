# ZNERTIA Software

A keyboard-first curses interface for discovering, inspecting, installing and
removing software through the existing APT and Flatpak backends.

This is an orchestration layer, not a replacement package manager. All package
operations are delegated to `apt-get`/`dpkg` and `flatpak`, run as the normal
user. The interface itself never runs as root and never asks for a password.

## Launch

```sh
~/.local/share/znertia/znertia-installer/bin/znertia-installer
```

Options:

- `--section discover|all|runtimes|installed|updates` — choose the initial section.
- `--refresh` — rebuild metadata caches on launch.
- `--version`, `--help` — standard CLI information.

The System Control Center entry **Packages** launches the same
command in Foot.

## Layout

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ ZNERTIA  │ Software Installer                             ◐ 2 warnings     │
├────────────────────┬─────────────────────────────────────────────────────┤
│  Library           │ Discover                            5 packages      │
│› ◉ Discover        │ Curated applications and tools from APT and Flatpak. │
│                    │                                                     │
│  ▦ All Packages    │ › ⌕ Search applications, packages and runtimes  ⚑  │
│                    │                                                     │
│  ❐ Runtimes        │    Builder          Develop software for GNOME     │
│                    │  ✓ Firefox ESR      Web browser based on Firefox    │
│  ✓ Installed    1  │    VLC              Multimedia player and framework │
│                    │                                                     │
│  ↑ Updates         │ ┌─ Package details ─────────────────── 1-5/11 ─┐   │
│                    │ │ VLC media player                  Available │   │
│                    │ │ Description  VLC is a free and open source… │   │
│                    │ │ Repository   Flatpak · flathub              │   │
│  Nord    ?  Help   │ │ Version      3.0.21                         │   │
│                    │ └─────────────────────────────────────────────┘   │
├────────────────────┴─────────────────────────────────────────────────────┤
│ VLC media player ·  Flatpak  ·  3.0.21  ·  142.8 MB      Details  Install │
└──────────────────────────────────────────────────────────────────────────┘
```

The shell is a centred, sharp terminal window drawn entirely with the active
theme's foreground and accent colours on a transparent background. Every
internal stroke is a thin, bold cell border; no panel rectangles are painted
with an opaque background. A slim header carries the ZNERTIA wordmark, the
current app name and the live loading/warning state. Below it, a narrow icon
rail lists the five views; labels appear when the terminal is wide enough and
collapse to icons on small windows. The main column contains the view title
and description, a single search field (with the Discover type-filter chip),
the scrolling package list, and a separate details card. The bottom action bar
shows the current selection or mark count on the left and two contextual
buttons on the right, so primary actions are always visible without a shortcut
legend.

Rows keep a stable name, summary and source/size rhythm. Selected rows use an
accent rail and bold text; installed, update, low-level and marked items have
small status glyphs. Long names and summaries are clipped rather than wrapped,
and the scrollbar appears only when the list overflows. The detail card scrolls
independently with `[` / `]`; `Enter` opens the full, unclipped metadata
modal. Empty, loading and error states replace the list with a centred message
instead of leaving a blank pane.

The interface works down to 70 × 20 and expands up to the launcher's 960 × 605
default window. Narrow terminals hide the rail labels, shorten descriptions
and shrink the detail card, but never remove a view or an action.

The launcher's Foot window uses the Nerd Font already configured for the
desktop; icon glyphs are decorative and every view and action also has a text
label or keyboard shortcut.

## Views

- **DISCOVER** (default) — the curated APT/Flatpak application catalogue.
- **ALL PACKAGES** — every available APT package (69,937 in this image), built
  from the same `apt-cache dumpavail` metadata. Package roles are labelled;
  low-level system/development dependencies are prefixed with `!` in the list
  and carry a `WARNING` line in the detail pane.
- **RUNTIMES** — Flatpak runtime refs from the configured remote, deduplicated
  by application ID **and** branch. Dated branches remain distinct because
  they are different runtime ABIs. A Flathub remote configured in both user
  and system scope produces only one set of refs.
- **INSTALLED / UPDATES** — unchanged application-focused state views.

`Tab` / `Shift-Tab` moves between all five views. The view header reports the
number of matching packages, and `f` cycles the app/tool filter in DISCOVER and
ALL PACKAGES. The bottom action bar reports the current selection or marked
count and offers the matching primary action.

## Window

The System Control Center launches the installer through
`bin/znertia-installer-window`. It opens a small Foot window sized from the
focused monitor, centred as a floating window, with the Foot config's matching
`colors.alpha=0.75` (foot 1.21) or `colors-dark.alpha=0.75` (modern foot)
so the themed desktop remains visible. Hyprland matches the `znertia-installer`
app-id to keep that window floating and centred; running `bin/znertia-installer`
directly still uses the current terminal.

## Theme synchronization

The installer is a palette consumer of the existing theme system. On launch it
reads `~/.local/state/znertia/theme/state/current-theme` through the theme engine at
`~/.local/share/znertia/theme-system/bin/theme-engine.py` and maps that theme's
`themes/<id>/colors.toml` semantic palette onto every curses pair: background,
foreground, panels, selection, search, details, borders, action bar and modals.

- No theme or palette is duplicated in this component.
- The framed TUI paints with a transparent curses background, so Foot's
  active theme background is visible: blue-tinted Nord or green-grey
  Everforest. No second palette is introduced.
- Generated theme files are never edited by the installer.
- If the active theme changes while the TUI is open, the palette is rebound on
  the next keypress and the screen is redrawn.
- If the active theme is unreadable, the engine's first registered theme is
  used. If the theme engine is unavailable entirely, the TUI falls back to
  basic terminal colours.
- Secondary copy uses the theme system's `foreground.secondary` value, quiet
  accents use `border.active`, and borders use `border.inactive`, exactly as
  defined in the source palette.

## Keys

| Key | Action |
|---|---|
| `↑` `↓` / `j` `k` | move selection |
| `PgUp` `PgDn` | page |
| `Home` `End` / `g` `G` | first / last |
| `Tab` / `Shift-Tab` | switch section |
| `/` | focus search; `Esc` clears, `Enter` leaves search |
| `Space` | mark/unmark item and advance |
| `a` / `c` | mark all visible / clear marks |
| `f` | cycle Discover type filter: all → apps → tools |
| `Enter` / `v` | full details modal |
| `[` / `]` | scroll the information pane |
| `i` | install marked/current item (Discover, All Packages and Runtimes) |
| `x` | remove marked/current installed item |
| `U` | apply marked/current update |
| `r` | refresh metadata |
| `?` | help and warnings |
| `q` / `Ctrl-C` | quit |

Marked items take precedence over the cursor for actions. If nothing is
marked, the action applies to the highlighted item. Every operation opens a
confirmation modal showing the backend and what it will do; nothing is
executed on selection alone.

## Backends

### APT

- Catalogue from `apt-cache dumpavail`, cached under `~/.cache/znertia-installer/`.
  One metadata pass fills both the curated catalogue (`apt-packages.json`) and
  the complete catalogue (`apt-all-packages.json`).
- Installed state from `dpkg-query -W`.
- Updates from `apt-get -s upgrade`.
- Libraries, development files, docs and system packages are filtered out
  where practical. `f` further filters by best-effort package kind:
  desktop application, command-line tool or other package.
- Every install/remove/update is simulated with `apt-get -s` before
  confirmation. The confirmation shows new, upgraded and removed package
  counts plus any dependency removals.
- Real operations use `sudo apt-get ...` with inherited stdio, so sudo
  authenticates in the terminal, never inside the TUI.

### Flatpak

- Flathub is preconfigured: the system layer installs the vendored
  `/etc/flatpak/remotes.d/flathub.flatpakrepo` for system scope, and
  `znertia-first-login` idempotently registers the same remote for the user
  installation with `flatpak remote-add --user --if-not-exists`, preferring
  the vendored file so setup also works offline.
- Flathub catalogue from `flatpak remote-ls`; user scope is preferred. The
  same remote present in both user and system installations is indexed once.
- AppStream metadata (name, summary, description, developer, license,
  homepage, categories) is parsed once and cached; catalogue IDs without
  AppStream data degrade gracefully to remote-ls fields.
- `.BaseApp` refs, extension/tool refs and duplicate application branches are
  filtered from DISCOVER; `stable` is preferred over `lts`.
- RUNTIMES uses `flatpak remote-ls --runtime` and deduplicates by ID + branch,
  keeping dated branches distinct. Installed runtimes are read from both user
  and system installations, with the original installation scope preserved.
- Installed state from `flatpak list` in both user and system installations.
- Updates from `flatpak remote-ls --updates`.
- Install: `flatpak install --user --assumeyes flathub <ids...>`.
- Remove: `flatpak uninstall --user --assumeyes <ids...>` — never
  `--delete-data`; application data is preserved.
- Flatpak-specific fields (scope, origin, branch, download/installed size) are
  shown explicitly and are not mixed into APT semantics.

## Duplicate applications

Applications available from both backends are marked with `*` in the source
column and show an `ALSO` line in the detail pane. This is intentionally a
visible distinction: an APT package and a Flatpak app are not the same
installation, even when their names match.

## Safety and privacy

- All subprocesses use argument vectors; no shell strings, `eval` or
  unvalidated identifiers.
- Package IDs are validated against conservative regexes and loaded catalogue
  membership before mutating commands.
- The launcher refuses to start the TUI as root.
- No password is requested, stored or logged.
- Logs are ISO-timestamped in `~/.local/state/znertia-installer/installer.log`.
- Notifications use the existing Mako D-Bus service through `gdbus`; if that
  fails, the result is still shown in the UI and log.

## Caches and state

```text
~/.cache/znertia-installer/
    apt-packages.json
    apt-all-packages.json
    flatpak-packages.json
    flatpak-runtimes.json
    flatpak-appstream.json
~/.local/state/znertia-installer/
    installer.log
```

Caches are rebuilt with `r` or `--refresh`, or invalidated automatically by
TTL (APT: 6 h, Flatpak catalogue: 24 h, AppStream: source mtime).

## Known limitations

- Debian does not ship a complete AppStream catalogue here, so APT "type"
  classification is best-effort from debtags; many packages appear as
  `system package`. Roles in ALL PACKAGES are derived from `Section`, priority
  and name patterns, not from a full dependency database.
- The complete APT catalogue is searched in memory (about 70k records here);
  only the visible terminal rows are rendered.
- Flatpak AppStream data is currently read from the system Flathub metadata
  directory when the user installation has no AppStream copy yet. This is
  read-only and IDs are the same remote.
- System-scope Flatpak operations would require a working polkit agent; this
  installer uses the authorized user Flathub remote.
- APT operations require sudo authentication in the terminal.
- Walker/Elephant menus remain static; only the Packages entry
  launches this TUI.
- No update-all or autoremove shortcut is provided; each operation is explicit.

## Rollback

Remove the component directory and its runtime files:

```sh
rm -rf ~/.local/share/znertia/znertia-installer ~/.cache/znertia-installer ~/.local/state/znertia-installer
```

To restore the previous placeholder menu action, revert the two edited lines
in `~/.config/elephant/menus/control-install.toml` and the
`install-packages` case in `~/.local/share/znertia/system-control/bin/control-center-action`.
