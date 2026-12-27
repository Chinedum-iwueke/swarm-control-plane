"""VM2 history gate. The audit namespace shares the immutable comparison log."""

from decimal import Decimal as D

from sqlalchemy import select

from app.models.arm_a import Approval, DecisionEvent
from app.services.arm_a_comparison import check
from app.services.arm_a_reflection import census
from app.services.quantitative_receipt import _digest

VERSION = "arm-a-008b/v1"


def regime(plan, job):
    v = job["snapshot"]["view"]
    bid, ask = D(v["bid"]), D(v["ask"])
    return (
        "tight" if (ask - bid) * 20000 <= plan["spread_bps"] * (ask + bid) else "wide"
    )


def resolved(item):
    if not item or not item["current"] or item["state"] in ("dispute", "pending"):
        return False
    r = item["current"]
    report = r["body"]["report"]
    return (
        report.get("terminal_frame")
        and r["report_digest"] == _digest(report)
        and r["observed_ms"] >= item["job"]["due"]
    )


def reflection(item):
    # Paths remain in the signed ARM-A-006 record. Replay quotes on VM1.
    report = item["current"]["body"]["report"]
    return {k: v for k, v in report.items() if k not in {"position_path", "price_path"}}


def history(plan, approval, rows, now):
    """Build one case per flat episode. Never count a resize or a second exit."""
    limits = plan["minimum"]
    reasons = []
    if now < plan["end"]:
        reasons.append("window_open")
    seen = set()
    finishes = {}
    flat = set()
    events = []
    fixes = {}
    for r in rows:
        check(
            r["event_id"] not in seen
            and r["agent_id"] == plan["agent"]
            and r["mandate"] == plan["mandate"],
            "Duplicate or foreign event",
        )
        seen.add(r["event_id"])
        if r["kind"] == "finish":
            finishes[r["event_id"]] = r
        if r["kind"] == "reserve":
            account = r["context"]["account"]
            if not account["orders"] and not account["positions"]:
                flat.add(r["event_id"])
        if r["kind"] == "execution":
            events.append(r["execution"])
        if r["kind"] == "assess_fix":
            fixes[r["subject"]] = r["body"]
    if events and (
        D(events[-1]["quantity"])
        or D(events[-1]["remaining"])
        or events[-1]["protecting"]
    ):
        reasons.append("open_or_pending")
    items = list(census(approval, rows, now))
    closes = {i["job"]["decision_id"]: i for i in items if i["job"]["phase"] == "close"}
    if len(closes) != sum(e["kind"] == "closed" for e in events):
        reasons.append("unmatched_close")
    cases = []
    episodes = set()
    stats = {
        key: {"closed": 0, "usable": 0, "sampled": 0, "covered": 0, "forced": 0}
        for key in limits
    }
    times = {key: [] for key in limits}
    for item in items:
        j = item["job"]
        if j["phase"] != "horizon":
            continue
        decision = finishes[j["decision_id"]]
        close = closes.get(j["decision_id"])
        episode = j["episode"]
        if not close:
            if (
                decision["parent_event_id"] not in flat
                or j["answer"]["action"] != "abstain"
            ):
                continue
            if (
                int(_digest([VERSION, plan["mandate"], episode]), 16) % 10000
                >= plan["abstention_bps"]
            ):
                continue
        if episode in episodes:
            reasons.append("duplicate_episode")
            continue
        episodes.add(episode)
        if j["due"] > now:
            reasons.append("pending_horizon")
        key = regime(plan, j)
        stat = stats[key]
        stat["sampled"] += 1
        forced = False
        if close:
            stat["closed"] += 1
            forced = any(e["protecting"] or e["halt"] for e in close["job"]["events"])
            stat["forced"] += int(forced)
        if not resolved(item) or (close and not resolved(close)):
            if forced:
                reasons.append("forced_exit_unresolved")
            if j["corrections"]:
                reasons.append("correction_pending")
            continue
        stat["covered"] += 1
        if close:
            stat["usable"] += 1
            times[key].append(j["start"])
        review = item["review"]
        r = item["current"]
        cases.append(
            {
                "episode": episode,
                "regime": key,
                "forced": forced,
                "job": j,
                "assessment": r["event_id"],
                "reflection": reflection(item),
                "review": (
                    {
                        "id": review["event_id"],
                        "at": review["observed_ms"],
                        "lesson": review["body"]["lesson"],
                    }
                    if review and item["state"] == "accept"
                    else None
                ),
                "debate": decision.get("debate"),
                "finished": decision["finished_ms"],
                "close": (
                    {
                        "assessment": close["current"]["event_id"],
                        "report": reflection(close),
                        "job": close["job"],
                    }
                    if close
                    else None
                ),
            }
        )
    for key, s in stats.items():
        span = max(times[key]) - min(times[key]) if times[key] else 0
        s["span_ms"] = span
        limit = limits[key]
        if s["usable"] < limit["closed"]:
            reasons.append(key + "_closed")
        if span < limit["span_seconds"] * 1000:
            reasons.append(key + "_span")
        if (
            not s["sampled"]
            or s["covered"] * 100 < s["sampled"] * limit["coverage_pct"]
        ):
            reasons.append(key + "_coverage")
    gate = {
        "status": "insufficient_history" if reasons else "eligible",
        "reasons": sorted(set(reasons)),
        "regimes": stats,
    }
    return {
        "plan": plan,
        "gate": gate,
        "journal_head": rows[-1]["event_id"] if rows else None,
        "cases": cases if not reasons else [],
        "events": events if not reasons else [],
        "corrections": list(fixes.values()) if not reasons else [],
    }


def inputs(db, plan, now):
    approval = db.get(Approval, plan["mandate"])
    rows = list(
        db.scalars(
            select(DecisionEvent.record)
            .where(
                DecisionEvent.agent_id == approval.agent_id,
                DecisionEvent.record["mandate"].as_string() == approval.digest,
            )
            .order_by(DecisionEvent.sequence)
        )
    )
    return history(plan, approval, rows, now)
