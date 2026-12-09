# Public releases and channels

## Status

Design only. No public release host, signing key, channel manifest, or publish
pipeline exists yet. Nothing in this document is a claim that releases are
available.

## Private source, public artifacts

The development repository stays private. End users must not need:

- a GitHub account;
- a GitHub personal access token;
- OpenCode or another coding agent;
- access to the private repository.

A separate public release location will publish only:

- `install.sh`;
- `channels/stable.json` and its signature;
- `channels/devs.json` and its signature;
- immutable release artifacts;
- checksums, notices, and license records.

The recommended host is a public GitHub repository such as
`zerodisplacement/znertia-releases`, using Releases for immutable artifacts and
Pages or raw files for the channel pointers. A dedicated HTTPS domain or CDN is
acceptable if it provides the same integrity properties.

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
| `stable` | Tested releases for normal users |
| `devs` | Development releases for testing |

No additional `beta`, `nightly`, or `edge` aliases. Release-channel selection
(`stable` / `devs`) does not rename or create permanent Git branches.

## Channel manifest

The schema is illustrative until the publish pipeline exists. No version,
checksum, or URL in this example is real.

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

## Trust chain

1. `install.sh` embeds a pinned public signing key. Only the public key is
   distributed.
2. It downloads `channels/<channel>.json` and the detached signature.
3. It verifies the signature with `minisign` (available in Debian 13).
4. It validates:
   - the channel is exactly `stable` or `devs`;
   - the minimum Debian version and architecture match the host;
   - the artifact URL is HTTPS and on the release allowlist;
   - the artifact size is sane;
   - the SHA-256 checksum matches the signed manifest.
5. Only then does it extract the artifact and execute installer code.
6. Extraction rejects absolute paths, `..`, device files, and symlinks that
   escape the staging directory.
7. The staging directory is mode 0700 and is removed on exit.

HTTP is never accepted. A checksum alone is not a trust anchor; the manifest
signature is.

## Publish flow

Private CI will:

1. run the full test suite and manifest validation;
2. build a sanitized payload from `src/`, `installer/`, `deploy/`,
   `bootstrap/`, `docs/`, and license records;
3. exclude `.git`, credentials, local profiles, generated state, backups,
   binaries, fonts, and caches;
4. produce the archive and SHA-256;
5. sign the channel manifest;
6. publish immutable artifacts and update the public channel pointer.

Signing keys live only in CI or offline custody. They are never committed and
never shipped to users.

## Release versioning

Not yet decided. The leading option is SemVer `0.x` with `stable` and `devs`
channel pointers. A date-based scheme remains an open decision.

## Unresolved decisions

- Public host and signing-key custody/rotation.
- SemVer versus date-based versioning.
- Whether `devs` releases share the same artifact retention policy as `stable`.
