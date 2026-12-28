# Releases and update channels

## ZNERTIA 1.1

ZNERTIA 1.1 is the current stable release. Its source is available at the signed `v1.1.0` tag on `main`; the ISO (`Znertia-1.1.iso`) is distributed from the official website and the [Internet Archive](https://archive.org/details/znertia-1.1). It brings the desktop up to date with the work since 1.0:

- Darknight theme, three-theme selector with active glow, per-theme wallpapers, and a font picker (CaskaydiaCove and JetBrainsMono Nerd Font)
- Live theme updates in Foot, OpenCode, and Nautilus, while Evince, Disks, and Iotas stay on the stock system theme
- A cleaner Walker/System Control: `Super + K` keybindings reference, aligned keybind rows, Night Light active glow, brightness SwayOSD bar, and improved screenshots
- Hypridle sleep lock: suspend or lid close locks with Hyprlock, and waking returns to the lock screen first
- Refreshed login and boot: black-and-grey GRUB theme, transparent sharp-cornered greeter with Username/Password icons, and a silent Hyprland start
- Neovim updates: absolute line numbers, LazyVim bootstrap repair, and a Neovim desktop launcher icon
- eza as interactive `ls`, simplified installer flow, and a smaller, cleaner set of shipped user guides

## ZNERTIA 1.0

ZNERTIA 1.0 is the first stable release. The source remains available at the signed `v1.0.0` tag, and the original ISO remains archived on the [Internet Archive](https://archive.org/details/znertia-1.0).

## Versioning

Stable releases use semantic versions and signed annotated Git tags named `vMAJOR.MINOR.PATCH` (for example `v1.0.0`). The tag is placed on the exact `main` commit that is released.

## Branches and update channels

ZNERTIA has two permanent branches:

| Branch | Purpose |
| --- | --- |
| `main` | Stable releases only. Normal installations and the stable update channel use this branch. |
| `develop` | Active development, fixes, and integration. Development users can select this channel explicitly. |

The update manager has two channels:

| Channel | Trust requirement |
| --- | --- |
| `main` | Exact commit plus a signed annotated `v*` release tag verified with ZNERTIA's pinned release key |
| `develop` | Allowlisted HTTPS origin and exact commit |

Stable updates fail closed if the target `main` commit lacks a valid signed release tag. A stable update must correspond to a published release.

## Release signing key

ZNERTIA publishes its public release key in the repository at [`deploy/keys/release-signing-key.asc`](../deploy/keys/release-signing-key.asc).

- Fingerprint: `D957DAC6A80EB81B8EA9C4CF308C4AB9AC71DDAF`
- The private signing key is never stored in the repository, embedded in an ISO, or included in logs.

## Verifying a downloaded release

1. Download the ISO and its `.sha256` checksum from the official website.
2. Verify the checksum:

   ```sh
   sha256sum -c Znertia-1.1.iso.sha256
   ```

3. When a signature file is published, verify the checksum signature with the pinned release key.

## Release engineering

Promotion, signing, artifact verification, and release automation are documented for maintainers in [Engineering: Releases](engineering/releases.md).
