"""VM2 append-only assessment, correction and independent review."""

import hmac
import itertools
import os
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select

from app.api.routes import arm_a
from app.api.routes.arm_a_decisions import Signature, check
from app.core.config import read_secret
from app.core.security import require_founder_channel
from app.models.arm_a import Approval, DecisionEvent, Standby
from app.models.evidence import CanonicalEvidenceObject
from app.models.execution_telemetry import ExecutionTelemetryReplay
from app.schemas.arm_a import Contract, Digest
from app.schemas.arm_a_coverage import Number
from app.services.arm_a_fleet import lanes
from app.services.arm_a_reflection import VERSION, queue, recurring
from app.services.lifecycle import is_active_expression
from app.services.quantitative_receipt import _digest

router = APIRouter(prefix="/v1/arm-a/{agent_id}")
founder = [Depends(require_founder_channel)]
Note = Annotated[str, Field(min_length=1, max_length=2048)]


class Assessment(Contract):
    subject: Digest
    input_digest: Digest
    previous: UUID | None
    report: dict


class Failure(Contract):
    subject: Digest
    input_digest: Digest
    previous: UUID | None
    failure: Literal["reconciliation_or_evidence", "local_storage", "arithmetic"]


class Review(Contract):
    assessment: UUID
    report_digest: Digest
    previous: UUID | None
    verdict: Literal["accept", "dispute"]
    reason: Note
    lesson: Note | None = None
    ri_object: UUID | None = None
    execution_replay: UUID | None = None


class Correction(Contract):
    fill: Digest
    previous: UUID | None
    fill_price: Number
    fee: Number
    evidence: Digest
    reason: Note


def authorize(agent, mandate, kind, body, signature):
    worker = read_secret(os.getenv("ARM_A_REFLECTION_KEY_FILE"))
    scoped = os.getenv("ARM_A_REFLECTION_MANDATE") == mandate
    if os.getenv("ARM_A_REFLECTION_FLEET_FILE"):
        keys = {
            digest: read_secret(path)
            for digest, path in lanes("ARM_A_REFLECTION_FLEET_FILE").items()
        }
        worker = keys.get(mandate)
        scoped = bool(worker) and len(set(keys.values())) == len(keys)
    reviewer = read_secret(os.getenv("ARM_A_REVIEW_KEY_FILE"))
    key = worker if kind in ("work", "assessment", "assess_failed") else reviewer
    token = _digest([VERSION, str(agent), mandate, kind, body])
    if (
        not key
        or len(key) < 32
        or worker == reviewer
        or (kind in ("work", "assessment", "assess_failed") and not scoped)
        or not hmac.compare_digest(
            hmac.digest(key.encode(), token.encode(), "sha256").hex().encode(),
            signature.encode(),
        )
    ):
        raise HTTPException(403, "Independent reflection credentials required")
    return token


def scope(db, agent_id, mandate):
    approval = db.get(Approval, mandate)
    check(approval and approval.agent_id == agent_id)
    return queue(db, approval, int(arm_a.now_utc().timestamp() * 1000))


@router.get("/session/reflections")
def work(
    agent_id: UUID,
    mandate: Digest,
    signature: Signature,
    db: arm_a.Database,
    paths: bool = False,
):
    authorize(agent_id, mandate, "work", {"paths": True} if paths else {}, signature)
    batch = []
    for item in scope(db, agent_id, mandate):
        current = item["current"]
        repair = (
            current
            and "missing terminal quote" in current["body"]["report"]["unresolved"]
        )
        due = item["state"] in ("missing", "late", "failed") or repair
        tracking = bool(item.get("tracking"))
        pending = item["state"] == "pending" and item["job"]["phase"] != "daily"
        if due or (paths and (tracking or pending)):
            row = {k: item[k] for k in ("job", "input_digest", "previous")}
            row["terminal_only"] = bool(current)
            if paths:
                row.update(tracking=tracking, capture_only=not due)
            batch.append(row)
    if not paths:
        return batch
    from datetime import datetime

    end = datetime.fromisoformat(
        db.get(Approval, mandate).contract["terms"]["end"].replace("Z", "+00:00")
    )
    return {
        "agent": str(agent_id),
        "mandate": mandate,
        "work": batch,
        "retire": not batch and arm_a.now_utc() >= end,
    }


