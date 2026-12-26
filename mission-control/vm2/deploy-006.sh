#!/usr/bin/env bash
set -euo pipefail
cd "$HOME/mc006"
if [[ "$1" == vm2 ]]; then
  prev=sha256:9c1d1d4b0d5f8b6e58473ef230b45b7d9753a332fe54d716193b0cfd4f6d5f1f
  test "$(docker inspect swarm-mission-control -f '{{.Image}}')" = "$prev"
  test "$(docker image inspect invariance-mission-control:mc005 -f '{{.Id}}')" = "$prev"
  docker build --network none -q -t invariance-mission-control:mc006 .
  deploy() {
    docker compose -p swarm-mission-control -f "$1" up -d --no-build --wait --wait-timeout 120 mission
  }
  trap 'trap - ERR; deploy "$HOME/mc005/compose.yaml"' ERR
  deploy compose.yaml
  docker exec -i swarm-mission-control sh -ec 'cd /mission/hermes_mission_control && sha256sum -c -' <release
  trap - ERR
elif [[ "$1" == mac2 ]]; then
  stage=$PWD
  root="$HOME/Library/Application Support/Hermes Mission Control"
  label="gui/$(id -u)/com.invariance.hermes-mission-control"
  cd "$root/venv/lib/python3.9/site-packages/hermes_mission_control"
  shasum -a 256 -c "$HOME/mc005/release"
  echo '027789cf9336b368d8b3f99c3c16387e5ff6e3816df416eaaed27c6c30604ac6  static/index.html' | shasum -a 256 -c -
  test ! -e work_stream.py
  mkdir -m700 "$stage/backup"
  mkdir "$stage/backup/static"
  cp -p agent_detail.py app.py control_plane.py "$stage/backup/"
  cp -p static/app.js static/index.html "$stage/backup/static/"
  restore() {
    trap - ERR
    cp -Rp "$stage/backup/." .
    if test -e work_stream.py; then mv work_stream.py "$stage/disabled.py"; fi
    launchctl kickstart -k "$label"
  }
  trap restore ERR
  cp -R "$stage/files/." .
  shasum -a 256 -c "$stage/release"
  "$root/venv/bin/python" -c 'from hermes_mission_control.app import create_app'
  launchctl kickstart -k "$label"
  sleep 3
  curl --retry 5 --retry-connrefused -fsS -o /dev/null http://127.0.0.1:8790/api/status
  trap - ERR
else
  exit 2
fi
