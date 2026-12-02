# Testing

## Current automated tests

Run from the repository root:

```sh
python3 -m unittest discover -s tests -t . -v
```

The suite uses only the Python standard library. It does not require root, does
not install packages, and does not touch the live desktop.

Covered in this milestone:

- installer profile parsing and rejection of invalid profiles;
- OS-release, memory, architecture, session, GPU, backlight, battery, package
  activity, lock, and network detection against fixtures;
- target-user and sudo detection, including root-without-`SUDO_USER` rejection;
- safe argument-vector command execution;
- atomic file and JSON writes;
- install journal atomicity and stage tracking;
- exclusive install lock behavior;
- preflight pass and failure paths;
- CLI parsing, channel validation, and stage-plan reporting;
- deploy and upstream manifest schema/invariant validation;
- `install.sh` POSIX syntax and argument handling.

## Static gates

```sh
sh -n install.sh
python3 -m compileall -q installer deploy tests
python3 -m unittest discover -s tests -t . -v
```

Optional when available:

```sh
shellcheck install.sh
```

## Mocked system tests

Future stages must be tested with a controlled `PATH` containing fakes for:

- `apt-get`
- `dpkg-query`
- `systemctl`
- `curl`
- `minisign`
- `theme-engine.py` where appropriate

Assertions must include:

- no destructive command is issued;
- no package operation happens without a simulation first;
- no root command runs outside the allowlist;
- no persistent write happens before preflight confirmation;
- failure injection at every stage;
- no secret is printed.

## Disposable Debian 13 VM matrix

The first real installation must happen in a disposable VM, never on the
development desktop.

| Case | Expectation |
|---|---|
| Debian 13, standard utilities only, no desktop | Install succeeds; reboot enters ZNERTIA |
| Existing GNOME/KDE/XFCE desktop | Preflight rejects with a clear explanation |
| Existing ZNERTIA install | Rerun enters repair/upgrade mode |
| Installer interrupted at each stage | `--resume` completes without duplication |
| Bad signature | Abort before extraction |
| Bad checksum | Abort before extraction |
| Network lost during download | Abort with a recoverable message |
| Rerun after success | No destructive changes, empty package plan |
| Reboot and graphical login | greetd/tuigreet, Hyprland, Waybar, Mako, Walker, Elephant, wallpaper, theme, keybindings |

## Acceptance test

1. Create a fresh Debian 13 VM with Standard system utilities only.
2. Create a normal user with `sudo`.
3. Download the public `install.sh`, inspect it, and run it as the user.
4. Confirm the preflight summary.
5. Let the installer finish and show a success summary.
6. Reboot.
7. Log in through the graphical login and verify the desktop components.
8. Run the installer again and compare file hashes, symlink targets, unit
   enablement, package plan, runtime links, theme state, logs, and backups.
9. Confirm the validator reports no missing required dependency.

This acceptance test has **not** been run yet. Until it passes, the installer is
not release-ready.

## Safety

- Never run installer tests against the live desktop.
- Never remove packages or directories to "reset" a test.
- Never commit generated output, state, backups, logs, binaries, fonts, or
  machine-specific profiles.
