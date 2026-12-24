"""One admitted background pass over newly registered DISC-010 survivors."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from disc010_publish import atomic_json
from disc010_reason import active, tick

STATE = Path.home() / ".local/state/invariance-swarm"
QUEUE = Path("/var/lib/invariance-swarm/disc010-investigation")
RUNS = STATE / "disc010/runs"
PAUSE = STATE / "alpha-autonomy.paused"
DRAIN = STATE / "alpha-autonomy-drain.json"
BT = Path("/opt/invariance/disc010-92d0a7d")
PYTHON = Path("/home/omenka/Projects/bulletproof_bt/.venv/bin/python")
DATA = PYTHON.parents[2] / "research_data"


def admitted(capacity, drain, now):
    def fresh(stamp):
        return (
            0
            <= now - datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
            < 120
        )

    slots = capacity["worker_slots"]
    return (
        fresh(capacity["updated_at"])
        and fresh(drain["synchronized_at"])
        and drain["new_native_jobs_blocked"] is False
        and drain["new_control_plane_leases_blocked"] is False
        and capacity["admission"]["paused"] is False
        and capacity["admission"]["mode"] == "active"
        and slots["target"]
        > slots["running"] + slots["external_locked"] + slots["paused"]
        and capacity["memory"]["available_gb"] >= 11
    )


def available():
    if not active(PAUSE, DRAIN):
        return False
    capacity = json.loads((STATE / "alpha-capacity-state.json").read_text())
    if not admitted(capacity, json.loads(DRAIN.read_text()), time.time()):
        return False
    base = os.environ["SWARM_API_URL"].rstrip("/").removesuffix("/v1")
    r = httpx.get(
        base + "/v1/agent/control",
        timeout=10,
        trust_env=False,
        headers={"Authorization": "Bearer " + os.environ["SWARM_AGENT_TOKEN"]},
    )
    return r.status_code == 200 and r.json().get("paused") is False


def reserve(queue, ticket, now):
    # systemd serializes this service. A crash still consumes the reservation.
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    path = queue / "daily" / (day + ".json")
    keys = json.loads(path.read_text()) if path.exists() else []
    if ticket in keys:
        return True
    if len(keys) >= 4:
        return False
    atomic_json(path, [*keys, ticket])
    return True


def cycle():
    pending = next((QUEUE / "pending").glob("*.json"), None)
    ticket = next((QUEUE / "reasoning").glob("*.json"), None)
    if not pending and not ticket:
        return "idle"
    if not available():
        return "await_admission"
    if not ticket:
        # No credentials, no user packages and one numerical thread in the native child.
        result = subprocess.run(
            [
                PYTHON,
                "-m",
                "scripts.disc010_followup",
                QUEUE,
                RUNS,
                DATA,
                PAUSE,
                DRAIN,
                "--queue-reasoning",
            ],
            cwd=BT,
            timeout=120,
            capture_output=True,
            check=True,
            env={
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": ".:src",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONNOUSERSITE": "1",
                "OMP_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
                "NUMEXPR_NUM_THREADS": "1",
            },
        )
        return "blocked" if b"blocked:" in result.stdout else "assessment_checked"
    failure = QUEUE / "provider-failure.json"
    if (
        failure.exists()
        and time.time() < json.loads(failure.read_text())["retry_after"]
    ):
        return "provider_cooldown"
    if not reserve(QUEUE, ticket.stem, time.time()):
        return "daily_limit"
    status = tick(
        QUEUE, RUNS, DATA, PAUSE, DRAIN, BT, PYTHON, admission=available, ticket=ticket
    )
    if status == "planner_failed":
        atomic_json(
            failure, {"parent": ticket.stem, "retry_after": time.time() + 21600}
        )
    return status


if __name__ == "__main__":
    status = cycle()
    print("DISC-010 investigation", status, flush=True)
    if status in {
        "blocked",
        "planner_failed",
        "diagnostic_failed",
        "interrupted_reservation",
    } or status.startswith("invalid"):
        sys.exit(1)
