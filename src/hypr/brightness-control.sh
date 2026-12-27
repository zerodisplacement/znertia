#!/usr/bin/env bash
# Brightness control for ZNERTIA. Prefer SwayOSD's native brightness action so
# the OSD shows the same progress bar as volume; fall back to systemd-logind
# arithmetic (no elevated privileges, no direct sysfs writes) if unavailable.

set -euo pipefail

readonly BACKLIGHT_ROOT="/sys/class/backlight"

die() {
    printf 'brightness-control: %s\n' "$*" >&2
    exit 1
}

# Deploy renders {{BACKLIGHT_DEVICE}} from host detection or the local
# profile. An empty value falls back to the first exposed backlight device.
DEVICE="${ZNERTIA_BACKLIGHT_DEVICE:-{{BACKLIGHT_DEVICE}}}"
if [ -z "$DEVICE" ]; then
    for candidate in "$BACKLIGHT_ROOT"/*; do
        [ -d "$candidate" ] || continue
        DEVICE=${candidate##*/}
        break
    done
fi
[ -n "$DEVICE" ] || die "no backlight device found"

readonly DEVICE
readonly BASE="${BACKLIGHT_ROOT}/${DEVICE}"
readonly BRIGHTNESS_FILE="${BASE}/brightness"
readonly MAX_FILE="${BASE}/max_brightness"
readonly MIN_FILE="${BASE}/min_brightness"

if [[ $# -ne 1 ]]; then
    die "usage: ${0##*/} up|down"
fi

case "$1" in
    up|down) direction="$1" ;;
    *) die "invalid argument '$1' (expected 'up' or 'down')" ;;
esac

# Native SwayOSD action updates the brightness in 5% steps and draws the
# progress bar, matching the volume OSD. Keep the logind path below as a safe
# fallback.
if command -v swayosd-client >/dev/null 2>&1; then
    case "$direction" in
        up) swayosd_brightness=raise ;;
        down) swayosd_brightness=lower ;;
    esac
    if swayosd-client --brightness="$swayosd_brightness" >/dev/null 2>&1; then
        exit 0
    fi
fi

command -v busctl >/dev/null 2>&1 || die "busctl is not available"

for file in "$BRIGHTNESS_FILE" "$MAX_FILE"; do
    [[ -r "$file" ]] || die "cannot read ${file}"
done

read -r raw_current < "$BRIGHTNESS_FILE" || die "failed to read ${BRIGHTNESS_FILE}"
read -r raw_max < "$MAX_FILE" || die "failed to read ${MAX_FILE}"

[[ "$raw_current" =~ ^[0-9]+$ ]] || die "invalid current brightness '${raw_current}'"
[[ "$raw_max" =~ ^[0-9]+$ ]] || die "invalid max brightness '${raw_max}'"

current=$((10#$raw_current))
max=$((10#$raw_max))
(( max > 0 )) || die "invalid max brightness '${raw_max}' (must be greater than zero)"

min=1
if [[ -r "$MIN_FILE" ]]; then
    read -r raw_min < "$MIN_FILE" || die "failed to read ${MIN_FILE}"
    [[ "$raw_min" =~ ^[0-9]+$ ]] || die "invalid min brightness '${raw_min}'"
    min=$((10#$raw_min))
fi
(( min < 1 )) && min=1
(( min <= max )) || die "min brightness ${min} exceeds max brightness ${max}"

# Clamp only the value used for arithmetic; raw_current is kept for the no-write check.
(( current < min )) && current=$min
(( current > max )) && current=$max

step=$(( (max + 10) / 20 ))
(( step < 1 )) && step=1

if [[ "$direction" == "up" ]]; then
    target=$(( current + step ))
    (( target > max )) && target=$max
else
    target=$(( current - step ))
    (( target < min )) && target=$min
fi

show_osd() {
    local percent=$1
    if command -v swayosd-client >/dev/null 2>&1; then
        swayosd-client --custom-message "Brightness ${percent}%" \
            --custom-icon display-brightness-symbolic >/dev/null 2>&1 || true
    fi
}

percent=$(( (target * 100 + max / 2) / max ))

# Avoid a redundant D-Bus write when already at the requested boundary.
if (( target == raw_current )); then
    show_osd "$percent"
    exit 0
fi

if ! busctl --system call \
    org.freedesktop.login1 \
    /org/freedesktop/login1/session/self \
    org.freedesktop.login1.Session SetBrightness \
    ssu backlight "$DEVICE" "$target"; then
    die "logind SetBrightness failed for ${DEVICE}=${target}"
fi

show_osd "$percent"
