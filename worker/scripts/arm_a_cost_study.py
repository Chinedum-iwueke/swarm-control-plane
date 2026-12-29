"""Read-only matched sensitivity analysis. Never emits orders or paper fills."""

import argparse
import gzip
import json
import re
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path
from statistics import mean, median

from bt.institutional.arm_a_risk import verify_frame
from bt.institutional.receipt import digest

HORIZONS = (2, 5, 10, 15)
RATES = (D(10), D("5.5"), D(0))
BPS = D(10000)
BOUND = re.compile(
    r"(?:forecast|projected) (?:maximum )?(?:upside|downside|decline) (?:is approximately|reaches only) (\d+(?:\.\d+)?) basis points",
    re.IGNORECASE,
)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_bytes())


def frames(root, key, commit, allowed):
    snapshots = {}
    closes = defaultdict(dict)
    for path in sorted((root / "evidence").glob("*.json.gz")):
        packet = json.loads(gzip.decompress(path.read_bytes()))
        data = verify_frame(packet, key, commit)
        ref = packet["receipt"]["receipt_digest"]
        check(path.name == ref + ".json.gz", "frame filename mismatch")
        snapshots[ref] = {}
        for row in data["rows"]:
            listing = row["listing_id"]
            if (
                listing not in allowed
                or row["stream"] != "subscribed"
                or row["state"] != "fresh"
            ):
                continue
            snapshots[ref][listing] = row["quote"]
            for minute, _, _, _, close in row["bars"]:
                # Require a later exchange minute to exclude unfinished bars.
                if (minute + 1) * 60000 <= row["quote"]["exchange_time"]:
                    prior = closes[listing].setdefault(minute, D(close))
                    check(prior == D(close), "conflicting sampled close")
    return snapshots, closes


def matched(closes, finished_ms, side):
    check(side in ("long", "short"), "unknown side")
    # First sampled minute boundary strictly after finish. No missing-bar interpolation.
    start = finished_ms // 60000
    if any(start + i not in closes for i in range(max(HORIZONS) + 1)):
        return None
    return {
        h: (closes[start + h] / closes[start] - 1) * BPS * (1 if side == "long" else -1)
        for h in HORIZONS
    }


def summarize(rows):
    def stats(sample, h, rate):
        gross = [r["moves"][h] for r in sample]
        net = [m - r["friction"] - 2 * rate for m, r in zip(gross, sample, strict=True)]
        return {
            "above_cost": sum(n > 0 for n in net),
            "either_direction": sum(
                abs(m) > r["friction"] + 2 * rate
                for m, r in zip(gross, sample, strict=True)
            ),
            "mean_bps": round(float(mean(net)), 2),
            "median_bps": round(float(median(net)), 2),
        }

    sample = [r for r in rows if r["moves"] is not None]
    bounds = [r for r in rows if r["bound"] is not None]
    qualifying = [
        r for r in bounds if r["moves"] is not None and r["bound"] > r["friction"] + 11
    ]
    return {
        "quantified_and_matched_above_base": len(qualifying),
        "base_two_minute_followthrough": sum(
            r["moves"][2] > r["friction"] + 11 for r in qualifying
        ),
        "valid": len(rows),
        "quantified": len(bounds),
        "forecast_ceiling_above_cost": {
            str(rate): sum(r["bound"] > r["friction"] + 2 * rate for r in bounds)
            for rate in RATES
        },
        "matched": len(sample),
        "excluded_sequences": [r["sequence"] for r in rows if r["moves"] is None],
        "sensitivity": {
            h: {str(rate): stats(sample, h, rate) for rate in RATES} for h in HORIZONS
        }
        if sample
        else {},
    }


def study(root, canonical, key):
    contract = load(root / "experiment.json")["contract"]
    terms = contract["terms"]
    allowed = {"bybit:linear:" + s for s in terms["bybit_linear_perpetual"]}
    exp = terms["experiment"]
    check(
        exp["timing"]["horizon_seconds"] == 120 and exp["impact_bps"] == 1,
        "expected two-minute baseline and 1 bp impact",
    )
    check(
        digest(load(root / "experiment.json")["environment"])
        == terms["paper_risk"]["environment"],
        "environment mismatch",
    )
    snapshots, closes = frames(root, key, exp["source_commit"], allowed)
    acks = [load(f) for f in (root / "decisions").glob("*/*.ack")]
    check(
        sorted(acks, key=lambda r: r["sequence"]) == canonical
        and len({r["event_id"] for r in canonical}) == len(canonical),
        "journal mismatch",
    )
    rows = []
    for event in canonical:
        check(
            event["mandate"] == digest(contract) and event["kind"] == "finish",
            "mandate mismatch",
        )
        if event["status"] != "journaled":
            continue
        a = event["answer"]
        check(a["action"] == "abstain", "study requires an abstention-only sample")
        listing = a["listing"]
        q = snapshots[event["evidence"][0]][listing]
        check(
            0 <= event["cutoff_ms"] - q["exchange_time"] <= terms["max_quote_age_ms"],
            "stale decision input",
        )
        bid, ask = map(D, (q["view"]["bid"], q["view"]["ask"]))
        spread = (ask - bid) * 2 * BPS / (ask + bid)
        m = BOUND.search(a["why_now"])
        rows.append(
            {
                "sequence": event["sequence"],
                "listing": listing,
                "side": a["opportunity"],
                "friction": spread + 2 * exp["impact_bps"],
                "bound": D(m[1]) if m else None,
                "moves": matched(
                    closes[listing], event["finished_ms"], a["opportunity"]
                ),
            }
        )
    return {
        "mandate": digest(contract),
        "frames": len(snapshots),
        "summary": summarize(rows),
        "observations": rows,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "canonical", "key"):
        p.add_argument(arg, type=Path)
    args = p.parse_args()
    print(
        json.dumps(
            study(args.root, load(args.canonical), args.key.read_bytes().strip()),
            default=str,
            indent=2,
        )
    )
