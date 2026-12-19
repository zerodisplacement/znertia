# Contributing to ZNERTIA

Thanks for your interest in ZNERTIA.

ZNERTIA is a Debian-based Linux desktop project by **ZERO DISPLACEMENT**. Contributions should prioritize correctness, safety, and clarity over cosmetic change.

## Before you start

- Read the [README](README.md) and [docs/install.md](docs/install.md).
- Check existing issues/discussions (if enabled) before opening a duplicate.
- For security vulnerabilities, do **not** open a public issue. See [SECURITY.md](SECURITY.md).

## Repository layout (high level)

- `install.sh` - local/bootstrap entrypoint
- `installer/` - Python installer (CLI, orchestration, stages, libs)
- `deploy/` - deployment manifest/planning/engine
- `bootstrap/` - upstream/runtime/package manifest (`upstream.toml`)
- `src/` - ZNERTIA-owned desktop source (Hyprland, Waybar, Walker, Elephant, theme system, system-control, branding, etc.)
- `docs/` - architecture/install/testing/release/recovery documentation
- `tests/` - automated tests

## Development setup

No special virtual environment is required for the current test suite.

Requirements:

- Python 3.11+ (Debian 13 uses Python 3.13)
- POSIX shell (`sh`)

Clone and inspect:

```sh
git clone https://github.com/zerodisplacement/znertia.git
cd znertia
```

## Validation (run before opening a PR)

```sh
sh -n install.sh
python3 -m compileall -q installer deploy tests
python3 -m unittest discover -s tests -t . -v
git diff --check
```

Optional (if installed):

```sh
shellcheck install.sh
```

## Coding and change guidelines

- **Preserve behavior unless the change is intentional and documented.**
- Prefer small, reviewable commits/PRs.
- Keep installer/deploy changes idempotent and safe to rerun.
- Do not weaken privilege boundaries (no unnecessary root, no broad shell execution).
- Do not hardcode machine-specific paths or user-specific values in source.
- Do not commit secrets, tokens, private keys, caches, logs, generated state, or binaries.
- Keep `deploy/manifest.toml` and `bootstrap/upstream.toml` consistent with actual implementation.
- Update docs when user-visible behavior or commands change.

## Documentation guidelines

- Use clear, factual language.
- Mark untested/planned behavior explicitly.
- Keep command examples copy/paste-ready.
- Use `ZNERTIA` (product) and `ZERO DISPLACEMENT` (organization) consistently.
- Prefer linking to source-of-truth files over duplicating long explanations.

## Tests

- Add/update tests for behavior changes in `installer/` or `deploy/`.
- Tests must not touch a live user desktop or require real root/package installs.
- Use temporary directories/fakes where possible (existing tests provide patterns).

## Pull requests

Please include:

- What changed and why
- Risk/impact (especially installer/deploy/security impact)
- Validation commands run and results
- Any docs updated
- Any follow-up work required

If your change affects installation, deployment, or security, call that out explicitly in the PR description.

## Reporting bugs / requesting features

- Bugs and feature requests: see [SUPPORT.md](SUPPORT.md)
- Security issues: see [SECURITY.md](SECURITY.md)

## License

By contributing, you agree that your contributions will be licensed under the repository's [MIT License](LICENSE).
