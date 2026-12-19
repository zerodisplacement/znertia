# Public launch checklist (ZNERTIA)

This checklist tracks what must be true before ZNERTIA is publicly announced, publicly source-published, or publicly installable. These are different milestones.

## Current snapshot (2026-12-07)

- Branch: `public-launch-prep` (based on `develop`)
- Repo is still private/local development context.
- Automated tests: passing locally (232 tests).
- Fresh VM acceptance: not run.
- Public release infrastructure: not published.

## 1. Source publication decision (owner decision required)

- [ ] **Decision:** publish source repository publicly **or** keep source private and publish sanitized release artifacts only.
- [ ] Document decision in `docs/releases.md` and README.
- [ ] If publishing source: complete secret/history audit before visibility change.
- [ ] If keeping source private: define public release artifact repository/host and access boundaries.

**Recommendation (current):** keep source private for first installer release until a full history/secret audit is completed; publish only sanitized release artifacts.

## 2. Security and privacy audit (critical before public visibility)

- [ ] Scan tracked files for secrets/tokens/private keys/internal endpoints.
- [ ] Scan git history for secrets/sensitive data (not just working tree).
- [ ] Review scripts/docs for personal paths, hostnames, internal infra assumptions.
- [ ] Confirm no private keys/certs/signing material are tracked.
- [ ] Confirm `.gitignore` covers generated/state files (and verify none are tracked).
- [ ] Review `install.sh` / `bootstrap.sh` private-repo assumptions for public-release model.
- [ ] Establish incident/remediation plan if sensitive history is found (do not rewrite history without owner approval).

## 3. Documentation readiness

- [x] README rebuilt with clear status and honest claims.
- [x] Install/testing/release docs aligned with actual implementation.
- [x] Support/security/contributing/community docs added.
- [ ] Add real screenshots/captures from validated VM (no mockups).
- [ ] Verify all doc links in GitHub rendering.
- [ ] Final copy pass for consistency (names, versions, commands).

## 4. Engineering/release readiness

- [x] Local automated validation passes (`sh -n`, compileall, unittest, `git diff --check`).
- [ ] Run on disposable Debian 13 VM (fresh install path).
- [ ] Validate reboot + graphical login (greetd/tuigreet) + Hyprland session.
- [ ] Validate Waybar/Walker/Elephant/theme/wallpaper/keybindings on VM.
- [ ] Validate rerun/idempotency on same VM.
- [ ] Validate failure/recovery paths (bad checksum/network loss/conflict).
- [ ] Confirm supported hardware assumptions and document caveats.

## 5. Public install/release infrastructure (required before "publicly installable")

- [ ] Create public release host/repo (if artifact model chosen).
- [ ] Implement signed channel manifests (`stable.json`, `devs.json`) and signature verification.
- [ ] Publish checksums and immutable artifacts.
- [ ] Ensure bootstrap verifies signature + checksum before execution.
- [ ] Ensure bootstrap rejects HTTP/unknown hosts/unsafe archive entries.
- [ ] Document key custody, rotation, and revocation.
- [ ] End-to-end test public install command on clean VM.

## 6. GitHub repository presentation (owner settings required)

Repository files (this repo) can be prepared in Git; settings below require GitHub owner/admin action.

- [ ] Set repository description (see suggestion below).
- [ ] Set repository topics (see suggestion below).
- [ ] Set website URL (only if official site exists; otherwise leave empty).
- [ ] Upload social preview image (use existing ZNERTIA branding; no fake screenshots).
- [ ] Enable/disable Issues/Discussions according to support plan.
- [ ] Enable Private Vulnerability Reporting (Security settings) if desired.
- [ ] Configure branch protection/rulesets for `main` and `develop`.
- [ ] Add CODEOWNERS (optional, when team ownership is defined).

### Suggested GitHub metadata

**Description (suggested):**
`ZNERTIA is a Debian-based Linux desktop project by ZERO DISPLACEMENT, built around Hyprland with a curated, cohesive desktop stack.`

**Topics (suggested):**
`linux`, `debian`, `hyprland`, `wayland`, `desktop-environment`, `desktop`, `python`, `shell`, `dotfiles-alternative`, `open-source`

(Adjust to taste; keep only accurate topics.)

**Website:**
Leave empty until an official ZNERTIA/ZERO DISPLACEMENT site is published.

## 7. Community/process readiness

- [x] `CONTRIBUTING.md`
- [x] `SECURITY.md` (private reporting guidance; owner must configure contact/channel)
- [x] `CODE_OF_CONDUCT.md`
- [x] `SUPPORT.md`
- [x] Issue / PR templates
- [x] CI workflow (basic validation)
- [ ] Confirm maintainer response process for issues/PRs/security
- [ ] Add CODEOWNERS / ownership routing (optional)

## 8. Legal/licensing readiness

- [x] `LICENSE` (MIT) present.
- [x] Third-party notices present.
- [ ] Verify all redistributed runtime artifacts have license records before public release.
- [ ] Confirm branding/assets licensing (wordmark, fonts, icons, wallpapers).
- [ ] Confirm no incompatible assets are bundled in release artifacts.

## 9. Pre-announcement final gate

- [ ] Final README/status review by owner
- [ ] Final security check by owner
- [ ] VM acceptance evidence attached/linked
- [ ] Release notes drafted
- [ ] Support channel confirmed
- [ ] Explicit "go/no-go" decision recorded

## Milestone definitions (do not conflate)

- **Ready for public source publication:** repo can be made public without leaking secrets/sensitive internals; docs/processes are in place.
- **Ready for public announcement:** project can be presented publicly (with honest status), even if installer is not broadly installable yet.
- **Ready for public installation:** signed, hosted, verified bootstrap + artifacts exist and fresh-VM install flow passes.

## Owner-only actions (cannot be completed from this repo alone)

- Change GitHub repository visibility
- Create/configure public release repository/hosting
- Configure GitHub security/contact settings
- Configure branch protection/rulesets
- Publish releases/signing keys
- Make public announcement
