#!/bin/sh
# Build the ZNERTIA live ISO with Debian live-build.
#
# The source tree is read-only to this script. All generated configuration,
# source staging, fetched runtime archives, live-build state, and output
# artifacts live in external directories created/managed by this script.
#
# Usage:
#   sh iso/scripts/build.sh [--build-dir DIR] [--output-dir DIR]
#                           [--cache-dir DIR] [--check] [--clean]
#
# The build must run on Debian 13 (trixie) amd64 with root privileges (or
# sudo for the live-build invocation). It requires network access at build
# time to bootstrap Debian packages and download pinned runtime archives.
set -eu

SCRIPT_PATH=$0
case "$SCRIPT_PATH" in
    */*) SCRIPT_DIR=${SCRIPT_PATH%/*} ;;
    *) SCRIPT_DIR=. ;;
esac
SCRIPT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)

PROGRAM=znertia-iso-build
DEFAULT_BUILD_DIR="${TMPDIR:-/tmp}/znertia-iso-build"
DEFAULT_OUTPUT_DIR="${TMPDIR:-/tmp}/znertia-iso-output"
BUILD_DIR="${ZNERTIA_ISO_BUILD_DIR:-$DEFAULT_BUILD_DIR}"
OUTPUT_DIR="${ZNERTIA_ISO_OUTPUT_DIR:-$DEFAULT_OUTPUT_DIR}"
CACHE_DIR="${ZNERTIA_ISO_CACHE_DIR:-}"
CLEAN_ONLY=0
CHECK_ONLY=0

usage() {
    cat <<'EOF'
Usage: sh iso/scripts/build.sh [options]

Build the ZNERTIA Debian 13 amd64 UEFI live ISO using live-build.

Options:
  --build-dir DIR    Isolated working directory (default: ${TMPDIR:-/tmp}/znertia-iso-build)
  --output-dir DIR   Artifact directory (default: ${TMPDIR:-/tmp}/znertia-iso-output)
  --cache-dir DIR    Runtime archive cache (default: <build-dir>/cache)
  --check            Check host prerequisites and exit
  --clean            Remove the managed build and output directories and exit
  --help             Show this help

Environment:
  ZNERTIA_ISO_BUILD_DIR, ZNERTIA_ISO_OUTPUT_DIR, ZNERTIA_ISO_CACHE_DIR
  SOURCE_DATE_EPOCH  Override the reproducible build timestamp

Generated artifacts (outside the source tree):
  <output-dir>/znertia-amd64.hybrid.iso
  <output-dir>/znertia-amd64.hybrid.iso.sha256
EOF
}

die() {
    printf '%s: %s\n' "$PROGRAM" "$1" >&2
    exit "${2:-1}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build-dir)
            [ "$#" -ge 2 ] || die "--build-dir requires a directory" 2
            BUILD_DIR=$2
            shift 2
            ;;
        --build-dir=*)
            BUILD_DIR=${1#*=}
            shift
            ;;
        --output-dir)
            [ "$#" -ge 2 ] || die "--output-dir requires a directory" 2
            OUTPUT_DIR=$2
            shift 2
            ;;
        --output-dir=*)
            OUTPUT_DIR=${1#*=}
            shift
            ;;
        --cache-dir)
            [ "$#" -ge 2 ] || die "--cache-dir requires a directory" 2
            CACHE_DIR=$2
            shift 2
            ;;
        --cache-dir=*)
            CACHE_DIR=${1#*=}
            shift
            ;;
        --check)
            CHECK_ONLY=1
            shift
            ;;
        --clean)
            CLEAN_ONLY=1
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            die "unknown option: $1 (try --help)" 2
            ;;
    esac
done

if [ -z "$BUILD_DIR" ] || [ -z "$OUTPUT_DIR" ]; then
    die "build and output directories must not be empty" 2
fi

if ! command -v python3 >/dev/null 2>&1; then
    die "python3 is required to validate paths and run the ISO scripts" 1
fi

# Canonicalize and validate every managed path before any filesystem change.
# This rejects source-tree destinations and accidental / targets; the sentinel
# guard below separately protects arbitrary non-empty directories.
if ! python3 - "$REPO_ROOT" "$BUILD_DIR" "$CACHE_DIR" "$OUTPUT_DIR" <<'PY'
# Reject source-tree, root, colliding, and whitespace-containing paths before
# touching the filesystem. The sentinel guard below separately protects
# arbitrary non-empty directories.
import pathlib
import sys

repo = pathlib.Path(sys.argv[1]).resolve()
build_dir = pathlib.Path(sys.argv[2]).expanduser().resolve()
cache_arg = sys.argv[3]
output_dir = pathlib.Path(sys.argv[4]).expanduser().resolve()
cache_dir = pathlib.Path(cache_arg).expanduser().resolve() if cache_arg else None

if any(" " in str(path) or "\n" in str(path) for path in [build_dir, output_dir, cache_dir] if path is not None):
    raise SystemExit("build/output/cache paths must not contain spaces or newlines")

for label, path in (
    ("build directory", build_dir),
    ("output directory", output_dir),
    ("cache directory", cache_dir),
):
    if path is None:
        continue
    if path == pathlib.Path("/"):
        raise SystemExit(f"refusing to use / as {label}")
    if path == repo or repo in path.parents:
        raise SystemExit(f"{label} must be outside the source tree: {path}")

if build_dir == output_dir:
    raise SystemExit("--build-dir and --output-dir must be different directories")
if cache_dir is not None and cache_dir in (build_dir, output_dir):
    raise SystemExit("--cache-dir must differ from --build-dir and --output-dir")
PY
then
    die "invalid build/output path" 2
fi

# Resolve the same paths in shell-safe canonical form for creation/deletion.
BUILD_DIR=$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).expanduser().resolve())' "$BUILD_DIR")
OUTPUT_DIR=$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).expanduser().resolve())' "$OUTPUT_DIR")

clean_managed_dir() {
    dir=$1
    sentinel=$2
    label=$3
    if [ ! -e "$dir" ]; then
        return 0
    fi
    [ -d "$dir" ] || die "refusing to remove non-directory $label: $dir" 1
    if [ ! -f "$dir/$sentinel" ]; then
        if [ -n "$(ls -A "$dir" 2>/dev/null || true)" ]; then
            die "refusing to delete unrecognized non-empty $label (missing $sentinel): $dir" 1
        fi
        rmdir -- "$dir" 2>/dev/null || true
        return 0
    fi
    rm -rf -- "$dir"
    echo "$PROGRAM: removed managed $label $dir"
}

prepare_managed_dir() {
    dir=$1
    sentinel=$2
    label=$3
    if [ -e "$dir" ]; then
        [ -d "$dir" ] || die "$label path exists and is not a directory: $dir" 1
        if [ ! -f "$dir/$sentinel" ] && [ -n "$(ls -A "$dir" 2>/dev/null || true)" ]; then
            die "refusing to use non-empty $label directory not created by $PROGRAM (missing $sentinel): $dir" 1
        fi
    else
        mkdir -p -- "$dir"
    fi
    : > "$dir/$sentinel"
}

if [ "$CLEAN_ONLY" -eq 1 ]; then
    clean_managed_dir "$BUILD_DIR" ".znertia-iso-build" "build directory"
    clean_managed_dir "$OUTPUT_DIR" ".znertia-iso-output" "output directory"
    echo "$PROGRAM: clean complete (external build/output directories only)"
    exit 0
fi

# Prerequisite checks. Missing tools are reported with their Debian packages.
check_prerequisites() {
    missing=""
    for requirement in \
        "lb:live-build" \
        "debootstrap:debootstrap" \
        "xorriso:xorriso" \
        "mksquashfs:squashfs-tools" \
        "unsquashfs:squashfs-tools" \
        "rsvg-convert:librsvg2-bin" \
        "dpkg-scanpackages:dpkg-dev" \
        "apt-ftparchive:apt-utils" \
        "wget:wget" \
        "grub-mkimage:grub-common" \
        "mcopy:mtools" \
        "mkfs.msdos:dosfstools" \
        "sha256sum:coreutils" \
        "python3:python3"
    do
        tool=${requirement%%:*}
        package=${requirement#*:}
        if ! command -v "$tool" >/dev/null 2>&1; then
            missing="$missing $tool($package)"
        fi
    done
    if [ -n "$missing" ]; then
        printf '%s: missing required host tools:%s\n' "$PROGRAM" "$missing" >&2
        printf '%s\n' \
            'On Debian 13 (trixie), install the build prerequisites with:' \
            '  sudo apt-get update' \
            '  sudo apt-get install -y --no-install-recommends \' \
            '    live-build debootstrap squashfs-tools xorriso librsvg2-bin fonts-dejavu-core \' \
            '    ca-certificates dpkg-dev apt-utils wget grub-common grub-efi-amd64-bin \' \
            '    grub-pc-bin mtools dosfstools python3' >&2
        return 1
    fi
    return 0
}

if ! check_prerequisites; then
    exit 1
fi

if [ "$CHECK_ONLY" -eq 1 ]; then
    echo "$PROGRAM: prerequisite check passed"
    echo "$PROGRAM: note: the actual build requires root or sudo for live-build"
    exit 0
fi

if [ "$(id -u)" -ne 0 ] && ! command -v sudo >/dev/null 2>&1; then
    die "live-build requires root or sudo; run as root or install sudo" 2
fi

# Ensure source inputs are present and readable.
for required in \
    "$REPO_ROOT/iso/manifest.toml" \
    "$REPO_ROOT/iso/live/auto/config" \
    "$REPO_ROOT/iso/live/packages-live.list" \
    "$REPO_ROOT/iso/scripts/render-package-lists.py" \
    "$REPO_ROOT/iso/scripts/fetch-runtime-payload.py" \
    "$REPO_ROOT/iso/scripts/verify-iso.py" \
    "$REPO_ROOT/bootstrap/upstream.toml" \
    "$REPO_ROOT/src/fastfetch/config.jsonc" \
    "$REPO_ROOT/src/btop/btop.conf" \
    "$REPO_ROOT/src/znertia-installer/bin/znertia-installer-window" \
    "$REPO_ROOT/system/gtkgreet/gtkgreet-znertia" \
    "$REPO_ROOT/system/flatpak/flathub.flatpakrepo"
do
    [ -f "$required" ] || die "missing required source file: $required" 1
done

prepare_managed_dir "$BUILD_DIR" ".znertia-iso-build" "build directory"
prepare_managed_dir "$OUTPUT_DIR" ".znertia-iso-output" "output directory"

LB_TREE="$BUILD_DIR/lb"
if [ -z "$CACHE_DIR" ]; then
    CACHE_DIR="$BUILD_DIR/cache"
else
    CACHE_DIR=$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).expanduser().resolve())' "$CACHE_DIR")
    mkdir -p -- "$CACHE_DIR"
fi

# Start the live-build tree clean on every invocation so a rebuild never
# depends on stale generated files. The cache directory is kept across builds
# unless --clean is used.
rm -rf -- "$LB_TREE"
mkdir -p -- "$LB_TREE/auto" "$LB_TREE/config" "$LB_TREE/config/package-lists"

# Fetch verified runtime archives in the background while the local tree is
# staged below — network downloads and file copies overlap instead of
# serialising. The fetch is joined (and its failure honoured) before lb build.
mkdir -p -- "$LB_TREE/config/includes.chroot/opt/znertia/payload/runtime"
echo "$PROGRAM: verifying runtime archives (background)"
python3 "$REPO_ROOT/iso/scripts/fetch-runtime-payload.py" \
    --repo-root "$REPO_ROOT" \
    --output-dir "$LB_TREE/config/includes.chroot/opt/znertia/payload/runtime" \
    --cache-dir "$CACHE_DIR" &
FETCH_PID=$!

echo "$PROGRAM: staging live-build configuration"
cp -a "$REPO_ROOT/iso/live/config/." "$LB_TREE/config/"
# Preconfigure Flathub as a system remote in the live image so Flatpak works
# out of the box (the same file is installed into targets by the system-layer
# manifest and shipped under /usr/share/znertia for offline user-scope setup).
install -d -m 0755 "$LB_TREE/config/includes.chroot/etc/flatpak/remotes.d"
install -m 0644 "$REPO_ROOT/system/flatpak/flathub.flatpakrepo" \
    "$LB_TREE/config/includes.chroot/etc/flatpak/remotes.d/flathub.flatpakrepo"
# Never ship Python bytecode or editor residue from the source checkout.
find "$LB_TREE/config" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$LB_TREE/config" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
cp -- "$REPO_ROOT/iso/live/auto/config" "$LB_TREE/auto/config"
chmod 0755 "$LB_TREE/auto/config"
cp -- "$REPO_ROOT/iso/live/packages-live.list" \
    "$LB_TREE/config/package-lists/znertia-live.list.chroot"

echo "$PROGRAM: rendering package lists from bootstrap/upstream.toml"
python3 "$REPO_ROOT/iso/scripts/render-package-lists.py" \
    --repo-root "$REPO_ROOT" \
    --output-dir "$LB_TREE/config/package-lists"

echo "$PROGRAM: staging ZNERTIA installer, deploy engine, and desktop source"
STAGED_SOURCE="$LB_TREE/config/includes.chroot/usr/share/znertia"
mkdir -p -- "$STAGED_SOURCE/bootstrap"
if ! tar -C "$REPO_ROOT" \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='*.pyo' \
    --exclude='.pytest_cache' \
    -cf - installer deploy src bootstrap/upstream.toml system migrations \
    | tar -C "$STAGED_SOURCE" -xf -; then
    die "failed to stage ZNERTIA source into the build tree" 1
fi

# Join the background runtime fetch before building.
if ! wait "$FETCH_PID"; then
    die "runtime payload fetch failed (see output above)" 1
fi
echo "$PROGRAM: runtime archives ready"

if command -v git >/dev/null 2>&1 && git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    BUILT_REVISION=$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || true)
else
    BUILT_REVISION=""
fi
# GitHub Actions provides the exact checked-out commit even if git metadata
# is unavailable or safe.directory rejects it inside the build container.
# Prefer GITHUB_SHA there so .znertia-revision is never silently omitted.
case "${GITHUB_SHA:-}" in
    *[!0-9a-fA-F]*|'') ;;
    *)
        if [ "${#GITHUB_SHA}" -eq 40 ]; then
            BUILT_REVISION=$GITHUB_SHA
        fi
        ;;
esac
if [ -n "$BUILT_REVISION" ]; then
    printf '%s\n' "$BUILT_REVISION" > "$STAGED_SOURCE/.znertia-revision"
    echo "$PROGRAM: staged source revision $BUILT_REVISION"
else
    echo "$PROGRAM: warning: source revision marker unavailable (not a git checkout)" >&2
fi

# Record the update channel this ISO was built from so the installed system's
# update manager tracks the matching remote branch (develop builds seeded
# against develop rather than the older stable main branch, and vice versa).
BUILT_CHANNEL=""
case "${GITHUB_REF_NAME:-}" in
    main|develop) BUILT_CHANNEL="$GITHUB_REF_NAME" ;;
esac
if [ -z "$BUILT_CHANNEL" ] && command -v git >/dev/null 2>&1 && \
    git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    BUILT_BRANCH=$(git -C "$REPO_ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || true)
    case "$BUILT_BRANCH" in
        main|develop) BUILT_CHANNEL="$BUILT_BRANCH" ;;
    esac
fi
if [ -n "$BUILT_CHANNEL" ]; then
    printf '%s\n' "$BUILT_CHANNEL" > "$STAGED_SOURCE/.znertia-channel"
fi
if [ -z "${SOURCE_DATE_EPOCH:-}" ]; then
    if command -v git >/dev/null 2>&1 && git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        SOURCE_DATE_EPOCH=$(git -C "$REPO_ROOT" log -1 --format=%ct 2>/dev/null || true)
    fi
    if [ -z "${SOURCE_DATE_EPOCH:-}" ]; then
        SOURCE_DATE_EPOCH=$(date -u +%s)
    fi
    export SOURCE_DATE_EPOCH
fi

echo "$PROGRAM: building live ISO with live-build (SOURCE_DATE_EPOCH=$SOURCE_DATE_EPOCH)"
run_lb_build() {
    if [ "$(id -u)" -eq 0 ]; then
        (cd "$LB_TREE" && env LC_ALL=C TZ=UTC DEBIAN_FRONTEND=noninteractive \
            SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" lb build)
    else
        (cd "$LB_TREE" && sudo env LC_ALL=C TZ=UTC DEBIAN_FRONTEND=noninteractive \
            SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" lb build)
    fi
}

if ! run_lb_build; then
    cat >&2 <<EOF
$PROGRAM: live-build failed.
Inspect the build tree at: $LB_TREE
Remove the managed external directories with:
  sh $REPO_ROOT/iso/scripts/build.sh --build-dir "$BUILD_DIR" --output-dir "$OUTPUT_DIR" --clean
EOF
    exit 1
fi

ISO_NAME="znertia-amd64.hybrid.iso"
ISO_SOURCE="$LB_TREE/$ISO_NAME"
if [ ! -f "$ISO_SOURCE" ]; then
    # live-build's default image type is iso-hybrid; if a different configured
    # suffix appears, report it instead of guessing.
    found_iso=""
    for candidate in "$LB_TREE"/znertia-*.iso; do
        if [ -f "$candidate" ]; then
            found_iso=$candidate
            break
        fi
    done
    if [ -z "$found_iso" ]; then
        die "live-build completed but no ZNERTIA ISO was found in $LB_TREE" 1
    fi
    ISO_SOURCE=$found_iso
    ISO_NAME=${found_iso##*/}
fi

[ -s "$ISO_SOURCE" ] || die "built ISO is empty: $ISO_SOURCE" 1

TARGET_ISO="$OUTPUT_DIR/$ISO_NAME"
TARGET_SUM="$OUTPUT_DIR/$ISO_NAME.sha256"
rm -f -- "$TARGET_ISO" "$TARGET_SUM"
cp -- "$ISO_SOURCE" "$TARGET_ISO"
chmod 0644 "$TARGET_ISO"
(
    cd "$OUTPUT_DIR"
    sha256sum "$ISO_NAME" > "$ISO_NAME.sha256"
)
chmod 0644 "$TARGET_SUM"

echo "$PROGRAM: verifying ISO and checksum"
python3 "$REPO_ROOT/iso/scripts/verify-iso.py" "$TARGET_ISO" --checksum "$TARGET_SUM" --check-squashfs
if command -v sha256sum >/dev/null 2>&1; then
    (cd "$OUTPUT_DIR" && sha256sum -c "$ISO_NAME.sha256")
fi

echo "$PROGRAM: build complete"
echo "ISO:      $TARGET_ISO"
echo "Checksum: $TARGET_SUM"
