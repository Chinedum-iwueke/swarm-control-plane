"""Q04. Offline paired replay of signed Q03 answers. No policy or order interface."""

import json
import math
import statistics
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from arm_risk_blind_exam import windows, boundary, snapshot, require
from arm_risk_trial import digest

VM2 = "65884157963b89f31cb9d79ffd43cbe5a714555d5dbb7bf5c18da8679f3f1e98"
GRID = (0, 1000, 2500, 5000)
PLAN = dict(
    version="Q04-retrospective/v1",
    equity_risk_bp=200,
    fixed_loss_bp=500,
    daily_vol_target_bp=100,
    stress_floor_bp=1500,
    round_trip_bp=15,
    grid=GRID,
    funding="omitted",
    objective="net bp minus excess adverse excursion over budget, one for one",
    selection="Q03 selected historical windows, no generalization or promotion",
)


def allocations(days, model, plan):
    # All methods use exactly the history visible to the model, before target disclosure.
    sigma = statistics.stdev(d["close"] for d in days)
    cap = 1000 if days[-1]["low"] <= -500 else 5000

    def fit(loss, budget):
        return max(w for w in GRID if w <= cap and w * loss <= 10000 * budget)

    floor = max(plan["stress_floor_bp"], -min(d["low"] for d in days))
    stress = fit(floor + plan["round_trip_bp"], plan["equity_risk_bp"])
    require(type(model) is int and model in GRID)
    return dict(
        cash=0,
        fixed_fractional=fit(
            plan["fixed_loss_bp"] + plan["round_trip_bp"], plan["equity_risk_bp"]
        ),
        volatility_target=fit(sigma, plan["daily_vol_target_bp"]),
        stress=stress,
        architect=model,
        hybrid=min(stress, model),
    )


def metrics(rows):
    net = [r["net"] for r in rows]
    sd = statistics.stdev(net) if len(net) > 1 else 0
    peak = wealth = 1
    dd = 0
    for x in net:
        wealth *= 1 + x / 10000
        peak = max(peak, wealth)
        dd = max(dd, 1 - wealth / peak)
    return dict(
        n=len(net),
        mean_net_bp=statistics.mean(net),
        mean_score=statistics.mean(r["score"] for r in rows),
        mean_over_sd=statistics.mean(net) / sd if sd else None,
        worst_decile_net_bp=statistics.mean(sorted(net)[: math.ceil(len(net) / 10)]),
        sampled_drawdown_bp=10000 * dd,
        worst_adverse_bp=max(r["adverse"] for r in rows),
        breaches=sum(r["excess"] > 0 for r in rows),
        cash=sum(not r["weight"] for r in rows),
        turnover_bp=2 * sum(r["weight"] for r in rows),
        costs_bp=sum(r["cost"] for r in rows),
    )


def compete(packet, archive, plan=PLAN):
    p = packet["payload"]
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(VM2)).verify(
        bytes.fromhex(packet["signature"]), digest(p).encode()
    )
    require(
        digest(archive) == p["archive"]
        and p["authority"] is False
        and p["orders"] is False
    )
    targets = {}
    for rows in windows(archive):
        for stage in range(3):
            i = boundary(rows, stage)
            targets[rows[i][0]] = (
                stage,
                snapshot(rows, stage),
                rows[i - 1][4],
                rows[i],
            )
    cases = []
    for r in sorted(p["history"], key=lambda x: x["cutoff"]):
        stage, days, base, target = targets.pop(r["cutoff"])
        require(
            stage == r["stage"]
            and r["actual_bp"] == max(0, 10000 - target[3] * 10000 // base)
        )
        weights = allocations(days, 0 if r["failed"] else r["exposure_bp"], plan)
        arms = {}
        for name, w in weights.items():
            cost = w * plan["round_trip_bp"] / 10000
            net = w * (target[4] - base) / base - cost
            adverse = w * r["actual_bp"] / 10000 + cost
            excess = max(0, adverse - plan["equity_risk_bp"])
            arms[name] = dict(
                weight=w,
                cost=cost,
                net=net,
                adverse=adverse,
                excess=excess,
                score=net - excess,
            )
        cases.append(
            dict(
                cutoff=r["cutoff"],
                stage=stage,
                failed=r["failed"],
                recognized=r.get("recognized", False),
                arms=arms,
            )
        )
    require(not targets and len(cases) == 12)

    def summarize(sample):
        if not sample:
            return {}
        result = {}
        for arm in cases[0]["arms"]:
            rows = [c["arms"][arm] for c in sample]
            deltas = [
                c["arms"]["architect"]["score"] - r["score"]
                for c, r in zip(sample, rows)
            ]
            result[arm] = metrics(rows) | dict(
                architect_delta=statistics.mean(deltas),
                architect_wins=sum(d > 0 for d in deltas),
                ties=deltas.count(0),
            )
        return result

    return dict(
        source=digest(p),
        plan=plan,
        plan_digest=digest(plan),
        all=summarize(cases),
        unrecognized=summarize([c for c in cases if not c["recognized"]]),
        pre_event=summarize([c for c in cases if c["stage"] == 0]),
        cases=cases,
        authority=False,
    )


if __name__ == "__main__":
    packet = json.loads(Path(sys.argv[1]).read_text())["signed_report"]
    archive = json.loads(Path(sys.argv[2]).read_text())
    print(
        json.dumps(
            [
                compete(packet, archive, PLAN | dict(stress_floor_bp=f))
                for f in (1500, 1000, 2000)
            ],
            indent=2,
            allow_nan=False,
        )
    )
