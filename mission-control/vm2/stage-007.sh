#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
dest=$(mktemp -d)
mkdir "$dest/files" "$dest/api"
cp deploy-007.sh base-007 "$dest/"
sed 's/invariance-mission-control:mc005/invariance-mission-control:mc007/' compose.yaml > "$dest/compose.yaml"
cat >"$dest/Dockerfile" <<'DOCKER'
FROM invariance-swarm-api:mc005 AS api
COPY --chown=10001:10001 api/ /app/
FROM invariance-mission-control:mc006 AS mission
COPY --chown=1000:10001 files/ /mission/hermes_mission_control/
DOCKER
(cd ../../backend && cp --parents alembic/versions/d73eab670007_inspection.py app/services/live_inspection.py app/api/routes/mission_control_telemetry.py "$dest/api/")
cd ../src/hermes_mission_control
files="app.py control_plane.py static/app.js static/index.html static/research-desk.js static/live-inspection.js"
cp --parents $files "$dest/files/"
sha256sum $files > "$dest/release"
cd "$dest"
(cd api && sha256sum alembic/versions/*.py app/*/*.py app/api/routes/*.py) > api-release
tar cf - . |ssh vm2 'umask 077; mkdir ~/mc007 && cd ~/mc007 && tar xf - && cd files && sha256sum -c ../release && cd ../api && sha256sum -c ../api-release'
tar cf - files base-007 deploy-007.sh release |ssh mac2 'umask 077; mkdir ~/mc007 && cd ~/mc007 && tar xf - && cd files && shasum -a 256 -c ../release'
