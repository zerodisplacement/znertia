# Contributing to ZNERTIA

Thanks for your interest in contributing. ZNERTIA is a Debian-based Linux desktop project created by **Daniel Feynman**, CEO & Co-Founder of **ZERO DISPLACEMENT**. Contributions should prioritize correctness, safety, and clarity over cosmetic change.

## Before you start

- Read the [README](README.md) and the [installation guide](docs/install.md).
- Read the [engineering documentation](docs/engineering/README.md).
- Check [existing issues](https://github.com/zerodisplacement/znertia/issues) before opening a duplicate.
- For security vulnerabilities, do **not** open a public issue. See [SECURITY.md](SECURITY.md).

## Branches

- **`main`** holds stable releases only. Do not open pull requests against `main`.
- **`develop`** is the integration branch. Open all pull requests against `develop`.

## Repository layout (high level)

- `install.sh` — local installer entrypoint
- `bootstrap.sh` — Debian 13 source bootstrap entrypoint
- `installer/` — Python installer (CLI, orchestration, stages, media/disk helpers)
- `deploy/` — deployment manifest, planner, engine, update helper, signing, snapshots
- `bootstrap/` — upstream runtime and APT package manifest (`upstream.toml`)
- `src/` — ZNERTIA-owned desktop source and configuration for upstream components (Hyprland, Waybar, Walker, Elephant, theme system, System Control, branding, etc.)
- `iso/` — Debian live ISO configuration, installer UI, disk backend, and build scripts
- `system/` — system-level assets such as greeter, update policy, and rollback units
- `migrations/` — declarative update migrations
- `docs/` — user guides; `docs/engineering/` contains architecture, deployment, testing, and release internals
- `tests/` — automated tests

## Development setup

No special virtual environment is required for the test suite. Requirements:

- Python 3.11+ (Debian 13 provides Python 3.13)
- POSIX shell (`sh`)
- Git

```sh
git clone https://github.com/zerodisplacement/znertia.git
cd znertia
git switch develop
```

## Validation

Run before opening a pull request:

```sh
sh -n install.sh
python3 -m compileall -q installer deploy tests
python3 -m unittest discover -s tests -t . -v
git diff --check
```

Optional when installed:

```sh
shellcheck install.sh
```

See [Engineering: Testing](docs/engineering/testing.md) for the full test map and optional checks.

## Coding and change guidelines

- **Preserve behaviour unless the change is intentional and documented.**
- Prefer small, reviewable commits and pull requests.
- Keep installer and deploy changes idempotent and safe to rerun.
- Do not weaken privilege boundaries (no unnecessary root, no broad shell execution).
- Do not hardcode machine-specific paths or user-specific values in source.
- Do not commit secrets, tokens, private keys, caches, logs, generated state, or binaries.
- Keep `deploy/manifest.toml` and `bootstrap/upstream.toml` consistent with actual behaviour.
- Update user and engineering docs when user-visible behaviour or commands change.

## Documentation guidelines

- Use clear, factual language.
- State known limitations plainly and describe environments generically (for example “UEFI virtual machine” or “physical test machine”), not personal hostnames.
- Keep command examples copy/paste-ready.
- Use `ZNERTIA` (product) and `ZERO DISPLACEMENT` (organization) consistently.
- Link to source-of-truth files instead of duplicating long explanations.

## Tests

- Add or update tests for behaviour changes in `installer/`, `deploy/`, `iso/`, and desktop integrations.
- Tests must not touch a live user desktop or require real root/package installs.
- Use temporary directories and fakes where possible.

## Pull requests

Include:

- What changed and why
- Risk/impact (especially installer, deploy, update, or security impact)
- Validation commands run and results
- Docs updated
- Any follow-up work required

## License

By contributing, you agree that your original contributions are licensed under the repository's [MIT License](LICENSE) (inbound = outbound). You retain copyright in your original contributions; no copyright assignment or Contributor License Agreement (CLA) is currently required.

Upstream components — including Debian packages, Hyprland, Waybar, Walker, Elephant, fonts, icons, and wallpapers — remain subject to their own licences and copyright notices. Contributions must not remove required notices or relicense third-party work. See [third_party/NOTICE.md](third_party/NOTICE.md) and the [branding and trademark policy](TRADEMARK.md).
