#!/bin/sh
# ZNERTIA public installer bootstrap.
#
# Fresh Debian 13 + TTY + network + one command:
#
#   sh install.sh --install
#
# Local checkout mode (existing repo) and private GitHub release mode are both
# supported. Run as your normal user, never as root; system steps use narrow
# sudo. Nothing is downloaded or executed until integrity is verified where a
# release artifact is used.
set -eu

PROGRAM=znertia-install
DEFAULT_CHANNEL=stable

# Private GitHub repository + prerelease source.
ZNERTIA_REPO="${ZNERTIA_REPO:-zerodisplacement/znertia}"
ZNERTIA_VERSION="${ZNERTIA_VERSION:-alpha-0.1.0}"
ZNERTIA_REF="${ZNERTIA_REF:-}"
ZNERTIA_SOURCE_DIR="${ZNERTIA_SOURCE_DIR:-}"

usage() {
    cat <<'EOF'
Usage: install.sh [options]

Bootstrap the ZNERTIA installer (fresh Debian 13 TTY: `sh install.sh --install`).

Options:
  --channel stable|devs   Runtime release channel (default: stable); Git source
                          branch selection is separate (`main` / `develop`).
  --install               Run the complete installer (Stages A-F) + graphical login.
  --preflight-only        Run read-only checks and exit without changes.
  --dry-run               Simulate installation (or preflight when --install is absent).
  --yes                   Assume yes for confirmations.
  --json                  Emit machine-readable JSON.
  --verbose               Show debug output.
  --quiet                 Suppress non-error console output.
  --help                  Show this help.
  --version               Show the bootstrap version.

Private repository:
  Runs from a local checkout if `installer/__main__.py` is present. Otherwise
  downloads a verified private GitHub release source asset. Requires one-time
  private GitHub authentication (see `bootstrap.sh`): `gh auth login`, or
  `GH_TOKEN`/`GITHUB_TOKEN` with `repo` scope. Integrity is verified with
  SHA-256 before anything is executed. Source checkouts use `main` for official
  stable code or `develop` for development; `bootstrap.sh` selects `main` by
  default and `ZNERTIA_GIT_REF=develop` explicitly. `ZNERTIA_REF`, when used in
  private-release mode, names a release artifact, not a Git source branch.
  Public unsigned download is not enabled.
EOF
}

die() {
    printf '%s: %s\n' "$PROGRAM" "$1" >&2
    exit "${2:-1}"
}

# --- Bootstrap-local arguments ------------------------------------------------

channel=$DEFAULT_CHANNEL
forward_install=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --help|-h)
            usage
            exit 0
            ;;
        --version)
            printf '%s\n' "$PROGRAM (source checkout bootstrap, pre-release)"
            exit 0
            ;;
        --channel)
            [ "$#" -ge 2 ] || die "--channel requires a value" 2
            channel=$2
            shift 2
            ;;
        --channel=*)
            channel=${1#*=}
            shift
            ;;
        --install)
            forward_install="--install"
            shift
            ;;
        --)
            shift
            break
            ;;
        *)
            break
            ;;
    esac
done

case "$channel" in
    stable|devs) ;;
    *)
        die "unsupported channel '$channel' (expected: stable or devs)" 2
        ;;
esac

# --- Safety checks ------------------------------------------------------------

if [ "$(id -u)" -eq 0 ]; then
    die "do not run this installer as root; run it as your desktop user and let it request sudo when needed" 2
fi

if ! command -v python3 >/dev/null 2>&1; then
    die "python3 is required to run the ZNERTIA installer" 20
fi

if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    die "python3 3.11 or newer is required (Debian 13 provides 3.13)" 20
fi

# Rebuild argv: forward `--install` plus anything after it.
set -- $forward_install "$@"

# --- Local checkout mode ------------------------------------------------------

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ -f "$script_dir/installer/__main__.py" ]; then
    cd "$script_dir"
    exec python3 -m installer --channel "$channel" "$@"
fi

# --- Private release mode -----------------------------------------------------
#
# No pre-existing clone required. Downloads a verified source asset from a
# private GitHub release. Fails closed on any network/integrity/auth failure.
# Requires one-time private GitHub authentication.

if [ -n "$ZNERTIA_SOURCE_DIR" ] && [ -f "$ZNERTIA_SOURCE_DIR/installer/__main__.py" ]; then
    cd "$ZNERTIA_SOURCE_DIR"
    exec python3 -m installer --channel "$channel" "$@"
fi

version=${ZNERTIA_REF:-$ZNERTIA_VERSION}
asset="znertia-${version}.tar.gz"
sum_asset="${asset}.sha256"
dest="${ZNERTIA_SOURCE_DIR:-$HOME/.local/share/znertia}"

tmp=$(mktemp -d "${TMPDIR:-/tmp}/znertia-bootstrap.XXXXXX")
trap 'rm -rf "$tmp"' EXIT INT TERM

downloaded=0

if command -v gh >/dev/null 2>&1; then
    if gh release download "$version" --repo "$ZNERTIA_REPO" \
        --pattern "$asset" --pattern "$sum_asset" --dir "$tmp" 2>/dev/null; then
        downloaded=1
    fi
fi

if [ "$downloaded" -eq 0 ]; then
    # Token fallback for private repos (no `gh`).
    token=${GH_TOKEN:-${GITHUB_TOKEN:-}}
    [ -n "$token" ] || die "private GitHub access requires one-time authentication: 'gh auth login' (repo scope) or GH_TOKEN/GITHUB_TOKEN" 20
    command -v curl >/dev/null 2>&1 || die "curl is required for private release retrieval" 20
    base="https://github.com/${ZNERTIA_REPO}/releases/download/${version}"
    # Private release assets require the GitHub API; `gh` is the supported path.
    if command -v gh >/dev/null 2>&1; then
        die "could not download private release '$version' asset '$asset'; check auth + network + that the release exists" 20
    fi
    die "private GitHub release retrieval requires the 'gh' CLI for authenticated access (gh auth login)" 20
fi

[ -f "$tmp/$asset" ] || die "release asset $asset was not downloaded; network/auth check failed" 20
[ -f "$tmp/$sum_asset" ] || die "checksum asset $sum_asset missing; refusing unverified download" 40

# Verify SHA-256 before extracting/executing anything.
if command -v sha256sum >/dev/null 2>&1; then
    ( cd "$tmp" && sha256sum -c "$sum_asset" ) || die "SHA-256 verification failed for $asset; aborting" 40
elif command -v shasum >/dev/null 2>&1; then
    ( cd "$tmp" && shasum -a 256 -c "$sum_asset" ) || die "SHA-256 verification failed for $asset; aborting" 40
else
    die "no sha256sum/shasum available; refusing unverified download" 40
fi

command -v tar >/dev/null 2>&1 || die "tar is required" 20

mkdir -p "$dest"
# Extract safely; do not let archive members escape $dest.
tar -xzf "$tmp/$asset" -C "$dest" --no-same-owner --no-same-permissions 2>/dev/null \
    || tar -xzf "$tmp/$asset" -C "$dest" || die "failed to extract verified source" 40

if [ ! -f "$dest/installer/__main__.py" ]; then
    die "extracted source is missing installer/__main__.py; aborting" 40
fi

cd "$dest"
exec python3 -m installer --channel "$channel" "$@"
