#!/usr/bin/env bash
# Waybar `custom/audio` data source backed by WirePlumber (`wpctl`).

set -u

json_escape() {
  local s=${1-}
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//$'\n'/\\n}
  s=${s//$'\r'/}
  printf '%s' "$s"
}

muted=false
volume=""
if command -v wpctl >/dev/null 2>&1; then
  state=$(wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>/dev/null || true)
  [[ "$state" == *MUTED* ]] && muted=true
  if [[ "$state" =~ ([0-9]+(\.[0-9]+)?) ]]; then
    volume=$(awk -v value="${BASH_REMATCH[1]}" 'BEGIN { printf "%d", (value * 100) + 0.5 }')
  fi
fi

if [[ "$muted" == true ]]; then
  icon="󰖁"
  class="muted"
  tooltip="Audio: muted"
elif [[ -n "$volume" ]]; then
  if (( volume < 34 )); then
    icon="󰕿"
    class="low"
  elif (( volume < 67 )); then
    icon="󰖀"
    class="medium"
  else
    icon="󰕾"
    class="high"
  fi
  tooltip="Audio: ${volume}%"
else
  icon="󰕿"
  class="low"
  tooltip="Audio"
fi

printf '{"text":"%s","tooltip":"%s","class":"%s"}\n' \
  "$(json_escape "$icon")" \
  "$(json_escape "$tooltip")" \
  "$(json_escape "$class")"