def links(db, r, review):
    refs = {}
    if review.get("ri_object"):
        obj = db.scalar(
            select(CanonicalEvidenceObject).where(
                CanonicalEvidenceObject.id == UUID(review["ri_object"]),
                CanonicalEvidenceObject.project == "arm-a",
                CanonicalEvidenceObject.access_class == "protected",
                is_active_expression(),
            )
        )
        if (
            not obj
            or obj.payload.get("kind") != "episode"
            or ("arm-a:" + r["event_id"] + ":" + r["report_digest"])
            not in obj.payload.get("protected_references", [])
        ):
            return None
        refs["RI-010"] = str(obj.id)
    if review.get("execution_replay"):
        replay = db.get(ExecutionTelemetryReplay, UUID(review["execution_replay"]))
        if not replay or replay.environment not in ("demo", "shadow"):
            return None
        events = replay.projection.get(
            "event_history", replay.projection.get("events", [])
        )
        if not any(
            e.get("payload", {}).get("mode") == "paper"
            and e.get("payload", {}).get("arm_a_event_id") in r["fills"]
            for e in events
        ):
            return None
        refs["EXEC-011"] = str(replay.id)
    return refs


def validate_report(job, report):
    check(
        "net_usdt" in report
        and (report["net_usdt"] is None or isinstance(report["net_usdt"], str))
    )
    check(
        all(
            isinstance(p, dict)
            and isinstance(p.get("mid"), str)
            and type(p.get("ms")) is int
            and job["start"] < p["ms"] <= job["due"]
            for p in report.get("price_path", [])
        )
        if isinstance(report.get("price_path", []), list)
        else False
    )
    check(
        report.get("phase") == job["phase"]
        and all(
            isinstance(report.get(k), str) and 0 < len(report[k]) <= 2048
            for k in (
                "assessment",
                "missed",
                "alternative",
                "follow_up",
                "change_condition",
            )
        )
    )
    check(
        all(
            isinstance(report.get(k), list)
            for k in ("unresolved", "anomalies", "position_path")
        )
    )
    check(
        all(
            isinstance(x, str) and len(x) <= 512
            for x in report["unresolved"] + report["anomalies"]
        )
    )
    check(
        set(report["anomalies"])
        <= {"false_premise", "forecast_miss", "corrected_execution", "cost_overrun"}
    )
    check(
        report["assessment"]
        in (
            "inconclusive",
            "contradicted despite gain",
            "contradicted",
            "supported despite loss",
            "supported",
            "realized portfolio only",
        )
    )
    check(
        report.get("costs") is None
        or isinstance(report["costs"], dict)
        and set(report["costs"]) == {"gross", "fees", "funding"}
    )
    events = [
        e
        for e in job["events"]
        if e["observed_ms"] >= job["start"]
        and (
            not job.get("portfolio_leg")
            or e["listing"] + "/" + e["side"] == job["portfolio_leg"]
        )
    ]
    check(
        all(isinstance(p, dict) for p in report["position_path"])
        and [p.get("event") for p in report["position_path"]]
        == [e["event_id"] for e in events]
    )
    fixes = {f["fill"]: f for f in job["corrections"]}
    for e, p in zip(events, report["position_path"], strict=True):
        revised = e | fixes.get(e["event_id"], {})
        check(
            p.get("quantity") == e["quantity"]
            and p.get("ms") == e["observed_ms"]
            and p.get("decision") == e["decision_id"]
            and p.get("fee") == revised["fee"]
            and p.get("fill")
            == (revised["fill_price"] if Decimal(e["fill_quantity"]) else None)
        )
    fills = [e["event_id"] for e in events if Decimal(e["fill_quantity"])]
    check(
        report.get("fill_count") == len(fills)
        and (
            job["phase"] == "daily"
            or bool(events and events[-1]["kind"] == "closed")
            == (report.get("net_usdt") is not None)
        )
    )
    if job["phase"] == "daily":
        check("claims" not in report and not report["anomalies"])
    else:
        a = job["answer"]
        check(
            report.get("action") == a["action"]
            and report.get("alternative") == a["alternative_explanation"]
            and report.get("disposition") == job.get("disposition", [])
        )
        points = report.get("price_path", [])
        terminal = report.get("terminal_frame")
        check(
            not terminal
            or (
                points
                and terminal == points[-1].get("frame")
                and job["due"] - points[-1]["ms"] <= job["age"]
            )
        )
        check(bool(terminal) == ("missing terminal quote" not in report["unresolved"]))
        check(
            not terminal
            or all(p["ms"] <= q["ms"] for p, q in itertools.pairwise(points))
        )
        check(
            report.get("forecast") == a["forecast"]
            and isinstance(report.get("claims"), list)
            and all(
                isinstance(c, dict)
                and c.get("status") in ("unknown", "supported", "contradicted")
                and (
                    c["status"] == "unknown"
                    or (terminal and c.get("frame") == terminal)
                )
                for c in report["claims"]
            )
        )
        check(
            [c.get("claim") for c in report["claims"]]
            == [s.strip() for s in a["assumptions"].split(";") if s.strip()]
        )
        check(report.get("forecast_status") in ("unknown", "supported", "contradicted"))
        if job["phase"] == "close" or not report.get("terminal_frame"):
            check(
                report["forecast_status"] == "unknown"
                and report.get("brier") is None
                and all(c["status"] == "unknown" for c in report["claims"])
            )
    return fills


