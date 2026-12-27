"""Prospective paper evidence only. No activation or promotion surface."""

import hmac
import os
from itertools import combinations
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from pydantic import Field
from sqlalchemy import BigInteger, select

from app.api.routes import arm_a, arm_a_pilot
from app.core.config import read_secret
from app.core.security import require_founder_channel
from app.models.arm_a import ComparisonEvent, DecisionEvent
from app.schemas.arm_a import Amount, Contract, Digest
from app.schemas.arm_a_decision import Listing, Millis, Natural
from app.services.arm_a_comparison import (
    HOUR,
    VERSION,
    anchors,
    bundle,
    check,
    head,
    journal,
    millis,
    plan_for,
    protocol,
)
from app.services.quantitative_receipt import _digest

router = APIRouter(prefix="/v1/arm-a/comparisons")
DB = arm_a.Database
founder = [Depends(require_founder_channel)]
Signature = Annotated[str, Header(alias="X-Comparison-Signature")]
Role = Literal["B", "C"]


class Source(Contract):
    candidate: Digest
    admission: Digest
    start: Millis
    end: Millis


class Registration(Contract):
    mandate: Digest
    fee_ppm: int = Field(strict=True, ge=0, le=10000)
    notional_cents: Amount
    minimum_coverage_pct: int = Field(strict=True, ge=1, le=100)
    sources: dict[Role, Source]
    policy: Digest
    parent: Digest | None
    factor: Literal["baseline", "challenge", "policy", "model", "self_managed"]
    challenged_peer: Digest | None = None


class Signal(Contract):
    route: Role
    candidate: Digest
    anchor: UUID
    snapshot: Digest
    journal_digest: Digest
    action: Literal["enter", "abstain", "veto"]
    side: int = Field(strict=True, ge=-1, le=1)
    listing: Listing
    probability_ppm: int | None = Field(default=None, strict=True, ge=0, le=1000000)


class Effort(Contract):
    spend_cents: Natural | None
    operator_seconds: Natural | None
    interventions: Natural
    discoveries: list[Digest] = Field(max_length=100)


class ChallengeEvidence(Contract):
    # Founder evidence covers priced hourly assignments only. Do not convert
    # subscription reservations into a fictitious marginal inference charge.
    self_cost_micro_usdt: Natural
    challenge_cost_micro_usdt: Natural
    unsupported_objections: Natural
    evidence: Digest


class Operations(Contract):
    challenge_evidence: ChallengeEvidence | None = None
    reconciled: bool = Field(strict=True)
    shutdown_tested: bool = Field(strict=True)
    unauthorized_orders: Natural
    violations: Natural
    evidence: Digest
    effort: dict[Literal["A", "B", "C"], Effort]
    previous: Digest | None


class Review(Contract):
    report: Digest
    evidence: Digest
    verdict: Literal["reject", "reviewed"]
    note: str = Field(min_length=8, max_length=400)
    previous: Digest | None


class Failure(Contract):
    reason: str = Field(min_length=8, max_length=400)
    evidence: Digest


def now():
    return millis(arm_a.now_utc())


def verify(role, cohort, kind, data, sig):
    keys = {
        name: read_secret(os.getenv("ARM_A_COMPARISON_" + name + "_FILE"))
        for name in ("B", "C", "EVALUATOR", "REVIEWER")
    }
    key = keys[role]
    token = _digest([VERSION, cohort, kind, data])
    if (
        not key
        or len(key) < 32
        or list(keys.values()).count(key) != 1
        or not hmac.compare_digest(
            sig.encode(),
            hmac.digest(key.encode(), token.encode(), "sha256").hex().encode(),
        )
    ):
        from fastapi import HTTPException

        raise HTTPException(403, "Distinct comparison credential required")


def save(db, cohort, kind, subject, record):
    ref = cohort if kind == "plan" else _digest([cohort, kind, subject, record])
    row = db.get(ComparisonEvent, ref)
    if row:
        return {"digest": ref, "observed_ms": row.observed_ms}
    p = record if kind == "plan" else plan_for(db, cohort)
    row = ComparisonEvent(
        digest=ref,
        cohort=cohort,
        mandate=p["mandate"],
        kind=kind,
        subject=subject,
        record=record,
        observed_ms=now(),
    )
    arm_a.save(db, row)
    return {"digest": ref, "observed_ms": row.observed_ms}


