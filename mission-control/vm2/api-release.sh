#!/usr/bin/env bash
# Run on VM2 after confirming backup and image checks, from the staged directory.
set -euo pipefail
stage=$PWD
cd /srv/invariance/swarm/control-plane-runtime
old=invariance-swarm-api:before-mc005
next=invariance-swarm-api:mc005
tag=invariance-swarm-api:0.4.0
test "$(docker inspect swarm-api -f '{{.Image}}')" = "$(docker image inspect "$old" -f '{{.Id}}')"
test "$(docker image inspect "$tag" -f '{{.Id}}')" = "$(docker image inspect "$old" -f '{{.Id}}')"
test ! -e compose.override.yaml
systemctl is-active --quiet invariance-swarm-control-plane-backup.service && exit 1
test "$(systemctl show invariance-swarm-control-plane-backup.service -p Result --value)" = success
test -S data/mission-control/mission.sock
test "$(docker exec -i swarm-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At' <<'SQL'
SELECT count(*) FROM tasks WHERE status IN ('leased','running');
SQL
)" = 0
rollback() {
  trap - ERR
  echo 'Restoring previous API image. Additive database tables retained.'
  docker tag "$old" "$tag"
  docker compose up -d --no-deps --force-recreate --wait --wait-timeout 90 api
}
install -m0644 "$stage/api-socket.yaml" compose.override.yaml
docker tag "$next" "$tag"
trap rollback ERR
# Migrate using the staged image with the same secrets and network as the API.
docker compose run --rm --no-deps api alembic upgrade c03b4471a2d3
docker compose up -d --no-deps --force-recreate --wait --wait-timeout 90 api
test "$(docker inspect swarm-api -f '{{.Image}}')" = "$(docker image inspect "$next" -f '{{.Id}}')"
docker exec -i swarm-api python - <<'PY'
import time, httpx
from app.core.config import get_settings
headers={"Authorization":"Bearer "+get_settings().orchestrator_secret}
with httpx.Client(base_url="http://127.0.0.1:8787/v1/mission-control",timeout=8,trust_env=False) as client:
    assert client.get("hosted/summary").status_code==401
    for _ in range(40):
        try:
            response=client.get("hosted/summary",headers=headers).raise_for_status().json()
            page=client.get("telemetry/changes",headers=headers).raise_for_status().json()
            if response["replay_available"] and page["status"]=="ok":
                print("Authenticated VM2 summary and replay ready",response["projection_version"])
                break
        except httpx.HTTPError:
            pass
        time.sleep(2)
    else:
        raise RuntimeError("Readiness timeout")
PY
trap - ERR
