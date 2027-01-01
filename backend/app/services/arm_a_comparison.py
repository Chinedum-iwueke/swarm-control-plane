"""VM2 freezes protocol and selects canonical evidence. VM1 owns all scoring."""

from collections import Counter
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.models.arm_a import Approval, ComparisonEvent, DecisionEvent, RiskEvent
from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.schemas.arm_a import Mandate
from app.services.arm_a_attention import current
from app.services.quantitative_receipt import _digest

VERSION = "arm-a-008/v1"
HOUR = 3600000
DAY = 24 * HOUR


def check(ok, message="Comparison evidence mismatch"):
    if not ok:
        raise HTTPException(409, message)


def millis(date):
    return int(date.timestamp() * 1000)


def protocol(db, body, now):
    approval = db.get(Approval, body.mandate)
    check(
        approval
        and current(db, approval.agent_id) == approval
        and millis(approval.approved_at) <= now,
        "Current confirmed mandate required",
    )
    m = Mandate.model_validate(approval.contract)
    t = m.terms
    exp = t.experiment
    check(
        m.digest() == approval.digest
        and m.agent_id == approval.agent_id
        and exp
        and exp.timing,
        "Timed experimental paper agent required",
    )
    if exp.policy and exp.policy.registry:
        check(
            body.policy == exp.policy.registry,
            "Comparison must reference approved registry policy",
        )
    check(
        not exp.challenge or exp.challenge.sample_bps < 10000,
        "Randomized comparisons require an untreated group",
    )
    start, end = millis(t.start), millis(t.end)
    check(
        now < start and start % HOUR == 0 and end - start == 30 * DAY,
        "Require a future, UTC hour aligned 30-day mandate",
    )
    risk = t.paper_risk
    timing = exp.timing
    check(
        timing.horizon_seconds <= 1800
        and timing.reasoning_seconds * 1000 + exp.latency_ms + t.max_quote_age_ms
        < timing.horizon_seconds * 1000,
        "Require nonoverlapping executable windows",
    )
    check(
        body.notional_cents
        <= min(
            t.max_exposure_usdt_cents,
            risk.gross_cents,
            risk.cluster_cents,
            risk.net_cents,
        ),
        "Notional outside envelope",
    )
    sources = {}
    for route, src in body.sources.items():
        receipt = db.scalar(
            select(QuantitativeProducerReceipt).where(
                QuantitativeProducerReceipt.receipt_digest == src.admission,
                QuantitativeProducerReceipt.milestone == "RISK-004",
            )
        )
        check(receipt, "Registered RISK-004 receipt required for external route")
        result = receipt.receipt["result"]
        check(
            result.get("requested_capital") == 0
            and result.get("candidate_digest") == src.candidate
            and result.get("eligible_for_authority_review") is True
            and result.get("recommended_action") == "admit"
            and not result.get("failures")
            and result.get("automatic_transition") is False,
            "Ineligible comparative source",
        )
        check(
            start <= src.start < src.end <= end
            and millis(datetime.fromisoformat(result["known_at"])) <= now
            and millis(datetime.fromisoformat(result["expires_at"])) >= src.end,
            "Outside source validity",
        )
        sources[route] = src.model_dump(mode="json")
    check(
        len({v["candidate"] for v in sources.values()} | {risk.candidate})
        == 1 + len(sources),
        "Duplicate strategy",
    )
    p = {
        "version": VERSION,
        "scoring": "hourly-touch-v1",
        "mandate": approval.digest,
        "agent": str(m.agent_id),
        "objective": t.objective,
        "start": start,
        "end": end,
        "universe": sorted(t.listings),
        "equity_cents": m.registration.virtual_usdt_cents,
        "exposure_cents": t.max_exposure_usdt_cents,
        "risk": risk.model_dump(
            mode="json", exclude={"candidate", "portfolio", "exam"}
        ),
        "daily_loss": t.daily_drawdown_usdt_cents,
        "total_loss": t.total_drawdown_usdt_cents,
        "hold_seconds": t.max_hold_seconds,
        "tools": sorted(t.tools),
        "timezone": t.reporting_timezone,
        "execution_ms": timing.execution_ms,
        "max_drift_bps": timing.max_drift_bps,
        "model": [t.model, t.model_version]
        + ([exp.competency_revision] if exp.competency_revision else []),
        "calls": t.max_calls,
        "budget_cents": t.max_cost_usd_cents,
        "cadence": exp.flat_scan_seconds or t.review_seconds,
        "review_seconds": t.review_seconds,
        "age_ms": t.max_quote_age_ms,
        "latency_ms": exp.latency_ms,
        "fee_ppm": body.fee_ppm,
        "impact_bps": exp.impact_bps,
        "horizon_ms": timing.horizon_seconds * 1000,
        "reasoning_ms": timing.reasoning_seconds * 1000,
        "minimum_coverage_pct": body.minimum_coverage_pct,
        "notional_cents": body.notional_cents,
        "sources": sources,
        "parent": body.parent,
        "factor": body.factor,
        "policy": body.policy,
        "challenge": exp.challenge.model_dump() if exp.challenge else None,
        "commit": exp.source_commit,
    }
    if exp.policy:
        p["architect"] = exp.policy.model_dump(
            mode="json", exclude={"architect_signature", "reviewer_signature"}
        )
    if exp.cohort == "self_managed":
        check(
            body.factor == "self_managed"
            and body.parent
            and body.challenged_peer
            and not body.sources,
            "Pin both Architect cohorts for slot five",
        )
        first = plan_for(db, body.parent)
        second = plan_for(db, body.challenged_peer)
        match_controls(p, first, second)
        p["challenged_peer"] = body.challenged_peer
        return p
    check(
        body.factor != "self_managed" and not body.challenged_peer,
        "Control references require slot five",
    )
    if not body.parent:
        check(
            body.factor == "baseline" and not exp.challenge,
            "Start with self-criticism alone",
        )
    else:
        prev = plan_for(db, body.parent)
        mutable = {"start", "end", "parent", "agent", "mandate", "factor", "sources"}
        changed = {
            k
            for k in p.keys() | prev.keys()
            if k not in mutable and prev.get(k) != p.get(k)
        }
        check(
            body.factor != "baseline" and changed == {body.factor},
            "Change exactly the declared factor, or register a separate baseline",
        )
        check(
            {k: v["candidate"] for k, v in sources.items()}
            == {k: v["candidate"] for k, v in prev["sources"].items()},
            "Comparator changed",
        )
    return p


