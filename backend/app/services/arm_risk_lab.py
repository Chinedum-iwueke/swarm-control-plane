"""Check signed investigation accounting and policy binding. VM1 independently reruns the maths."""

import re

from app.services.quantitative_receipt import _digest

METHODS = ("fixed_fractional_bps", "volatility_target_bps")


def ensure(condition):
    if not condition:
        raise ValueError("Invalid investigation evidence")


def validate(a, p, now):
    r = p["report"]
    log = r["investigation"]
    b = a["investigation"]
    steps = log["steps"]
    n = len(steps)
    deadline = min(p["at"] + 1000 * b["seconds"], a["start_ms"], r["rules_until"])
    ensure(
        set(log)
        == {
            "version",
            "cycle",
            "authority",
            "input",
            "deadline",
            "steps",
            "reserved_cents",
            "order_rights",
            "choice",
        }
        and log["version"] == "arm-risk-q02/v1"
        and log["order_rights"] is False
        and log["authority"] == _digest(a)
        and log["input"] == r["input_digest"]
        and log["choice"] == _digest(p["choice"])
        and log["deadline"] == deadline
        and isinstance(steps, list)
        and n <= b["max_calls"]
        and log["reserved_cents"] == n * b["call_cents"] <= b["budget_cents"]
    )
    prev = p["at"]
    tested = finished = False
    last = None
    for i, s in enumerate(steps, 1):
        start, end = s["start_ms"], s["end_ms"]
        usage = s["usage"]
        ensure(
            usage is None
            or (
                isinstance(usage, dict)
                and {"input_tokens", "output_tokens"}
                <= set(usage)
                <= {"input_tokens", "output_tokens", "cached_input_tokens"}
                and all(type(v) is int and 0 <= v < 2**63 for v in usage.values())
            )
        )
        ensure(
            set(s)
            == {
                "index",
                "start_ms",
                "end_ms",
                "cost_cents",
                "usage",
                "context",
                "request",
                "result",
            }
            and type(start) is type(end) is int
            and prev <= start <= end <= now
            and end < min(deadline, start + 120000)
            and s["cost_cents"] == b["call_cents"]
            and s["index"] == i
            and re.fullmatch("[0-9a-f]{64}", s["context"])
        )
        prev = end
        q, out = s["request"], s["result"]
        if "tool" not in q:
            ensure(
                i == n
                and tested
                and last
                and _digest(q) == log["choice"]
                and out == {"choice": log["choice"]}
            )
            finished = True
            continue
        ensure(
            set(q)
            == {
                "tool",
                "start",
                "stop",
                "next",
                "expression",
                "fixed_bps",
                "volatility_bps",
                "loss_bps",
                "extra_gap_bps",
                "hypothesis",
                "rival",
                "finding",
            }
            and q["next"] in ("continue", "conclude")
            and all(
                isinstance(q[k], str) and 12 <= len(q[k]) <= 240
                for k in ("hypothesis", "rival", "finding")
            )
            and q["hypothesis"].casefold() != q["rival"].casefold()
        )
        if q["tool"] == "history":
            ensure(
                0 <= q["start"] < q["stop"] <= r["history"]["observations"]
                and 1 <= len(q["expression"]) <= 160
            )
            if "error" not in out:
                ensure(out["observations"] == q["stop"] - q["start"])
                tested = True
        elif q["tool"] == "compare":
            ensure(
                set(out) == set(METHODS)
                and 1 <= q["extra_gap_bps"] <= 2000
                and q["fixed_bps"] != q["volatility_bps"]
            )
            if a.get("controls"):
                ensure(
                    q["loss_bps"] == a["controls"]["loss_bps"]
                    and q["extra_gap_bps"] == a["controls"]["extra_gap_bps"]
                )
            for method, field in zip(METHODS, ("fixed_bps", "volatility_bps")):
                v = out[method]
                ensure(
                    v["method"] == method
                    and v["allocation_bps"] == q[field]
                    and v["stressed_loss_bps"] == q["loss_bps"]
                    and v["eligible"] is (not v["reasons"] and not v["shock_vetoes"])
                )
            last = out
        else:
            ensure(q["tool"] == "abstain" and i == n and out == {"status": "abstain"})
    c = p["choice"]
    if c["method"] == "abstain":
        ensure(
            r["status"] == "abstain"
            and c["allocation_bps"] == c["stressed_loss_bps"] == 0
        )
        return
    ensure(finished and r["status"] == "proposed")
    selected = last[c["method"]]
    ensure(
        selected["eligible"]
        and selected["baseline"]
        == _digest({k: v for k, v in r.items() if k != "investigation"})
        and all(selected[k] == c[k] for k in ("allocation_bps", "stressed_loss_bps"))
    )
