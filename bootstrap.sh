#!/bin/sh
#
# ZNERTIA bootstrap installer for Debian 13.
#
# Fresh minimal Debian 13, normal (non-root) user, internet, and sudo are
# required. Run:
#
#   ./bootstrap.sh
#
# This script prepares only the installer's required prerequisites, obtains the
# public ZNERTIA source repository, and calls the canonical installer:
#
#   sh install.sh --install
#
# It does not partition disks, create users, remove desktop environments,
# replace existing configuration, reset repositories, or expose access tokens.
set -eu

PROGRAM=znertia-bootstrap
REPO_NAME=zerodisplacement/znertia
REPO_URL=https://github.com/zerodisplacement/znertia.git
SUPPORTED_DEBIAN_VERSION=13

# Normal downloads use official stable. Development users can explicitly choose
# `develop` with ZNERTIA_GIT_REF when cloning/updating a standalone checkout.
DEFAULT_REPO_REF=main
PRIVATE_REPO=${ZNERTIA_PRIVATE:-0}

current_step="starting"
home_dir=${HOME:-}
repo_dir=
repo_ref=${ZNERTIA_GIT_REF:-$DEFAULT_REPO_REF}
state_dir=
log_file=
journal_file=

if [ -n "$home_dir" ]; then
    state_base=${XDG_STATE_HOME:-$home_dir/.local/state}
    state_dir=$state_base/znertia
    log_file=$state_dir/install.log
    journal_file=$state_dir/install-state.json
fi

say() {
    printf '%s\n' "$*"
}

die() {
    message=$1
    status=${2:-1}
    printf '%s: ERROR: %s\n' "$PROGRAM" "$message" >&2
    exit "$status"
}

print_diagnostic_help() {
    printf '%s\n' "Step: $current_step" >&2
    if [ -n "$log_file" ]; then
        printf '%s\n' "Diagnostic log: $log_file" >&2
    fi
    if [ -n "$journal_file" ]; then
        printf '%s\n' "Install journal: $journal_file" >&2
    fi
    printf '%s\n' \
        "Review the output above, correct the problem, and re-run this bootstrap." \
        "Bootstrap does not reset, clean, stash, discard, or overwrite local changes." \
        >&2
}

on_exit() {
    status=$?
    if [ "$status" -ne 0 ]; then
        printf '\n%s: bootstrap failed (exit status %s).\n' \
            "$PROGRAM" "$status" >&2
        print_diagnostic_help
    fi
}

trap on_exit EXIT

usage() {
    cat <<'EOF'
Usage: ./bootstrap.sh [installer options]

Install ZNERTIA on a fresh Debian 13 (trixie) amd64 system.

Run as a normal, non-root user with sudo administrative access and an
internet connection. The public `zerodisplacement/znertia` repository is
cloned without a GitHub account, token, or GitHub CLI. No access token needs to
be pasted into this script for a public install.

Prerequisites `git`, `curl`, `ca-certificates`, and `python3` are checked;
missing prerequisites are installed transparently with `sudo apt-get`.
`sudo` itself must already be installed and authorized.

Additional arguments are forwarded to the canonical `sh install.sh --install`
command. Bootstrap always requests a real installation; `--preflight-only`,
`--dry-run`, `--version`, `--help`, and `-h` cannot replace that mode.
Bootstrap's own `--help` or `-h` prints this help.

Optional environment:
  ZNERTIA_SOURCE_DIR  Checkout location
                      (default: $HOME/.local/share/znertia; inside an existing
                      ZNERTIA checkout, that checkout is used).
  ZNERTIA_GIT_REF     Branch for standalone cloning/updating
                      (default: main).
  ZNERTIA_PRIVATE=1   Use the authenticated private-repository path. This
                      requires `gh auth login`; public installs do not.
  XDG_STATE_HOME      Diagnostic state location (default: $HOME/.local/state).

Reboot is required after successful installation.
EOF
}

case "${1:-}" in
    -h|--help)
        usage
        exit 0
        ;;
esac

