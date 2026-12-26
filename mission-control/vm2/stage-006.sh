#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
dest=$(mktemp -d)
mkdir "$dest/files"
cp deploy-006.sh "$dest/"
sed 's/invariance-mission-control:mc005/invariance-mission-control:mc006/' compose.yaml > "$dest/compose.yaml"
cat > "$dest/Dockerfile" <<'DOCKER'
FROM invariance-mission-control:mc005
COPY --chown=1000:10001 files/ /mission/hermes_mission_control/
DOCKER
cd ../src/hermes_mission_control
files="app.py agent_detail.py control_plane.py static/app.js static/index.html work_stream.py"
cp --parents $files "$dest/files/"
sha256sum $files > "$dest/release"
for host in vm2 mac2; do
  tar -C "$dest" -cf - . | ssh "$host" 'umask 077; mkdir ~/mc006 && cd ~/mc006 && tar xf - && cd files && (sha256sum -c ../release || shasum -a 256 -c ../release)'
done
