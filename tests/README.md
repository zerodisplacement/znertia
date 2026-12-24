# Tests

Validation and regression tests for the ZNERTIA source tree, installer
foundation, and deployment contract.

Run from the repository root:

```sh
python3 -m unittest discover -s tests -t . -v
```

Current coverage:

- `tests/installer/` — installer profile parsing, host detection with fixture
  roots, safe command runner, install journal, exclusive lock, Stage A
  preflight pass/fail paths, and CLI behavior.
- `tests/manifests/` — `deploy/manifest.toml` and `bootstrap/upstream.toml`
  schema and invariant validation.
- `tests/test_install_script.py` — `install.sh` POSIX syntax, help, and channel
  rejection.

Validation gates from [`docs/engineering/testing.md`](../docs/engineering/testing.md):

- Shell syntax checks for imported scripts.
- Python compilation for the theme engine and installer.
- Ignore-rule audit: generated, state, backups, binaries, fonts, logs, secrets.
- Absolute-path audit for `/home/<user>` and host-specific values.
- Manifest ownership audit: every live path has exactly one class.
- Symlink target audit before cutover.
- Theme-engine validate/dry-run/font/wallpaper checks after import.
- Mocked package-manager operations and disposable Debian 13 VM acceptance.

No live desktop modification is permitted from the test suite.