def append(db, agent_id, mandate, kind, body, signature):
    data = body.model_dump(mode="json")
    token = authorize(agent_id, mandate, kind, data, signature)
    agent = db.scalar(select(Standby).where(Standby.id == agent_id).with_for_update())
    check(agent)
    history = select(DecisionEvent).where(DecisionEvent.agent_id == agent_id)
    old = db.scalar(
        history.where(DecisionEvent.kind == kind, DecisionEvent.source_id == token)
    )
    if old:
        return old.record
    items = scope(db, agent_id, mandate)
    now = int(arm_a.now_utc().timestamp() * 1000)
    details = {}
    if kind in ("assessment", "assess_failed"):
        item = next((i for i in items if i["job"]["subject"] == body.subject), None)
        check(
            item
            and item["state"] != "pending"
            and item["input_digest"] == body.input_digest
            and item["previous"] == data["previous"]
        )
        j = item["job"]
        subject = body.subject
        parent = body.previous or (j["parent"] if j["phase"] != "daily" else None)
        episode = j.get("episode")
        decision = j.get("decision_id")
        if kind == "assess_failed":
            check(not item["current"])
            details = {
                "input_digest": body.input_digest,
                "phase": j["phase"],
                "due": j["due"],
            }
        else:
            fills = validate_report(j, body.report)
            if item["current"]:
                prior = item["current"]["body"]["report"]
                check(
                    "missing terminal quote" in prior["unresolved"]
                    and body.report.get("terminal_frame")
                    and "missing terminal quote" not in body.report["unresolved"]
                )
            details = {
                "input_digest": body.input_digest,
                "phase": j["phase"],
                "due": j["due"],
                "report_digest": _digest(body.report),
                "fills": fills,
                "evidence": j.get("evidence", []),
            }
    else:
        if kind == "assess_review":
            subject = data["assessment"]
            r = next(
                (
                    i["current"]
                    for i in items
                    if i["current"] and i["current"]["event_id"] == subject
                ),
                None,
            )
            check(
                r
                and body.report_digest == r["report_digest"]
                and links(db, r, data) is not None
            )
            if body.verdict == "accept":
                check(
                    r["phase"] != "close"
                    and body.lesson
                    and body.lesson.strip()
                    and not r["body"]["report"]["unresolved"]
                    and all(
                        c["status"] != "unknown"
                        for c in r["body"]["report"].get("claims", [])
                    )
                )
            elif body.lesson:
                raise HTTPException(409, "Disputed lessons cannot be reused")
        else:
            subject = body.fill
            row = db.scalar(
                history.where(
                    DecisionEvent.kind == "execution",
                    DecisionEvent.source_id == subject,
                )
            )
            check(
                row
                and row.record["mandate"] == mandate
                and row.record["fill_id"] == subject
                and Decimal(body.fill_price) > 0
                and Decimal(body.fee) >= 0
            )
            r = row.record
        previous = db.scalar(
            history.where(
                DecisionEvent.kind == kind,
                DecisionEvent.record["subject"].as_string() == subject,
            )
            .order_by(DecisionEvent.sequence.desc())
            .limit(1)
        )
        check((str(previous.id) if previous else None) == data["previous"])
        parent = body.previous or r["event_id"]
        episode = r["episode_id"]
        decision = r["decision_id"]
    last = db.scalar(history.order_by(DecisionEvent.sequence.desc()).limit(1))
    ident = uuid4()
    seq = last.sequence + 1 if last else 1
    record = dict(
        schema=VERSION,
        event_id=str(ident),
        sequence=seq,
        kind=kind,
        producer="vm1" if kind in ("assessment", "assess_failed") else "vm2",
        role="bulletproof"
        if kind in ("assessment", "assess_failed")
        else "independent_reviewer",
        mode="paper",
        agent_id=str(agent.id),
        journal_id=str(agent.journal_id),
        session_id=str(agent.session_id),
        episode_id=episode,
        decision_id=decision,
        mandate=mandate,
        observed_ms=now,
        parent_event_id=str(parent) if parent else None,
        access="founder",
        dispatch_authority=False,
        subject=subject,
        body=data,
        **details,
    )
    db.add(
        DecisionEvent(
            id=ident,
            agent_id=agent_id,
            sequence=seq,
            kind=kind,
            source_id=token,
            request_digest=token,
            record=record,
        )
    )
    db.commit()
    return record


