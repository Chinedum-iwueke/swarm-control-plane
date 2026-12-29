"""Retrospective evidence only. No writes to trading, reflection or policy state."""

import hmac
import os
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import Field
from sqlalchemy import select

from app.api.routes import arm_a, arm_a_pilot
from app.api.routes.arm_a_comparison import founder, now
from app.api.routes.arm_a_reflection import links
from app.core.config import read_secret
from app.models.arm_a import Approval, ComparisonEvent, Standby
from app.schemas.arm_a import Contract, Digest, Mandate
from app.schemas.arm_a_decision import Listing, Note
from app.services.arm_a_attention import current
from app.services.arm_a_audit import VERSION, inputs
from app.services.arm_a_comparison import check, millis
from app.services.arm_a_fleet import lanes
from app.services.quantitative_receipt import _digest

router = APIRouter(prefix="/v1/arm-a/audits")
DB = arm_a.Database
Signature = Annotated[str, Header(alias="X-Audit-Signature")]


class Minimum(Contract):
    closed: int = Field(strict=True, ge=2, le=100000)
    span_seconds: int = Field(strict=True, ge=1, le=31536000)
    coverage_pct: int = Field(strict=True, ge=1, le=100)


class Limits(Contract):
    tight: Minimum
    wide: Minimum


class Protocol(Contract):
    minimum: Limits
    spread_bps: int = Field(strict=True, ge=1, le=9999)
    abstention_bps: int = Field(strict=True, ge=1, le=10000)
    benchmark: Listing


class Review(Contract):
    report: Digest
    verdict: Literal["reject", "refer_for_testing"]
    reason: Note
    evidence: Digest
    ri_object: UUID | None


def verify(mandate, kind, body, sig):
    paths = (
        lanes("ARM_A_AUDIT_FLEET_FILE") if os.getenv("ARM_A_AUDIT_FLEET_FILE") else {}
    )
    keys = {m: read_secret(path) for m, path in paths.items()}
    reviewer = read_secret(os.getenv("ARM_A_AUDIT_REVIEWER_FILE"))
    key = reviewer if kind == "review" else keys.get(mandate)
    other = [
        read_secret(os.getenv("ARM_A_" + name + "_FILE"))
        for name in (
            "REFLECTION_KEY",
            "REVIEW_KEY",
            "SIGNING_KEY",
            "DECISION_KEY",
            "RISK_KEY",
            "EXECUTION_KEY",
            "COMPARISON_EVALUATOR",
            "COMPARISON_REVIEWER",
        )
    ]
    if os.getenv("ARM_A_REFLECTION_FLEET_FILE"):
        other.extend(
            read_secret(v) for v in lanes("ARM_A_REFLECTION_FLEET_FILE").values()
        )
    token = _digest([VERSION, mandate, kind, body])
    if (
        not key
        or len(key) < 32
        or [*keys.values(), reviewer, *other].count(key) != 1
        or not hmac.compare_digest(
            hmac.digest(key.encode(), token.encode(), "sha256").hex().encode(),
            sig.encode(),
        )
    ):
        raise HTTPException(403, "Independent audit credentials required")


def namespace(mandate):
    return _digest([VERSION, mandate])


def lookup(db, m, kind, subject):
    return db.scalar(
        select(ComparisonEvent).where(
            ComparisonEvent.cohort == namespace(m),
            ComparisonEvent.kind == kind,
            ComparisonEvent.subject == subject,
        )
    )


def save(db, m, kind, subject, record):
    ref = _digest([VERSION, m, kind, subject, record])
    old = lookup(db, m, kind, subject)
    if old:
        check(old.digest == ref, "Immutable audit evidence")
    else:
        arm_a.save(
            db,
            ComparisonEvent(
                digest=ref,
                cohort=namespace(m),
                kind=kind,
                subject=subject,
                mandate=m,
                observed_ms=now(),
                record=record,
            ),
        )
    return {"digest": ref, "policy_change": False}


@router.post("/{mandate}/register", dependencies=founder)
def register(mandate: Digest, body: Protocol, db: DB):
    approval = db.get(Approval, mandate)
    check(approval, "Missing mandate")
    db.scalar(select(Standby).where(Standby.id == approval.agent_id).with_for_update())
    m = Mandate.model_validate(approval.contract)
    terms = m.terms
    start, end = millis(terms.start), millis(terms.end)
    check(
        current(db, approval.agent_id) == approval
        and m.digest() == mandate
        and terms.experiment
        and body.benchmark in terms.listings
    )
    check(
        millis(approval.approved_at) <= now() < start
        and all(
            x.span_seconds * 1000 < end - start
            for x in (body.minimum.tight, body.minimum.wide)
        ),
        "Preregister before observation",
    )
    plan = body.model_dump(mode="json") | {
        "agent": str(m.agent_id),
        "portfolio": str(terms.paper_risk.portfolio),
        "mandate": mandate,
        "version": VERSION,
        "start": start,
        "end": end,
        "universe": sorted(terms.listings),
        "commit": terms.experiment.source_commit,
        "equity_cents": m.registration.virtual_usdt_cents,
    }
    return save(db, mandate, "audit_plan", "root", plan)