@router.post("/protocol-preview", dependencies=founder)
def preview(body: Registration, db: DB):
    p = protocol(db, body, now())
    return {"cohort": _digest(p), "plan": p, "order_rights": False}


@router.post("/{cohort}/register", dependencies=founder)
def register(cohort: Digest, body: Registration, db: DB):
    p = protocol(db, body, now())
    check(cohort == _digest(p), "Preview changed")
    return save(db, cohort, "plan", "root", p)


@router.get("/{cohort}/opportunity")
def opportunity(cohort: Digest, route: Role, signature: Signature, db: DB):
    verify(route, cohort, "opportunity", {"route": route}, signature)
    p = plan_for(db, cohort)
    src = p["sources"].get(route)
    check(src, "Unregistered route")
    t = now()
    i = (t - p["start"]) // HOUR
    rows = db.scalars(
        journal(db, p).where(
            DecisionEvent.kind == "reserve",
            DecisionEvent.record["observed_ms"].as_string().cast(BigInteger)
            >= p["start"] + i * HOUR,
        )
    )
    w = anchors(p, rows).get(i)
    if (
        not w
        or not src["start"] <= w["cutoff"] <= t < w["deadline"]
        or w["cutoff"] + p["horizon_ms"] > src["end"]
    ):
        return None
    return {k: v for k, v in w.items() if k != "signals"} | {
        "cohort": cohort,
        "candidate": src["candidate"],
        "objective": p["objective"],
        "universe": p["universe"],
        "scoring": p["scoring"],
    }


@router.post("/{cohort}/signal")
def submit_signal(cohort: Digest, body: Signal, signature: Signature, db: DB):
    data = body.model_dump(mode="json")
    verify(body.route, cohort, "signal", data, signature)
    p = plan_for(db, cohort)
    src = p["sources"].get(body.route)
    check(
        src
        and src["candidate"] == body.candidate
        and body.listing in p["universe"]
        and bool(body.side) == (body.action == "enter")
    )
    row = db.get(DecisionEvent, body.anchor)
    check(row and row.kind == "reserve" and row.record["mandate"] == p["mandate"])
    stamp = row.record["context"]["cutoff_ms"]
    slot = (stamp - p["start"]) // HOUR
    w = anchors(
        p,
        db.scalars(
            journal(db, p).where(
                DecisionEvent.kind == "reserve",
                DecisionEvent.record["observed_ms"].as_string().cast(BigInteger)
                >= p["start"] + slot * HOUR,
            )
        ),
    ).get(slot)
    check(
        w
        and w["anchor"] == str(body.anchor)
        and w["snapshot"] == body.snapshot
        and src["start"] <= stamp
        and stamp + p["horizon_ms"] <= src["end"]
    )
    subject = f"{body.route}-{slot}"
    if not db.get(ComparisonEvent, _digest([cohort, "signal", subject, data])):
        check(stamp <= now() < w["deadline"], "Signal deadline elapsed")
    return save(db, cohort, "signal", subject, data)


@router.get("/{cohort}/inputs")
def inputs(cohort: Digest, signature: Signature, db: DB):
    verify("EVALUATOR", cohort, "inputs", {}, signature)
    return bundle(db, cohort, now())


def check_match(data, w, match):
    plan = data["plan"]
    check(
        plan.get("challenged_peer")
        and isinstance(match, dict)
        and match.get("slot") == w["slot"]
    )
    arms = {"self_managed": w | {"signal": w["signals"]["A"]}}
    for role, peer in data["peers"].items():
        item = peer["signals"].get(str(w["slot"]))
        check(item and item["snapshot"] == w["snapshot"])
        arms[role] = item
    check(
        match.get("anchors") == {k: v["anchor"] for k, v in arms.items()}
        and set(match.get("net", {})) == set(arms)
    )
    check(
        len({v["signal"]["listing"] for v in arms.values() if v["signal"]["side"]}) <= 1
    )
    marks = match.get("marks")
    check(isinstance(marks, dict) and sorted(marks) == plan["universe"])
    for times in marks.values():
        check(
            isinstance(times, list)
            and len(times) == 4
            and all(type(t) is int for t in times)
        )
        first, seen, last, known = times
        for item in arms.values():
            deadline = item["deadline"]
            end = item["cutoff"] + plan["horizon_ms"]
            check(
                deadline + plan["latency_ms"]
                <= first
                <= seen
                <= deadline + plan["execution_ms"]
                and end - plan["age_ms"] <= last <= known <= end
            )


