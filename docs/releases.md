# Releases and update channels

## ZNERTIA 1.0

ZNERTIA 1.0 is the first stable release of the desktop. It is available as:

- **Source code** — every release on GitHub includes the complete source snapshot (and the source tree at that release's signed tag), so you can inspect it, install from source, or build your own ISO. See [Installing on Debian 13](bootstrap.md) and the [ISO build guide](../iso/README.md).
- **Live installer ISO** — the ZNERTIA 1.0 ISO is distributed through the official ZNERTIA website.

> **Download placeholder:** the ZNERTIA 1.0 ISO download link and checksum will be published on the official ZNERTIA website.
> <!-- PLACEHOLDER: replace with the official website ISO download URL and checksum. -->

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

Stable updates fail closed if the target `main` commit lacks a valid signed release tag. This is intentional: a stable update must correspond to a published release.

## Release signing key

ZNERTIA publishes its public release key in the repository at [`deploy/keys/release-signing-key.asc`](../deploy/keys/release-signing-key.asc).

- Fingerprint: `D957DAC6A80EB81B8EA9C4CF308C4AB9AC71DDAF`
- The private signing key is never stored in the repository, embedded in an ISO, or included in logs.

## Verifying a downloaded release

1. Download the ISO and its `.sha256` checksum from the official website.
2. Verify the checksum:

   ```sh
   sha256sum -c Znertia-1.0.iso.sha256
   ```

3. Verify the checksum signature with the pinned release key when a signature file is published.

## Release engineering

Promotion, signing, artifact verification, and release automation are documented for maintainers in [Engineering: Releases](engineering/releases.md).
