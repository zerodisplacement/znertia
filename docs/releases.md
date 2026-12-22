# Releases and distribution model

## Status

**Signed release verification and promotion automation are implemented; no
stable release has been published yet.** The public development bootstrap uses
`develop` directly. A stable release must not be announced until the QEMU
update/rollback acceptance matrix in [`testing.md`](testing.md) passes and the
release checklist below is complete.

Current repository reality:

- `main` is the official stable branch; `develop` is the only development and
  integration branch.
- The ZNERTIA update manager verifies updates by channel:
  - `main` requires an annotated `v*` tag signed by the pinned ZNERTIA release
    key on the exact target commit.
  - `develop` requires the exact remote commit fetched from the allowlisted
    HTTPS repository URL; no release signature is required for development.
- The pinned public release key is
  [`deploy/keys/release-signing-key.asc`](../deploy/keys/release-signing-key.asc),
  fingerprint `D957DAC6A80EB81B8EA9C4CF308C4AB9AC71DDAF`. Only the public key is
  tracked in Git.
- The private signing key is kept outside the repository with mode `0600`.
- [`.github/workflows/promote.yml`](../.github/workflows/promote.yml) creates a
  signed `vMAJOR.MINOR.PATCH` tag on a `main` commit, builds and verifies the
  ISO, signs its checksum, and publishes the GitHub release. It refuses to run
  from any other branch and fails closed unless the release secret matches the
  pinned public key.
- No signed public channel manifest (`stable.json` / `devs.json`) or separate
  release artifact host is published. The update manager currently resolves the
  `main` and `develop` Git branches directly.

## Permanent Git branch model

ZNERTIA has exactly two permanent source branches:

| Branch | Purpose |
|---|---|
| `main` | Official stable product; normal downloads and releases |
| `develop` | All development, fixes, integration, testing, and contributions |

No permanent `public-launch-prep`, `feature/*`, `release/*`, `beta`, `nightly`,
`edge`, or replacement branches. Source checkouts use `main` by default;
development users explicitly select `develop`. Nothing is merged or pushed to
`main` except the separately approved official stable release flow.

## Update channels

The currently implemented update manager uses the Git branch names as update
channels:

| Channel | Trust requirement | Notes |
|---|---|---|
| `main` | HTTPS origin allowlist, exact commit SHA, and a valid signed annotated `v*` tag on that commit verified by `deploy/signing.py` | Stable updates fail closed without a signed tag |
| `develop` | HTTPS origin allowlist and exact commit SHA | Development/testing only |

Verification of a signed tag:

1. Resolve the target channel head and exact commit with `git ls-remote`.
2. Fetch the exact commit into root-owned staging under
   `/var/lib/znertia/staging/<revision>`; never trust a user-writable checkout.
3. Convert the pinned public key into an isolated temporary keyring.
4. Read each `v*` annotated tag pointing at the exact commit.
5. Verify the tag object signature with `gpgv` using only that isolated keyring.
6. Accept the release only when signature verification reports a valid
   fingerprint from the pinned key.

The historical `stable` / `devs` signed channel-manifest names are not
implemented; do not use or document them as available channels.

## Stable promotion workflow

Promotion is manual and only runs from `main`:

1. Complete development and testing on `develop`, including the QEMU update
   lifecycle acceptance run in [`testing.md`](testing.md).
2. With explicit owner approval, merge the tested `develop` commit into `main`.
3. Configure the repository/environment secret
   `ZNERTIA_RELEASE_SIGNING_KEY` (ASCII-armored private release key) and protect
   the GitHub `release` environment as required.
4. Run **Promote stable release** (`promote.yml`) from `main`, entering a
   `MAJOR.MINOR.PATCH` version.

The workflow then:

1. Refuses any ref other than `refs/heads/main`, validates the version, and
   verifies that the checked-out commit is the current `origin/main` head and
   the tag does not already exist.
2. Re-runs shell syntax, Python compilation, and the full unit test suite.
3. Verifies the pinned public key has the expected fingerprint and contains no
   private material.
4. Imports the repository secret into an isolated temporary `GNUPGHOME` and
   checks that its primary key fingerprint matches the pinned public key.
5. Creates an annotated signed `v<version>` tag on the exact `main` commit,
   verifies it with `deploy/signing.py` and the pinned public key, and pushes
   only the tag.
6. Checks out that tag in a privileged Debian 13 container, builds the hybrid
   ISO, and verifies checksum, ISO structure, boot layout, and squashfs
   contents.
7. Re-verifies the ISO and checksum, creates an armored detached signature for
   the `.sha256` file with the pinned key, verifies that signature with `gpgv`
   and the pinned public key, and creates the GitHub release with the ISO,
   checksum, checksum signature, and public key.

The workflow never signs unsigned local changes and does not modify `main`.
If any earlier commit on `main` lacks a signed tag, stable update checks fail
closed rather than treating that commit as a release.

## Key custody and rotation

- The private key is never committed, copied into an ISO, included in build
  logs, or passed on a command line. The local copy lives outside the checkout
  in a `0700` directory with file mode `0600`; CI receives it only through the
  protected `ZNERTIA_RELEASE_SIGNING_KEY` secret. The CI copy must be an
  ASCII-armored private key usable non-interactively (no passphrase prompt).
- The public key and expected fingerprint live in the repository
  (`deploy/keys/release-signing-key.asc` and `PINNED_RELEASE_FINGERPRINT` in the
  promotion workflow). Both must match.
- To rotate keys, generate a new signing key offline, commit only its public
  key, update the pinned fingerprint in the workflow and documentation, update
  the protected CI secret, and publish a release signed by the new key. Retire
  and revoke a compromised key immediately and publish the replacement public
  key and revocation notice in a new release; do not silently replace the
  pinned key without a reviewed commit.

## Release checklist (minimum before public announcement)

- [ ] Owner approval to promote tested `develop` to `main`
- [ ] QEMU update lifecycle acceptance passes: fresh ISO install, update,
      package/runtime change, preserved user edit, interrupted-update recovery,
      rollback, reboot verification, and second check up-to-date
- [ ] `main` protected; only release tags signed by the pinned key are accepted
- [ ] Signing secret stored in the protected `release` environment
- [ ] Key custody, backup, and rotation policy confirmed by owner
- [ ] Fresh Debian 13 VM acceptance passes
- [ ] Install/release/update docs updated for the public flow
- [ ] Release notes/changelog prepared
- [ ] Security/support/contact paths verified
- [ ] Secret/history audit completed before public source announcement

## Planned distribution artifacts

If a separate public artifact host or signed channel manifest is introduced
later, it must follow the same fail-closed rules: HTTPS only, allowlisted URLs,
pinned-key signature verification, SHA-256 verification against signed metadata,
safe archive extraction, and no execution before verification. No
checksum-only trust model and no blind execution.

See also: [`public-launch-checklist.md`](public-launch-checklist.md),
[`deployment.md`](deployment.md), and [`testing.md`](testing.md).
