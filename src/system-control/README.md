# System Control Center (Walker)

This directory is the user-scoped control-center layer for the Zero Displacement desktop. Walker is the only interactive menu frontend; Elephant supplies applications and native custom menus. Wofi is no longer referenced by any active menu binding.

## Layout

```text
~/.config/walker/config.toml                 Walker's own config
~/.config/walker/themes/theme-system/        palette-derived CSS (theme-system symlink)
~/.config/elephant/menus/*.toml              native Elephant/Walker menu definitions
~/.local/share/znertia/system-control/bin/                small interface/action scripts
~/.local/share/znertia/theme-system/templates/walker/     CSS template rendered by theme-engine.py
~/.local/share/znertia/theme-system/icons/                Lucide registry + menu icon adapters
~/.local/share/znertia/theme-system/generated/icons/     palette-tinted icons (`current` symlink)
```

Architecture:

- **Interface:** Walker config + native Elephant TOML menus.
- **Navigation:** Elephant `submenu`/`parent` fields, not a custom UI or daemon. Style's Themes, Font and Wallpapers entries all use this native parent chain.
- **Actions:** small POSIX scripts in `bin/`; no arbitrary command execution from menu data.
- **Theme & typography:** `~/.local/share/znertia/theme-system/bin/theme-engine.py` remains authoritative; fonts come from `~/.local/share/znertia/theme-system/fonts/fonts.toml`.
- **Icons:** custom-menu icon fields resolve through `~/.local/share/znertia/theme-system/icons/registry/icons.toml`. The native `desktopapplications` provider and its artwork are not modified.

## Keybindings

| Shortcut | Action | Entry point |
|---|---|---|
| `Super + Space` | Application launcher | `bin/open-launcher` (Walker `desktopapplications` provider) |
| `Super + Alt + Space` | System Control Center | `bin/open-control-center` (Walker `menus:control-center`) |
| `Super + Ctrl + T` | Theme selector | `bin/open-theme-selector` (Walker `menus:theme-selector`) |
| `Super + Ctrl + Shift + T` | Wallpaper selector | `bin/open-wallpaper-selector` (Walker `menus:theme-system-wallpapers`) |
| Battery icon in Waybar | Power Profile menu | `bin/open-power-profiles` (Walker `menus:control-power-profiles`) |
| `Print` or `Ctrl + Shift + S` | Screenshot region | `bin/znertia-screenshot region` |
| `Shift + Print` | Screenshot full screen | `bin/znertia-screenshot full` |
| `Walker → Trigger → Screenshot` | Screenshot submenu (Full Screen, Select Region) | `bin/control-center-action screenshot-*` |
| `Escape` in a direct `Super + Space` launcher | Close immediately | Walker top-level close (no submap) |
| `Escape` in a launcher opened from `Apps` | Return to System Control Center | `bin/launcher-escape` via the menu-origin submap |

Provider openers use Walker's in-place provider activation (`walker --provider ...`) when another provider is visible, and open fresh when hidden; only same-provider activation toggles closed. This removes the close/reopen round-trip while keeping provider state reset deterministic: the variant matches `is_stay_open_explicit_provider`, clears the list, and never sends async `menus:parent` updates. Because Walker merges bundled provider actions by action name, `config.toml` explicitly unsets the bundled `menus:parent` fallback action; otherwise its built-in `Escape` binding survives config merge and races asynchronous menu queries. Walker reads its config once at service start, so the wrapper records the loaded config stamp and menu openers restart an active `walker.service` when a refreshed config differs, ensuring updates take effect on the next menu open without relogin. Shared transition/escape locks serialize rapid inputs, `refresh_graphical_env` takes a pure-shell stat fast path when already attached to live Hyprland, and `layerrule = no_anim on, match:namespace walker` removes the 700 ms layer fade so open/switch/close is immediate. The application launcher keeps Escape origin-aware: a direct `Super + Space` launcher never arms the launcher submap and closes immediately through Walker's top-level close binding. A launcher opened from `System Control -> Apps` (`open-launcher --from-menu`) arms the launcher submap only after it is visible; `launcher-escape` invalidates the watcher token, holds a single-flight lock, verifies Walker is still visible, resets the submap, and calls `open_walker_provider control-center menus:control-center ...` directly to return in place to System Control via synchronous provider activation (never async `menus:parent`). `walker-submap-watcher` resets the submap if the menu-origin launcher closes or is superseded. Within System Control menus Escape always uses Walker's top-level close binding (no async provider queries); submenus rely on that clean close with no redundant Back/Cancel rows. Escape elsewhere is never intercepted and cannot open Walker over another application.

