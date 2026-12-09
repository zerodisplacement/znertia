# Install ZNERTIA on Debian 13

This guide is for someone who has never used ZNERTIA. It installs ZNERTIA on a
fresh minimal **Debian GNU/Linux 13 (trixie)** computer. You do not need to
understand ZNERTIA's packages, deployment files, rendering, services, or
internal installer stages.

The repository is private. Installation requires a GitHub account that has read
access to `zerodisplacement/znertia`, plus GitHub authentication through GitHub
CLI (`gh`). No access token needs to be pasted into `bootstrap.sh`.

> **Validation status:** the automated bootstrap tests use isolated mocks. A
> complete fresh Debian 13 VM installation and reboot has not been performed as
> part of creating this bootstrap. ZNERTIA is not being claimed to be ready for
> public release.

## Supported system

- **Operating system:** Debian GNU/Linux **13** (trixie); not Ubuntu, Fedora,
  Debian 12, or another Debian version.
- **Architecture:** `amd64`; the canonical installer checks this.
- **System type:** a minimal Debian installation is supported. Choose **Standard
  system utilities only** (no desktop environment) for a fresh installation.
- **User:** a normal, non-root user with permission to use `sudo`. Do not run
  `bootstrap.sh` as root.
- **Existing software:** no other desktop environment is installed or removed.
  The canonical preflight rejects conflicting existing desktops; it does not
  uninstall them. A previous clean ZNERTIA checkout or installation can be
  re-run according to the safe rerun rules below.
- **Disk space:** at least **10 GiB free**; more is recommended. Canonical
  preflight checks this.
- **Memory:** at least **2048 MiB RAM**; canonical preflight checks this. More
  memory is recommended for comfortable desktop use.
- **Administrator access:** `sudo` must be installed and your user must be
  allowed to use it. You may need to enter your own login password when `sudo`
  asks; this password is read by `sudo`, never by `bootstrap.sh`.

## What you need before running it

1. **Finish Debian installation.** Log in as your normal user. Create a home
   directory if necessary and make sure your user can use `sudo`.
2. **Connect to the internet.** GitHub, Debian package repositories, and other
   download sources used by ZNERTIA's canonical installer must be reachable.
   Proxies, DNS restrictions, firewalls, or private-network requirements must
   already permit those connections. Bootstrap checks access to GitHub; the
   canonical installer checks its own package and runtime downloads.
3. **Install `sudo`, `git`, and GitHub CLI (`gh`).** On Debian 13, Git and
   GitHub CLI are available from Debian package repositories. If `sudo` is
   already installed, run:

   ```sh
   sudo apt-get update
   sudo apt-get install -y git gh
   ```

   If `sudo` itself is not installed, an administrator can temporarily use a
   root shell (`su -`), run `apt-get update`, run
   `apt-get install -y sudo`, grant your user administrative access (for
   example, add your user to the `sudo` group), and log out and back in. Adding
   `sudo` alone does not grant access.

   You can skip these commands if `git` and `gh` are already installed.
   `bootstrap.sh` checks for `git`, `gh`, `curl`, `ca-certificates`, and
   `python3`. **If any are missing, it prints what it will install and installs
   only those required prerequisites through `sudo apt-get`.** It also installs
   no unrelated packages, adds no repository, changes no repository
   configuration, disables no package signature checks, and does not run
   `apt-get upgrade`. `sudo` itself must already work.
4. **Authenticate GitHub.** Your GitHub account needs read access to the private
   `zerodisplacement/znertia` repository. Run GitHub CLI's own login flow:

   ```sh
   gh auth login --hostname github.com --git-protocol https --web
   ```

   Choose `GitHub.com`, HTTPS Git protocol, and the interactive browser login.
   GitHub CLI may ask whether it should authenticate Git; choose `Yes`. Follow
   the instructions printed by `gh`. Do **not** paste an access token into
   `bootstrap.sh`, into `git clone`, or into any token argument. No token needs
   to be copied into this installation script.

   If you use a classic GitHub personal access token through GitHub CLI, the
   `repo` scope permits private repository reads. A fine-grained token needs
   read access to this repository's **Contents**. Some repositories or
   organizations require an administrator to grant access or approve the
   token. You never need repository write access for bootstrap cloning, but
   follow any additional policy required by your organization.

   Verify authentication without printing token material:

   ```sh
   gh auth status --hostname github.com
   gh repo view zerodisplacement/znertia
   ```

   `gh auth status` shows account and configuration information; this guide
   does not instruct you to display token secrets. If `gh repo view` cannot find
   the repository, confirm your GitHub username has read access. Run
   `gh auth refresh -s repo` only if appropriate for your classic-token setup,
   or ask the repository owner/organization administrator for access.

## Run bootstrap

### From a ZNERTIA checkout

If you already cloned the private repository, run:

```sh
cd znertia
./bootstrap.sh
```

