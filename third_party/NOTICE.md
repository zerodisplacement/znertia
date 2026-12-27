# Third-party notices

ZNERTIA's original source code and documentation are licensed under the root
[MIT License](../LICENSE). That licence applies only to original ZNERTIA work.
It does not override, replace, or relicense third-party components, and ZERO
DISPLACEMENT does not claim ownership of Debian, Hyprland, or any other
upstream project.

Third-party components are either provided by Debian, fetched from pinned
upstream releases, or included as documented source assets. Upstream copyright
notices and licence conditions always apply. Verbatim licence records live in
[`third_party/licenses/`](licenses/), and icon notices live alongside their
source assets in `src/theme-system/icons/LICENSES/`.

## Components

| Component | Upstream project | Distribution | Licence | Licence record |
| --- | --- | --- | --- | --- |
| Debian GNU/Linux base and Debian packages | Debian Project (including Hyprland and other Debian-packaged desktop components) | Debian-provided packages; not vendored in this repository | Various free-software licences; installed package copyright files govern each package | `/usr/share/doc/<package>/copyright` on installed systems |
| Hyprland | [hyprwm/Hyprland](https://github.com/hyprwm/Hyprland) | Debian package | BSD-3-Clause | Debian package copyright on installed systems |
| Waybar | [Alexays/Waybar](https://github.com/Alexays/Waybar) 0.12.0 | Debian package | MIT (Expat) | [`waybar-MIT.txt`](licenses/waybar-MIT.txt); Debian package copyright also lists embedded components |
| foot | [dnkl/foot](https://codeberg.org/dnkl/foot) 1.21.0 | Debian package | MIT (Expat) | [`foot-MIT.txt`](licenses/foot-MIT.txt) |
| mako | [emersion/mako](https://github.com/emersion/mako) 1.10.0 (`mako-notifier`) | Debian package | MIT (Expat) | [`mako-MIT.txt`](licenses/mako-MIT.txt) |
| swaybg | [swaywm/swaybg](https://github.com/swaywm/swaybg) 1.2.1 | Debian package | MIT (Expat) | [`swaybg-MIT.txt`](licenses/swaybg-MIT.txt) |
| Walker | [abenz1267/walker](https://github.com/abenz1267/walker) 2.17.2 | Fetched user-local release archive | GPL-3.0-only | [`GPL-3.0-only.txt`](licenses/GPL-3.0-only.txt) |
| Elephant, `menus` provider, `desktopapplications` provider | [abenz1267/elephant](https://github.com/abenz1267/elephant) 2.22.1 | Fetched user-local release archives | GPL-3.0-only | [`GPL-3.0-only.txt`](licenses/GPL-3.0-only.txt) |
| Satty | [Satty-org/Satty](https://github.com/Satty-org/Satty) 0.23.1 | Fetched user-local release archive | MPL-2.0 | [`satty-MPL-2.0.txt`](licenses/satty-MPL-2.0.txt) |
| LocalSend | [localsend/localsend](https://github.com/localsend/localsend) 1.19.1 | Fetched user-local release archive | Apache-2.0 | [`localsend-Apache-2.0.txt`](licenses/localsend-Apache-2.0.txt) |
| Neovim | [neovim/neovim](https://github.com/neovim/neovim) 0.13.0 | Fetched user-local release archive | Apache-2.0 | [`neovim-Apache-2.0.txt`](licenses/neovim-Apache-2.0.txt) |
| bluetui | [pythops/bluetui](https://github.com/pythops/bluetui) 0.8.3 | Fetched user-local raw binary | GPL-3.0-only | [`GPL-3.0-only.txt`](licenses/GPL-3.0-only.txt) |
| nmrs-tui | [y2w8/nmrs-tui](https://github.com/y2w8/nmrs-tui) 0.2.0 | Fetched user-local raw binary | GPL-3.0-only | [`GPL-3.0-only.txt`](licenses/GPL-3.0-only.txt) |
| CaskaydiaCove Nerd Font | [ryanoasis/nerd-fonts](https://github.com/ryanoasis/nerd-fonts) v3.5.1 `CascadiaCode` archive (Cascadia Code by Microsoft) | Fetched user-local font bundle | SIL Open Font License 1.1 | [`CaskaydiaCove-OFL-1.1.txt`](licenses/CaskaydiaCove-OFL-1.1.txt) |
| JetBrainsMono Nerd Font | [ryanoasis/nerd-fonts](https://github.com/ryanoasis/nerd-fonts) v3.5.1 `JetBrainsMono` archive (JetBrains Mono project) | Fetched user-local font bundle | SIL Open Font License 1.1 | [`JetBrainsMono-OFL-1.1.txt`](licenses/JetBrainsMono-OFL-1.1.txt) |
| Lucide icons | [lucide-icons/lucide](https://github.com/lucide-icons/lucide) | Vendored source assets under `src/theme-system/icons/assets/lucide/` | ISC; listed icons derived from Feather are MIT | [`src/theme-system/icons/LICENSES/lucide-ISC.txt`](../src/theme-system/icons/LICENSES/lucide-ISC.txt) |
| Feather icons | [feathericons/feather](https://github.com/feathericons/feather) | Derived icons under `src/theme-system/icons/assets/` | MIT | [`src/theme-system/icons/LICENSES/feather-MIT.txt`](../src/theme-system/icons/LICENSES/feather-MIT.txt) |
| Hyprland logo mark | [hyprwm/Hyprland](https://github.com/hyprwm/Hyprland) | Vendored monochrome SVG under `src/theme-system/icons/assets/brand/` | All rights reserved; subject to the [Hyprland trademark usage policy](https://hypr.land/trademark-usage/) | [`src/theme-system/icons/LICENSES/hyprland-logo-NOTICE.txt`](../src/theme-system/icons/LICENSES/hyprland-logo-NOTICE.txt) |
| Everforest palette | [sainnhe/everforest](https://github.com/sainnhe/everforest) | Palette colour values and metadata under `src/theme-system/themes/everforest/colors.toml` | MIT | [`everforest-MIT.txt`](licenses/everforest-MIT.txt) |
| Vantablack palette (Darknight) | [bjarneo/vantablack.nvim](https://github.com/bjarneo/vantablack.nvim) / [bjarneo/vantablack-vscode](https://github.com/bjarneo/vantablack-vscode) | Palette colour values and metadata under `src/theme-system/themes/darknight/colors.toml` | MIT | [`vantablack-MIT.txt`](licenses/vantablack-MIT.txt) |
| gtkgreet (one-form patch) | [gtkgreet](https://git.sr.ht/~kennylevinsen/gtkgreet) 0.8 + `src/login/gtkgreet-onestep.patch` | Bundled patched build at `system/gtkgreet/gtkgreet-znertia` | GPL-3.0-only | [`GPL-3.0-only.txt`](licenses/GPL-3.0-only.txt); corresponding source is upstream gtkgreet 0.8 with the patch in `src/login/` |

## Project asset notes

- The bundled wallpaper images under `src/theme-system/themes/*/wallpapers/`
  are not claimed here as part of any upstream project's palette or software
  licence. Their provenance and redistribution terms are tracked separately and
  must be confirmed before redistribution.
- ZNERTIA's own branding assets are ZNERTIA project assets and are not
  upstream third-party works; see the [branding and trademark policy](../TRADEMARK.md).

## Licence records

All licence records in [`third_party/licenses/`](licenses/):

- `CaskaydiaCove-OFL-1.1.txt`
- `everforest-MIT.txt`
- `foot-MIT.txt`
- `GPL-3.0-only.txt`
- `JetBrainsMono-OFL-1.1.txt`
- `localsend-Apache-2.0.txt`
- `mako-MIT.txt`
- `neovim-Apache-2.0.txt`
- `satty-MPL-2.0.txt`
- `swaybg-MIT.txt`
- `vantablack-MIT.txt`
- `waybar-MIT.txt`

The icon subsystem carries its upstream notices with its source assets:

- `src/theme-system/icons/LICENSES/lucide-ISC.txt`
- `src/theme-system/icons/LICENSES/feather-MIT.txt`
- `src/theme-system/icons/LICENSES/hyprland-logo-NOTICE.txt`

## Rules

1. Do not commit third-party binaries, archives, provider libraries, or fonts.
   The only audited exception is the patched `system/gtkgreet/gtkgreet-znertia`
   binary whose source patch and GPL-3.0-only licence record live in this tree.
2. Record the upstream version, source, checksum, and licence before enabling a
   runtime in bootstrap.
3. Preserve upstream licence text and copyright notices verbatim when source
   assets are imported.
4. Keep build/test-only tools out of the runtime manifest unless the installer
   explicitly needs them.
5. Do not redistribute an artifact whose licence has not been reviewed.
6. Never remove required third-party copyright or licence notices, and do not
   describe the root MIT licence as covering third-party components.
