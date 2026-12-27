#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sudo -n install -d -m700 /etc/mc-renew
sudo -n install -d -m755 /var/lib/mc-renew
sudo -n install -m700 renew /opt/mc-watch/renew
sudo -n install -m600 renewal.py /opt/mc-watch/
sudo -n install -m644 mc-renew.{service,timer} /etc/systemd/system/
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now mc-renew.timer
sudo -n systemctl start mc-renew.service
sudo -n systemctl is-active --quiet mc-renew.timer