def material(db, mandate, lock=False):
    plan = lookup(db, mandate, "audit_plan", "root")
    if not plan:
        raise HTTPException(404, "Unknown audit")
    if lock:
        db.scalar(
            select(Standby)
            .where(Standby.id == UUID(plan.record["agent"]))
            .with_for_update()
        )
    return inputs(db, plan.record, now())


@router.get("/{mandate}/inputs")
def work(mandate: Digest, signature: Signature, db: DB):
    verify(mandate, "inputs", {}, signature)
    return material(db, mandate)


@router.post("/{mandate}/reports")
def publish(mandate: Digest, body: dict, signature: Signature, db: DB):
    verify(mandate, "reports", body, signature)
    data = material(db, mandate, True)
    check(
        data["gate"]["status"] == "eligible"
        and body.get("input_digest") == _digest(data),
        "Stale or insufficient evidence",
    )
    check(
        body.get("version") == VERSION
        and body.get("policy_change") is False
        and body.get("order_rights") is False
    )
    cases = {c["episode"]: c for c in data["cases"]}
    rows = body.get("cases")
    check(
        isinstance(rows, list)
        and len(rows) == len(cases)
        and all(isinstance(r, dict) and isinstance(r.get("episode"), str) for r in rows)
        and {r.get("episode") for r in rows} == cases.keys()
    )
    repeats = {}
    for row in rows:
        c = cases[row["episode"]]
        job = c["job"]
        check(
            row.get("decision") == job["decision_id"]
            and row.get("assessment") == c["assessment"]
            and row.get("regime") == c["regime"]
            and row.get("forced") == c["forced"]
            and row.get("close_assessment")
            == (c["close"]["assessment"] if c["close"] else None)
            and row.get("listing") == job["answer"]["listing"]
            and row.get("review") == c["review"]
            and row.get("reflection") == c["reflection"]["assessment"]
            and row.get("forecast")
            == ((c["debate"] or {}).get("original") or job["answer"])["forecast"]
            and row.get("snapshot") == job["evidence"][0]
            and row.get("terminal") == c["reflection"]["terminal_frame"]
            and row.get("net_usdt") == c["reflection"]["net_usdt"]
        )
        check(isinstance(row.get("errors"), list))
        for error in row["errors"]:
            check(isinstance(error, str))
            repeats.setdefault(error, set()).add(c["episode"])
    proposals = body.get("proposals")
    check(
        isinstance(proposals, list)
        and all(
            isinstance(p, dict)
            and isinstance(p.get("test"), str)
            and p["test"].strip()
            and isinstance(p.get("error"), str)
            and isinstance(p.get("episodes"), list)
            and all(isinstance(e, str) for e in p["episodes"])
            and len(p["episodes"]) == len(set(p["episodes"]))
            for p in proposals
        )
    )
    required = {k: v for k, v in repeats.items() if len(v) > 1}
    check(
        len(proposals) == len(required)
        and {p.get("error"): set(p["episodes"]) for p in proposals} == required
    )
    return save(db, mandate, "audit_report", body["input_digest"], body)


@router.post("/{mandate}/review", dependencies=founder)
def review(mandate: Digest, body: Review, signature: Signature, db: DB):
    record = body.model_dump(mode="json")
    verify(mandate, "review", record, signature)
    data = material(db, mandate, True)
    report = lookup(db, mandate, "audit_report", _digest(data))
    check(
        report
        and report.digest == body.report
        and data["gate"]["status"] == "eligible",
        "Stale audit",
    )
    if body.verdict == "refer_for_testing":
        check(
            report.record["proposals"]
            and body.ri_object
            and links(
                db,
                {"event_id": report.digest, "report_digest": _digest(report.record)},
                record,
            ),
            "Protected RI reference required",
        )
    else:
        check(not body.ri_object)
    return save(db, mandate, "audit_review", report.digest, record)


@router.get("/{mandate}/history", dependencies=founder)
def history(mandate: Digest, db: DB):
    return list(
        db.scalars(
            select(ComparisonEvent)
            .where(ComparisonEvent.cohort == namespace(mandate))
            .order_by(ComparisonEvent.observed_ms, ComparisonEvent.digest)
        )
    )


@router.get("", dependencies=arm_a_pilot.controls)
def overview(db: DB):
    result = []
    for p in db.scalars(
        select(ComparisonEvent).where(ComparisonEvent.kind == "audit_plan")
    ):
        data = inputs(db, p.record, now())
        report = lookup(db, p.mandate, "audit_report", _digest(data))
        review = (
            lookup(db, p.mandate, "audit_review", report.digest) if report else None
        )
        result.append(
            {
                "plan": p.record,
                "gate": data["gate"],
                "report_digest": report.digest if report else None,
                "report": report.record if report else None,
                "review": review.record["verdict"] if review else None,
                "policy_change": False,
            }
        )
    return result