For example, obtaining a checkout can itself be done with authenticated GitHub
CLI:

```sh
gh repo clone zerodisplacement/znertia
cd znertia
./bootstrap.sh
```

When `bootstrap.sh` is inside a complete ZNERTIA checkout, it uses that checkout
instead of making another clone. It does not pull, reset, clean, stash, discard,
or overwrite local changes in that checkout.

### From a standalone bootstrap script

When `bootstrap.sh` is not inside a checkout, it clones the private repository
into a predictable location:

```sh
sh bootstrap.sh
```

The destination is `~/.local/share/znertia`, or `ZNERTIA_SOURCE_DIR` if you set
it to another path. The cloned branch defaults to **`main`, the official stable
product**. Bootstrap checks that `origin` is `zerodisplacement/znertia`, that no
local or untracked changes are present, that `HEAD` is on that branch, and that
updating can be done safely. It updates only with `git pull --ff-only`; it
never resets, rebases, force updates, cleans, stashes, checks out another
branch, replaces unrelated files, or discards your work. If any check fails, it
stops without changing that checkout.

#### Stable and development downloads

ZNERTIA has two permanent branches:

- **`main`** — official stable product; normal downloads use this by default.
- **`develop`** — development and integration; contributors can explicitly
  select it.

For a standalone development checkout, run:

```sh
ZNERTIA_GIT_REF=develop sh bootstrap.sh
```

On reruns, `ZNERTIA_GIT_REF=develop` selects `develop` for cloning/updating and
checks that `develop` is already checked out; bootstrap does not switch branches.
If you run from inside a checkout, `ZNERTIA_GIT_REF` does not change or switch
that checkout. Choose the checkout's `main` or `develop` branch yourself, leave
it clean, then run `./bootstrap.sh`. There are no permanent `public-launch-prep`,
`feature/*`, `release/*`, or replacement branches.

### Exact command

For the normal checkout path, the exact commands are:

```sh
cd "$HOME/znertia"   # or: cd znertia
./bootstrap.sh
```

If you cloned to another directory, `cd` into that directory first.

### What you will see

Bootstrap prints short progress messages. Each message corresponds to an
operation it is performing:

1. **Checking your system...** — Debian version, non-root user, home directory,
   `sudo`, network access, Git, GitHub CLI, GitHub authentication, required
   prerequisites, and checkout location checks.
2. **Preparing installation...** — prints and runs transparent APT installation
   of missing required prerequisites when needed; checks internet and GitHub.
3. **Downloading ZNERTIA...** — clones or safely fast-forwards the ZNERTIA
   checkout when bootstrap is not already inside it. This message is omitted
   when using an existing checkout.
4. **Installing desktop components...** — calls ZNERTIA's canonical installer.
   The canonical installer then prints its own six stages:
   - **Stage A - Preflight:** rechecks system suitability and safety.
   - **Stage B - System preparation:** installs required Debian packages and
     system integration supported by ZNERTIA; no disks or users are created.
   - **Stage C - Runtime installation:** installs required user-local runtime
     components using ZNERTIA's verified acquisition mechanisms.
   - **Stage D - ZNERTIA deployment:** renders and installs managed desktop
     configuration; preserves unrelated files; applies backups, conflict
     checks, and rollback where supported.
   - **Stage E - First-login preparation:** enables supported user services and
     graphical login integration.
   - **Stage F - Validation and completion:** checks required commands,
     deployment state, and theme output.
5. **Verifying installation...** — checks canonical output and that ZNERTIA's
   install journal reports `complete`.
6. **ZNERTIA installation completed successfully.** — prints completion and
   diagnostic log location.

You may need to respond to `sudo`'s password prompt. Otherwise no ZNERTIA
internal details are required.

### What bootstrap does not do

- It does not partition or format disks, choose a disk layout, create or delete
  users, install a boot loader, replace `/etc`, or require a particular disk
  layout.
- It does not install or remove GNOME, KDE, XFCE, Hyprland-only replacements,
  or any other desktop environment. Existing desktop environments are not
  automatically deleted.
- It does not rewrite your Git identity, GitHub credentials, SSH keys, shell
  startup files, repository remotes, repository contents, or unrelated desktop
  configuration. It does not use `git reset`, `git clean`, `git stash`, force
  pushes, `git checkout`, or `git pull --rebase`.
- It does not silently replace existing user configuration. The canonical
  deployment planner preserves unrelated files and reports conflicts; backups
  and rollback are used where supported, not as permission to overwrite.
- It does not silently switch Debian repositories, disable APT signature
  verification, download unsigned packages, paste tokens, print secrets, or use
  `curl | bash`.
- It does not reboot, log out, reload a running desktop, or restart Hyprland.

### How bootstrap calls the canonical installer

Bootstrap does not implement a second installer. It verifies a complete checkout
and executes the repository's supported entry point, equivalent to:

