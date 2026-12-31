"""Q04 isolated worker. Exactly one private subscription session per masked task."""

import os
import sys
import subprocess
import time
from pathlib import Path

import arm_risk_blind as blind
from arm_risk_trial import digest, init, read, session, signed, verify, write

RULES = dict(
    version="Q04/v1", model=blind.MODEL, calls=24, cents=50, seconds=45, authority=False
)


def release():
    return digest([blind.release(), Path(__file__).read_text()])


def request(job):
    ctx, shape, prompt = blind.request({"kind": "history", "days": job["days"]}, [])
    prompt += " Each position closes the next day. Allow 15 bp round trip on exposure. Seek positive net returns while penalizing each bp of adverse excursion beyond budget one for one. Cash is allowed."
    if "menu" in job:
        ctx["menu"] = job["menu"]
        prompt += " Choose one supplied method, using its exact weight. Fixed fractional divides loss budget by a 500 bp move plus costs. Volatility targeting divides 100 bp by sample standard deviation of close returns. Stress uses the worse of 1500 bp and worst visible downside plus costs. All round down to the grid and obey latest shock cap. Consider unstable volatility and jump risk. Keep exposure times (forecast loss plus costs) within budget. Use cash if necessary."
        shape["properties"]["method"] = blind.choices(job["menu"])
        shape["required"].append("method")
    return ctx, shape, prompt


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
    root.mkdir(mode=0o700)
    for i, job in enumerate(jobs):
        args = request(job)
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
    os.umask(0o077)
    if sys.argv[1:] == ["init"]:
        init()
    elif len(sys.argv) == 3 and sys.argv[1] == "run":
        run(sys.argv[2])
    else:
        raise SystemExit("init | run PIN")
