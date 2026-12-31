"""Q05 VM2. Forward-only minute shadow experiment. No order or activation client."""

import hmac
import json
import math
import statistics
import sys
from decimal import Decimal
from pathlib import Path

from app.api.routes import arm_a, arm_risk as registry, arm_risk_exam
from app.services.quantitative_receipt import _digest

MINUTE = 60000
PLAN = dict(
    protocol="Q05/v1",
    instrument="BTCUSDT",
    product="linear",
    source="VPS1",
    windows=6,
    history=3,
    interval_ms=MINUTE,
    cost_bp=15,
    budget_bp=200,
    quantile_bp=9000,
    grid=[0, 1000, 2500, 5000],
    fixed_move_bp=500,
    stress_bp=1500,
    volatility_target_bp=100,
    model="gpt-6.3-astra",
    authority=False,
    orders=False,
    call_cents=50,
    primary="guided minus stress mean net bp less excess adverse bp; missing calls cash, missing outcomes unscored",
)


def require(ok):
    if not ok:
        raise ValueError("invalid prospective evidence")


def bar(row, start):
    require(
        row["symbol"] == "BTCUSDT"
        and row["start"] == start
        and row["end"] == start + MINUTE - 1
        and row["end"] <= row["exchange"] <= row["end"] + 10000
        and -1500 <= row["received"] - row["exchange"] <= 10000
    )
    o, h, l, c = map(Decimal, row["prices"])
    require(0 < l <= min(o, c) <= max(o, c) <= h < 1000000000)
    return [int(10000 * (p / o - 1)) for p in (h, l, c)]


def inputs(history, target):
    require(len(history) == PLAN["history"])
    moves = [bar(row, target - (4 - i) * MINUTE) for i, row in enumerate(history)]
    # Leave an entire minute for the model and VM2 precommit.
    sigma = statistics.stdev(r[2] for r in moves)

    def weight(rate, budget):
        return max(w for w in PLAN["grid"] if w * rate <= budget * 10000)

    menu = dict(
        cash=0,
        fixed=weight(515, 200),
        volatility=weight(sigma, 100),
        stress=weight(max(1500, -min(r[1] for r in moves)) + 15, 200),
    )
    return dict(moves=moves, menu=menu)


def validate_answer(context, answer):
    require(
        set(answer) == {"method", "loss_bp"}
        and answer["method"] in context["menu"]
        and type(answer["loss_bp"]) == int
        and 0 <= answer["loss_bp"] <= 10000
    )


def summarize(plan, records, bars):
    arms = {
        k: [] for k in ["cash", "fixed", "volatility", "stress", "guided", "hybrid"]
    }
    errors = []
    rows = []
    for i in range(plan["windows"]):
        t = plan["start"] + i * MINUTE
        record = records.get(t)
        if record:
            require(record["locked"] < t and record["target"] == t)
        if str(t) not in bars:
            rows.append(dict(target=t, status="missing_outcome"))
            continue
        row = bars[str(t)]
        bar(row, t)
        o, _, low, c = map(Decimal, row["prices"])
        downside = float(10000 * (1 - low / o))
        ret = float(10000 * (c / o - 1))
        context = record["context"] if record else None
        answer = record["answer"] if record else None
        if not context:
            rows.append(dict(target=t, status="missing_inputs"))
            continue
        weights = dict(context["menu"])
        chosen = weights[answer["method"]] if answer else 0
        veto = bool(answer and chosen * (answer["loss_bp"] + 15) > 2000000)
        weights["guided"] = 0 if veto else chosen
        weights["hybrid"] = min(weights["guided"], weights["stress"])
        if answer:
            errors.append(downside - answer["loss_bp"])
        rows.append(
            dict(
                target=t,
                status="veto" if veto else "forecast" if answer else "missed",
                downside_bp=downside,
                return_bp=ret,
                weights=weights,
                forecast=answer,
            )
        )
        for k, w in weights.items():
            net = w * (ret - 15) / 10000
            adverse = w * (downside + 15) / 10000
            arms[k].append((w, net, adverse, net - max(0, adverse - 200)))
    result = {}
    for name, obs in arms.items():
        if not obs:
            continue
        peak = wealth = 1
        dd = 0
        for _, net, _, _ in obs:
            wealth *= 1 + net / 10000
            peak = max(peak, wealth)
            dd = max(dd, 1 - wealth / peak)
        exposure = sum(r[0] for r in obs)
        pnl = sum(r[1] for r in obs)
        result[name] = dict(
            n=len(obs),
            mean_net_bp=pnl / len(obs),
            score=statistics.mean(r[3] for r in obs),
            max_drawdown_bp=10000 * dd,
            adverse_breaches=sum(r[2] > 200 for r in obs),
            cash=sum(r[0] == 0 for r in obs),
            mean_weight_bp=exposure / len(obs),
            net_per_unit_exposure_bp=10000 * pnl / exposure if exposure else None,
        )
    n = len(errors)
    calibration = None
    if n:
        p = sum(x <= 0 for x in errors) / n
        z = 1.96
        mid = (p + z * z / (2 * n)) / (1 + z * z / n)
        width = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        calibration = dict(
            n=n,
            coverage=p,
            nominal=0.9,
            wilson95_descriptive=[max(0, mid - width), min(1, mid + width)],
            mae_bp=statistics.mean(map(abs, errors)),
            pinball_bp=statistics.mean(max(0.9 * x, -0.1 * x) for x in errors),
        )
    return dict(
        rows=rows,
        arms=result,
        calibration=calibration,
        locked_answers=sum(bool(v["answer"]) for v in records.values()),
        expected=plan["windows"],
        authority=False,
        orders=False,
        primary_delta=result["guided"]["score"] - result["stress"]["score"]
        if result
        else None,
    )


