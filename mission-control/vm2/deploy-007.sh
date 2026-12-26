#!/usr/bin/env bash
set -euo pipefail
cd "$HOME/mc007"
stage=$PWD
if [[ "$1" == mac2 ]]; then
  root="$HOME/Library/Application Support/Hermes Mission Control"
  label="gui/$(id -u)/com.invariance.hermes-mission-control"
  cd "$root/venv/lib/python3.9/site-packages/hermes_mission_control"
  shasum -a 256 -c "$stage/base-007"
  test ! -e static/live-inspection.js
  mkdir -m700 "$stage/backup"
  mkdir "$stage/backup/static"
  cp -p app.py control_plane.py "$stage/backup/"
  cp -p static/{app.js,index.html,research-desk.js} "$stage/backup/static/"
  restore() {
    trap - ERR
    cp -Rp "$stage/backup/." .
    if test -e static/live-inspection.js; then mv static/live-inspection.js "$stage/disabled.js"; fi
    launchctl kickstart -k "$label"
  }
  trap restore ERR
  cp -R "$stage/files/." .
  shasum -a 256 -c "$stage/release"
  launchctl kickstart -k "$label"
  sleep 4
  curl --retry 5 --retry-connrefused -fsS -o /dev/null http://127.0.0.1:8790/api/status
  trap - ERR
  exit
fi
api=sha256:4fff67643f1d1e9a6404b87281c246b7f89a2218418f69e3fc082cebf5087836
mc=sha256:9c0160611931a8f0a492b7a8b8de0cbc27019931424299e9c6a0b0b771e2e4d8
tag=invariance-swarm-api:0.4.0
test "$(docker inspect swarm-mission-control -f '{{.Image}}')" = "$mc"
test "$(docker inspect swarm-api -f '{{.Image}}')" = "$api"
test "$(docker image inspect invariance-swarm-api:mc005 -f '{{.Id}}')" = "$api"
test "$(docker image inspect invariance-mission-control:mc006 -f '{{.Id}}')" = "$mc"
test "$(docker image inspect "$tag" -f '{{.Id}}')" = "$api"
if [[ "$1" == build ]]; then
  docker build -q --network none --target api -t invariance-swarm-api:mc007 .
  docker build -q --network none --target mission -t invariance-mission-control:mc007 .
  exit
fi
if [[ "$1" == index ]]; then
  cd /srv/invariance/swarm/control-plane-runtime
  test "$(systemctl show invariance-swarm-control-plane-backup.service -p Result --value)" = success
  docker compose -f compose.yaml -f - run --rm -T --no-deps api alembic upgrade d73eab670007 <<'YAML'
services:
  api:
    image: invariance-swarm-api:mc007
YAML
  exit
fi
test "$1" = vm2
cd /srv/invariance/swarm/control-plane-runtime
test "$(docker exec -i swarm-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At' <<'SQL'
SELECT count(*) FROM tasks WHERE status IN ('leased','running') OR NOT EXISTS (SELECT 1 FROM alembic_version WHERE version_num='d73eab670007');
SQL
)" = 0
start_api() {
  docker tag "$1" "$tag"
  docker compose up -d --no-deps --force-recreate --wait --wait-timeout 90 api
}
start_mc() {
  docker compose -p swarm-mission-control -f "$1/compose.yaml" up -d --no-build --wait --wait-timeout 110 mission
}
rollback() {
  trap - ERR
  start_api "$api"
  start_mc "$HOME/mc006"
}
trap rollback ERR
start_api invariance-swarm-api:mc007
docker exec -i swarm-api sh -ec 'cd /app; sha256sum -c -' < "$stage/api-release"
start_mc "$stage"
docker exec -i swarm-mission-control sh -ec 'cd /mission/hermes_mission_control; sha256sum -c -' < "$stage/release"
trap - ERR
