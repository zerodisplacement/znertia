#!/usr/bin/env bash
# Waybar audio click: launch pavucontrol as a centred 960x605 floating window.

set -u

command -v pavucontrol >/dev/null 2>&1 || exit 0

if ! command -v hyprctl >/dev/null 2>&1; then
  exec pavucontrol
fi

find_window() {
  hyprctl clients -j 2>/dev/null | python3 -c '
import json
import sys

try:
    clients = json.load(sys.stdin)
except Exception:
    raise SystemExit(0)

for client in clients:
    classes = ("%s %s" % (client.get("class", ""), client.get("initialClass", ""))).lower()
    title = ("%s %s" % (client.get("title", ""), client.get("initialTitle", ""))).lower()
    if "pavucontrol" in classes or "volume control" in title:
        print(client.get("address", ""))
        break
'
}

setsid pavucontrol >/dev/null 2>&1 < /dev/null &
i=0
addr=""
while [ "$i" -lt 40 ]; do
  addr=$(find_window)
  if [ -n "$addr" ]; then
    break
  fi
  i=$((i + 1))
  sleep 0.05
done

if [ -n "$addr" ]; then
  hyprctl dispatch setfloating "address:$addr" >/dev/null 2>&1 || true
  hyprctl dispatch resizewindowpixel "exact 960 605,address:$addr" >/dev/null 2>&1 || true
  hyprctl dispatch centerwindow "address:$addr" >/dev/null 2>&1 || true
  hyprctl dispatch focuswindow "address:$addr" >/dev/null 2>&1 || true
fi
