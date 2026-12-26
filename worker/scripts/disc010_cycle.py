"""One admitted background pass over newly registered DISC-010 survivors."""

import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from heapq import nsmallest
from pathlib import Path

import disc010_science as science
import httpx
from disc010_publish import atomic_json
from disc010_reason import UNCERTAINTIES, active, sha, tick

SLATE = 4
DAILY = 4
MAX_WAIT = 86400
# Decision-changing diagnostics, not estimated profits or calibrated probabilities.
VALUE = {
    "needs_independent_review": 3,
    "needs_independent_episode_replication": 2,
    "inconsistent_incremental_forecast": 1,
}

STATE = Path.home() / ".local/state/invariance-swarm"
QUEUE = Path("/var/lib/invariance-swarm/disc010-investigation")
RUNS = STATE / "disc010/runs"
PAUSE = STATE / "alpha-autonomy.paused"
DRAIN = STATE / "alpha-autonomy-drain.json"
BT = Path("/opt/invariance/disc010-92d0a7d")
SCIENCE_BT = Path("/opt/invariance/disc010-1d55778")
LEGACY_SHA = "b66fe271b51497a0e836ce49a8471dc4239b844f4240f232c4b513a85f37708d"
PYTHON = Path("/home/omenka/Projects/bulletproof_bt/.venv/bin/python")
DATA = PYTHON.parents[2] / "research_data"


def pending_screens(database):
    """Only a confirmed homogeneous DISC-010 backlog is peer work."""
    try:
        with closing(
            sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as db:
            rows = db.execute(
                "SELECT item_type FROM queues WHERE queue_name='approved_backtests' AND status='PENDING' LIMIT 4"
            ).fetchall()
    except sqlite3.Error:
        return None
    if len(rows) > 3 or any(kind != "disc010_signal_screen" for (kind,) in rows):
        return None
    return len(rows)


def admitted(capacity, drain, now, *, screens=0):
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
        and screens is not None
        and capacity.get("queue_counts", {}).get("PENDING", 0) == screens
        and slots["target"]
        > slots["running"]
        + slots["external_locked"]
        + slots["paused"]
        + (6 if screens else 0)
        and capacity["memory"]["available_gb"] >= 11
    )


def available():
    if not active(PAUSE, DRAIN):
        return False
    capacity = json.loads((STATE / "alpha-capacity-state.json").read_text())
    screens = 0
    if os.getenv("SWARM_DISC010_ALLOCATION") == "decision-v1":
        screens = pending_screens(STATE / "research-capacity.sqlite")
    if not admitted(
        capacity, json.loads(DRAIN.read_text()), time.time(), screens=screens
    ):
        return False
    base = os.environ["SWARM_API_URL"].rstrip("/").removesuffix("/v1")
    r = httpx.get(
        base + "/v1/agent/control",
        timeout=10,
        trust_env=False,
        headers={"Authorization": "Bearer " + os.environ["SWARM_AGENT_TOKEN"]},
    )
    return r.status_code == 200 and r.json().get("paused") is False


def daily(queue, now):
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    path = queue / "daily" / (day + ".json")
    keys = json.loads(path.read_text()) if path.exists() else []
    return path, keys


def commissioning(now):
    """One UTC date and one explicit slate; never clear the ordinary ledger."""
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    if os.getenv("SWARM_DISC010_EXTRA_DAY") != day:
        return set()
    parents = set(os.getenv("SWARM_DISC010_EXTRA_PARENTS", "").split(","))
    if len(parents) != DAILY or not all(
        re.fullmatch("[a-f0-9]{64}", h) for h in parents
    ):
        raise ValueError("Invalid commissioning slate")
    return parents


def reserve(queue, ticket, now):
    path, keys = daily(queue, now)
    if ticket in keys:
        return True
    if len(keys) >= DAILY and (
        len(keys) >= 2 * DAILY or ticket not in commissioning(now)
    ):
        return False
    atomic_json(path, [*keys, ticket])
    return True