def match_controls(control, first, second):
    check(
        first.get("architect")
        and not first["challenge"]
        and second.get("architect") == first["architect"]
        and second["challenge"]
        and second["factor"] == "challenge"
        and second["parent"] == _digest(first)
        and len({p["agent"] for p in (control, first, second)}) == 3,
        "Independent Architect pair required",
    )
    # Only risk policy and discretionary holding limits may differ. The
    # evaluator normalizes hypothetical size without changing either book.
    common = (
        "version",
        "scoring",
        "objective",
        "start",
        "end",
        "universe",
        "equity_cents",
        "tools",
        "timezone",
        "execution_ms",
        "max_drift_bps",
        "model",
        "calls",
        "budget_cents",
        "cadence",
        "review_seconds",
        "age_ms",
        "latency_ms",
        "fee_ppm",
        "impact_bps",
        "horizon_ms",
        "reasoning_ms",
        "minimum_coverage_pct",
        "notional_cents",
        "commit",
    )
    for peer in (first, second):
        check(
            all(control[k] == peer[k] for k in common)
            and all(
                control["risk"][key] == peer["risk"][key]
                for key in (
                    "environment",
                    "rule_version",
                    "leverage",
                    "max_orders",
                    "divergence_bps",
                )
            ),
            "Unmatched paper comparison settings",
        )


def plan_for(db, cohort):
    row = db.get(ComparisonEvent, cohort)
    if not row or row.kind != "plan":
        raise HTTPException(404, "Unknown comparison")
    check(_digest(row.record) == cohort)
    return row.record


