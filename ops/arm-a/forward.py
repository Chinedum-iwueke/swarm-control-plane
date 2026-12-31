"""Operator bridge. The worker sees only one pre-outcome job at a time."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

M = 60000


def read(p):
    return json.loads(p.read_bytes())


def store(p, value):
    with p.open("x") as out:
        json.dump(value, out, allow_nan=False)


def now():
    return time.time_ns() // 1000000


def wait(t):
    time.sleep(max(0, (t - now()) / 1000))


def pilot(root, worker, invoke, send):
    grade = read(root / "grade.json")
    require = (
        grade["current"] and grade["status"] == "passed" and not grade["order_rights"]
    )
    if not require:
        raise ValueError("Q01 required")
    path = root / "plan.json"
    if path.exists():
        raise ValueError("use a fresh approved study directory")
    worker_hash = hashlib.sha256(json.dumps(worker.read_text()).encode()).hexdigest()
    plan = send(
        "plan",
        dict(grade=grade["digest"], candidate=grade["candidate"], worker=worker_hash),
    )
    store(path, plan)
    start = plan["record"]["start"]
    print("plan", plan["digest"], start, flush=True)

    def candle(t):
        p = root / "candles" / f"{t}.json"
        while not p.exists() and now() < t + M + 11500:
            time.sleep(0.2)
        return read(p) if p.exists() else None

    for i in range(6):
        target = start + i * M
        wait(target - M + 500)
        history = [candle(target - k * M) for k in (4, 3, 2)]
        if None in history:
            print("missing history", i, flush=True)
            continue
        body = dict(plan=plan["digest"], target=target, history=history)
        ctx = send("prepare", body)
        job = root / f"job-{i}.json"
        store(job, dict(plan=plan, target=target, context=ctx))
        job.chmod(0o644)
        rec = dict(answer=None)
        try:
            response = invoke(job.name)
            store(root / f"reply-{i}.json", response)
            rec = dict(answer=response["answer"], signature=response["signature"])
        except (subprocess.CalledProcessError, ValueError, KeyError) as e:
            print("spent", i, type(e).__name__, flush=True)
        if now() >= target - 2500:
            print("late", i, flush=True)
            continue
        receipt = send("lock", body | rec)
        store(root / f"lock-{i}.json", receipt)
        print(
            "locked",
            i,
            target - receipt["record"]["locked"],
            bool(rec["answer"]),
            flush=True,
        )
    wait(start + 6 * M + 1800)
    bars = {str(t): row for t in range(start, start + 6 * M, M) if (row := candle(t))}
    if len(bars) < 6:
        wait(start + 7 * M + 1000)
    result = send("settle", dict(plan=plan["digest"], bars=bars))
    store(root / "result.json", result)
    print("settled", result["digest"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    root, worker, wrapper = map(Path, sys.argv[1:])

    def invoke(name):
        return json.loads(subprocess.check_output(["bash", str(wrapper), name]))

    with subprocess.Popen(
        [
            "ssh",
            "-oBatchMode=yes",
            "-oServerAliveInterval=15",
            "vm2",
            "docker exec -i swarm-api python -Bu -m app.services.arm_risk_forward serve",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:

        def send(command, data):
            print(json.dumps([command, data]), file=proc.stdin, flush=True)
            response = json.loads(proc.stdout.readline())
            if "error" in response:
                raise ValueError(response["error"])
            return response

        pilot(root, worker, invoke, send)
