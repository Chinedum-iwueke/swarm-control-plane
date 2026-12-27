#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sudo -n install -d -m755 /opt/mc-watch
sudo -n install -m644 collector.py observations.sql /opt/mc-watch/
sudo -n install -m644 mc-watch.{service,timer} /etc/systemd/system/
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now mc-watch.timer
sudo -n systemctl start mc-watch.service
python3 - <<'PY'
import json
s=json.load(open("/var/lib/mc-watch/snapshot.json"))
print("Collection",s["errors"],s["recovery"],len(s["db"]["agents"]),s["cursor"])
assert not s["errors"]
PY