Escape closes the top-level menu without activating anything; submenus rely on that clean Walker top-level close (there are no redundant Back/Cancel rows). The Power Profile menu likewise cancels straight back to the desktop. Power actions run immediately from the System menu after a logind capability check; the old confirmation submenus are no longer referenced. **Packages** launches the ZNERTIA Software TUI for APT/Flatpak operations; **Updates** remains the separate approval-gated ZNERTIA source updater.

## Menu map

- **Apps** — application launcher; File Roller (Archive Manager) and Volume Control (pavucontrol) are hidden from Walker while retaining archive MIME handling and Waybar/Trigger audio access. LocalSend is installed as a verified user-local runtime and appears in the launcher as LocalSend.
- **Trigger** — Night Light ON/OFF toggle backed by a user-session `hyprsunset` at 4500 K; **Screenshot** opens a native submenu with two choices: **Full Screen** and **Select Region**, both through the unified `bin/znertia-screenshot` command; **Wi-Fi** launches `nmrs-tui` (falling back to `nmtui`), **Bluetooth** launches `bluetui` (falling back to `bluetoothctl`), and **Audio** launches `pavucontrol`.
- **Power profiles** — Performance / Balanced / Power Saver, backed by `power-profiles-daemon`; reachable only from the Waybar battery icon.
- **Style** — theme selector; Font selector (generated from the central font registry); active-theme wallpaper selector using theme-owned images.
- **Packages** — ZNERTIA Software TUI backed by APT and Flatpak; separate from ZNERTIA source updates.
- **Setup** — configuration categories generated from the validated index at `~/.local/share/znertia/config/index.json`; selecting a file opens its editable path in the terminal editor. Overridable files open a user-owned override under `~/.config/znertia/overrides/` (seeded once when missing); managed files open their live path. System information remains under **About**.
- **Updates** — verified incremental ZNERTIA updates; see below.
- **Learn** — local guides and upstream documentation.
- **About** — desktop identity, theme/wallpaper state, fastfetch.
- **System** — lock-screen availability, and capability-checked suspend/restart/shutdown that run immediately on selection. Hypridle locks through Hyprlock before suspend/lid-close and re-asserts the lock screen on resume, so waking always lands on the lock screen first.

## ZNERTIA Updates

**Walker → Updates** opens `bin/open-updates`, which launches `bin/znertia-update` in Foot at 960×605 with 0.75 alpha. The interface keeps the existing ZNERTIA theme palette and presents a compact left-aligned panel: choose the update branch (`main` or `develop`), then press **Update ZNERTIA** (or click the button). Clicking the **GitHub** link in the panel opens `https://github.com/zerodisplacement/znertia` in the desktop browser. There is no separate check/review/confirm sequence. **Update** checks GitHub and Debian package repositories, applies all verified ZNERTIA/runtime/configuration and declared package updates in one safe transaction, and says **Everything is up to date** when neither GitHub nor APT has changes. A branch switch only changes the tracked branch; it does not install anything.

The underlying safety and recovery model is unchanged. On installed systems the UI calls `/usr/libexec/znertia-update-helper` through Polkit `pkexec` (or terminal `sudo` fallback). The helper is installed as a regular root-owned executable at that exact path, so pkexec selects the ZNERTIA Polkit action and shows one clear authentication prompt; if Polkit is unavailable, the `sudo` fallback refreshes credentials visibly in the terminal before capturing the helper's JSON output. The helper independently fetches the exact commit into root-owned staging. `main` requires a signed annotated `v*` tag verified by the pinned release key; `develop` requires the allowlisted HTTPS origin and exact commit. Package updates are declared-only, never auto-remove user packages or downgrade, and retain existing conffiles. User overrides are preserved; structural conflicts stop the update with the original saved and reported. Versioned migrations are declarative and idempotent. Interrupted transactions recover from phase journals; APT is not falsely described as atomic. Active theme state is read from `~/.local/state/znertia/theme/state/current-theme` (with a read-only legacy fallback), so updates regenerate the palette the user is actually using.

On Btrfs systems, **Rollback** is a separate recovery command (`znertia-update --rollback`): it schedules a GRUB boot into the pre-update snapshot. The interface reports **Rollback pending** until reboot verification confirms the restored system is healthy. `/home` is a separate subvolume and user files are restored from the local update snapshot. Non-Btrfs installs retain file-level recovery without whole-root package rollback.

Controls: **Enter** or clicking **Update ZNERTIA** updates, **C** or **← / →** or clicking **Switch branch** changes branch, **?** opens help, and **Q / Esc** quits. `znertia-update --check [--json]` remains available for a read-only diagnostic; `znertia-update --recover` and `znertia-update --rollback` are recovery commands. State is in `~/.local/state/znertia/update-state.json`; local backups are under `~/.local/state/znertia/backups/update-transactions/`, and root state is under `/var/lib/znertia/`.