def rank(rows, used):
    oldest = min(rows, key=lambda r: (-r["age_seconds"], r["parent"]))
    if oldest["age_seconds"] >= MAX_WAIT or used == DAILY - 1:
        return oldest, "age_reserve"
    return min(
        rows, key=lambda r: (-r["value"], -r["age_seconds"], r["parent"])
    ), "decision_value"


def allocate(queue, now, pending):
    _, charged = daily(queue, now)
    # Never lose an in-flight reservation behind a newly eligible family.
    tickets = nsmallest(
        SLATE,
        (queue / "reasoning").glob("*.json"),
        key=lambda p: (
            not (queue / "sessions" / p.name).exists(),
            p.stem not in charged,
            p.stat().st_mtime_ns,
            p.name,
        ),
    )
    rows = []
    native_only = None
    for path in tickets:
        if (queue / "sessions" / path.name).exists() or path.stem in charged:
            return path, "resume"
        source = queue / "assessments" / path.name
        if (
            path.is_symlink()
            or path.stat().st_size > 4096
            or source.is_symlink()
            or source.stat().st_size > 128000
        ):
            raise ValueError("Invalid allocation input")
        ticket = json.loads(path.read_text())
        if ticket["parent"] != path.stem or ticket["assessment_hash"] != sha(source):
            raise ValueError("Allocation binding mismatch")
        trials = json.loads(source.read_text())["trials"]
        value = max(
            (VALUE[t["status"]] for t in trials if t["status"] in UNCERTAINTIES),
            default=0,
        )
        if not value:
            native_only = native_only or path
            continue
        rows.append(
            {
                "parent": path.stem,
                "age_seconds": max(0, int(now - path.stat().st_mtime)),
                "assessment_hash": ticket["assessment_hash"],
                "value": value,
            }
        )
    snapshot = {
        "schema": "disc010-allocation-v1",
        "at": now,
        "charged": len(charged),
        "slate": rows,
    }
    if native_only and (
        len(charged) >= DAILY or not any(r["age_seconds"] >= 900 for r in rows)
    ):
        return native_only, "native_only"
    if len(charged) >= DAILY:
        extra = commissioning(now) if len(charged) < 2 * DAILY else set()
        eligible = [row for row in rows if row["parent"] in extra]
        if eligible:
            selected, reason = rank(eligible, len(charged) - DAILY)
            snapshot.update(
                selected=selected["parent"],
                fifo=eligible[0]["parent"],
                commissioning=True,
            )
            atomic_json(queue / "allocation.json", snapshot | {"reason": reason})
            return queue / "reasoning" / (selected["parent"] + ".json"), reason
        # Only stage assessments: a full daily ledger still forbids new planner calls.
        reason = "assess" if pending and len(tickets) < SLATE else "daily_limit"
    elif (
        pending and len(rows) < SLATE and not any(r["age_seconds"] >= 900 for r in rows)
    ):
        reason = "assess"
    elif rows:
        selected, reason = rank(rows, len(charged))
        snapshot.update(selected=selected["parent"], fifo=rows[0]["parent"])
    else:
        reason = "idle"
    snapshot["reason"] = reason
    atomic_json(queue / "allocation.json", snapshot)
    if "selected" not in snapshot:
        return None, reason
    path = queue / "reasoning" / (selected["parent"] + ".json")
    return path, reason


