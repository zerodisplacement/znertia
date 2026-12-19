# ZNERTIA desktop baseline audit

**Audit date:** 2026-12-11
**Mode:** audit only. No feature implementation, source edits, VM changes, deployments, commits, or pushes. The only output created is this report.
**Dexter checkout:** `/home/rayllith/znertia`
**Canonical source:** GitHub `zerodisplacement/znertia`, branch `develop`
**Dexter revision:** `a14aa4150bd9e496219987fc83c222b4f4733994`
**`origin/develop`:** `a14aa4150bd9e496219987fc83c222b4f4733994`
**Remote `main`:** `cf467359e4a0d77c528720d73157349d5f12f361`; read-only check, not modified
**VM:** existing Debian GNU/Linux 13.8 VM, actual hostname `debian`, user `dani`, UID 1000; reported integration name **ZNERTIA-ALPHA-01**; not reinstalled or reconfigured
**VM ZNERTIA revision:** `a14aa4150bd9e496219987fc83c222b4f4733994`; `last_result=up_to_date`
**Host `git status`:** pre-existing modified and untracked work was present and left untouched.

## Status vocabulary

| Status | Meaning |
|---|---|
| **Working** | Verified installed and operational at the stated checks. |
| **Partial** | Source-implemented and/or installed, but incomplete, unintegrated, not user-tested, or not fully configured. |
| **Source only** | Present in repository but not active in inspected VM. |
| **Missing** | No implementation, installation, or integration found. |
| **Broken** | Present with verified failure or inconsistency. |
| **Platform N/A** | Relevant software exists, but hardware is absent in VM; not a claim of hardware failure. |
| **Planned** | Explicitly documented future work; not implemented. |

Facts are based on repository inspection and read-only Dexter/VM checks. Untested items are identified rather than assumed. Previous agent reports were checked against actual state where practical.

---

## 1. Executive findings

ZNERTIA currently has a reliable foundation, **not a complete daily-driver desktop**.

### What is working