## Installed runtime

Walker, Elephant and their providers are the official upstream release binaries; nothing was built from a development branch. The one system package installed for this desktop is Debian's standard `power-profiles-daemon`, which owns the CPU/platform power state.

| Component | Version | Installed location |
|---|---|---|
| Walker frontend | v2.17.2 | `~/.local/bin/walker` (wrapper) and `~/.local/bin/walker.bin` |
| Elephant service | v2.22.1 | `~/.local/bin/elephant` |
| desktopapplications provider | v2.22.1 | `~/.config/elephant/providers/desktopapplications.so` |
| menus provider | v2.22.1 | `~/.config/elephant/providers/menus.so` |
| gtk4-layer-shell runtime | 1.0.4-2 | privately extracted under `~/.local/share/walker-runtime/libs/` |
| Night Light controller | hyprsunset v0.4.0 | `/usr/bin/hyprsunset` (CLI `-t/--temperature`, IPC via `hyprctl hyprsunset`) |
| Power profile controller | power-profiles-daemon 0.30-1.1 | Debian package: `/usr/bin/powerprofilesctl` + `power-profiles-daemon.service` |

Release archives, checksums and staged binaries are kept in `~/.local/share/walker-runtime/`. Walker/Elephant use no sudo/root or `/usr` writes. `power-profiles-daemon` is the deliberate system-level exception: it is installed from the Debian 13 archive, enabled at `graphical.target`, and exposes its profile switch through polkit so the active desktop user can change profiles without a password.

User services:

```text
~/.config/systemd/user/elephant.service   installed with `elephant service enable`
~/.config/systemd/user/walker.service     `walker --gapplication-service`
```

Both are enabled from `default.target.wants` because this Hyprland session does not activate `graphical-session.target`; their `After=graphical-session.target` ordering still applies to compositor-managed sessions. Walker's service wrapper supplies the private `libgtk4-layer-shell` path and both services use absolute binary paths.

`open-updates` and other floating Foot tools use `foot-float`, which selects `colors.alpha` or `colors-dark.alpha` to match the installed Foot dialect instead of pinning an invalid section. The update dialogs also stay in the active theme palette. Neovim ships with a default LazyVim starter under `~/.config/nvim`; one seeded plugin spec loads the generated `theme-system` colorscheme and a timer re-applies it after theme changes, so Neovim follows the desktop palette like the rest of the session.

Hyprland's `PATH` starts with `~/.local/bin` so `exec` bindings resolve managed wrappers for Walker, Elephant, Neovim, LocalSend, and friends. Wofi remains installed for rollback.

## Font selector

`Style → Font` opens Walker's native `menus:font-selector` Elephant menu. Entries are generated from `~/.local/share/znertia/theme-system/fonts/fonts.toml` into a symlinked TOML at `~/.config/elephant/menus/font-selector.toml`; the menu holds no font configuration itself. The registered families today are **CaskaydiaCove Nerd Font** (`caskaydia-cove`, default) and **JetBrainsMono Nerd Font** (`jetbrains-mono`). The active font entry is marked with `state = ["active"]` and glows in the Walker accent like the theme, wallpaper and power-profile selectors. Selecting an entry calls `control-center-action font:<id>` → `theme-engine.py font-set <id>`, which re-renders all managed configs, updates GTK gsettings fonts, reloads Mako, restarts SwayOSD and Walker, and restarts Waybar in an independent transient user unit so its Pango font map sees newly installed font bundles. Foot and GTK user CSS apply to new processes only. The generated greeter stylesheet also follows the active font; rerun the login stage to refresh the system-owned copy under `/etc/greetd`. Elephant loads static TOML menus once at service startup, so after changing the entries in `font-selector.toml` (for example a newly registered font), run `systemctl --user restart elephant.service` once; selecting between existing entries needs no restart. `font:<id>` actions are generated from registered ids only, and the runner validates the id against the registry before applying, so menu data cannot inject arbitrary fonts or commands.

## Night Light

`trigger → Night Light` is a single ON/OFF toggle; there is no temperature menu or confirmation step. It starts `hyprsunset -t 4500` in the user session and stops that same process on the next activation. The process carries a private `ZNERTIA_SYSTEM_CONTROL_NIGHTLIGHT=1` environment marker, so state checks and shutdown only affect this feature's instance and never an unrelated `hyprsunset` client. Hyprland reloads and session restarts need no service or extra setup: the menu checks the live process each time. When night light is active the Night Light entry carries `state = ["active"]` and glows in the Walker accent like the selector choices; when off, that marker is removed. No temperature or ON/OFF suffix is shown beside the label.

## Screenshots