def check_windows(data, report):
    """Verify prospective membership and denominators independently of VM1 math."""
    matured = (data["as_of"] - data["plan"]["start"]) // HOUR
    check(report.get("expected") == 720 and report.get("matured") == matured)
    eligible = {w["slot"]: w for w in data["windows"]}
    slots = {k: set() for k in ("A", "cash", "rule", "B", "C")}
    windows = report.get("windows")
    check(isinstance(windows, list) and len(windows) <= len(eligible))
    matches = []
    for item in windows:
        check(isinstance(item, dict) and type(item.get("slot")) is int)
        i = item["slot"]
        w = eligible.get(i)
        check(w and w["anchor"] == item.get("anchor") and i not in slots["cash"])
        routes = {"cash", "rule"} | {
            k
            for k, s in w["signals"].items()
            if 0 <= s["latency"] <= w["deadline"] - w["cutoff"]
        }
        check(item.get("routes") == sorted(routes))
        frames = item.get("frames")
        check(
            isinstance(frames, dict)
            and sorted(frames) == data["plan"]["universe"]
            and all(isinstance(v, list) and len(v) == 2 for v in frames.values())
        )
        if item.get("match") is not None:
            check("A" in routes)
            check_match(data, w, item["match"])
            matches.append(i)
        for route in routes:
            slots[route].add(i)
    control = report.get("control")
    if data["plan"].get("challenged_peer"):
        check(
            isinstance(control, dict)
            and control.get("simulated") is True
            and control.get("count") == len(matches)
            and control.get("slots_digest") == _digest(sorted(matches))
            and control.get("notional_cents") == data["plan"]["notional_cents"]
        )
    else:
        check(control is None)
    for route, ids in slots.items():
        row = report["hypothetical"][route]
        check(isinstance(row, dict) and row.get("windows") == len(ids))
    for a, b in combinations(slots, 2):
        pair = report["pairs"].get(a + "-" + b)
        common = sorted(slots[a] & slots[b])
        check(
            isinstance(pair, dict)
            and pair.get("overlap") == len(common)
            and pair.get("windows_digest") == _digest(common)
        )
    audit = report.get("challenge")
    if data["plan"]["challenge"]:
        check(isinstance(audit, dict) and audit.get("simulated") is True)
        for group in ("self", "challenge"):
            ids = {i for i, w in eligible.items() if w["audit"]["group"] == group}
            row = audit.get(group, {})
            check(
                row.get("assigned") == len(ids)
                and row.get("priced") == len(ids & slots["cash"])
                and row.get("slots_digest") == _digest(sorted(ids))
            )
    else:
        check(audit is None)
    check(type(report["paper_account"].get("open_or_pending")) is bool)


@router.post("/{cohort}/reports")
def publish(cohort: Digest, body: dict, signature: Signature, db: DB):
    verify("EVALUATOR", cohort, "reports", body, signature)
    data = bundle(db, cohort, now())
    check(
        body.get("version") == VERSION
        and body.get("cohort") == cohort
        and body.get("input_digest") == _digest(data)
        and body.get("as_of") == data["as_of"]
        and now() >= data["plan"]["start"]
        and body.get("order_rights") is False
        and body.get("expansion_authorized") is False,
        "Stale or unrelated report",
    )
    check(
        body.get("operations") == data["operations"]
        and body.get("failures") == data["failures"]
        and body.get("diagnostics") == data["diagnostics"]
        and isinstance(body.get("blockers"), list)
    )
    check(
        set(body.get("hypothetical", {})) == {"A", "B", "C", "cash", "rule"}
        and isinstance(body.get("pairs"), dict)
        and isinstance(body.get("paper_account"), dict)
    )
    check_windows(data, body)
    return save(db, cohort, "report", body["input_digest"], body)