- **Session:** Debian 13 + Hyprland `0.55.2+ds-1~bpo13+1`; greetd + tuigreet; `_greetd` (legacy `greeter` fallback); VT 7; `Hyprland`; `graphical.target`; no autologin. Greetd, session, Hyprland, `render-copy`, generated modular configuration verified. Hyprland `hyprctl configerrors` clean after `hyprctl reload config-only`.
- **Shell/desktop:** Waybar `0.12.0`; Walker `2.17.2`; Elephant `2.22.1`; `menus` + `desktopapplications`; Foot `1.21`; Mako `1.10`; Hyprlock `0.9.6`; swaybg; stable generated wallpaper; Nord + Everforest; 55 generated icons per theme; `CaskaydiaCove Nerd Font` + Mono; `menu.update`. No failed user units in current VM checks.
- **Core controls:** Apps; Trigger; Style; Packages; Updates; Setup; About; System. Night Light; screenshot full/region + clipboard; screenshot availability; theme; wallpaper; fonts; generated Elephant menus; configuration + user overrides; power profiles; lock; safe confirmation-gated power; Hyprland keybindings. `render_icons`, `render_all`, generated output, symlinks, `theme-engine validate`, `render` testing.
- **Nautilus:** installed + GVFS + volume monitors + localsearch; `org.gnome.Nautilus.desktop`; `inode/directory`. Basic session verified; full file-type testing not performed. Super+E; Foot Super+Q; Neovim `$EDITOR`, `$VISUAL`; Neovim generated theme. `nvim`, `vim`, `nano`. `Foot`, `foot-server`, `footclient`.
- **Audio:** PipeWire + `pipewire-pulse` + WirePlumber; `wpctl`; `pavucontrol`; output sink + source; volume + mute + keyboard + Waybar; output volume 40%, input volume 100% in VM. No output content test.
- **Brightness:** source `brightness-control.sh`, logind `SetBrightness`, rendered backlight, `XF86MonBrightnessUp/Down`, clamping; no backlight device in VM. No Waybar/menu brightness.
- **Battery/power:** `power-profiles-daemon`; `powerprofilesctl`; `performance` / `balanced` / `power-saver`; `power-profile`; `balanced` verified. Battery status icon exists. No battery in VM; no real battery test.
- **Plymouth/branding:** ZNERTIA wordmark (ASCII/PNG/SVG); Plymouth `znertia`; selected theme + initramfs; `quiet splash`; Hyprland logo + splash disabled; generated `menu.update`; no screenshot pixel check in this audit.
- **Provisioning:** Debian APT curated runtime + optional + backports; `trixie-backports`; `-t`; candidate + `apt-cache policy`; `apt-get` simulation; no force; verified checksums + versioned runtimes; Walker + Elephant + providers + CaskaydiaCove; generated + state preservation. `[apt].runtime`, `[apt.optional]`, `[apt.backports]`, user `[[runtime]]`, `[[font]]`, `[commands]`.
- **Deploy:** `deploy/manifest.toml`; render + copy + copy-tree + generated + link + symlink; `{{HOME}}`, `{{CONFIG_HOME}}`, `{{BACKLIGHT_DEVICE}}`, `{{LOCALE}}`, `{{KEYBOARD_LAYOUT}}`; `render-copy`, `copy`, `copy-tree`, `symlink`; ownership `files` + `links`; conflicts; unrelated preservation; user `mimeapps` not currently managed. `DeployEngine` atomic writes + backups + rollback + idempotency. Per-file `hyprland-append`, `json-merge`, `toml-replace`, `text-replace`, `none`. User `~/.config/znertia/overrides`, `local.toml`, `~/.local/share/znertia/overlays`. No silent force.
- **Updates:** `deploy/update.py`; `src/system-control/bin/znertia-update`; `open-updates`; Foot; `Walker → Updates`. Native curses; header `ZNERTIA / SYSTEM UPDATE`; channel `develop`; installed + available; status; last success; changed + unchanged; changelog; conflicts; progress; result. `CHECK FOR UPDATES`; `APPLY UPDATE`; explicit confirmation; arrows; Enter; `R`; `A`; Esc; `Q`. Repository `zerodisplacement/znertia`; ref `develop`; never `main`. Verified temp checkout; exact SHA; remote match; incremental `DeployEngine`; conflicts; backups; generated output; validation; `installed_revision`; `available_revision`; history; `last_successful_update`; revision-only; repeated no-op; interrupted `update-transaction.json`; `recover_interrupted`; `rollback_last`. CLI check + recover + rollback. **No check/apply on launch.** No package updates. VM check + confirmed apply + check + repeat apply + repeated check all `up_to_date`; history unchanged on repeat; revision `a14aa41`.

### What is missing or incomplete

