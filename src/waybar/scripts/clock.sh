#!/bin/sh
# Waybar date/time display with clickable format presets.
#
# Running with --next advances to the next preset (wrapping around) and stores
# the choice in $XDG_STATE_HOME/znertia/waybar/clock-preset. Without arguments
# it prints the current time/date in the remembered preset. No "·" separators
# and no calendar tooltip; clicking only changes the displayed time/date format.
set -eu

STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/znertia/waybar"
STATE="$STATE_DIR/clock-preset"
DEFAULT_INDEX=1
PRESET_COUNT=5

mkdir -p "$STATE_DIR"

read_index() {
    value=$(cat "$STATE" 2>/dev/null || true)
    case "$value" in
        ''|*[!0-9]*) value=$DEFAULT_INDEX ;;
        *)
            if [ "$value" -ge "$PRESET_COUNT" ]; then
                value=$DEFAULT_INDEX
            fi
            ;;
    esac
    printf '%s\n' "$value"
}

if [ "${1:-}" = "--next" ]; then
    current=$(read_index)
    next=$(( (current + 1) % PRESET_COUNT ))
    printf '%s\n' "$next" >"$STATE"
    # Ask Waybar to refresh the custom/clock module immediately if the signal
    # helper is available; the module also polls every second as a fallback.
    if command -v pkill >/dev/null 2>&1; then
        pkill -RTMIN+8 -x waybar 2>/dev/null || true
    fi
    exit 0
fi

index=$(read_index)
case "$index" in
    0) fmt='+%H:%M' ;;
    1) fmt='+%H:%M  %a %d %b' ;;
    2) fmt='+%I:%M %p' ;;
    3) fmt='+%a %d %b' ;;
    4) fmt='+%d %b %Y  %H:%M' ;;
    *) fmt='+%H:%M  %a %d %b' ;;
esac

date "$fmt"
