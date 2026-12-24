# Third-party notices

ZNERTIA keeps third-party application archives, provider libraries, and font
files out of this repository; they are fetched from their upstream release
channels and recorded in [`bootstrap/upstream.toml`](../bootstrap/upstream.toml).
The deliberate exception is the tiny patched one-form `gtkgreet` binary
(`system/gtkgreet/gtkgreet-znertia`), built from the upstream source plus the
patch in `src/login/gtkgreet-onestep.patch` and shipped under GPL-3.0-only.

## Upstream software referenced by the initial manifest

| Component | Role | Distribution status | License record |
| --- | --- | --- | --- |
| Hyprland | Wayland compositor | Debian package | Upstream Debian copyright |
| Waybar | Status bar | User-local release | MIT, record required |
| foot | Terminal | User-local release | MIT, record required |
| mako | Notification daemon | User-local release | MIT, record required |
| swaybg | Wallpaper daemon | User-local release | MIT, record required |
| Walker | Launcher frontend | User-local release | Record required |
| Elephant | Data provider / menu host | User-local release | Record required |
| Satty | Screenshot annotation editor | User-local release | MPL-2.0, see `third_party/licenses/satty-MPL-2.0.txt` |
| LocalSend | Nearby file-sharing app | User-local release | Apache-2.0, see `third_party/licenses/localsend-Apache-2.0.txt` |
| Neovim | Editor | User-local archive | Record required |
| CaskaydiaCove Nerd Font | Terminal/UI font | User-local font bundle | SIL Open Font License 1.1 |
| JetBrainsMono Nerd Font | Terminal/UI font | User-local font bundle | SIL Open Font License 1.1 |
| Lucide icons | Interface icons | Source assets under theme system | ISC, see `src/theme-system/icons/LICENSES/lucide-ISC.txt` |
| Feather icons | Derived interface icons | Source assets under theme system | MIT, see `src/theme-system/icons/LICENSES/feather-MIT.txt` |
| Everforest | Theme palette colours | Source metadata under theme system | MIT, Copyright (c) 2019 sainnhe, see `third_party/licenses/everforest-MIT.txt` |
| gtkgreet (one-form patch) | Login greeter | Bundled patched build from `src/login/gtkgreet-onestep.patch` | GPL-3.0-only; upstream gtkgreet source + patch in `src/login/` |
| bluetui | Bluetooth TUI runtime | User-local release (raw binary, fetched) | GPL-3.0-only |
| nmrs-tui | NetworkManager Wi-Fi TUI runtime | User-local release (raw binary, fetched) | GPL-3.0-only |

## Current license files

The icon subsystem already carries its upstream notices:

- `src/theme-system/icons/LICENSES/lucide-ISC.txt`
- `src/theme-system/icons/LICENSES/feather-MIT.txt`

Those files will be imported with the theme-system source. Until then, this
notice records the expected provenance.

## Rules

1. Do not commit third-party binaries, archives, provider libraries, or fonts.
   The only audited exception is the patched `system/gtkgreet/gtkgreet-znertia`
   binary whose source patch and GPL-3.0-only licence record live in this tree.
2. Record the upstream version, source, checksum, and license before enabling a
   runtime in bootstrap.
3. Preserve upstream license text verbatim when source assets are imported.
4. Keep build/test-only tools out of the runtime manifest unless the installer
   explicitly needs them.
5. Do not redistribute an artifact whose license has not been reviewed.