check_supported_os() {
    os_release_file=${ZNERTIA_OS_RELEASE_FILE:-/etc/os-release}
    os_id=""
    os_version=""

    if [ -r "$os_release_file" ]; then
        os_id=$(os_release_value ID "$os_release_file")
        os_version=$(os_release_value VERSION_ID "$os_release_file")
    fi

    if [ "$os_id" != "debian" ]; then
        die "unsupported operating system '${os_id:-unknown}'; ZNERTIA requires Debian $SUPPORTED_DEBIAN_VERSION." 10
    fi

    if [ "$os_version" != "$SUPPORTED_DEBIAN_VERSION" ]; then
        die "unsupported Debian version '${os_version:-unknown}'; ZNERTIA requires Debian $SUPPORTED_DEBIAN_VERSION (trixie)." 10
    fi
}

os_release_value() {
    key=$1
    file=$2
    line=""
    value=""

    if [ ! -r "$file" ]; then
        printf '%s' ""
        return 0
    fi

    line=$(grep -m 1 "^$key=" "$file" 2>/dev/null || printf '%s' '')
    if [ -z "$line" ]; then
        printf '%s' ""
        return 0
    fi

    value=${line#*=}
    value=${value#\"}
    value=${value%\"}
    value=${value#\'}
    value=${value%\'}
    printf '%s' "$value"
}

check_privileges() {
    if [ "$(id -u)" -eq 0 ]; then
        die "do not run bootstrap as root; run it as a normal user and let sudo handle administrative steps." 2
    fi

    if [ -z "$home_dir" ]; then
        die "HOME is not set; log in as a normal user with a home directory." 2
    fi

    if ! command -v sudo >/dev/null 2>&1; then
        die "sudo is required. Install sudo and grant your user administrative access, then log out and back in. On a root shell: apt-get update && apt-get install -y sudo && usermod -aG sudo YOUR_USERNAME." 20
    fi

    say "Administrator access is required for system packages; sudo may ask for your password."
    if ! sudo -v; then
        die "sudo access is required. Ask an administrator to grant your user administrative access, then re-run bootstrap." 20
    fi
}

package_installed() {
    package_name=$1
    package_status=""

    if ! command -v dpkg-query >/dev/null 2>&1; then
        return 1
    fi

    package_status=$(dpkg-query -W -f='${Status}' "$package_name" 2>/dev/null || printf '%s' '')
    [ "$package_status" = "install ok installed" ]
}

add_missing_package() {
    package_to_add=$1
    if [ -z "$missing_packages" ]; then
        missing_packages=$package_to_add
    else
        missing_packages="$missing_packages $package_to_add"
    fi
}

check_required_command() {
    command_name=$1
    package_name=$2

    if ! command -v "$command_name" >/dev/null 2>&1; then
        add_missing_package "$package_name"
    fi
}

require_command_after_install() {
    required_command=$1
    if ! command -v "$required_command" >/dev/null 2>&1; then
        die "required command '$required_command' is still unavailable after prerequisite checks." 20
    fi
}

ensure_prerequisites() {
    missing_packages=""

    check_required_command git git
    if [ "$PRIVATE_REPO" = "1" ]; then
        check_required_command gh gh
    fi
    check_required_command curl curl
    check_required_command python3 python3

    if ! package_installed ca-certificates; then
        add_missing_package ca-certificates
    fi

    if [ -n "$missing_packages" ]; then
        if ! command -v apt-get >/dev/null 2>&1; then
            die "missing prerequisites ($missing_packages), and apt-get is unavailable." 20
        fi

        say "Installing missing prerequisites through APT: $missing_packages"
        say "Only required ZNERTIA bootstrap prerequisites are installed; no repositories or unrelated packages are added."

        if ! run_scrubbed sudo apt-get update; then
            die "could not update APT package lists. Check your internet connection, Debian repositories, disk space, and APT output above; no repository settings were changed." 20
        fi

        # Package names are fixed tokens produced above; intentional word splitting.
        if ! run_scrubbed sudo apt-get install -y --no-install-recommends $missing_packages; then
            die "could not install required prerequisites: $missing_packages. Check APT output above; no repository settings were changed." 20
        fi
    fi

    require_command_after_install git
    if [ "$PRIVATE_REPO" = "1" ]; then
        require_command_after_install gh
    fi
    require_command_after_install curl
    require_command_after_install python3

    if ! package_installed ca-certificates; then
        die "required package 'ca-certificates' is not installed." 20
    fi

    if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
        die "Python 3.11 or newer is required; Debian 13 provides Python 3.13." 20
    fi
}

check_network() {
    network_output=""
    network_status=0

    if network_output=$(
        curl -fsSIL --max-time 20 -o /dev/null https://github.com 2>&1
    ); then
        network_status=0
    else
        network_status=$?
    fi

    if [ "$network_status" -ne 0 ]; then
        if [ -n "$network_output" ]; then
            printf '%s\n' "$network_output" | scrub_output
        fi
        die "cannot reach GitHub. Check internet connection, DNS, firewall/proxy settings, HTTPS access to github.com, and try again." 20
    fi
}

check_github_auth() {
    if ! gh auth status --hostname github.com >/dev/null 2>&1; then
        cat >&2 <<'EOF'
znertia-bootstrap: ERROR: GitHub authentication is missing or cannot access github.com.

ZNERTIA uses the private GitHub repository `zerodisplacement/znertia`.
You must already have a GitHub account with read access to that repository.

Authenticate with GitHub CLI's own authentication mechanism. Run:

  gh auth login --hostname github.com --git-protocol https --web

Choose HTTPS for Git operations and allow GitHub CLI to authenticate Git when
asked. Do not paste an access token into this script. If you use a classic
GitHub token, GitHub CLI's `repo` scope is appropriate for private repository
access; fine-grained tokens need read access to this repository's Contents.

Then verify:

  gh auth status --hostname github.com
  gh repo view zerodisplacement/znertia

If authentication succeeds but repository access fails, ask the repository
owner to grant your GitHub account access. Re-run this bootstrap afterward.
EOF
        exit 20
    fi
}

run_scrubbed() {
    scrubbed_output=""
    scrubbed_status=0

    if scrubbed_output=$("$@" 2>&1); then
        scrubbed_status=0
    else
        scrubbed_status=$?
    fi

    if [ -n "$scrubbed_output" ]; then
        printf '%s\n' "$scrubbed_output" | scrub_output
    fi

    return "$scrubbed_status"
}

scrub_output() {
    python3 -c '
import os
import re
import sys

text = sys.stdin.read()

# Replace credentials obtained from GitHub CLI or Git when a called tool prints
# diagnostic output. Values are never logged separately or shown unsanitized.
secret_names = (
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "GIT_TOKEN",
    "GIT_PASSWORD",
    "GIT_USERNAME",
)
for name in secret_names:
    value = os.environ.get(name, "")
    if value:
        text = text.replace(value, "[REDACTED]")

text = re.sub(
    r"(https?://)([^/@\s:]+):([^@\s/]+)@",
    r"\1[REDACTED]@",
    text,
    flags=re.IGNORECASE,
)
text = re.sub(
    r"\b(?:github_pat_|ghp_|gho_|ghu_|ghs_|ghr_)[A-Za-z0-9_]+",
    "[REDACTED]",
    text,
)
sys.stdout.write(text)
'
}

git_with_github_cli_auth() {
    # Per-command configuration only; never print a token and never modify the
    # user's global Git or GitHub CLI configuration. Diagnostic output shown to
    # the user is scrubbed of known credential forms.
    command_output=""
    command_status=0

    if command_output=$(
        GIT_TERMINAL_PROMPT=0 \
        GIT_TRACE= GIT_TRACE_CURL= GIT_CURL_VERBOSE= \
        git \
            -c credential.helper= \
            -c "credential.helper=!gh auth git-credential" \
            "$@" 2>&1
    ); then
        command_status=0
    else
        command_status=$?
    fi

    if [ -n "$command_output" ]; then
        printf '%s\n' "$command_output" | scrub_output
    fi

    return "$command_status"
}

git_with_repo_auth() {
    if [ "$PRIVATE_REPO" = "1" ]; then
        git_with_github_cli_auth "$@"
    else
        GIT_TERMINAL_PROMPT=0
        export GIT_TERMINAL_PROMPT
        run_scrubbed git "$@"
    fi
}

repo_remote_matches() {
    remote_url=""
    normalized_remote=""

    remote_url=$(git -C "$repo_dir" remote get-url origin 2>/dev/null || printf '%s' '')
    normalized_remote=$(printf '%s' "$remote_url" | tr '[:upper:]' '[:lower:]')
    normalized_remote=${normalized_remote%/}
    normalized_remote=${normalized_remote%.git}
    normalized_remote=${normalized_remote%/}

    case "$normalized_remote" in
        *github.com/zerodisplacement/znertia|*github.com:zerodisplacement/znertia)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

clone_or_update_repo() {
    if [ -z "$repo_ref" ]; then
        die "ZNERTIA_GIT_REF cannot be empty." 2
    fi

    if ! git check-ref-format --branch "$repo_ref" >/dev/null 2>&1; then
        die "invalid repository branch name in ZNERTIA_GIT_REF." 2
    fi

    if [ "$repo_dir" = / ]; then
        die "repository checkout path cannot be the filesystem root." 50
    fi

    if [ -L "$repo_dir" ]; then
        die "repository checkout path '$repo_dir' is a symlink; refusing to use it." 50
    fi

    if [ -e "$repo_dir" ]; then
        if [ ! -d "$repo_dir" ]; then
            die "repository checkout path '$repo_dir' exists and is not a directory; refusing to replace it." 50
        fi

        if [ -L "$repo_dir/.git" ]; then
            die "repository checkout '$repo_dir' has a symlinked .git; refusing to use it." 50
        fi

        if [ ! -e "$repo_dir/.git" ]; then
            die "repository checkout path '$repo_dir' exists but is not a Git checkout; refusing to overwrite it." 50
        fi

        if ! git -C "$repo_dir" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
            die "repository checkout path '$repo_dir' exists but is not a valid Git checkout; refusing to overwrite it." 50
        fi

        if ! repo_remote_matches; then
            die "existing checkout '$repo_dir' does not have origin pointing to $REPO_NAME; refusing to update it. No remote URL was changed." 50
        fi

        if ! repo_status=$(git -C "$repo_dir" status --porcelain); then
            die "could not inspect repository checkout '$repo_dir'; no update was attempted." 50
        fi

        if [ -n "$repo_status" ]; then
            die "repository checkout '$repo_dir' has local or untracked changes; refusing to update. Preserve or move those changes yourself, then re-run. Nothing was reset, cleaned, stashed, or overwritten." 50
        fi

        current_branch=""
        current_branch=$(git -C "$repo_dir" symbolic-ref --quiet --short HEAD 2>/dev/null || printf '%s' '')
        if [ -z "$current_branch" ]; then
            die "existing checkout '$repo_dir' has detached HEAD; refusing to update. No branch was switched." 50
        fi
        if [ "$current_branch" != "$repo_ref" ]; then
            die "existing checkout '$repo_dir' is on branch '$current_branch', not '$repo_ref'; refusing to update. No branch was switched." 50
        fi

        say "Updating existing ZNERTIA checkout safely..."
        if ! git_with_repo_auth -C "$repo_dir" pull --ff-only; then
            die "could not update '$repo_dir' with git pull --ff-only. Check GitHub authentication, network, and whether local history has diverged. No reset, rebase, force update, or discard was attempted." 50
        fi
    else
        repo_parent=""
        repo_parent=$(dirname "$repo_dir")
        if ! mkdir -p "$repo_parent"; then
            die "could not create repository parent directory '$repo_parent'." 50
        fi

        say "Cloning $REPO_NAME..."
        if ! git_with_repo_auth clone --branch "$repo_ref" "$REPO_URL" "$repo_dir"; then
            if [ "$PRIVATE_REPO" = "1" ]; then
                die "could not clone private repository $REPO_NAME. Check GitHub authentication with 'gh auth status', network, GitHub repository read access, branch '$repo_ref', and output above. No existing checkout was reset or removed." 50
            fi
            die "could not clone public repository $REPO_NAME. Check network access to github.com, branch '$repo_ref', and output above. No existing checkout was reset or removed." 50
        fi
    fi
}

verify_installation() {
    if [ -z "$journal_file" ]; then
        die "cannot verify installation because no state directory is available." 70
    fi

    if ! python3 -c '
import json
import sys
from pathlib import Path

journal = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
raise SystemExit(0 if journal.get("status") == "complete" else 1)
' "$journal_file"; then
        die "canonical installer returned success but its install journal does not report completion; inspect output and logs." 70
    fi
}

reject_conflicting_modes() {
    for argument in "$@"; do
        case "$argument" in
            --preflight-only|--dry-run|--version|--help|-h)
                die "'$argument' cannot be combined with bootstrap's real-install mode; run canonical install.sh separately for other modes." 2
                ;;
            --token|--token=*|--access-token|--access-token=*|--github-token|--github-token=*|--password|--password=*|--secret|--secret=*)
                die "access tokens and passwords are not accepted as arguments. Authenticate with 'gh auth login'; no argument value was printed." 2
                ;;
        esac
    done
}

main() {
    reject_conflicting_modes "$@"
    case "$PRIVATE_REPO" in
        0|1) ;;
        *) die "ZNERTIA_PRIVATE must be 0 (public) or 1 (private)." 2 ;;
    esac

    current_step="Checking your system"
    say "Checking your system..."
    check_supported_os
    check_privileges

    if [ -n "${ZNERTIA_SOURCE_DIR:-}" ]; then
        repo_dir=$ZNERTIA_SOURCE_DIR
    elif [ -n "$home_dir" ]; then
        repo_dir=$home_dir/.local/share/znertia
    fi

    # Find the repository containing this script without resolving symlinks in
    # user configuration. An existing checkout needs no second clone.
    script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
    inside_checkout=0
    if [ -f "$script_dir/install.sh" ] && [ -f "$script_dir/installer/__main__.py" ]; then
        inside_checkout=1
    fi

    if [ -z "${ZNERTIA_SOURCE_DIR:-}" ] && [ "$inside_checkout" -eq 1 ]; then
        repo_dir=$script_dir
    fi

    if [ -z "$repo_dir" ]; then
        die "cannot determine repository checkout location." 2
    fi

    current_step="Preparing installation"
    say "Preparing installation..."
    ensure_prerequisites
    check_network
    if [ "$PRIVATE_REPO" = "1" ]; then
        check_github_auth
    fi

    if [ "$inside_checkout" -eq 1 ] && [ "$repo_dir" = "$script_dir" ]; then
        say "Using ZNERTIA checkout at $repo_dir"
    else
        current_step="Downloading ZNERTIA"
        say "Downloading ZNERTIA..."
        clone_or_update_repo
    fi

    if [ ! -f "$repo_dir/install.sh" ] || [ ! -f "$repo_dir/installer/__main__.py" ]; then
        die "ZNERTIA checkout is incomplete; expected install.sh and installer/__main__.py in '$repo_dir'." 50
    fi

    current_step="Installing desktop components"
    say "Installing desktop components..."
    say "ZNERTIA's canonical installer will configure your desktop and verify the result."
    say "This may install required packages, create a login session, and request sudo."

    # Supported canonical entrypoint. We are inside a complete checkout, so
    # install.sh will run `python3 -m installer --install`, not release download.
    if sh "$repo_dir/install.sh" --install "$@"; then
        installer_status=0
    else
        installer_status=$?
    fi

    if [ "$installer_status" -ne 0 ]; then
        die "ZNERTIA installer failed with exit status $installer_status. Its output and logs were not hidden; no installer failure was converted into success. Re-run after correcting the reported problem." "$installer_status"
    fi

    current_step="Verifying installation"
    say "Verifying installation..."
    verify_installation

    current_step="Installation complete"
    printf '\n%s\n' "ZNERTIA installation completed successfully."
    printf '%s\n' "Reboot required: yes"
    printf '%s\n' "Reboot your computer, then log in to your new ZNERTIA desktop."
    if [ -n "$log_file" ]; then
        printf '%s\n' "Diagnostic log: $log_file"
    fi
}

main "$@"
