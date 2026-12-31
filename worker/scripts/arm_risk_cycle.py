"""VM1 timer for a single pinned authority and role. No founder client."""

import json
import os
import subprocess
import sys
from pathlib import Path

from arm_risk_policy import scope, require
from arm_a_decide import now_ms


def tick(authority_path, folder, role, clock=now_ms):
    a, ref = scope(json.loads(authority_path.read_bytes()))
    require(role in ("architect", "reviewer") and a.get("controls"), "wrong_lane")
    if clock() >= a["start_ms"]:
        return "closed"
    root = folder / ref
    kind = "proposal" if role == "architect" else "review"
    for path in sorted(root.glob(kind + "-*.job")):
        output = path.with_suffix(".signed")
        if output.exists():
            continue
        job = json.loads(path.read_bytes())
        require(
            job["authority"] == ref and path.stem == kind + "-" + job["parent"],
            "wrong_job",
        )
        inputs = path.with_suffix(".inputs")
        if not inputs.is_file():
            continue
        if role == "architect":
            if clock() < job["due_ms"]:
                continue
            option = ["--cycle", path]
            attempt = job["attempt"]
        else:
            proposal = job["proposal"]
            from arm_risk_policy import digest, VERSION

            require(
                job["parent"]
                == digest([VERSION, "proposal", proposal["parent"], proposal["body"]]),
                "wrong_proposal",
            )
            cycle = proposal["body"]["report"]["investigation"]["cycle"]
            attempt = cycle["attempt"] if cycle else 0
            source = path.with_suffix(".proposal")
            with source.open("x") as out:
                json.dump(proposal, out)
            option = ["--proposal", source]
        require(
            type(attempt) == int
            and int(kind == "proposal") <= attempt <= a["controls"]["retries"],
            "attempt_limit",
        )
        pending = path.with_suffix(".pending")
        # A timeout consumes the attempt. A changed event cannot buy a second call.
        (root / f"{kind}-{attempt}.reserved").touch(mode=0o600, exist_ok=False)
        subprocess.run(
            [
                sys.executable,
                Path(__file__).with_name("arm_risk_policy.py"),
                authority_path,
                inputs,
                pending,
                *option,
            ],
            check=True,
            timeout=min(640, max(1, (a["start_ms"] - clock()) / 1000)),
        )
        pending.rename(output)
        return kind
    return "idle"


if __name__ == "__main__":
    os.umask(0o077)
    print(tick(Path(sys.argv[1]), Path(sys.argv[2]), os.environ["ARM_RISK_ROLE"]))
