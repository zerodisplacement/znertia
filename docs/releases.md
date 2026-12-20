# Releases and distribution model

## Status

**Public development bootstrap implemented; signed stable release design is incomplete.** No signed channel manifest, signing key, or end-to-end stable publish pipeline exists yet. This document does not claim that stable releases are available.

Current repository reality:

- `bootstrap.sh` clones the public source repository without GitHub authentication; the current development flow uses `develop` and is documented in `docs/bootstrap.md`.
- `install.sh` supports local-checkout installation and contains a private GitHub release download path for authenticated users.
- The private release path requires `gh` authentication (or equivalent approved access), a published release asset, and SHA-256 verification before execution.
- No signed public channel manifest (`stable.json` / `devs.json`) is published.
- No public stable release host or signing-key custody process has been finalized.
- A complete blank-VM install and reboot acceptance run is still required before a stable release is announced.

## Distribution model (planned)

The intended model separates development from public delivery:

- **Public development repository:** `zerodisplacement/znertia` (source development)
- **Stable release location (planned):** a release host for installer/bootstrap metadata and immutable artifacts

End users should not need:

- a GitHub account;
- a GitHub personal access token;
- access to the private repository;
- local development tooling.

## Proposed public artifacts

A public release location should publish only what end users need, for example:

- `install.sh` (bootstrap)
- signed channel metadata (`channels/stable.json`, `channels/devs.json`)
- detached signatures
- immutable release artifacts (`.tar.zst` or equivalent)
- checksums
- release notes
- licensing/notice files relevant to distributed artifacts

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

## Release channel model

Separately from Git source branches, exactly two release channels are planned:

| Channel | Purpose |
|---|---|
| `stable` | Tested releases for general users |
| `devs` | Development/testing releases |

No additional `beta`, `nightly`, or `edge` aliases. Release-channel selection
(`stable` / `devs`) does not rename or create permanent Git branches.

## Channel manifest (illustrative schema)

The schema below is illustrative. Values are placeholders.

```json
{
  "schema": 1,
  "channel": "stable",
  "version": "0.0.0-example",
  "release_tag": "v0.0.0-example",
  "created_at": "1970-01-01T00:00:00Z",
  "minimum_debian": "13",
  "architectures": ["amd64"],
  "artifact": {
    "url": "https://example.invalid/znertia-artifact.tar.zst",
    "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "size": 0
  }
}
```

## Trust and verification requirements (before public launch)

Before any public install command is published, the bootstrap must:

1. Download channel metadata from an HTTPS allowlisted location.
2. Verify a detached signature using a pinned public key.
3. Validate channel name, supported OS/architecture, artifact URL allowlist, and size.
4. Download the artifact.
5. Verify SHA-256 checksum against signed metadata.
6. Extract safely (no path traversal, no unsafe links/devices).
7. Execute only after verification succeeds.

No checksum-only trust model. No HTTP. No blind execution.

## Private-source vs public-source decision

The development repository is now public and follows Option B below. A separate signed stable artifact/release host remains a release-engineering decision; the historical options are retained for that decision.

### Option A: Keep source private, publish sanitized public artifacts
**Pros:** tighter control over release payload; lower risk of accidental secret/history exposure.<br>
**Cons:** lower transparency; harder for community to audit/build; more release-engineering responsibility.

### Option B: Make source repository public
**Pros:** transparency, community contributions, easier trust/auditing.<br>
**Cons:** requires full history audit for secrets/sensitive material; support/issue volume expectations; requires cleaner public development hygiene.

**Recommendation (current):** default to **Option A for the first public installer release** unless/until a full secret/history audit and repository sanitization review are completed. The repository currently contains internal development context and has not been audited for safe public-source publication.

This is a recommendation, not an executed decision.

## Release checklist (minimum before public announcement)

- [ ] Owner decision: public source vs private source + public artifacts
- [ ] Secret/history audit completed
- [ ] Public release host/repo created (if using artifacts model)
- [ ] Signing key generated, stored, and rotation policy documented
- [ ] Signed manifest format finalized and tested
- [ ] CI builds/tests pass on clean environment
- [ ] Fresh Debian 13 VM acceptance passes
- [ ] Install docs updated for real public flow
- [ ] Release notes/changelog prepared
- [ ] Security/support/contact paths verified

See also: [`docs/public-launch-checklist.md`](public-launch-checklist.md).