@router.post("/session/reflections")
def submit(
    agent_id: UUID,
    mandate: Digest,
    body: Assessment | Failure,
    signature: Signature,
    db: arm_a.Database,
):
    return append(
        db,
        agent_id,
        mandate,
        "assess_failed" if isinstance(body, Failure) else "assessment",
        body,
        signature,
    )


@router.post("/reflections/review", dependencies=founder)
def review(
    agent_id: UUID,
    mandate: Digest,
    body: Review,
    signature: Signature,
    db: arm_a.Database,
):
    return append(db, agent_id, mandate, "assess_review", body, signature)


@router.post("/reflections/correct", dependencies=founder)
def correct(
    agent_id: UUID,
    mandate: Digest,
    body: Correction,
    signature: Signature,
    db: arm_a.Database,
):
    return append(db, agent_id, mandate, "assess_fix", body, signature)


@router.get("/reflections", dependencies=founder)
def retrieve(agent_id: UUID, mandate: Digest, db: arm_a.Database):
    items = scope(db, agent_id, mandate)
    lessons = []
    for item in items:
        if item["state"] != "accept":
            continue
        r = item["current"]
        review = item["review"]
        refs = links(db, r, review["body"])
        if refs is not None:
            lessons.append(
                {
                    "assessment": r["event_id"],
                    "review": review["event_id"],
                    "lesson": review["body"]["lesson"],
                    "links": refs,
                }
            )
    return {
        "status": [
            {
                "subject": i["job"]["subject"],
                "phase": i["job"]["phase"],
                "due": i["job"]["due"],
                "state": i["state"],
                "assessment": i["current"] and i["current"]["event_id"],
                "unresolved": i["current"]
                and i["current"]["body"]["report"]["unresolved"],
            }
            for i in items
        ],
        "lessons": lessons,
        "rq_008": recurring(items),
        "dispatch_authority": False,
    }
