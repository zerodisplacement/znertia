#!/bin/sh
# ZNERTIA private-alpha one-command bootstrap for fresh Debian 13 + TTY.
#
# Intended invocation (as a normal, non-root user with network + sudo):
#
#   sh bootstrap.sh
#
# This is a thin wrapper that obtains `install.sh` + source from the PRIVATE
# GitHub repository and runs the complete installer. Requires ONE-TIME private
# GitHub authentication first (see "Private authentication" below).
#
# Private authentication (one-time, pick one):
#   * `gh auth login`                         (interactive; token with `repo` scope)
#   * `export GH_TOKEN=github_pat_...`        (token with `repo` scope)
#   * `export GITHUB_TOKEN=github_pat_...`
#
# Source retrieval is `gh`-authenticated (private repo) and SHA-256 verified
# before anything is executed. `main` is not used; `develop`/release refs only.
set -eu

PROGRAM=znertia-bootstrap
REPO="${ZNERTIA_REPO:-zerodisplacement/znertia}"
VERSION="${ZNERTIA_VERSION:-alpha-0.1.0}"
REF="${ZNERTIA_REF:-}"
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || printf '.')

die() { printf '%s: %s\n' "$PROGRAM" "$1" >&2; exit "${2:-1}"; }

if [ "$(id -u)" -eq 0 ]; then
    die "do not run as root; run as a normal user and let it request sudo" 2
fi

command -v python3 >/dev/null 2>&1 || die "python3 is required" 20
command -v sh >/dev/null 2>&1 || die "sh is required" 20

# One-time private GitHub authentication.
if command -v gh >/dev/null 2>&1; then
    :
elif [ -n "${GH_TOKEN:-${GITHUB_TOKEN:-}}" ]; then
    :
else
    die "one-time private GitHub authentication required: run 'gh auth login' (repo scope) or export GH_TOKEN/GITHUB_TOKEN" 20
fi

# Fresh Debian minimal: ensure curl/git/sudo are present (narrow apt).
if command -v sudo >/dev/null 2>&1; then
    :
else
    die "sudo is required; install sudo and grant your user administrative access" 20
fi

# If we already have a verified local checkout + install.sh, just run it.
if [ -f "$HERE/install.sh" ] && [ -f "$HERE/installer/__main__.py" ]; then
    exec sh "$HERE/install.sh" --install "$@"
fi

version=${REF:-$VERSION}

# `install.sh` performs authenticated, SHA-256-verified private release
# retrieval, then runs `python3 -m installer --install`. Prefer `gh`.
if ! command -v gh >/dev/null 2>&1; then
    die "the 'gh' CLI is required for private GitHub repository access" 20
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/znertia-bootstrap.XXXXXX")
trap 'rm -rf "$tmp"' EXIT INT TERM

# Obtain `install.sh` from the private release.
gh release download "$version" --repo "$REPO" --pattern 'install.sh' --dir "$tmp" \
    || die "could not download install.sh from private release '$version'; check 'gh auth status', network, and that the release exists" 20

[ -f "$tmp/install.sh" ] || die "install.sh asset missing in release" 40

# `install.sh` then downloads + verifies the full source asset itself.
exec sh "$tmp/install.sh" --install "$@"