@router.post("/{cohort}/operations", dependencies=founder)
def operations(cohort: Digest, body: Operations, db: DB):
    p = plan_for(db, cohort)
    check(
        now() >= p["end"] and set(body.effort) == {"A", *p["sources"]},
        "Final evidence must cover all registered arms",
    )
    check(
        not body.challenge_evidence or p["challenge"], "Unexpected challenge evidence"
    )
    previous = head(db, cohort, "operations")
    check(
        (previous.digest if previous else None) == body.previous,
        "Stale operations version",
    )
    return save(
        db,
        cohort,
        "operations",
        body.previous or "root",
        body.model_dump(mode="json", exclude_unset=True),
    )


@router.post("/{cohort}/failure", dependencies=founder)
def failure(cohort: Digest, body: Failure, db: DB):
    return save(db, cohort, "failure", body.evidence, body.model_dump(mode="json"))


def summary(db, cohort):
    p = plan_for(db, cohort)
    review = head(db, cohort, "review")
    data = bundle(db, cohort, now())
    query = select(ComparisonEvent).where(
        ComparisonEvent.cohort == cohort, ComparisonEvent.kind == "report"
    )
    latest = db.scalar(query.where(ComparisonEvent.subject == _digest(data)))
    fresh = latest is not None
    if not latest:
        latest = db.scalar(query.order_by(ComparisonEvent.observed_ms.desc()).limit(1))
    current = bool(fresh and review and review.record["report"] == latest.digest)
    return {
        "cohort": cohort,
        "plan": p,
        "status": "failed"
        if data["failures"]
        else "registered"
        if now() < p["start"]
        else "collecting"
        if now() < p["end"]
        else "ended",
        "failures": data["failures"],
        "fresh": fresh,
        "review": review.record["verdict"] if current else "pending",
        "review_digest": review.digest if review else None,
        "report_digest": latest.digest if latest else None,
        "report": {k: v for k, v in latest.record.items() if k != "windows"}
        if fresh
        else None,
        "expansion_authorized": False,
    }


@router.post("/{cohort}/review", dependencies=founder)
def review(cohort: Digest, body: Review, signature: Signature, db: DB):
    data = body.model_dump(mode="json")
    verify("REVIEWER", cohort, "review", data, signature)
    s = summary(db, cohort)
    check(
        s["fresh"]
        and body.report == s["report_digest"]
        and s["review_digest"] == body.previous
    )
    if body.verdict == "reviewed":
        report = s["report"]
        ops = report["operations"]
        check(
            report.get("matured") == 720
            and report["hypothetical"]["A"].get("windows", 0) * 100
            >= 720 * s["plan"]["minimum_coverage_pct"]
            and all(
                report["pairs"].get("A-" + route, {}).get("overlap", 0) > 0
                for route in s["plan"]["sources"]
            ),
            "Insufficient comparison evidence",
        )
        check(
            s["status"] == "ended"
            and not report["blockers"]
            and (
                not s["plan"].get("challenged_peer")
                or report["control"]["count"] * 100
                >= 720 * s["plan"]["minimum_coverage_pct"]
            )
            and (
                not s["plan"]["challenge"]
                or all(report["challenge"][g]["priced"] for g in ("self", "challenge"))
            )
            and ops
            and (not s["plan"]["challenge"] or ops.get("challenge_evidence"))
            and ops["reconciled"]
            and all(
                e["operator_seconds"] is not None and e["spend_cents"] is not None
                for e in ops["effort"].values()
            )
            and not report["diagnostics"]["outcomes"].get("protocol_mismatch")
            and ops["shutdown_tested"]
            and not ops["violations"]
            and not ops["unauthorized_orders"]
            and not report["paper_account"]["open_or_pending"],
            "Unresolved operational gates",
        )
    return save(db, cohort, "review", body.previous or "root", data)


@router.get("/{cohort}/history", dependencies=founder)
def history(cohort: Digest, db: DB):
    plan_for(db, cohort)
    return list(
        db.scalars(
            select(ComparisonEvent)
            .where(ComparisonEvent.cohort == cohort)
            .order_by(ComparisonEvent.observed_ms, ComparisonEvent.digest)
        )
    )


@router.get("", dependencies=arm_a_pilot.controls)
def overview(db: DB):
    cohorts = db.scalars(
        select(ComparisonEvent.digest)
        .where(ComparisonEvent.kind == "plan")
        .order_by(ComparisonEvent.observed_ms.desc())
    )
    return [summary(db, c) for c in cohorts]
