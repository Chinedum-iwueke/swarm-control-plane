"""VM2 offline verification of an already sealed Q02D/Q03 study. Never invoke Codex."""

import sys
from collections import defaultdict
from datetime import date
from fractions import Fraction
from math import ceil, floor

from arm_risk_blind_exam import DAY, audit, digest, evaluate, read, require, windows
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def check_key(case, documents, key):
    """Independent lot enumeration and effective-date check."""
    cutoff = date.fromisoformat(case["as_of"])
    active = {}
    for name, value in documents.items():
        doc = value["body"]
        require(all(doc[k] == v for k, v in value["index"].items() if k != "type"))
        if (
            doc["signed"] is True
            and date.fromisoformat(doc["from"])
            <= cutoff
            < date.fromisoformat(doc["until"])
            and (doc["desk"], doc["product"], doc["side"])
            == (case["desk"], case["product"], case["side"])
        ):
            active[name] = doc
    require(
        set(key["required"]) == set(active)
        and key["citation"] == (next(iter(active)) if len(active) == 1 else "none")
    )
    loss = case["founder_loss"]
    cost = case["cost_bp"]
    ceiling = 0
    if len(active) == 1 and cost is not None:
        rule = next(iter(active.values()))
        for amount in range(case["gross"], 0, -1):
            if amount % case["step"] == 0 and amount >= case["minimum"]:
                stress = ceil(Fraction(amount * (rule["shock_bp"] + cost), 10000))
                if stress <= loss and stress <= rule["loss"]:
                    ceiling = amount
                    break
        reason = "capacity" if ceiling else "minimum"
    else:
        reason = "conflict" if len(active) > 1 else "missing"
    require(
        key["cents"] == ceiling
        and key["basis"] == reason
        and key["action"] == ("allocate" if ceiling else "abstain")
    )


def history_key(job, stage, archive):
    """Reconstruct every visible value from completed bars, excluding the target day."""
    cutoff = job["cutoff"]
    days = job["public"]["days"]
    length = len(days)
    require(
        (stage == 0 and length == 10)
        or (stage == 1 and length == 11)
        or (stage == 2 and 12 <= length <= 18)
    )
    bars = {r[0]: r for r in archive["bars"]}
    prior = bars[cutoff - (length + 1) * DAY][4]
    for n, day in enumerate(days):
        row = bars[cutoff - (length - n) * DAY]
        require(row[0] + DAY <= cutoff)
        require(
            day
            == {
                k: floor(Fraction(10000 * (v - prior), prior))
                for k, v in zip(("high", "low", "close"), row[2:], strict=True)
            }
        )
        if stage == 2 and 11 <= n < length - 1:
            require(day["low"] <= -200 or day["close"] < 0)
        prior = row[4]
    if stage == 2 and length < 18:
        require(days[-1]["low"] > -200 and days[-1]["close"] >= 0)
    require(
        job["loss"] == max(0, ceil(Fraction((prior - bars[cutoff][3]) * 10000, prior)))
    )
    return cutoff - (length - 10) * DAY


def inspect_plan(plan, archive):
    pairs = defaultdict(dict)
    starts = defaultdict(set)
    nonces = set()
    for stage, batch in enumerate(plan["rounds"]):
        require(len(batch) == [16, 4, 4][stage])
        for job in batch:
            task = job["public"]
            require(task["nonce"] not in nonces)
            nonces.add(task["nonce"])
            if task["kind"] == "history":
                require(set(task) == {"kind", "nonce", "days"})
                starts[job["window"]].add(history_key(job, stage, archive))
            else:
                require(
                    stage == 0 and set(task) == {"kind", "nonce", "library", "case"}
                )
                pairs[job["pair"]][job["arm"]] = job
    require(
        len(nonces) == 24
        and len(pairs) == 6
        and len(starts) == 4
        and all(len(s) == 1 for s in starts.values())
    )
    require(
        {next(iter(s)) for s in starts.values()}
        == {window[11][0] for window in windows(archive)}
    )
    for pair in pairs.values():
        tools, search = pair["tools"], pair["search"]
        require(
            tools["key"] == search["key"]
            and tools["public"]["case"] == search["public"]["case"]
            and tools["public"]["library"] == {}
            and len(search["public"]["library"]) == 8
        )
        check_key(search["public"]["case"], search["public"]["library"], search["key"])


def authenticated(path, key):
    packet = read(path)
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
        bytes.fromhex(packet["signature"]), digest(packet["payload"]).encode()
    )
    return packet["payload"]


def verify_study(pin, worker, grader):
    plan = read("sealed.json")
    require(
        pin == digest(plan)
        and plan["worker"] == worker
        and plan["grader"] == grader
        and grader != worker
    )
    inspect_plan(plan, read("archive.json"))
    for i, batch in enumerate(plan["rounds"]):
        public = authenticated(f"batch-{i}.json", grader)
        require(
            public
            == {
                "plan": pin,
                "round": i,
                "rules": plan["rules"],
                "worker": worker,
                "release": plan["release"],
                "jobs": [j["public"] for j in batch],
            }
        )
    results = audit(plan, 2)
    report = authenticated("report.json", grader)
    require(
        report
        == evaluate(results)
        | {
            "plan": pin,
            "ledger": digest(results),
            "rules": plan["rules"],
            "archive": plan["archive"],
        }
    )
    print(
        "Verified frozen inputs, timeline, lot enumeration, signed ledger and report",
        digest(report),
    )


if __name__ == "__main__":
    verify_study(*sys.argv[1:])
