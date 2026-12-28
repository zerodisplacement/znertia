# Release engineering

This document describes how ZNERTIA releases are promoted, signed, built, and published. For user-facing release and channel information, see [Releases and update channels](../releases.md).

## Branches

| Branch | Purpose |
| --- | --- |
| `main` | Stable release commits only. Each released commit carries a signed `vMAJOR.MINOR.PATCH` tag. |
| `develop` | Development, integration, fixes, and testing. Promoted to `main` for releases. |

No permanent `public-launch-prep`, `feature/*`, `release/*`, `beta`, `nightly`, or replacement branches exist. `main` should be protected against force pushes and deletion.

## Update channels

| Channel | Trust requirement |
| --- | --- |
| `main` | HTTPS origin allowlist, exact commit SHA, and a valid signed annotated `v*` tag on that commit verified by `deploy/signing.py` with the pinned key |
| `develop` | HTTPS origin allowlist and exact commit SHA |

Stable (`main`) updates fail closed without a signed tag on the exact target commit. The update helper resolves the remote head, stages the exact commit under `/var/lib/znertia/staging/<revision>`, and verifies the tag with `gpgv` in an isolated keyring.

## Release artifacts

- **GitHub release:** source snapshots are generated automatically by GitHub from the signed tag. Release assets include the ISO checksum, its detached signature, and the public signing key. The ISO itself is **not attached to GitHub Releases** because release assets are limited to 2 GiB while the ZNERTIA ISO is larger; the ISO is distributed from the official website.
- **ISO build:** `.github/workflows/iso.yml` builds and verifies the live ISO on `develop` pushes and manual dispatch and uploads it as a workflow artifact.
- **Website:** the official website hosts the final ISO and checksum for public download (URL placeholder until the site is live).

## Signing key

- Public key tracked in repository: [`deploy/keys/release-signing-key.asc`](../../deploy/keys/release-signing-key.asc)
- Fingerprint: `D957DAC6A80EB81B8EA9C4CF308C4AB9AC71DDAF`
- The private signing key is never committed, copied into an ISO, included in build logs, or passed on a command line.
- Local custody keeps the private key outside the checkout in a `0700` directory with file mode `0600`.
- For CI promotion, the ASCII-armored private key is provided through the protected `release` environment secret `ZNERTIA_RELEASE_SIGNING_KEY` (no passphrase prompt).
- On rotation: generate a new key offline, commit only its public key, update the pinned fingerprint in the promotion workflow and docs, update the CI secret, and publish a release signed by the new key. Revoke a compromised key immediately.

## Promotion workflow

[`.github/workflows/promote.yml`](../../.github/workflows/promote.yml) is manual and only runs from `main`:

1. Verifies the ref is `refs/heads/main`, validates `MAJOR.MINOR.PATCH`, checks the checked-out commit is the current `origin/main` head, and ensures the tag does not already exist.
2. Runs shell syntax, Python compilation, and the full unit test suite on a clean tree.
3. Verifies the pinned public key fingerprint and imports the CI private key into an isolated temporary `GNUPGHOME`; refuses if the secret is missing or does not match the pinned key.
4. Creates the signed annotated `v<version>` tag, verifies it with `deploy/signing.py`, and pushes only the tag.
5. Builds and verifies the ISO in a privileged Debian 13 container from the signed tag. The ISO is uploaded as a workflow artifact, not a GitHub release asset.
6. Signs the ISO checksum, verifies the signature with the pinned public key, and creates the GitHub release with the checksum, signature, and public key. The release body links to the official website download.
7. Removes signing key material from the runner.

The workflow never signs unsigned local changes and does not modify `main` or attach an oversized ISO to GitHub Releases.

## Manual release steps

If the workflow cannot be used, a maintainer performs the same steps locally from a clean checkout:

1. Merge the tested `develop` commit into `main`.
2. Run the validation suite and verify documentation and version numbers.
3. Create an annotated signed tag with the release key:

   ```sh
   git tag -s v1.1.0 -m "ZNERTIA v1.1.0" <main-commit>
   git push origin refs/tags/v1.1.0
   ```

4. Verify the tag with `deploy/signing.py` against the pinned key.
5. Build the ISO from the tag using `iso/scripts/build.sh` in a Debian 13 environment, verify checksum/structure/squashfs, and publish it through the website host.
6. Create the GitHub release with release notes, checksum, checksum signature, and public key; do not attach the ISO.

## Release checklist

Use the [release checklist](release-checklist.md) before and after each release.

## Version locations

Keep these in sync when releasing:

- `installer/__init__.py` (`__version__`)
- `iso/manifest.toml` (`version`)
- `install.sh` (`ZNERTIA_VERSION` default)
- Git tag `vMAJOR.MINOR.PATCH`
