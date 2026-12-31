#!/usr/bin/env bash
# Disposable synthetic test only. No production configuration, account or model.
set -euo pipefail
umask 077
repo=$(cd "$(dirname "$0")/../.." && pwd)
bt=$(cd "${BT_ROOT:?Set BT_ROOT to the Bulletproof checkout}" && pwd)
engine=${BT_PYTHON:-$bt/.venv/bin/python}
backend=${BACKEND_PYTHON:-$repo/backend/.venv/bin/python}
work=$(mktemp -d /tmp/paper-cert.XXXXXXXX)
db=
cleanup() {
    if [[ -n "$db" ]]; then docker stop "$db" >/dev/null; fi
    if [[ "$work" == /tmp/paper-cert.???????? ]]; then rm -rf -- "$work"; fi
}
trap cleanup EXIT
mkdir "$work/pg"
db=$(docker run --pull=never --rm --network none -d -e POSTGRES_HOST_AUTH_METHOD=trust \
    -v "$work/pg:/var/run/postgresql" postgres:16-bookworm -c listen_addresses='')
for _ in {1..40}; do
    if docker exec "$db" pg_isready -U postgres >/dev/null 2>&1; then break; fi
    sleep .5
done
docker exec "$db" pg_isready -U postgres
site=$("$engine" -c 'import sysconfig;print(sysconfig.get_path("purelib"))')
(
    cd "$bt"
    export PYTHONPATH="$bt:$bt/src:$bt/scripts:$bt/tests"
    TEST_CERT=1 "$engine" tests/test_arm_a_execution.py >"$work/cert.json"
    "$engine" tests/test_arm_a_risk.py >"$work/risk.json"
)
cd "$repo/backend"
env -i HOME="$work" PATH="$PATH" PYTHONPATH="$bt/src:$site" \
    POSTGRES_PASSWORD_FILE=/etc/hostname ARM_A_TEST_SOCKET="$work/pg" \
    ARM_A_CERT_REPLAY="$work/cert.json" ARM_A_RISK_REPLAY="$work/risk.json" \
    "$backend" -m pytest tests/test_arm_a_decisions.py -q -k certification \
    --junitxml="$work/report.xml" --tb=short
"$backend" - "$work/report.xml" <<'PY'
import sys
from xml.etree import ElementTree

cases=ElementTree.parse(sys.argv[1]).findall(".//testcase")
names={row.attrib["name"] for row in cases if not list(row)}
required={"test_vm1_to_vm2[certification"+s+"]" for s in
          ("","_drift","_account","_denied","_pause","_timeout","_stale","_watchdog")}
if not required<=names:
    raise SystemExit("Incomplete synthetic paper certification")
print("ARM-A-005H synthetic paper certification passed. No campaign or trading authority.")
PY
