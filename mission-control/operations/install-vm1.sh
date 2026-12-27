#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
test "$(loginctl show-user "$USER" -p Linger --value)" = yes
install -d -m700 "$HOME/.local/lib/mc-monitor" "$HOME/.local/state/mission-control"
mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user"
install -m600 monitor.py collector.py inventory.json "$HOME/.local/lib/mc-monitor/"
install -m700 mc-monitor "$HOME/.local/bin/"
install -m600 mc-monitor.{service,timer} "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
"$HOME/.local/bin/mc-monitor" test
systemctl --user enable --now mc-monitor.timer
systemctl --user start mc-monitor.service
"$HOME/.local/bin/mc-monitor" status
