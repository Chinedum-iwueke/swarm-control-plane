"""Continue unspent Q04 jobs only, preserving all failures."""

import sys
import subprocess
import time
from pathlib import Path
from arm_risk_benchmark import (
    RULES,
    blind,
    digest,
    read,
    request,
    release,
    session,
    signed,
    verify,
    write,
)


def run(pin):
    batch = verify(read("batch.json"))
    jobs = batch["jobs"]
    if (
        digest(batch) != pin
        or batch["worker"] != read("identity.json")
        or batch["rules"] != RULES
        or batch["release"] != release()
        or len(jobs) != RULES["calls"]
    ):
        raise ValueError("unapproved benchmark")
    root = Path("ledger")
    if not root.is_dir():
        raise ValueError("missing ledger")
    for i, job in enumerate(jobs):
        args = request(job)
        if (root / f"{i}.reserve").exists():
            # A failed reservation stays failed. Never resubmit a spent job.
            packet = read(root / f"{i}.json")
            saved = packet["payload"]
            if (
                signed(saved) != packet
                or saved["plan"] != pin
                or saved["input"] != digest(args)
                or saved["job"] != digest(job)
            ):
                raise ValueError("invalid prior ledger")
            continue
        time.sleep(3)
        rec = dict(plan=pin, job=digest(job), input=digest(args), start=time.time_ns())
        write(root / f"{i}.reserve", rec)
        try:
            response = session(*args)
            if not blind.valid(dict(response), args[1]):
                raise ValueError("schema")
            rec.update(answer=dict(response), usage=response.usage or {})
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
            rec["error"] = type(e).__name__
        rec["end"] = time.time_ns()
        write(root / f"{i}.json", signed(rec))
        print(i, rec.get("error", "ok"), flush=True)
        if "error" in rec:
            break


if __name__ == "__main__":
    run(sys.argv[1])
