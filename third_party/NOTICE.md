# Third-party notices

ZNERTIA does not vendor third-party binaries, application archives, provider
libraries, or font files in this repository. Upstream software is fetched from
its own release channel and recorded in [`bootstrap/upstream.toml`](../bootstrap/upstream.toml).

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
| Neovim | Editor | User-local archive | Record required |
| CaskaydiaCove Nerd Font | Terminal/UI font | User-local font bundle | SIL Open Font License 1.1 |
| JetBrainsMono Nerd Font | Terminal/UI font | User-local font bundle | SIL Open Font License 1.1 |
| Lucide icons | Interface icons | Source assets under theme system | ISC, see `src/theme-system/icons/LICENSES/lucide-ISC.txt` |
| Feather icons | Derived interface icons | Source assets under theme system | MIT, see `src/theme-system/icons/LICENSES/feather-MIT.txt` |

## Current license files

The icon subsystem already carries its upstream notices:

- `src/theme-system/icons/LICENSES/lucide-ISC.txt`
- `src/theme-system/icons/LICENSES/feather-MIT.txt`

Those files will be imported with the theme-system source. Until then, this
notice records the expected provenance.

## Rules

1. Do not commit third-party binaries, archives, provider libraries, or fonts.
2. Record the upstream version, source, checksum, and license before enabling a
   runtime in bootstrap.
3. Preserve upstream license text verbatim when source assets are imported.
4. Keep build/test-only tools out of the runtime manifest unless the installer
   explicitly needs them.
5. Do not redistribute an artifact whose license has not been reviewed.
