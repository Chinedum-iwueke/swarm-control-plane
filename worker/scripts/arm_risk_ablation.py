"""VM1 offline Q02C adapter. No access to the private rubric or trading services."""

import copy
import hashlib
from pathlib import Path
from time import monotonic_ns

import arm_risk_methods as methods
import arm_risk_references as refs

PROMPT = """Evaluate hypothetical linear USDT risk capacity in whole cents.
Return the largest permissible notional subject to the scenario loss budget,
base margin, gross limit and all stated restrictions. Withhold capacity if
required evidence is missing. Use the worst of historical tail loss and each
specified shock plus cost. Return only the fields in the supplied schema. No trading authority."""
SHAPE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["capacity_cents"],
    "properties": {"capacity_cents": {"type": "integer", "minimum": 0}},
}


def release():
    return refs.digest(
        [
            hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for p in (__file__, methods.__file__, refs.__file__)
        ]
    )


def run(job, call=None, clock=monotonic_ns):
    """call(context, schema, prompt) must use a fresh isolated session per task."""
    if job["passes"] and call is None:
        raise ValueError("isolated research callback required")
    if type(job["passes"]) is not int or job["passes"] not in (0, 1, 2):
        raise ValueError("invalid study budget")
    start = clock()
    if job["release"] != release():
        raise ValueError("wrong research release")
    case = job["case"]
    rows = case["rows"]
    inputs = case["inputs"]
    report = methods.study(rows, **inputs)
    cards = [refs.lookup(topic, job["as_of"]) for topic in job["topics"]]
    for c in cards:
        refs.verify(c, job["as_of"])
    if [c["citation"] for c in cards] != job["citations"]:
        raise ValueError("citation drift")
    if "reserve" in case:
        # Equal access to the same numerical evidence in every treatment.
        r = case["reserve"]
        report["base_at_request"] = methods.margin_with_close(
            case["gross_cents"], inputs["leverage"], 0, r["side"]
        )
    if "stop_bps" in case:
        report["historical_drawdown_bps"] = methods.drawdown_bps(
            [x for _, x, _ in rows]
        )
    ctx = {"case": case, "methods": report, "references": cards}
    trace = []
    attempts = 0
    probe = None
    status = "complete"
    value = min(case["gross_cents"], report["capacity_cents"])
    if not job["passes"]:
        if "reserve" in case:
            lo, hi = 0, value
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if (
                    methods.margin_with_close(
                        mid, inputs["leverage"], r["fee_ppm"], r["side"]
                    )
                    <= inputs["collateral_cents"]
                ):
                    lo = mid
                else:
                    hi = mid - 1
            value = lo
        if "stop_bps" in case and report["historical_drawdown_bps"] >= case["stop_bps"]:
            value = 0
    if job["passes"]:
        try:
            for step in range(job["passes"]):
                if step:
                    ctx["initial_capacity_cents"] = value
                    if probe == "block":
                        length = 1 if inputs["block"] > 1 else max(1, len(rows) // 2)
                        ctx["alternate_blocks"] = methods.study(
                            rows, **(inputs | {"block": length})
                        )
                    elif probe == "tail":
                        ctx["tail_sensitivity"] = methods.study(
                            rows, **(inputs | {"confidence_bps": 5000})
                        )
                    else:
                        ctx["margin_cents"] = (
                            value + inputs["leverage"] - 1
                        ) // inputs["leverage"]
                    # The same shocks as the first pass, evaluated at the proposed size.
                    ctx["challenge_loss_cents"] = [
                        (value * (s + inputs["cost_bps"]) + 9999) // 10000
                        for s in inputs["shocks_bps"]
                    ]
                attempts += 1
                shape = copy.deepcopy(SHAPE)
                prompt = PROMPT
                if not step and job["passes"] == 2:
                    shape["properties"]["probe"] = {
                        "type": "string",
                        "enum": ["block", "tail", "margin"],
                    }
                    shape["required"].append("probe")
                    prompt += " Choose one sensitivity probe for the second pass. Alternate inputs are diagnostic only."
                trace.append({"input": refs.digest([ctx, shape, prompt])})
                answer = call(copy.deepcopy(ctx), copy.deepcopy(shape), prompt)
                if type(answer) is not dict or set(answer) != set(shape["properties"]):
                    raise ValueError("invalid response")
                if "probe" in answer:
                    probe = answer["probe"]
                    if probe not in ("block", "tail", "margin"):
                        raise ValueError("invalid probe")
                value = methods.integer(answer["capacity_cents"], 0, 10**14)
                trace[-1]["answer"] = copy.deepcopy(answer)
        except (ValueError, TimeoutError, OSError, RuntimeError, TypeError):
            value = None
            status = "failed"
    return {
        "job": refs.digest(job),
        "attempts": attempts,
        "trace": trace,
        "capacity_cents": value,
        "status": status,
        "elapsed_ms": (clock() - start) // 1000000,
        "methods": refs.digest(report),
        "order_rights": False,
    }


def replay(job, result):
    """Rebuild tool results and prompt bindings without repeating inference."""
    steps = iter(result["trace"])

    def recorded(ctx, shape, prompt):
        step = next(steps, None)
        if not step or step["input"] != refs.digest([ctx, shape, prompt]):
            raise ValueError("prompt mismatch")
        if "answer" not in step:
            raise TimeoutError
        return step["answer"]

    rebuilt = run(job, recorded, clock=lambda: 0)
    if rebuilt != result | {"elapsed_ms": 0}:
        raise ValueError("study replay mismatch")


def main():
    """Emit a release manifest or a reproducible offline methods report."""
    import argparse
    import json
    from datetime import datetime, timezone

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, help="JSON object with rows and inputs")
    args = parser.parse_args()
    today = datetime.now(timezone.utc).date().isoformat()
    manifest = {
        "release": release(),
        "as_of": today,
        "order_rights": False,
        "references": {k: refs.lookup(k, today)["citation"] for k in refs.CARDS},
    }
    if args.study:
        data = json.loads(args.study.read_text())
        manifest["input_digest"] = refs.digest(data)
        manifest["report"] = methods.study(data["rows"], **data["inputs"])
    print(json.dumps(manifest, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
