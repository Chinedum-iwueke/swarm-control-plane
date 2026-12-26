#!/usr/bin/env bash
set -euo pipefail
cd ~/mc005
expected=sha256:9ea019164b2ffa223e4a550c82010e79c719cc8e8014bbba43d423b6885c3810
test "$(docker inspect swarm-api -f '{{.Image}}')" = "$expected"
docker tag "$expected" invariance-swarm-api:before-mc005
docker build -q --network none --build-arg API_BASE=invariance-swarm-api:before-mc005 --target api -t invariance-swarm-api:mc005 .
docker build -q --network none --build-arg API_BASE=invariance-swarm-api:before-mc005 --target mission -t invariance-mission-control:mc005 .
docker run --rm --network none --read-only --tmpfs /tmp --user 1000:10001 invariance-mission-control:mc005 python -c 'from hermes_mission_control.hosted import create_app,MissionControlSettings; from pathlib import Path;p=Path("/tmp/token");p.write_text("synthetic-test-only"*2);p.chmod(0o600);print(len(create_app(MissionControlSettings(hosted=True,api_url="http://localhost",orchestrator_token_file=p,data_root="/tmp/probe")).routes))'
docker run --rm --network none --tmpfs /tmp --read-only invariance-swarm-api:mc005 sh -ec 'echo localcheck >/tmp/test; export POSTGRES_PASSWORD_FILE=/tmp/test; alembic heads; python -c "from app.main import app;print(len(app.routes))"'
