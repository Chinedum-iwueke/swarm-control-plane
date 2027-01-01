#!/usr/bin/env bash
# Exercise the deployed governance services with synthetic identities only.
set -euo pipefail
cd "$(dirname "$0")/../../backend"
py="$PWD/.venv/bin/python"
dir=$(mktemp -d)
export PYTHONPATH="$PWD:$PWD/../mission-control/operations" POSTGRES_USER=postgres
export POSTGRES_DB=mc_renew_test POSTGRES_HOST=127.0.0.1 POSTGRES_PASSWORD_FILE="$dir/test-password"
export AGENT_TOKEN_SECRET_FILE="$dir/test-password"
export PACKAGE_SIGNING_SECRET_FILE="$dir/test-password" MC_RENEW_TEST=disposable
echo synthetic-disposable-package-key-never-live >"$POSTGRES_PASSWORD_FILE"
db=$(docker run --rm -d --pull never -p 127.0.0.1::5432 -e POSTGRES_DB=mc_renew_test -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine)
trap 'docker stop "$db" >/dev/null' EXIT
port=$(docker port "$db" 5432/tcp |cut -d: -f2)
[[ $port =~ ^[0-9]+$ ]]
export POSTGRES_PORT="$port"
for i in {1..20}; do
  if docker exec "$db" pg_isready -U postgres -d mc_renew_test >/dev/null; then break; fi
  sleep 1
done
"$py" -m alembic upgrade head >"$dir/migrate.log" 2>&1 || { tail -16 "$dir/migrate.log"; exit 1; }
"$py" -m pytest -q --tb=short ../mission-control/operations/test*.py
if [[ ${MC_TIMELINE_BROWSER:-0} == 1 ]]; then
  node ../mission-control/scripts/check-timeline.cjs --postgres
fi
