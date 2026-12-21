#!/usr/bin/env bash
# Waybar `custom/network` data source.
#
# Reports the interface that actually owns the default route, without relying
# on NetworkManager (which may not manage every interface). Reads only
# /sys, /proc and `ip`; every command is optional and has a fallback.
#
# Output: one line of JSON for a Waybar custom module with return-type=json.
#   text       -> icon shown in the bar
#   tooltip    -> multi-line detail
#   class      -> wifi | ethernet | disconnected (for CSS)
#   percentage -> Wi-Fi link quality, or 0

set -u

json_escape() {
  local s=${1-}
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//$'\n'/\\n}
  s=${s//$'\r'/}
  printf '%s' "$s"
}

route_line=""
iface=""

# 1. Preferred: default route from `ip`.
if command -v ip >/dev/null 2>&1; then
  route_line=$(ip -o route show default 2>/dev/null | head -n 1)
  if [[ -n "$route_line" ]]; then
    iface=$(awk '{ for (i = 1; i <= NF; i++) if ($i == "dev") { print $(i + 1); exit } }' <<<"$route_line")
  fi
fi

# 2. Fallback if `ip` is unavailable: /proc/net/route default entry.
if [[ -z "$iface" && -r /proc/net/route ]]; then
  iface=$(awk '$2 == "00000000" && $1 != "lo" { print $1; exit }' /proc/net/route 2>/dev/null)
fi

# 3. Last resort: first non-loopback interface that is operationally up.
if [[ -z "$iface" ]]; then
  for state_file in /sys/class/net/*/operstate; do
    [[ -r "$state_file" ]] || continue
    candidate=${state_file%/operstate}
    candidate=${candidate##*/}
    [[ "$candidate" == "lo" ]] && continue
    if [[ $(cat "$state_file" 2>/dev/null) == "up" ]]; then
      iface=$candidate
      break
    fi
  done
fi

if [[ -z "$iface" ]]; then
  printf '{"text":"󰤮","tooltip":"No active network interface","class":"disconnected","percentage":0}\n'
  exit 0
fi

# Wireless dirs are authoritative; name patterns cover odd drivers.
kind="ethernet"
if [[ -d "/sys/class/net/$iface/wireless" || "$iface" == wl* || "$iface" == wlan* ]]; then
  kind="wifi"
fi

gateway=""
if [[ -n "$route_line" ]]; then
  gateway=$(awk '{ for (i = 1; i <= NF; i++) if ($i == "via") { print $(i + 1); exit } }' <<<"$route_line")
fi

address=""
if command -v ip >/dev/null 2>&1; then
  address=$(ip -o -4 addr show dev "$iface" 2>/dev/null | awk '{ print $4 }' | cut -d/ -f1 | head -n 1)
fi

quality=""
ssid=""
if [[ "$kind" == "wifi" ]]; then
  if [[ -r /proc/net/wireless ]]; then
    quality=$(awk -v dev="$iface" '$1 == dev ":" { gsub(/\./, "", $3); print int($3); exit }' /proc/net/wireless 2>/dev/null)
  fi
  # Optional: iw is not installed by default; absence is handled quietly.
  if command -v iw >/dev/null 2>&1; then
    ssid=$(iw dev "$iface" link 2>/dev/null | sed -n 's/^[[:space:]]*SSID:[[:space:]]*//p' | head -n 1)
  fi
fi

case "$kind" in
  wifi)
    label="Wi-Fi"
    if [[ -z "$quality" || "$quality" -le 20 ]]; then
      icon="󰤟"
    elif (( quality <= 45 )); then
      icon="󰤢"
    elif (( quality <= 75 )); then
      icon="󰤥"
    else
      icon="󰤨"
    fi
    ;;
  ethernet)
    icon="󰈀"
    label="Ethernet"
    ;;
  *)
    icon="󰤮"
    label="Network"
    ;;
esac

tooltip="$label [$iface]"
[[ -n "$ssid" ]] && tooltip+=$'\n'"SSID: $ssid"
[[ -n "$address" ]] && tooltip+=$'\n'"Address: $address"
[[ -n "$gateway" ]] && tooltip+=$'\n'"Gateway: $gateway"
[[ -n "$quality" ]] && tooltip+=$'\n'"Link quality: ${quality}%"
if [[ -z "$address" && -z "$gateway" && -z "$quality" ]]; then
  tooltip+=$'\n'"No address information available"
fi

percentage=0
[[ -n "$quality" ]] && percentage=$quality

printf '{"text":"%s","tooltip":"%s","class":"%s","percentage":%s}\n' \
  "$(json_escape "$icon")" \
  "$(json_escape "$tooltip")" \
  "$(json_escape "$kind")" \
  "$percentage"