def records(db, cohort, kind):
    return list(
        db.scalars(
            select(ComparisonEvent)
            .where(ComparisonEvent.cohort == cohort, ComparisonEvent.kind == kind)
            .order_by(ComparisonEvent.observed_ms, ComparisonEvent.digest)
        )
    )


def head(db, cohort, kind):
    versions = records(db, cohort, kind)
    parents = {row.record["previous"] for row in versions}
    return next((row for row in versions if row.digest not in parents), None)


def journal(db, p):
    return (
        select(DecisionEvent)
        .where(
            DecisionEvent.agent_id == db.get(Approval, p["mandate"]).agent_id,
            DecisionEvent.record["mandate"].as_string() == p["mandate"],
        )
        .order_by(DecisionEvent.sequence)
    )


def anchor(p, r):
    c = r["context"]
    account = c["account"]
    slot, offset = divmod(c["cutoff_ms"] - p["start"], HOUR)
    if not (
        0 <= slot < 720
        and offset < 300000
        and not account["orders"]
        and not account["positions"]
    ):
        return None
    return {
        "slot": slot,
        "anchor": r["event_id"],
        "snapshot": c["snapshot"],
        "market": c.get("comparison_market", c["market"]),
        "cutoff": c["cutoff_ms"],
        "deadline": c["deadline_ms"],
        "signals": {},
    }


def anchors(p, rows):
    windows = {}
    for row in rows:
        if row.kind != "reserve":
            continue
        w = anchor(p, row.record)
        if w:
            windows.setdefault(w["slot"], w)
    return windows


def assignment(p, r):
    ctx = r["context"]
    duration = ctx["challenge_ms"]
    group = ctx.get("audit_group")
    check(
        group == ("challenge" if duration else "self")
        and duration in (0, p["challenge"]["timeout_ms"]),
        "Unbound review assignment",
    )
    return {
        "group": group,
        "seats": ctx.get("seats", []),
        "review_calls": ctx.get("review_calls", 2 if duration else 0),
        "reserved_cents": r["reserved_cents"],
        "outcome": "unfinished",
    }


def audit_result(w, r, committed_ms):
    audit = w["audit"]
    meta = r.get("audit", {})
    check(
        meta.get("group") == audit["group"] and meta.get("snapshot") == w["snapshot"],
        "Mismatched challenge evidence",
    )
    debate = r.get("debate") or {}
    stages = meta["stages"]
    audit.update(
        outcome=r["reason"],
        actual_calls=len(r["starts"]) if r.get("starts") is not None else None,
        agreement=(r.get("panel") or {}).get("agreement"),
        used_findings=len((r.get("answer") or {}).get("used_findings", [])),
        latency=max(r["finished_ms"], committed_ms) - w["cutoff"],
        finding=debate.get("review", {}).get("finding"),
        citation_valid=meta.get("citation_valid"),
        disposition=debate.get("final", {}).get("disposition") if r["answer"] else None,
    )
    if "review_ms" in stages:
        audit["review_ms"] = stages["review_ms"] - stages["review_start_ms"]
    if meta.get("original_valid"):
        a = debate["original"]
        target = a["target_signed_cents"]
        audit["original"] = {
            "action": a["action"],
            "listing": a["listing"],
            "side": (target > 0) - (target < 0),
            "latency": stages["original_ms"] - w["cutoff"],
            "forecast": a["forecast"],
        }


