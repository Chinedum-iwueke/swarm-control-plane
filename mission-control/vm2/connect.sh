#!/usr/bin/env bash
# For a trusted operator account with existing SSH access to VM2.
set -euo pipefail
echo "Open http://127.0.0.1:8792/?view=work after SSH connects. Press Ctrl-C to disconnect."
exec ssh -NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=3 \
    -L 127.0.0.1:8792:/srv/invariance/swarm/control-plane-runtime/data/mission-control/mission.sock \
    "${1:-vm2}"
