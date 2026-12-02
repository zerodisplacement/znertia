#!/bin/sh
# ZNERTIA public installer bootstrap.
#
# This script is deliberately small. It does not contain installation logic,
# does not download code from the network in this build, and never executes an
# unverified artifact. All installation work is performed by the Python
# installer in this repository (or, once published, by a verified release).
#
# The supported invocation is:
#
#     sh install.sh --preflight-only
#
# Run it as your normal desktop user, never as root.

set -eu

PROGRAM=znertia-install
DEFAULT_CHANNEL=stable

usage() {
    cat <<'EOF'
Usage: install.sh [options]

Bootstrap the ZNERTIA installer.

Options:
  --channel stable|devs   Release channel to use (default: stable).
  --preflight-only        Run read-only checks and exit without changes.
  --dry-run               Alias for --preflight-only.
  --yes                   Assume yes for confirmations.
  --json                  Emit the preflight report as JSON.
  --verbose               Show debug output.
  --help                  Show this help.
  --version               Show the bootstrap version.

This build implements Stage A (preflight) only. Stages B-F are not present,
and public release retrieval is not enabled yet. The bootstrap refuses to run
downloaded code until signature and checksum verification are implemented.
EOF
}

die() {
    printf '%s: %s\n' "$PROGRAM" "$1" >&2
    exit "${2:-1}"
}

# --- Bootstrap-local arguments ------------------------------------------------

channel=$DEFAULT_CHANNEL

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

# --- Local checkout mode ------------------------------------------------------

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ -f "$script_dir/installer/__main__.py" ]; then
    cd "$script_dir"
    exec python3 -m installer --channel "$channel" "$@"
fi

# --- Public release mode ------------------------------------------------------
#
# Deliberately not implemented in this build. A public bootstrap must verify a
# signed channel manifest and the release artifact checksum before extracting or
# executing anything. Until that exists, fail closed.

cat >&2 <<'EOF'
znertia-install: public release retrieval is not enabled in this build.

This checkout does not contain the Python installer, so there is nothing safe
to execute. A published bootstrap must first verify a signed channel manifest
and the release checksum. That mechanism is planned but not implemented.

No files were downloaded or executed.
EOF

exit 40
