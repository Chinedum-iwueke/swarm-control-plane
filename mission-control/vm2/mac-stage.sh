#!/usr/bin/env bash
cd "$(dirname "$0")/../.."
set -euo pipefail
cd mission-control/src/hermes_mission_control
files="app.py agent_detail.py control_plane.py config.py overview_events.py freshness.py static/app.js"
dst=$(mktemp -d)
for f in $files; do git show "c6e3ea7:mission-control/src/hermes_mission_control/$f" |sha256sum |sed "s|  -|  $f|" >>"$dst/base"; done
sha256sum $files live_projection.py > "$dst/release"
cp --parents $files live_projection.py "$dst/"
tar cf - -C "$dst" . |ssh mac2 'umask 077;mkdir -p ~/mc005 && cd ~/mc005 && tar xf - && shasum -a 256 -c release && cd "$HOME/Library/Application Support/Hermes Mission Control/venv/lib/python3.9/site-packages/hermes_mission_control" && shasum -a 256 -c "$HOME/mc005/base"'