def cycle():
    if not QUEUE.exists():
        return "idle"
    with (QUEUE / "cycle.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"
        return admitted_cycle()


def release(ticket):
    mode = os.getenv("SWARM_DISC010_SCIENCE", "")
    if not mode:
        return BT, False
    if mode != "v1":
        raise ValueError("Unknown science policy")
    digest = science.NATIVE_SHA
    if ticket:
        if ticket.is_symlink() or ticket.stat().st_size > 4096:
            raise ValueError("Unsafe ticket")
        digest = json.loads(ticket.read_text())["diagnostic_hash"]
    if digest not in (science.NATIVE_SHA, LEGACY_SHA):
        raise ValueError("Unrecognized native pin")
    native = SCIENCE_BT if digest == science.NATIVE_SHA else BT
    diagnostic = native / "scripts/disc010_diagnostic.py"
    if diagnostic.is_symlink() or sha(diagnostic) != digest:
        raise ValueError("Diagnostic release mismatch")
    return native, digest == science.NATIVE_SHA


def expire_waiting(now):
    """Closing a timed-out checkpoint needs no compute admission or new charge."""
    with (QUEUE / "reasoning.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        for ticket in (QUEUE / "reasoning").glob("*.json"):
            checkpoint = QUEUE / "sessions" / ticket.name
            if not checkpoint.exists() or checkpoint.is_symlink():
                continue
            state = json.loads(checkpoint.read_bytes())
            if (
                state.get("clock") != "active-v1"
                or state["status"]
                not in {"ready", "paused", "chosen", "await_capacity"}
                or now < state["deadline"]
            ):
                continue
            if ticket.is_symlink() or ticket.stat().st_size > 4096:
                raise ValueError("Unsafe expiry ticket")
            binding = json.loads(ticket.read_bytes())
            if binding["parent"] != ticket.stem or any(
                state["binding"].get(key) != binding[key]
                for key in ("parent", "assessment_hash", "diagnostic_hash")
            ):
                raise ValueError("Expiry binding mismatch")
            state.update(
                status="expired",
                expiry_reason="wall_limit",
                last_wall=now,
                wait_seconds=max(
                    0, state["deadline"] - state["started_at"] - state["active_seconds"]
                ),
            )
            atomic_json(checkpoint, state)
            ticket.unlink()
            return True
    return False


def admitted_cycle():
    pending = next((QUEUE / "pending").glob("*.json"), None)
    ticket = next((QUEUE / "reasoning").glob("*.json"), None)
    now = time.time()
    policy = os.getenv("SWARM_DISC010_ALLOCATION", "legacy")
    if policy == "decision-v1":
        oldest = min(
            (p.stat().st_mtime for p in (QUEUE / "pending").glob("*.json")),
            default=None,
        )
        atomic_json(
            QUEUE / "queue-health.json",
            {
                "schema": "disc010-queue-v1",
                "at": now,
                "oldest_pending_seconds": max(0, int(now - oldest))
                if oldest is not None
                else None,
                "pending": sum(1 for _ in (QUEUE / "pending").glob("*.json")),
                "reasoning": sum(1 for _ in (QUEUE / "reasoning").glob("*.json")),
            },
        )
    if not pending and not ticket:
        return "idle"
    if ticket and expire_waiting(now):
        return "expired"
    if not available():
        return "await_admission"
    reason = "legacy"
    now = time.time()
    if policy == "decision-v1":
        ticket, reason = allocate(QUEUE, now, pending)
        if not ticket and reason != "assess":
            return reason
    elif policy != "legacy":
        raise ValueError("Unknown allocation policy")
    native, scientific = release(ticket)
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
            cwd=native,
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
        reason != "native_only"
        and failure.exists()
        and time.time() < json.loads(failure.read_text())["retry_after"]
    ):
        return "provider_cooldown"
    if (
        reason != "native_only"
        and not (QUEUE / "sessions" / ticket.name).exists()
        and not reserve(QUEUE, ticket.stem, now)
    ):
        return "daily_limit"
    if reason in {"age_reserve", "decision_value"}:
        # Keep one week of four daily selection traces; never prune evidence or charges.
        _, keys = daily(QUEUE, now)
        index = keys.index(ticket.stem)
        slot = int(now // 86400) % 7 * DAILY + index % DAILY
        if index >= DAILY:
            slot = f"commissioning-{slot}"
        atomic_json(
            QUEUE / "allocations" / f"{slot}.json",
            json.loads((QUEUE / "allocation.json").read_text()),
        )
    status = tick(
        QUEUE,
        RUNS,
        DATA,
        PAUSE,
        DRAIN,
        native,
        PYTHON,
        admission=available,
        ticket=ticket,
        native_only=reason == "native_only",
        scientific=scientific,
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
