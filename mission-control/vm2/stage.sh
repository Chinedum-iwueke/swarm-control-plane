#!/usr/bin/env bash
# Create an explicit overlay on a verified API base, excluding operator files.
set -euo pipefail
cd "$(dirname "$0")/../.."
dst=$(realpath "$1")
mkdir -p "$dst/backend" "$dst/frontend"
cp mission-control/vm2/{compose.yaml,api-socket.yaml,Dockerfile,build.sh,api-release.sh} "$dst/"
(cd backend && cp --parents app/main.py app/api/routes/{mission_control_telemetry,mission_control_hosted,tasks}.py app/models/{__init__,mission_control_outbox}.py app/services/{live_replay,mission_control_outbox}.py alembic/versions/{b6a482ef0901_mission_control_outbox,c03b4471a2d3_live_replay}.py "$dst/backend/")
(cd mission-control/src && cp --parents hermes_mission_control/*.py "$dst/frontend/" && cp -R hermes_mission_control/static "$dst/frontend/hermes_mission_control/")
(cd mission-control/.venv/lib/python*/site-packages && cp -R python_multipart multipart python_multipart-*.dist-info "$dst/frontend/")
(cd "$dst" && find frontend backend -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -print0 | sort -z | xargs -0 sha256sum > checksums)
