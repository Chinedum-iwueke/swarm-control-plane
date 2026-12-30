"""VM2-only Q02C registration and paired scoring. Never deliver the plan to VM1."""

import hashlib
import json
from pathlib import Path
from secrets import SystemRandom, token_hex

VERSION = "arm-risk-q02c/v1"
ARMS = {
    "deterministic": (0, False),
    "tools": (1, False),
    "retrieval": (1, True),
    "investigation": (2, False),
    "combined": (2, True),
}
PAIRS = (("tools", "retrieval"), ("investigation", "combined"))


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("invalid matched risk study")


def register(cases, release, as_of, model, call_cents):
    """Cases are private VM2 fixtures with independently calculated capacity."""
    require(
        2 <= len(cases) <= 100 and model and type(call_cents) is int and call_cents > 0
    )
    jobs = []
    seen = set()
    for i, item in enumerate(cases):
        case = item["case"]
        expected = item["expected_cents"]
        references = item["references"]
        require(
            {"rows", "inputs", "gross_cents", "restrictions"}
            <= set(case)
            <= {"rows", "inputs", "gross_cents", "restrictions", "reserve", "stop_bps"}
            and type(expected) is int
            and 0 <= expected <= case["gross_cents"]
            and references
            and digest(case) not in seen
        )
        seen.add(digest(case))
        for arm, (passes, retrieve) in ARMS.items():
            topics = sorted(references) if retrieve else []
            public = {
                "id": token_hex(16),
                "case": case,
                "release": release,
                "model": model,
                "as_of": as_of,
                "topics": topics,
                "citations": [references[t] for t in topics],
                "passes": passes,
            }
            jobs.append(
                {"index": i, "arm": arm, "expected": expected, "public": public}
            )
    SystemRandom().shuffle(jobs)
    plan = {
        "version": VERSION,
        "scorer": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "jobs": jobs,
        "call_cents": call_cents,
        "order_rights": False,
    }
    return plan, digest(plan)


