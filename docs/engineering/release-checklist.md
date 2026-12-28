# Release checklist

Checklist for stable ZNERTIA releases. Complete every item before announcing a release.

## Source and documentation

- [ ] All changes are merged into `develop`; working tree clean.
- [ ] User documentation reflects the release (install, bootstrap, configuration, updates, recovery, releases).
- [ ] Engineering documentation is current (architecture, installer, deployment, testing, release process).
- [ ] Version numbers updated in `installer/__init__.py`, `iso/manifest.toml`, and `install.sh`.
- [ ] ISO manifest version and limitations match actual behaviour.
- [ ] No personal hostnames, internal paths, secrets, or transient status notes in tracked files.

## Validation

- [ ] `sh -n install.sh`
- [ ] `sh -n bootstrap.sh`
- [ ] `sh -n iso/scripts/build.sh`
- [ ] `python3 -m compileall -q installer deploy tests iso/scripts`
- [ ] `python3 -m unittest discover -s tests -t . -v`
- [ ] `git diff --check`
- [ ] GitHub Actions CI passes on `develop`.
- [ ] ISO build passes in GitHub Actions and `verify-iso.py --check-squashfs` succeeds.
- [ ] Fresh install from the release ISO reaches the desktop, reboot works, and the update manager reports up to date on `main`.
- [ ] Update from `develop` to `main` channel and rollback paths behave as documented.
- [ ] No unresolved blockers remain in the issue tracker.

## Promotion and publishing

- [ ] `develop` merged into `main` (fast-forward or reviewed merge).
- [ ] `main` has branch protection enabled.
- [ ] `release` environment and `ZNERTIA_RELEASE_SIGNING_KEY` secret configured, or manual signing key available locally.
- [ ] Signed annotated tag `vMAJOR.MINOR.PATCH` created on the exact `main` release commit and pushed.
- [ ] Tag verified with `deploy/signing.py` and the pinned public key fingerprint.
- [ ] Final ISO built from the signed tag, checksum verified, ISO stored on the website host.
- [ ] Checksum signature created and verified with the pinned public key.
- [ ] GitHub release published with source snapshots, checksum, signature, public key, and website download link. ISO is not attached to GitHub Releases.
- [ ] Website download link and checksum updated (replace README/download placeholders).
- [ ] Old superseded prereleases/tags removed or marked historical as appropriate.
- [ ] Post-release smoke check: `znertia-update --check` on a fresh 1.1 installation reports up to date on `main`, and an existing 1.0 system can update to 1.1 on `main`.
