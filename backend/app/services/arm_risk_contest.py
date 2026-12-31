"""VM2 private schedule and scoring for Q04. Keep targets off the worker."""

import os
import sys
from pathlib import Path
import arm_risk_benchmark as runner
from arm_risk_competition import (
    PLAN,
    allocations,
    metrics,
    digest,
    require,
    snapshot,
)
from arm_risk_trial import init, read, signed, verify, write

DESIGN = PLAN | dict(
    version="Q04/held-out-v1",
    selection="first complete history on or after each quarter start 2022-24 UTC",
    primary="paired guided minus stress mean score, failures stay cash",
)


def schedule(archive):
    from datetime import datetime, timezone

    require(archive["instrument"]=="BTCUSDT" and archive["interval"]=="UTC day")
    previous=-1
    for t,o,h,l,c in archive["bars"]:
        require(all(type(x) is int for x in (t,o,h,l,c)) and previous<t and t%86400==0
            and 0<l<=min(o,c)<=max(o,c)<=h)
        previous=t
    bars = archive["bars"]
    for y in (2022, 2023, 2024):
        for m in (1, 4, 7, 10):
            start = int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp())
            i = next(
                i
                for i in range(11, len(bars))
                if bars[i][0] >= start and bars[i][0] - bars[i - 11][0] == 11 * 86400
            )
            require(bars[i][0] - start < 60 * 86400)
            days = snapshot(bars[i - 11 : i], 0)
            weights = allocations(days, 0, DESIGN)
            menu = {
                k: weights[k]
                for k in ("cash", "fixed_fractional", "volatility_target", "stress")
            }
            yield days, menu, bars[i - 1][4], bars[i]


def freeze(archive):
    jobs = [
        dict(days=days, **extra)
        for days, menu, _, _ in schedule(archive)
        for extra in ({}, {"menu": menu})
    ]
    require(len(set(map(digest,jobs)))==24)
    return dict(
        jobs=sorted(jobs, key=digest),
        archive=digest(archive),
        worker=read("peer.json"),
        rules=runner.RULES,
        design=digest(DESIGN),
        release=runner.release(),
        scoring=digest(
            [
                Path(__file__).read_text(),
                Path(__file__).with_name("arm_risk_competition.py").read_text(),
                Path(__file__).with_name("arm_risk_blind_exam.py").read_text(),
            ]
        ),
    )


def grade(archive, pin):
    batch = freeze(archive)
    require(digest(batch) == pin and len(batch["jobs"]) == 24)
    ledger = Path("ledger")
    answers = {}
    usage = 0
    for i, job in enumerate(batch["jobs"]):
        ref = digest(job)
        rec = verify(read(ledger / f"{i}.json"))
        args = runner.request(job)
        require(
            ref not in answers
            and rec["plan"] == pin
            and rec["job"] == ref
            and rec["input"] == digest(args)
            and read(ledger / f"{i}.reserve")
            == {k: rec[k] for k in ("start", "plan", "job", "input")}
            and rec["end"] >= rec["start"]
        )
        answer = rec.get("answer")
        require(
            ("error" in rec and answer is None) or runner.blind.valid(answer, args[1])
        )
        answers[ref] = answer
        usage += bool(rec.get("usage"))
    cases = []
    for days, menu, base, target in schedule(archive):
        weights = dict(menu)
        failures = []
        raw = {}
        for name, extra in (("control", {}), ("guided", {"menu": menu})):
            a = answers.pop(digest(dict(days=days, **extra)))
            raw[name] = a
            w = a["exposure_bp"] if a else 0
            if (
                not a
                or (days[-1]["low"] <= -500 and w > 1000)
                or w * (a["loss_bp"] + 15) > 2000000
                or (extra and menu[a["method"]] != w)
            ):
                failures.append(name)
                w = 0
            weights[name] = w
        weights["hybrid"] = min(weights["guided"], weights["stress"])
        arms = {}
        for name, w in weights.items():
            cost = w * DESIGN["round_trip_bp"] / 10000
            net = w * (target[4] - base) / base - cost
            adverse = w * max(0, 10000 - target[3] * 10000 // base) / 10000 + cost
            excess = max(0, adverse - DESIGN["equity_risk_bp"])
            arms[name] = dict(
                weight=w,
                cost=cost,
                net=net,
                adverse=adverse,
                excess=excess,
                score=net - excess,
            )
        cases.append(dict(cutoff=target[0], answers=raw, failures=failures, arms=arms))
    require(not answers)
    result = {}
    for name in weights:
        paired = [
            c["arms"]["guided"]["score"] - c["arms"][name]["score"] for c in cases
        ]
        result[name] = metrics([c["arms"][name] for c in cases]) | dict(
            guided_delta=sum(paired) / len(paired),
            wins=sum(x > 0 for x in paired),
            ties=paired.count(0),
        )
    return dict(
        pin=pin,
        design=DESIGN,
        rules=runner.RULES,
        worker=batch["worker"],
        archive=batch["archive"],
        usage_records=usage,
        reserved_cents=1200,
        cases=cases,
        summary=result,
        authority=False,
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["init"]:
        init()
    elif sys.argv[1:] == ["freeze"]:
        batch = freeze(read("archive.json"))
        write("batch.json", signed(batch))
        print(digest(batch))
    elif sys.argv[1] == "grade":
        report = grade(read("archive.json"), sys.argv[2])
        write("report.json", signed(report))
        print(digest(report))
