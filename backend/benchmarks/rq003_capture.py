"""Retain private matched pools on VM1; never send research passages to a model."""
import json
import subprocess
import sys
from pathlib import Path

from benchmarks.rq003_topics import cohort


def capture(root):
    root.mkdir(mode=0o700, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise ValueError("private study directory required")
    rows = cohort()
    epoch = None
    source = Path(__file__).with_name("rq003_collect.py").read_text()
    for start in range(0, len(rows), 6):
        keys = list(rows)[start:start + 6]
        batch = {k: rows[k] for k in keys if not (root / f"{k}.json").exists()}
        records = {}
        if batch:
            result = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "vm2", "sudo", "-n", "docker",
                 "exec", "-i", "swarm-api", "python", "-B", "-"],
                input=source + "\ncollect(" + repr(batch) + ")\n",
                text=True, capture_output=True, timeout=300,
            )
            if result.returncode:
                raise RuntimeError(f"read-only collection failed: {result.stderr[-500:]}")
            records = {r["key"]: r for r in map(json.loads, result.stdout.splitlines())}
            if records.keys() != batch.keys():
                raise ValueError("incomplete collection")
        for k in keys:
            target = root / f"{k}.json"
            record = records[k] if k in records else json.loads(target.read_text())
            epoch = epoch or (record["corpus"], record["epoch"])
            if (record["topic"] != rows[k] or record["key"] != k or
                    epoch != (record["corpus"], record["epoch"])):
                raise ValueError("topic or corpus drift; use a fresh study directory")
            if k in records:
                with target.open("x") as f:
                    json.dump(record, f)
        print(start + len(keys), epoch, flush=True)


if __name__ == "__main__":
    capture(Path(sys.argv[1]))
