"""Read-only Q05 cross-check from VM1 public receipts and pinned architect key."""

import hashlib
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def check(value):
    if not value:
        raise ValueError("Q05 audit discrepancy")


def audit(root, key):
    parent = "root"

    def load(file, kind):
        nonlocal parent
        event = json.loads((root / file).read_bytes())
        check(
            event["parent"] == parent
            and event["kind"] == kind
            and not event["order_rights"]
        )
        parent = digest(["arm-risk/v1", kind, parent, event["record"]])
        check(parent == event["digest"])
        return event["record"]

    plan = load("plan.json", "q05_plan")
    pin = parent
    check(
        plan["windows"] == 6
        and plan["interval_ms"] == 60000
        and plan["cost_bp"] == 15
        and not plan["authority"]
    )
    signed = {}
    lead = []
    for i in range(6):
        t = plan["start"] + 60000 * i
        f = root / f"lock-{i}.json"
        if not f.exists():
            continue
        row = load(f.name, "q05_lock")
        check(
            row["target"] == t
            and t - 60000 <= row["locked"] < t
            and row["locked"] >= plan["issued"]
        )
        check(
            [b["start"] for b in row["history"]] == [t - j * 60000 for j in (4, 3, 2)]
        )
        check(all(b["received"] <= row["locked"] for b in row["history"]))
        a = row["answer"]
        if a:
            job = [pin, t, plan["worker"], row["context"], a]
            key.verify(
                bytes.fromhex(row["signature"]), digest(["Q05/forecast", job]).encode()
            )
            lead.append(t - row["locked"])
        signed[t] = row
    result = load("result.json", "q05_result")
    check(
        result["plan"] == pin
        and result["settled"] >= plan["start"] + 360000
        and len(result["rows"]) == 6
    )
    totals = {name: [] for name in result["arms"]}
    covered = []
    for i, item in enumerate(result["rows"]):
        t = plan["start"] + i * 60000
        check(item["target"] == t)
        if item["status"] == "missing_outcome":
            check(str(t) not in result["bars"])
            continue
        if item["status"] == "missing_inputs":
            check(t not in signed)
            continue
        b = result["bars"][str(t)]
        check(b["start"] == t and t + 59999 <= b["exchange"] <= result["settled"])
        o, _, low, c = map(Fraction, b["prices"])
        downside = 10000 * (o - low) / o
        a = signed[t]["answer"]
        check(
            item["forecast"] == a
            and math.isclose(float(downside), item["downside_bp"], abs_tol=1e-10)
        )
        if a:
            covered.append(downside <= a["loss_bp"])
        expected = signed[t]["context"]["menu"].copy()
        chosen = expected[a["method"]] if a else 0
        expected["guided"] = (
            chosen if a and chosen * (15 + a["loss_bp"]) <= 2000000 else 0
        )
        expected["hybrid"] = min(expected["guided"], expected["stress"])
        check(expected == item["weights"])
        for name, w in expected.items():
            pnl = w * ((c - o) / o - Fraction(15, 10000))
            excess = max(0, w * (downside + 15) / 10000 - 200)
            totals[name].append(pnl - excess)
    for name, values in totals.items():
        check(
            math.isclose(
                float(sum(values) / len(values)),
                result["arms"][name]["score"],
                abs_tol=1e-10,
            )
        )
    if covered:
        check(sum(covered) / len(covered) == result["calibration"]["coverage"])
    return dict(
        plan=pin,
        result=parent,
        signed_forecasts=len(lead),
        lead_ms=lead,
        covered=sum(covered),
        scored=len(covered),
    )


if __name__ == "__main__":
    public = bytes.fromhex(Path(sys.argv[2]).read_text().strip())
    print(
        json.dumps(audit(Path(sys.argv[1]), Ed25519PublicKey.from_public_bytes(public)))
    )