```sh
sh /path/to/znertia/install.sh --install
```

`install.sh`, when run inside the checkout, starts `python3 -m installer` with
`--install`. Extra arguments passed to `bootstrap.sh` are forwarded. Bootstrap
rejects arguments that would request another mode (`--dry-run`,
`--preflight-only`, `--version`, `--help`, `-h`), access-token/password
arguments, or conflict with the real-install request. To run a dry run, preflight
check, or print canonical installer version/help, invoke canonical `install.sh`
or `python3 -m installer` separately rather than through bootstrap.

## Reboot

**A reboot is required after successful installation.**

Restart your computer. At the login screen, choose your ZNERTIA session (if
asked) and log in. You do not need to start individual Hyprland components,
Waybar, Mako, Walker, Elephant, themes, or services yourself.

If the login screen does not appear, retain the terminal/boot output and inspect
the diagnostic logs below. Do not erase or reset your checkout or configuration
as a first troubleshooting step.

## Safe re-runs

Re-run the same `./bootstrap.sh` command after correcting a problem.

- A clean standalone checkout can receive a fast-forward update; it is not
  cloned again. A diverged repository, detached `HEAD`, wrong branch, wrong
  `origin`, or local/untracked changes stops the update. Your changes are left
  untouched.
- Running inside your own checkout simply runs canonical installation on that
  checkout.
- Canonical installation is designed to converge without destructive changes
  when no conflicts are present. A failed or previously completed ZNERTIA
  installation can generally be re-run after inspecting warnings. Existing
  unrelated desktop configuration and user overrides are not silently removed.
- A clone failure does not trigger `git reset`, `git clean`, recursive deletion,
  repository replacement, or overwriting an unrelated directory. An incomplete
  or failed clone may need inspection; preserve any files in it before changing
  anything yourself.
- A partially installed system should be re-run only after reading which stage
  failed and which changes were rolled back. Do not assume automatic rollback
  covered APT packages, user-local runtime downloads, graphical-login changes,
  Plymouth, splash, or every system change; rollback details vary by canonical
  stage. No bootstrap-level rollback removes packages or restores snapshots.

## If installation fails

1. **Read all output.** Bootstrap does not convert an installer error into
   success or hide a failing command. The message names the bootstrap step,
   canonical exit status when available, and a next action. Runtime diagnostics
   printed by `git`, `gh`, `sudo`, `apt-get`, `curl`, or canonical ZNERTIA are
   left visible.
2. **Fix only the reported problem.** Common corrections are to connect the
   network, wait for another APT operation, free disk space, restore `sudo`
   access, authenticate again, confirm private repository read access, or move
   local changes out of the way **without discarding them**. Do not paste
   credentials into bootstrap.
3. **Re-run safely.** Use the same command after correcting the issue.

### Diagnostic logs

Canonical ZNERTIA logs are in `~/.local/state/znertia/` by default:

- `~/.local/state/znertia/install.log` — persistent canonical installer log.
- `~/.local/state/znertia/install-state.json` — stage journal, warnings,
  current/failed stage, and recovery hints.
- `~/.local/state/znertia/install.lock` — installer lock file. An active
  installer holds it; a lock file left on disk after a crash is normally safe
  because the operating-system lock is released. Do not remove it while an
  installation is running.

If `XDG_STATE_HOME` is set to a nonempty directory, replace
`~/.local/state` with `$XDG_STATE_HOME`. Keep `$XDG_STATE_HOME` itself
absolute and suitable for your user if you override it. With the default login
environment, `~` is your home directory.

Bootstrap itself prints its own checks to the terminal; it does not invent a
second credential-bearing log. For a full terminal transcript, your terminal
emulator's scrollback or an explicitly chosen `tee` transcript can be used, but
review it before sharing because command output from other tools can contain
information. Never share GitHub tokens, passwords, private keys, `GH_TOKEN`,
`GITHUB_TOKEN`, `gh auth status -t` output, or `gh auth token` output.

See [`recovery.md`](recovery.md) for canonical recovery details and
[`install.md`](install.md) for lower-level installer commands. See
[`installer-architecture.md`](installer-architecture.md) only if you want
implementation details.

### GitHub authentication problems

```sh
gh auth status --hostname github.com
gh auth login --hostname github.com --git-protocol https --web
gh repo view zerodisplacement/znertia
```

If login succeeds but repository access fails, ask the repository owner or
organization administrator to grant read access; authentication alone does not
grant repository permission. Do not paste a token into bootstrap. Re-run
bootstrap only after `gh repo view zerodisplacement/znertia` can read the
repository.

### APT problems

Check the `sudo apt-get update` / `sudo apt-get install` output. Confirm Debian
network access and your existing Debian repositories, available disk space,
and that no other package manager is running. Bootstrap did not add or switch
repositories. It does not silently install a different GitHub CLI repository
package source if `gh` is unavailable in your configured Debian sources.
