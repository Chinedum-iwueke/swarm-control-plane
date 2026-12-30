"""Verify public VM1 research receipts without credentials or private answer keys."""

import json
from collections import Counter, defaultdict
from pathlib import Path

import arm_risk_ablation as vm1
import arm_risk_trial as trial
from arm_risk_references import digest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def require(condition):
    if not condition:
        raise ValueError("unverified research receipts")


def unpack(packet, public):
    payload = packet["payload"]
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(
        bytes.fromhex(packet["signature"]), digest(payload).encode()
    )
    return payload


def verify(root, plan, vm2, worker):
    batch = unpack(trial.read(root / "batch.json"), vm2)
    require(
        batch["plan"] == plan
        and batch["protocol"] == trial.LIMITS
        and batch["worker"] == worker
        and batch["runner"] == digest(Path(trial.__file__).read_text())
    )
    expected = {(0, False), (1, False), (1, True), (2, False), (2, True)}
    matrix = defaultdict(list)
    ledger = root / "ledger"
    jobs = batch["jobs"]
    ids = {digest(job) for job in jobs}
    require(
        len(ids) == len(jobs) == 50 and {p.stem for p in ledger.glob("*.json")} == ids
    )
    usage = Counter()
    attempts = last = failed = records = 0
    reservations = set()
    for job in jobs:
        require(job["model"] == trial.MODEL and job["release"] == vm1.release())
        matrix[digest(job["case"])].append((job["passes"], bool(job["topics"])))
        ref = digest(job)
        p = unpack(trial.read(ledger / (ref + ".json")), worker)
        result = p["result"]
        require(
            p["plan"] == plan
            and result["job"] == ref
            and result["order_rights"] is False
        )
        vm1.replay(job, result)
        n = result["attempts"]
        require(len(p["calls"]) == len(result["trace"]) == n <= job["passes"])
        if result["status"] == "complete":
            require(n == job["passes"])
        else:
            failed += 1
        for i, call in enumerate(p["calls"]):
            reserve = ledger / f"{ref}.{i}.reserve"
            reservations.add(reserve)
            require(trial.read(reserve) == {"plan": plan, "start": call["start"]})
            require(last <= call["start"] < call["end"])
            last = call["end"]
            attempts += 1
            if call.get("usage"):
                counters = call["usage"]
                require(all(type(v) is int and v >= 0 for v in counters.values()))
                require(
                    counters["input_tokens"] >= counters.get("cached_input_tokens", 0)
                    and counters["output_tokens"] > 0
                )
                usage.update(counters)
                records += 1
            if "error" in call:
                require(result["status"] == "failed")
    require(
        len(matrix) == 10
        and all(len(v) == 5 and set(v) == expected for v in matrix.values())
    )
    require(
        attempts <= trial.LIMITS["calls"]
        and reservations == set(ledger.glob("*.reserve"))
    )
    return {
        "plan": plan,
        "jobs": len(ids),
        "calls": attempts,
        "failed": failed,
        "usage_records": records,
        "tokens": dict(usage),
    }


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    summary = verify(
        root,
        sys.argv[2],
        trial.read(root / "peer.json"),
        trial.read(root / "worker.json"),
    )
    if (root / "report.json").exists():
        report = unpack(
            trial.read(root / "report.json"), trial.read(root / "peer.json")
        )
        require(
            report["commitment"] == summary["plan"]
            and all(
                summary[k] == report[k] for k in ("calls", "usage_records", "tokens")
            )
        )
    print(json.dumps(summary))
