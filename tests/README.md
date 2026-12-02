# Tests

Validation and regression tests for the ZNERTIA source tree and deploy contract
will live here.

Initial gates:

- TOML parsing for `deploy/manifest.toml` and `bootstrap/upstream.toml`.
- Shell syntax checks for imported scripts.
- Python compilation for the theme engine and installer.
- Ignore-rule audit: generated, state, backups, binaries, fonts, logs, secrets.
- Absolute-path audit for `/home/<user>` and host-specific values.
- Manifest ownership audit: every live path has exactly one class.
- Symlink target audit before cutover.
- Theme-engine validate/dry-run/font/wallpaper checks after import.

No live desktop modification is permitted from the test suite.