`bin/znertia-screenshot` is the single implementation used by Hyprland keybindings and Walker → Trigger → Screenshot. The Trigger menu shows one **Screenshot** entry; selecting it opens a native submenu with exactly two choices: **Full Screen** and **Select Region**. Both menu capture actions close a visible Walker layer before running the central command, so **Select Region** shows the exact same interactive `slurp` selection overlay as `Print` / `Ctrl+Shift+S`, and **Full Screen** never captures the menu over the desktop. Menu activation also pipes the selected entry's value to the action on stdin; the menu dispatch redirects stdin from `/dev/null` and the central command always starts `slurp` with stdin detached, so `slurp` never mistakes a menu value for predefined selection boxes. A real `slurp` error is reported as a failure rather than a cancellation. The command itself also keeps `window` (focused Hyprland window) and `annotate` (satty) modes available for CLI use, but they are intentionally not shown in the menu.

| Invocation | Menu label | Behaviour |
|---|---|---|
| `znertia-screenshot full` | Full Screen | Capture every output with `grim` (multi-monitor desktop). |
| `znertia-screenshot region` | Select Region | Select an area with `slurp`, then capture it with `grim`. |
| `znertia-screenshot window` | — | Query the focused window with `hyprctl activewindow -j` and capture its geometry with `grim -g`. |
| `znertia-screenshot annotate` | — | Select a region, then open it in `satty`; saving writes the annotated PNG to the normal destination. |

Successful captures are stored in `~/Pictures/Screenshots/` (override with `ZNERTIA_SCREENSHOT_DIR`) as `screenshot-<YYYY-MM-DD_HH-MM-SS>-<mode>.png`; collisions get `-1`, `-2`, … and existing files are never overwritten. The directory is created when needed. The mako notification (**Screenshot saved** with the destination folder, for example `~/Pictures/Screenshots`, shortened with `~` when under the home directory) is sent immediately after the file is saved, before the best-effort Wayland clipboard copy, so the confirmation is never delayed by clipboard handling. The Mako template styles `app-name=ZNERTIA` notifications as a sharp-cornered palette card with the themed screenshot icon, accent border, and success/cancel/failure border colors that follow the active theme. Cancelling `slurp` or exiting `satty` without saving leaves no screenshot, removes temporary files, and reports a low-urgency cancellation; failures report the missing tool or compositor error. The action and result (including clipboard success or failure) are also appended to `~/.local/state/system-control/actions.log`.

This Hyprland compositor supports active-window capture reliably through `hyprctl`; region selection and full-desktop capture work across monitors. Clipboard copy is best-effort and runs after the notification: if `wl-copy` is unavailable or fails, the PNG is still saved and the notification still shows only the save folder; the clipboard result is recorded in the action log. The copy helper redirects `wl-copy` stderr to a temporary file instead of a pipe because the forked clipboard owner inherits open descriptors, which previously kept the call blocked until timeout. `satty` is installed as a pinned user-local runtime because Debian 13 does not package it; the menu status reports it unavailable if the runtime is missing.

## Power profiles

The Waybar battery icon is the only entry point to `menus:control-power-profiles`; the option is intentionally absent from System Control. The opener shows a compact, search-free panel in the centre of the screen with all three entries — **Performance**, **Balanced** and **Power Saver** — visible at once, and Escape cancels straight back to the desktop. The active entry is reported through `control-center-status power-profile <id>`.

`bin/power-profile` is the only writer. It accepts only the three registered ids, forwards the request to `powerprofilesctl set <id>`, verifies the daemon's returned profile, and logs the result. Menu data therefore cannot inject a shell command. The profile itself is applied by `power-profiles-daemon` through `intel_pstate`/ACPI platform profile, so Performance raises the CPU energy-performance preference, Balanced restores the normal balance, and Power Saver asks for maximum efficiency.

`power-profile init` runs once from Hyprland autostart. Reading the current value activates the D-Bus daemon at login and makes it reapply the profile stored in `/var/lib/power-profiles-daemon`, so the chosen profile survives a session restart. Switching does not require confirmation because it is reversible and does not end the session.

## Status limitations

Unavailable features are shown as status text rather than broken actions: lock screen and package changes. Night Light reports `OFF` when no managed `hyprsunset` process is running, or `unavailable` if the `hyprsunset` binary is missing. Power profiles report `unavailable` if `powerprofilesctl` or its D-Bus daemon is missing. Screenshots use the installed `grim`/`slurp`/`wl-copy`/`notify-send` utilities, with `satty` for annotation. Power actions use `systemctl` only after `busctl ... CanSuspend|CanReboot|CanPowerOff` reports `yes`; selecting the entry runs the action directly with no confirmation submenu. (systemd 257 no longer accepts the power verbs on `loginctl`.)
