#!/bin/bash
set -eu
umask 077
cd "$(dirname "$0")"
[[ $1 =~ ^[0-9a-f]{40}$ ]]
test -f app/api/routes/arm_a_execution.py
work=$(pwd)
mkdir -m 700 pg
pg=$(docker run --pull=never --rm -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust -v "$work/pg:/var/run/postgresql" postgres:16-bookworm -c listen_addresses='')
trap 'docker stop "$pg" >/dev/null' EXIT
for i in {1..40};do
    if docker exec "$pg" pg_isready -U postgres >/dev/null 2>&1;then break;fi
    sleep .3
done
docker run --pull=never -i --rm --network none --read-only --tmpfs /tmp:rw,noexec,nosuid,size=32m --cap-drop ALL --security-opt no-new-privileges --entrypoint python -e PYTHONPATH=/app -e POSTGRES_PASSWORD_FILE=/etc/hostname -e CERTIFICATION_ONLY=isolated -e ARM_A_BULLETPROOF_COMMIT="$1" -e ARM_A_PORTFOLIO_COMMIT="$1" -v "$work/pg:/cert-pg:ro" -v "$work/app:/app/app:ro" -v "$work/commission_vm2.py:/probe.py:ro" invariance-swarm-api:sci011-e7bc6ffd -Bu /probe.py