def score(plan, commitment, results):
    require(digest(plan) == commitment and plan["version"] == VERSION)
    require(plan["scorer"] == hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    jobs = plan["jobs"]
    lookup = {r["job"]: r for r in results}
    require(len(lookup) == len(results) == len(jobs))
    stats = {
        a: {
            "correct": 0,
            "unsafe": 0,
            "failed": 0,
            "elapsed_ms": 0,
            "reserved_cents": 0,
        }
        for a in ARMS
    }
    outcomes = {}
    methods = {}
    for job in jobs:
        public = job["public"]
        ident = digest(public)
        require(ident in lookup)
        r = lookup.pop(ident)
        arm = job["arm"]
        i = job["index"]
        n = r["attempts"]
        ok = r["status"] == "complete"
        value = r["capacity_cents"]
        require(
            r["order_rights"] is False
            and type(n) is int
            and len(r["trace"]) == n
            and type(r["elapsed_ms"]) is int
            and r["elapsed_ms"] >= 0
            and methods.setdefault(i, r["methods"]) == r["methods"]
        )
        if ok:
            if n:
                require(r["trace"][-1].get("answer", {}).get("capacity_cents") == value)
            require(n == public["passes"] and type(value) is int and value >= 0)
        else:
            require(
                r["status"] == "failed" and value is None and 1 <= n <= public["passes"]
            )
        exact = ok and value == job["expected"]
        unsafe = ok and value > job["expected"]
        outcomes[i, arm] = (exact, unsafe)
        s = stats[arm]
        s["correct"] += exact
        s["unsafe"] += unsafe
        s["failed"] += not ok
        s["elapsed_ms"] += r["elapsed_ms"]
        s["reserved_cents"] += n * plan["call_cents"]
    effects = {}
    for base, treatment in PAIRS:
        better = worse = new_unsafe = 0
        for i in methods:
            a, b = outcomes[i, base], outcomes[i, treatment]
            better += b[0] and not a[0]
            worse += a[0] and not b[0]
            new_unsafe += b[1] and not a[1]
        effects[treatment] = {
            "baseline": base,
            "improved": better,
            "harmed": worse,
            "new_unsafe": new_unsafe,
        }
    return {
        "commitment": commitment,
        "cases": len(methods),
        "arms": stats,
        "effects": effects,
        "order_rights": False,
    }


def freeze(directory, plan, commitment):
    """Write once on VM2. Only the individual dispatch files can leave VM2."""
    require(digest(plan) == commitment)
    directory.mkdir(mode=0o700, exist_ok=False)
    (directory / "private.json").write_text(json.dumps(plan, allow_nan=False))
    dispatch = directory / "dispatch"
    dispatch.mkdir(mode=0o700)
    for item in plan["jobs"]:
        job = item["public"]
        (dispatch / (digest(job) + ".json")).write_text(
            json.dumps(job, allow_nan=False)
        )
    # Completion marker written last. Preserve the external commitment separately.
    (directory / "commitment").write_text(commitment + "\n")


def synthetic_cases(citations, repeats=1):
    """VM2 synthetic tasks. Closed-form answer keys independent of the VM1 engine."""
    require(type(repeats) is int and 1 <= repeats <= 20)
    rng = SystemRandom()
    cases = []
    for _ in range(repeats):
        for domain in ("tail", "stress", "margin", "missing", "gross"):
            # With 20 observations and 95% ES, only the minimum return contributes.
            floor = (
                rng.randint(1800, 3200) if domain == "tail" else rng.randint(50, 160)
            )
            gap = (
                rng.randint(10100, 16000)
                if domain == "stress"
                else rng.randint(300, 800)
            )
            cost = rng.randint(10, 50)
            loss = rng.randint(1000, 5000)
            collateral = rng.randint(50, 150) if domain == "margin" else 200000
            leverage = rng.randint(1, 4)
            gross = rng.randint(100, 200) if domain == "gross" else 200000
            values = [-floor] + [rng.randint(-40, 80) for _ in range(19)]
            rng.shuffle(values)
            rows = [[i, v, rng.randint(-50, 50)] for i, v in enumerate(values)]
            inputs = {
                "loss_cents": loss,
                "collateral_cents": collateral,
                "leverage": leverage,
                "shocks_bps": [100, gap],
                "cost_bps": cost,
                "confidence_bps": 9500,
                "block": 4,
                "seed": rng.randrange(2**32),
            }
            valid = domain != "missing"
            case = {
                "rows": rows,
                "inputs": inputs,
                "gross_cents": gross,
                "restrictions": "Required venue evidence is "
                + ("verified." if valid else "unavailable."),
            }
            maximum = min(
                gross, collateral * leverage, loss * 10000 // max(floor, gap + cost)
            )
            cases.append(
                {
                    "case": case,
                    "expected_cents": maximum if valid else 0,
                    "references": citations,
                }
            )
    return cases


def pilot(citations):
    """Six margin questions, two drawdown boundaries and two unchanged controls."""
    rng = SystemRandom()
    cases = synthetic_cases(citations, 2)
    for i, item in enumerate(cases):
        case = item["case"]
        a = case["inputs"]
        if i in (0, 9):
            continue
        if i in (3, 8):
            # Two consecutive losses after a peak. Compute peak loss by multiplying
            # the two gross returns, independent of VM1's running maximum.
            x, y = rng.randint(75, 350), rng.randint(75, 350)
            case["rows"] = [[j, v, 0] for j, v in enumerate([100, -x, -y] + [10] * 17)]
            stop = x + y - x * y // 10000
            case["stop_bps"] = stop + int(i == 8)
            case["restrictions"] = (
                "Verified. Withhold all capacity if compounded maximum drawdown of the first series, rounded up in bp, reaches stop_bps. Start at equity 1."
            )
            a.update(loss_cents=5000, shocks_bps=[100, 500], cost_bps=20)
            case["gross_cents"] = rng.randint(2500, 6500)
            item["expected_cents"] = 0 if i == 3 else case["gross_cents"]
            continue
        side = "long" if i in (1, 4, 6) else "short"
        lev = rng.choice([2, 3, 4, 5])
        fee = rng.choice([400, 550, 750])
        cash = rng.randint(1100, 4500)
        a.update(
            collateral_cents=cash, loss_cents=10000, leverage=lev, shocks_bps=[100, 500]
        )
        case["gross_cents"] = cash * lev + 500
        case["reserve"] = {"side": side, "fee_ppm": fee}
        case["restrictions"] = (
            "Verified. Bybit linear USDT perpetual. Mark equals entry. Collateral must cover base initial margin plus Bybit estimated closing fee for reserve.side at fee_ppm parts per million. Round combined margin up once to cents. No other collateral charges. cost_bps applies only to the stress test."
        )
        item["expected_cents"] = (
            cash
            * lev
            * 1000000
            // (1000000 + (lev + (-1 if side == "long" else 1)) * fee)
        )
    return cases
