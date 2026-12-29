"""Reconstruct matched risk proxies from signed public screens. No strategy P&L."""

import argparse
import gzip
import json
import time
from collections import Counter
from decimal import Decimal as D, ROUND_FLOOR
from pathlib import Path

from bt.institutional.arm_a_risk import verify_frame
from bt.institutional.receipt import digest

BTC = "bybit:linear:BTCUSDT"
METHOD = (
    "Retrospective risk proxy only. Equal weight long first fresh gainer and loser vs BTC. "
    "Overlapping 900s +/-5s, skip UTC hour crossings, ask to bid less 5.5bp fee and 1bp impact per side. "
    "No fills, latency or agent returns. Missing exits dropped, possible survival bias."
)


def snapshot(frame, ref):
    at = frame["as_of"]
    rows = {}
    if set(frame["inventory"].values()) == {"ok"}:
        for row in frame["rows"]:
            q = row.get("quote")
            if (
                row["state"] == "fresh"
                and row["stream"] == "subscribed"
                and q
                and 0 <= at - q["exchange_time"] <= 5000
            ):
                v = q["view"]
                bid, ask = D(v["bid"]), D(v["ask"])
                if 0 < bid < ask and min(D(v["bid_size"]), D(v["ask_size"])) > 0:
                    rows[row["listing_id"]] = (bid, ask, row["revision"])
    board = frame.get("discovery") or {"stamp": 0}
    groups = board["groups"] if 0 <= at - board["stamp"] <= 15000 else {}
    picks = [
        next((s for s in groups.get(g, []) if s != BTC and s in rows), None)
        for g in ("gainers", "losers")
    ]
    return at, ref, rows, picks


def build(samples):
    history, pairs = [], []
    skipped = Counter()
    cost = D("0.00065")
    for i, (start, ref, entry, picks) in enumerate(samples):
        if BTC not in entry or None in picks or len(set(picks)) != 2:
            skipped["missing_entry"] += 1
            continue
        end = next((f for f in samples[i + 1 :] if f[0] - start >= 895000), None)
        if not end or end[0] - start > 905000 or (history and end[0] <= history[-1][0]):
            skipped["no_matching_exit_time"] += 1
            continue
        at, close, exit_rows, _ = end
        if start // 3600000 != at // 3600000:
            skipped["funding_boundary"] += 1
            continue
        names = [*picks, BTC]
        if any(s not in exit_rows or entry[s][2] != exit_rows[s][2] for s in names):
            skipped["missing_exit_or_revision"] += 1
            continue
        a, b, bench = [
            10000 * (exit_rows[s][0] * (1 - cost) / (entry[s][1] * (1 + cost)) - 1)
            for s in names
        ]
        history.append(
            [
                at,
                *[
                    int(x.to_integral_value(rounding=ROUND_FLOOR))
                    for x in ((a + b) / 2, bench)
                ],
            ]
        )
        pairs.append([start, at, ref, close, picks])
    return dict(
        method=METHOD,
        inputs=[s[1] for s in samples],
        pairs=pairs,
        history=history,
        skipped=dict(skipped),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--commit", action="append", required=True)
    args = p.parse_args()
    key = args.key.read_bytes().strip()
    samples = []
    for path in sorted(args.archive.glob("*.json.gz")):
        with gzip.open(path) as f:
            packet = json.load(f)
        doc = packet["receipt"]
        if doc["source_commit"] not in args.commit:
            raise ValueError("Unapproved producer revision")
        frame = verify_frame(packet, key, doc["source_commit"])
        if path.name != str(frame["as_of"]) + ".json.gz" or (
            samples and frame["as_of"] <= samples[-1][0]
        ):
            raise ValueError("Invalid archive sequence")
        samples.append(snapshot(frame, doc["receipt_digest"]))
    artifact = build(samples)
    source = dict(
        artifact=digest(artifact),
        history=digest(artifact["history"]),
        benchmark=METHOD,
        horizon_seconds=900,
        available_ms=int(time.time() * 1000),
        unit="net_bps",
    )
    args.output.mkdir(mode=0o700, exist_ok=False)
    for name, data in (
        ("source", source),
        ("history", artifact["history"]),
        ("artifact", artifact),
    ):
        (args.output / (name + ".json")).write_text(json.dumps(data))
    print(
        len(samples), len(artifact["history"]), artifact["skipped"], source["artifact"]
    )


if __name__ == "__main__":
    main()