def bundle(db, cohort, now):
    p = plan_for(db, cohort)
    hours = min(720, max(0, (now - p["start"]) // HOUR))
    as_of = p["start"] + hours * HOUR
    # Retain only the selected anchors. A month of full prompts and assessments
    # can dwarf the bounded comparison payload.
    rows = db.scalars(
        journal(db, p)
        .where(DecisionEvent.kind.in_(("reserve", "finish", "execution", "assess_fix")))
        .execution_options(yield_per=100)
    )
    seen = set()
    by_id = {}
    outcomes = Counter()
    executions = []
    corrections = {}
    reserved = 0
    vetoes = {
        r["parent"]
        for r in db.scalars(
            select(RiskEvent.projection).where(
                RiskEvent.projection["mandate"].as_string() == p["mandate"],
                RiskEvent.projection["status"].as_string() == "veto",
            )
        )
        if hours == 720 or r["observed_ms"] < as_of
    }
    for row in rows:
        r = row.record
        if r["observed_ms"] >= as_of and hours < 720:
            continue
        if row.kind == "reserve":
            reserved += r["reserved_cents"]
            w = anchor(p, r)
            if w and w["slot"] < hours and w["slot"] not in seen:
                seen.add(w["slot"])
                by_id[w["anchor"]] = w
                if p["challenge"]:
                    w["audit"] = assignment(p, r)
                rules = r["context"]["account"]["rules"]
                if (
                    set(rules) != set(p["universe"])
                    or any(x["taker_fee_ppm"] != p["fee_ppm"] for x in rules.values())
                    or r["context"]["horizon_ms"] != p["horizon_ms"]
                ):
                    outcomes["protocol_mismatch"] += 1
                    del by_id[r["event_id"]]
        elif row.kind == "finish":
            a = r["answer"]
            outcomes[a["action"] if a else r["reason"]] += 1
            w = by_id.get(r["parent_event_id"])
            if w and p["challenge"]:
                audit_result(w, r, millis(row.committed_at))
            if not w or not a:
                continue
            action = "veto" if r["decision_id"] in vetoes else a["action"]
            if action not in ("abstain", "enter", "veto"):
                continue
            target = a["target_signed_cents"]
            w["signals"]["A"] = {
                "action": action,
                "listing": a["listing"],
                "side": (1 if target > 0 else -1) if action == "enter" else 0,
                "latency": max(r["finished_ms"], millis(row.committed_at))
                - w["cutoff"],
                "forecast": a["forecast"],
                "decision": r["decision_id"],
            }
        elif row.kind == "execution":
            executions.append(r["execution"])
        elif row.kind == "assess_fix":
            corrections[r["subject"]] = r["body"]
    for row in records(db, cohort, "signal"):
        signal = row.record
        w = by_id.get(signal["anchor"])
        if w:
            w["signals"][signal["route"]] = signal | {
                "latency": row.observed_ms - w["cutoff"]
            }
    # Only the independent scoring endpoint receives peer signals. Never
    # include other books, prompts, rationales, reviews or model context.
    peers = {}
    if p.get("challenged_peer"):
        for role, pin in (
            ("architect", p["parent"]),
            ("challenged", p["challenged_peer"]),
        ):
            peer = bundle(db, pin, now)
            signals = {}
            for window in peer["windows"]:
                s = window["signals"].get("A")
                if s and 0 <= s["latency"] <= window["deadline"] - window["cutoff"]:
                    signals[str(window["slot"])] = {
                        k: window[k]
                        for k in ("snapshot", "cutoff", "deadline", "anchor")
                    } | {
                        "signal": {
                            k: s[k] for k in ("action", "side", "listing", "latency")
                        }
                    }
            peers[role] = {
                "cohort": pin,
                "failed": bool(
                    peer["failures"]
                    or peer["diagnostics"]["outcomes"].get("protocol_mismatch")
                ),
                "signals": signals,
            }
    ops = head(db, cohort, "operations")
    return {
        **({"peers": peers} if peers else {}),
        "cohort": cohort,
        "plan": p,
        "as_of": as_of,
        "windows": list(by_id.values()),
        "events": executions,
        "corrections": [
            x
            for k, x in corrections.items()
            if any(e["event_id"] == k for e in executions)
        ],
        "operations": ops.record if ops else None,
        "failures": [r.record for r in records(db, cohort, "failure")],
        "diagnostics": {
            "outcomes": dict(outcomes),
            "vetoes": len(vetoes),
            "reserved_cost_cents": reserved,
        },
    }