def verify_bars(rows):
    for row in rows:
        fields = dict(row)
        proof = fields.pop("proof")
        require(
            hmac.compare_digest(
                proof,
                arm_a.signature("ARM_A_SIGNING_KEY_FILE", "Q05/bar:" + _digest(fields)),
            )
        )


def event(db, command, data):
    registry.locked(db)
    now = registry.now()
    if command == "plan":
        grade = registry.load(db, data["grade"], "q01_grade")
        candidate = arm_risk_exam.replay(db, grade)["candidate"]
        require(
            grade == registry.head(db, arm_risk_exam.stream())
            and grade.record["score"]["passed"]
            and candidate["model"] == PLAN["model"]
            and data["candidate"] == candidate
        )
        start = (now // MINUTE + 2) * MINUTE
        study = PLAN | dict(
            start=start,
            candidate=candidate,
            qualification=grade.digest,
            worker=data["worker"],
            scorer=_digest(Path(__file__).read_text()),
            issued=now,
        )
        stream = _digest(["Q05", grade.digest, start])
        require(not registry.head(db, stream))
        return registry.append(db, stream, None, "q05_plan", study)
    root = registry.load(db, data["plan"], "q05_plan")
    plan = root.record
    require(plan["scorer"] == _digest(Path(__file__).read_text()))
    prior = registry.head(db, root.stream)
    item = prior
    records = {}
    while item.digest != root.digest:
        e = registry.load(db, item.digest, "q05_lock")
        require(
            e.record["target"] not in records and e.observed_ms < e.record["target"]
        )
        records[e.record["target"]] = e.record
        item = registry.load(db, e.parent)
    if command in ("lock", "prepare"):
        target = data["target"]
        require(
            target in range(plan["start"], plan["start"] + 6 * MINUTE, MINUTE)
            and target - MINUTE <= now < target - 1500
            and target not in records
        )
        require(
            arm_risk_exam.stream()
            and registry.head(db, arm_risk_exam.stream()).digest
            == plan["qualification"]
        )
        proof = data["history"]
        verify_bars(proof)
        context = inputs(proof, target)
        require(all(r["received"] <= now for r in proof))
        if command == "prepare":
            return context
        answer = data["answer"]
        if answer is not None:
            validate_answer(context, answer)
            payload = [root.digest, target, plan["worker"], context, answer]
            registry.verify(
                "proposal", _digest(["Q05/forecast", payload]), data["signature"]
            )
        record = dict(
            target=target,
            context=context,
            history=proof,
            answer=answer,
            signature=data.get("signature"),
            locked=registry.now(),
            authority=False,
        )
        require(record["locked"] < target - 1000)
        return registry.append(db, root.stream, prior, "q05_lock", record)
    require(command == "settle" and now >= plan["start"] + 6 * MINUTE)
    allowed = {str(plan["start"] + i * MINUTE) for i in range(6)}
    require(
        set(data["bars"]) <= allowed
        and (set(data["bars"]) == allowed or now >= plan["start"] + 7 * MINUTE)
    )
    require(all(r["received"] <= now for r in data["bars"].values()))
    verify_bars(data["bars"].values())
    report = summarize(plan, records, data["bars"])
    return registry.append(
        db,
        root.stream,
        prior,
        "q05_result",
        report | dict(bars=data["bars"], plan=root.digest, settled=now),
    )


if __name__ == "__main__":
    from app.db.session import SessionLocal

    if sys.argv[1] == "serve":
        for line in sys.stdin:
            command, data = json.loads(line)
            try:
                with SessionLocal() as db:
                    reply = event(db, command, data)
                print(json.dumps(reply, allow_nan=False), flush=True)
            except Exception as error:
                print(json.dumps({"error": type(error).__name__}), flush=True)
    else:
        with SessionLocal() as db:
            print(
                json.dumps(
                    event(db, sys.argv[1], json.load(sys.stdin)), allow_nan=False
                )
            )