1. **Browser:** no browser in required or optional APT; none on VM; no default `http`, `https`, `text/html`, `x-scheme-handler/http`, `x-scheme-handler/https`, `x-www-browser`, `BROWSER`. `text/html=nvim.desktop`. Source `open_link` + `xdg-open`. Flatpak no apps + no remotes. Firefox ESR + Chromium are available as Debian candidates, not installed. Browser choice not made.
2. **`xdg-utils`, XDG home, MIME:** `xdg-open`, `xdg-mime`, `xdg-settings`, `xdg-open` dependencies absent; `xdg-utils` package absent. `xdg-user-dirs`, `xdg-user-dirs-gtk` packages installed; no `~/.config/user-dirs.dirs`; no `mimeapps.list`; no `~/Documents`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Videos`, `~/Desktop`, `~/Public`, `~/Templates`. `xdg-user-dir` returns `$HOME`. Screenshot can create `~/Pictures`; not pre-created. No `xdg-user-dirs-update`. `gio` can query, but `xdg-*` can’t. `text/plain=nvim.desktop`, `inode/directory`, `text/html`, but no PDF/image. No XDG `.desktop` app for ZNERTIA itself. No `XDG_CURRENT_DESKTOP=ZNERTIA`; Hyprland sets `XDG_CURRENT_DESKTOP=Hyprland`. No ZNERTIA icon app entry.
3. **Image viewer:** `imv` only `[apt.optional]`, not active. No `imv`, `feh`, `sxiv`, `nsxiv`, `eog`, `gthumb`, `loupe`, `gwenview`, `ristretto`, `shotwell`, `xviewer`; no verified external `image/png`, `image/jpeg`, `image/*`; Nautilus internal rendering not tested. `imv` Debian candidate.
4. **PDF viewer:** none. No `evince`, `atril`, `okular`, `mupdf`, `zathura`, `xpdf`, `mutool`, `pdf`; no `application/pdf`. `evince` Debian candidate. Browser check unavailable.
5. **Archive manager:** none. No `file-roller`, `xarchiver`, `engrampa`, `ark`, `thunar-archive-plugin`; no `p7zip-full`, `unrar`, `bsdtar`. Basic `tar`, `gzip`, `bzip2`, `libarchive`, `zip` / `unzip` presence not equal graphical archive support. Nautilus archive hook doesn’t create/open archives. `file-roller` Debian candidate.
6. **Daily apps:** no calendar, mail, office, music, video, notes, calculator, printing, scanner, disk-management, tasks, reading apps. `gnome-calculator`, `gnome-disk-utility`, `gnome-calendar`, `thunderbird`, `evolution`, `libreoffice`, `vlc`, `mpv`, `audacious`, `rhythmbox`, `obsidian`, `joplin`, `xournal`, `xournalpp`, `shotwell`, `eog`, `evince`, `cups`, `cups-pdf`, `system-config-printer`. Only `gnome-calculator`, `gnome-disk-utility`, `imv` are repository `[apt.optional]`, not VM-selected.
7. **Software management GUI:** active **Packages** dispatches `install-packages`, but `~/.config/znertia-installer/bin/znertia-installer-window` is absent; `deploy` says legacy `~/.config/znertia-installer` is out of scope. Source `control-install`, `control-remove`, `control-update` contain `approval-notice`; inactive because not referenced. No `gnome-software`, `discover`, `plasma-discover`, `synaptic`, `aptitude`, `nala`, `flatpak` GUI. No `nmrs-tui`, `bluetui`, `bluetooth-manager`, `blueman`, `overskride`, `bluetuith`, `btm`, `wifitui`, `rfkill`. **APT**, **Flatpak CLI**, **Updates** are separate; no APT/Flatpak Updates inside ZNERTIA Updates. **Packages active menu action is currently broken**, not merely unavailable.
8. **Wi-Fi:** NetworkManager + `nmcli` + `networkctl` + `ip` + `ss` + network icon + `network-status.sh`; Wi-Fi vs Ethernet + address + gateway + tooltip; Wi-Fi SSID only if optional `iw`, which is absent; no quality test without hardware. Waybar launch `~/.cargo/bin/nmrs-tui`, absent. No `nmtui`, `nm-connection-editor`, `nm-applet`, `network-manager-gnome`, `iwgtk`. No NetworkManager profile provisioning, Wi-Fi passwords, hotspot, VPN, proxy, captive portal, Ethernet profile. No `rfkill`, `iw`. VM has no Wi-Fi hardware; `enp1s0` Ethernet is unmanaged; Ethernet externally connected. WiFi radio software enabled; hardware missing.
9. **Bluetooth:** BlueZ + `bluetoothctl` + `busctl` + `bluetooth.service` active+enabled + `mpris-proxy`; icon reads `org.bluez.Adapter1`, `org.bluez.Device1`, `Powered`, `Connected`. Waybar launch `bluetui`, absent. No controller in VM. No controller vs adapter-off distinction; both `Bluetooth: off` / `disabled`. No pairing/scan/trust/connect/disconnect/audio test. No `pipewire` Bluetooth profile check.
10. **Screen recording:** `control-center-status recorder`, `screen-record`, `control-center-status screenshot`, `screenshot-full`, `screenshot-region`. Screenshot working. `Screen recording - unavailable`; `screen-record` no supported recorder; no `wf-recorder`, `gpu-screen-recorder`, `kooha`, `flameshot`, `spectacle`. No annotation.
11. **Screenshot polish:** `grim`, `slurp`, `wl-copy`, `wl-paste`, `~/Pictures`, `screenshot-full`, `screenshot-region`, timestamped PNG, output + clipboard. No screenshot key binding; no `PrintScreen`; no name-collision or annotation test. Actual `grim` screenshot succeeded in VM. No claim of pixel inspection.
12. **Audio completeness:** output volume + mute + scroll + Pavucontrol; no mic mute/volume, output/input switching, per-app keys, media keys, `XF86Audio*`, `playerctl`, Bluetooth-specific test, `easyeffects`, `helvum`, `qpwgraph`, `pamixer`, `amixer`.
13. **Brightness/hardware:** no real backlight; no external `brightnessctl`, `light`, `ddcutil`, `wlsunset`, keyboard backlight, `XF86KbdBrightness*`, Waybar brightness, `upower`, `rfkill`. No real backlight test.
14. **Battery incorrectly renders:** `_run_battery_icon` checks only `/sys/class/power_supply/BAT1`; no absent check; always `Battery`; no BAT0/BAT2/BAT*; no `AC`, `ACAD`, `ADP`, `ADP1`; no charging/full/low test; no battery percentage; no-battery VM still renders. Battery conditional + correct hardware verification needed.
15. **Power:** no `hypridle`; no idle lock; no session-lock on suspend; no lid; no hibernate; no sleep; no `XF86Sleep`, `XF86PowerOff`, logout key; no autologin; no real suspend/power test. `power_can` + `loginctl` + `systemctl` + `--confirm`; source power confirmation submenus + active `power:*`; test `control-center-action`.
16. **First-login:** `prepare` renders output + stable wallpaper, not `set`. No `znertia-first-login.service`. No `gsettings`, XDG, `xdg-mime`, `xdg-settings`, `xdg-user-dirs`, first-login rendering + restarts. No auto `theme-engine set`. Existing VM already `nord`, `Lake.png`, `caskaydia-cove`, generated output + links. Fresh `prepare` alone doesn’t guarantee `current-theme`, generated app settings, GTK, wallpaper state, or service restarts.
17. **Recovery:** installer no `--resume`, `--repair`, `--rollback`; rerun convergence not full transaction. No installer-wide backup for APT, runtime, Plymouth, splash, graphical login. Deploy per-run backups + rollback. Updates per-run snapshots + rollback. No real kill/restart test in audit. No failed units now.
18. **Source-only / inactive:** `control-install`, `control-remove`, `control-update`, `control-confirm-*`, `wofi`, `control-update`. **Wofi legacy** installed + generated style, no active binding. `control-center-action approval-notice`. **Screen recording** no-op.
19. **Packaging portability:** `UpdateEngine` needs shared `deploy`; `_find_repo_root` checks `ZNERTIA_SOURCE_DIR`, `~/.local/share/znertia`, `~/znertia`, `~/.znertia`, current; no standalone installed checkout test.
20. **Docs conflicts:** `docs/installer-architecture.md` says no display manager/autologin, VM acceptance not performed, first-login `set` pending; verified greetd + VM. `bootstrap/upstream.toml [warnings]` repeats no display manager + `bluetui` + `nmrs-tui`; first conflicts with source, latter absent. `src/system-control/README.md` still says **Package install/remove/update actions intentionally approval-gated** + **Install/Remove/Update placeholders**; active **Packages** + **Updates** implemented. `docs/recovery.md` planned `install.sh --resume`, `--repair`, `--rollback`; actual `znertia-update --rollback`, not installer. `docs/public-launch-checklist.md` pre-existing untracked snapshot says `public-launch-prep`, 232 tests, VM unchecked; actual `develop`, 442 tests, VM exercised. `src/theme-system` `swaybg` source notes vs actual Debian. No docs changed.

---

## 2. Architecture

### Source-of-truth layers

```text
Git source defaults
  → render / copy / fetch
  → live user configuration in <config-home>
  → generated output
  → verified runtimes
  → user/system state

User overrides in <config-home>/znertia/overrides
  + rendered defaults + local.toml
  → effective configuration

Package provisioning (APT / verified runtime / fonts)
  ≠ configuration deployment
```

`<config-home>` is `$XDG_CONFIG_HOME` if valid + absolute + non-empty, else `~/.config`. No legacy tree merging. Manifest `~/.config/...` remaps to `<config-home>/...`; other `~/...` uses `$HOME`. XDG rendering; no root TUI; narrow sudo.

### DeployEngine

`Planner` reads `deploy/manifest.toml`, resolves tokens + overlays, checks source existence, detects `CREATE`, `UPDATE`, `UNCHANGED`, `CONFLICT`, `GENERATE`, `LINK`, `RUNTIME`, `SERVICE`, `SKIP`, `missing_sources`, `override_errors`, `warnings`, owned `files` + `links`. Conflict if unowned would be overwritten, directory/symlink conflict, invalid override, source conflict; user unknown files preserved. `render-copy`, `copy`, `copy-tree`, `render`, `render-or-copy`, `preserve`, `never-touch`. `GENERATE` `theme-engine prepare`; `render_icons`, `render_all`.

`DeployEngine` reads `deploy-state.json`, acquires `_FileLock`, snapshots `backups`, `created`, `previous_state`, writes staging `*.znertia-new`, `os.replace`, `fsync`, mode `0755` / `0644`, generated output, symlinks, verifies + `_restore_applied`, restores originals + removes run-created only, preserves `backups` + `created`. Backups under `~/.local/state/znertia/backups`. It doesn’t back up overrides.

**Classes:** `source`, `generated`, `link`, `state`, `runtime`, `local`, `ignore`. **Package vs config:** `system.py`, `runtime.py`, `login.py`, `graphical_login.py`, `plymouth.py`, `splash.py`, `deploy.py`, `orchestrator.py`. **System vs user:** APT + backports + greetd + Plymouth + splash + power-profiles-daemon + `systemctl` need system privileges; generated + rendered + runtime + services are user. No `/etc` ZNERTIA MIME currently.

### Installer A–F

1. **A preflight** Debian 13, amd64, non-root + sudo, home, network, disk, memory, package locks + audit, conflicting desktops, Hyprland, existing install, GPU, battery, backlight, print facts read-only.
2. **B system** APT curated; backports `trixie-backports`.
3. **C runtime** verified `tar`/`zip`, checksums, safe extraction, versioned `current`, Walker, Elephant, providers, font.
4. **D deploy** manifest + generated + links + service planning.
5. **E login** user service enable + greetd + graphical + verify.
6. **F validation** required + optional + conflicts + missing + drift + `theme-engine validate`.

### Session services / autostart

`walker.service` `WantedBy=default.target`; `elephant.service` `WantedBy=default.target`, `After=graphical-session.target`; `theme-wallpaper`. Hyprland `exec-once` Waybar, Mako, hyprpolkitagent, `power-profile init`. No `graphical-session.target`. Portals + GVFS + XDG + Bluetooth + NetworkManager + power + Plymouth + greetd. No extra portals. No `xdg-user-dirs`.

### Theme

`render_all`, `render-copy`, `render_icons`, `set`, `prepare`, `render`, `current`, `rollback`, `wallpaper`, `wallpaper-set`, `wallpaper-current`, `wallpaper-set`, `font-*`. GTK 3/4, Foot, Mako, Waybar, Walker, Hyprland, Hyprlock, Neovim, Btop, Elephant, Wofi legacy.

---

## 3. Repository inventory and tests

- 271 tracked files at audit; 39 test modules + subdirectory tests; `src/system-control/bin` 18; Elephant menus 22; templates 16; icons 55; 2 themes.
- **Host test run:** `python3 -m pytest -q` **442 passed** at revision `a14aa41` + report creation. `python3 -m unittest discover -s tests -t . -q` **428 passed**. Unittest count excludes pytest-specific tests; no tests removed. **VM test run:** **427 passed**; current VM feature checks separately. No tests were re-run just for this audit.
- CI Python 3.13; `sh -n`; `compileall`; `unittest`; `git diff --check`. `shellcheck`, `ruff`, `mypy` not available.
- Docs + known TODO scan performed; no source TODO feature simply because menu placeholder exists doesn’t mean it’s implemented.
- Source inspection.

---

## 4. Prioritized implementation matrix

Priority **P0** blocker; **P1** essential; **P2** strong completeness; **P3** optional. Dependencies are prerequisites, not current claims. “Source status” means repository; “VM status” means actual inspected VM.

| Priority | Component | Source status | VM status | Required work | Dependencies |
|---|---|---|---|---|---|
| P0 | Browser | Missing | Missing; no default; `text/html`→Neovim | Choose `firefox-esr` or `chromium`; add package; register `http`, `https`, `text/html`, scheme handlers + `xdg-settings`; test web + downloads | `xdg-utils`, XDG, no conflicting browser |
| P0 | `xdg-utils`, XDG home + MIME + `xdg-user-dirs` | `xdg-open` called; no provisioning | `xdg-utils` absent; dirs + `mimeapps` + `user-dirs.dirs` absent | Safe create-if-missing dirs; `xdg-user-dirs-update`; render/merge `mimeapps`; `xdg-mime`; `xdg-settings`; preserve user choices; test + idempotence | `gio`, `xdg-desktop-portal`, `shared-mime-info`, `desktop-file-utils`; apps |
| P0 | Image viewer | `imv` optional | Missing | Promote `imv` or choose `loupe`/`eog`; register `image/png`, `image/jpeg`; test + default | `xdg-utils`, XDG |
| P0 | PDF viewer | Missing | Missing | Add `evince` (or `atril`, `mupdf`, `zathura`, `okular`); register `application/pdf`; test | `xdg-utils`, XDG |
| P0 | Archive manager | Missing | Missing | Add `file-roller` (or `xarchiver`, `engrampa`, `ark`); register zip/tar/gzip; test create + extract + Nautilus hook | `xdg-utils`, `zip`, `unzip`, `tar`, `gzip`, `bzip2`; optional `p7zip-full`, `unrar` |
| P0 | First-login initialization | Partial | Existing session only; no first-login `set` | `znertia-first-login.service` or equivalent `set` + `gsettings` + XDG + checks; conditional no-overwrite; verify clean VM | `hyprctl`, Mako, Waybar, Elephant; session readiness; XDG |
| P1 | Packages | Broken active `Packages`; inactive placeholders | `znertia-installer` absent; no package GUI | Implement `Packages` safe APT/Flatpak + approval-gated ops or truthfully relabel/remove; preserve conflicts + backups; simulation; no force | `xdg-utils`, polkit, Flatpak if chosen; `hyprpolkitagent` |
| P1 | Flatpak | Package + `flatpak`; `[flatpak]` lists empty; separate from Updates | Flatpak installed; no apps + no remotes | Choose remotes/apps + update policy; provision only chosen; test | Network, portals, XDG, polkit |
| P1 | Bluetooth | Partial icon + BlueZ; no UI | BlueZ active; no `bluetui`; no controller | Provision `bluetui` or native UI; no-controller vs off; pair/scan/trust/connect/disconnect/audio on hardware | BlueZ, `rfkill`, PipeWire, WirePlumber, hardware |
| P1 | Wi-Fi | Partial `nmcli` + `nmrs-tui` action | NetworkManager active; no `nmrs-tui`; `enp1s0` unmanaged; no Wi-Fi | Provision `nmrs-tui`, `nmtui`, `nm-connection-editor`, or native UI; scan/connect/forget/DHCP; secure secrets | NetworkManager, `iw`, `rfkill`, keyring, hardware |
| P1 | Battery | Partial hardcoded BAT1; always shown | No battery; no test | Conditional render; discover BAT*; percentage + status + charging/full/low; no-battery test; optional `upower` | Battery hardware; power profiles |
| P1 | Brightness | Source + keybindings | No backlight | Test real backlight; device render; optional `brightnessctl`; UI; keyboard | Backlight hardware; logind; `XF86MonBrightness*` |
| P1 | Screen recording | Explicit no-op + status | No recorder | `wf-recorder` or `gpu-screen-recorder`; full/region; output + audio policy; wire `screen-record` + status; test | PipeWire; screen capture; `slurp`, `wl-clipboard`; XDG Pictures/Videos |
| P1 | Screenshot polish | Full + region + clipboard + `~/Pictures` | Full test; no annotation; no pre-create | Verify output, clipboard, name collision; keybinding; optional annotation; create `~/Pictures` safe | `grim`, `slurp`, `wl-copy`, XDG |
| P1 | Audio | Output + mic source + `pavucontrol` + `wpctl` | Basic output; no mic key; no switching | Mic + output/input + per-app + media keys + Waybar; Bluetooth test | PipeWire, WirePlumber, `pavucontrol`, hardware |
| P1 | Idle / lock / session | `hyprlock` + power + no `hypridle` | No idle test | Decide `hypridle`, idle lock, suspend lock, keyring, lid; test | `hyprlock`, PAM, `logind`, `hypridle` |
| P1 | Recovery | Deploy + Updates; no installer `--resume/--repair/--rollback` | No injected recovery test; no failed units | Kill/restart + failed restore + conflict + idempotence; optional installer commands | Snapshots; avoid package/runtime side effects |
| P1 | Fresh-install acceptance | CI + VM re-run | Existing VM not blank; hardware absent | Blank Debian 13 VM; first login + reboot + no conflicts + offline + optional; hardware lab | All provisioning; no `main`; no host changes |
| P1 | Home + MIME + desktop identity | Missing | Standard XDG + MIME absent | XDG dirs; `mimeapps`; `.desktop`; icons; `XDG_CURRENT_DESKTOP` choice | `xdg-utils`, `desktop-file-utils`, `shared-mime-info`, branding |
| P2 | Session restart precision | `set` restarts; Updates no restart | Working current; clean test pending | Scope generated-output restarts; no unrelated restarts; test | Walker, Elephant, Waybar, Mako, Foot, Hyprland, wallpaper |
| P2 | Waybar essentials | Slim | Core; no brightness/memory/disk/media/tray etc. | Product choice; add modules + actions | Audio, battery, brightness, Bluetooth, network, `playerctl`, `hyprsunset` |
| P2 | Essential applications | Minimal | Core + no daily apps | Chosen app set + MIME + launchers + defaults | Browser, XDG, apps |
| P2 | Network details | Basic | Ethernet verified; no Wi-Fi | SSID + VPN + disconnected + no controller + details | `iw`, NetworkManager, hardware |
| P2 | Bluetooth details | Basic | No controller | Connected vs no-controller vs off; audio; pairing; profiles | `bluetui`, BlueZ, PipeWire, hardware |
| P2 | Power detail | Basic profile + safe power | Balanced; no hardware | Confirmation + `logind` + real power + lid + suspend + battery test | `power-profiles-daemon`, `hyprlock`, `hypridle`, hardware |
| P2 | Printing | Missing | No CUPS check positive | `cups`, `cups-pdf`, `system-config-printer`, test | CUPS, MIME, printer |
| P2 | Clipboard manager | `wl-copy`, `wl-paste`, screenshot | No persistent manager | `cliphist`, `wl-clip-persist`, or native; secure policy; menu | Wayland, `wl-clipboard`, Walker |
| P2 | Display output | Hyprland + rendered monitors | One virtual output | `nwg-displays` / `wdisplays`; per-output wallpaper; scaling; lid; multi-monitor test | Hyprland, hardware |
| P2 | Keyboard completeness | Core shortcuts | Core verified; extra keys not | Conventional `XF86*`, screenshot, media, brightness, Bluetooth, search, calculator; test hardware | Hardware; test injection separate |
| P2 | Docs reconciliation | Conflicts listed | Source stale | Correct display manager, VM, placeholders, packages. | Source change would require explicit task |
| P3 | UI polish | Updates TUI polished; rest slim | No pixel check | Targeted visual verification only after functionality | Screenshot + model/user review |
| P3 | Wofi | Legacy generated + package | Installed; no active binding | Separate removal; verify no references | Conflicts + rollback |
| P3 | Optional apps | `gnome-calculator`, `gnome-disk-utility`, `imv`, etc. | Not selected | Add individually | Core |

---

## 5. Proposed implementation sequence

### Phase 0 — truth + reproducible baseline
1. Reconcile docs + active placeholders.
2. Blank Debian 13 VM test current `develop`, no checkout, no user overrides, first login + reboot + re-run + offline + conflict.
3. Verify fresh `prepare` vs `set`, generated state, GTK, `gsettings`, services, current theme + wallpaper.
4. Inject failed + killed update + failed restore + repeated update.

### Phase 1 — daily-driver foundation
1. `xdg-utils`, XDG home, `xdg-user-dirs`, `mimeapps`, safe defaults preserving user work.
2. Browser (recommend **`firefox-esr`** for stable Debian 13; **`chromium`** if policy requires; choice not made).
3. `imv`, `evince`, `file-roller`, archive tools; register MIME.
4. Flatpak only when remotes/apps chosen.

### Phase 2 — hardware + system completeness
Battery conditional + hardware; Bluetooth; Wi-Fi; brightness; screen recording; audio; idle/lock; suspend; power.

### Phase 3 — apps + release
Packages; chosen apps; printing; keyring; monitoring; recovery CLI; packaging + checksums + licenses + secrets + docs; no unrelated parallel work.

**Essential vs optional:** Essential = browser, XDG + MIME + dirs, image + PDF + archive, first-login, active Packages truthfulness, reliability + recovery + docs + blank VM. Strong = idle, keyring, printing, extra apps, recorder if baseline. Optional = calendar, mail, office, media, cloud, Wofi removal, extra Waybar, accessibility. Hardware-specific = Wi-Fi, Bluetooth, backlight, battery, lid, suspend, acceleration.

---

## Recommend exactly ONE next implementation task

### **Add a reproducible daily-driver baseline slice: `xdg-utils`, XDG home + safe `mimeapps`, `file-roller`, `imv`, `evince`, `firefox-esr`, with explicit preserve-existing-user-choice policy.**

Concretely:

1. Add `xdg-utils`, `file-roller`, `imv`, `evince`, `firefox-esr`, `xdg-user-dirs`, `shared-mime-info`, `desktop-file-utils` to runtime **only after confirming no conflicts**; don’t add unrelated packages.
2. Create standard XDG dirs only if absent; never remove/rename; invoke `xdg-user-dirs-update` without `--force`, or write `user-dirs.dirs` only if absent.
3. Render/merge `mimeapps.list`, not replace; preserve all user-owned associations; backup + rollback; set Firefox, Nautilus, `imv`, `evince`, `file-roller`, directory + web + image + PDF + archive associations **only when absent or explicitly allowed**.
4. Register `xdg-open`, `xdg-mime`, `xdg-settings`, Firefox, Nautilus, `imv`, `evince`, `file-roller`, sample image + PDF + ZIP + directory + HTTPS + no-op repeat + conflict tests.
5. Verify on blank + existing VM; preserve user work.

This single slice unlocks broken URLs, file type baseline, `xdg-open`, essential daily use without redesigning anything. **Product choice required:** Firefox ESR recommended, Chromium optional alternative; this audit didn’t choose.

---

## Verified vs assumptions

### Verified

- Dexter `/home/rayllith/znertia`, `develop`, HEAD + `origin/develop`, remote `main`, `origin`.
- Pre-existing Dexter + VM work preserved; no source change in audit besides this report; no commit/push; no VM change; no host live change; no `main`.
- Repository + manifest + tests + docs + TODO inspection.
- VM packages + apps + services + session + Hyprland + Waybar + Walker + Elephant + Foot + Mako + Hyprlock + wallpaper + theme + fonts + icons.
- XDG + `gio` + MIME + `mimeapps` + home + Flatpak + archive + image + PDF + browser + app checks.
- Hardware presence + absence + audio + power + battery + Bluetooth + Wi-Fi + brightness.
- Current `nord`, `Lake.png`, `caskaydia-cove`, `a14aa41`; repeated Updates no-op.
- No failed units + Hyprland clean.

### Not independently verified / assumptions

- `ZNERTIA-ALPHA-01` alias not matched to actual `debian`, `debian13`, machine-id; SSH target `dani@192.168.122.160`.
- Blank VM + full clean first-login + reboot + offline + conflict + hardware test not performed in this audit. Existing VM has previous test work + pre-existing conflicts.
- Physical output + actual Wi-Fi + Bluetooth + brightness + battery + suspend + lid + printing + external display + GPU + Bluetooth audio + power backend + real-battery test.
- Full app association + Nautilus type + PDF + image + archive test.
- Full visual pixel inspection; this model can’t inspect images. Screenshot capture + rendering checks aren’t pixel review.
- No claim that inactive source component is user-reachable.
- No installation-time measurement. No claim about untested apps or hardware.
- No `/dev/sdb`, SSD, Omarchy access or modification. No host live Hyprland / Walker / Waybar / `~/.config` change. No `main`.
