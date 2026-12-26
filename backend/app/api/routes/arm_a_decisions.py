"""VM2 journal. VM1 signs a restricted paper envelope, never a dispatch grant."""

import hmac
import os
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.routes import arm_a
from app.core.config import read_secret
from app.models.arm_a import Approval, AttentionLog, DecisionEvent, Standby
from app.schemas.arm_a import Mandate
from app.schemas.arm_a_coverage import Decision
from app.schemas.arm_a_decision import Answer, Finish, Protection, Reserve
from app.services.arm_a_attention import advance, current
from app.services.quantitative_receipt import _digest

router = APIRouter(prefix="/v1/arm-a/{agent_id}/session")
Signature = Annotated[str, Header(alias="X-Arm-Signature")]
VERSION = "arm-a-004/v1"


def check(ok):
    if not ok:
        raise HTTPException(409, "Unconfirmed decision input")


def begin(db, agent_id, kind, source, body, signature):
    key = read_secret(os.getenv("ARM_A_DECISION_KEY_FILE"))
    digest = _digest([VERSION, str(agent_id), kind, body.model_dump(mode="json")])
    if (
        not key
        or len(key) < 32
        or not hmac.compare_digest(
            hmac.digest(key.encode(), digest.encode(), "sha256").hex().encode(),
            signature.encode(),
        )
    ):
        raise HTTPException(403, "VM1 signature required")
    agent = db.scalar(select(Standby).where(Standby.id == agent_id).with_for_update())
    check(agent)
    events = select(DecisionEvent).where(DecisionEvent.agent_id == agent_id)
    old = db.scalar(
        events.where(DecisionEvent.kind == kind, DecisionEvent.source_id == source)
    )
    if old:
        check(old.request_digest == digest)
        return agent, old
    last = db.scalar(events.order_by(DecisionEvent.sequence.desc()).limit(1))
    row = DecisionEvent(
        id=uuid4(),
        agent_id=agent_id,
        kind=kind,
        source_id=source,
        request_digest=digest,
        sequence=last.sequence + 1 if last else 1,
    )
    return agent, row


def publish(db, row, agent, episode, mandate, observed, parent, **data):
    row.record = dict(
        schema=VERSION,
        event_id=str(row.id),
        sequence=row.sequence,
        kind=row.kind,
        producer="vm1",
        role={"protect": "paper_protection", "execution": "bulletproof"}.get(
            row.kind, "codex_worker"
        ),
        mode="paper",
        agent_id=str(agent.id),
        journal_id=str(agent.journal_id),
        session_id=str(agent.session_id),
        episode_id=str(episode),
        mandate=mandate,
        observed_ms=observed,
        parent_event_id=parent,
        access="founder",
        dispatch_authority=False,
        **data,
    )
    db.add(row)
    db.commit()


def response(row):
    result = row.record | {"committed_at": row.committed_at}
    if row.kind == "reserve":
        result["output_schema"] = Answer.model_json_schema()
    return result


def attention(db, agent_id):
    return db.scalar(
        select(AttentionLog)
        .where(AttentionLog.agent_id == agent_id)
        .order_by(AttentionLog.revision.desc())
        .limit(1)
    )


@router.post("/reserve")
def reserve(agent_id: UUID, body: Reserve, db: arm_a.Database, signature: Signature):
    agent, row = begin(db, agent_id, "reserve", body.wake, body, signature)
    if row.record:
        return response(row) | {"first_delivery": False}
    head = current(db, agent_id)
    check(head and head.digest == body.mandate and agent.session_id == body.session_id)
    mandate = Mandate.model_validate(head.contract)
    terms = mandate.terms
    risk = terms.paper_risk
    check(
        mandate.digest() == head.digest
        and mandate.agent_id == agent_id
        and risk
        and risk.portfolio == body.portfolio
        and risk.environment == body.environment
        and terms.model == "codex"
        and set(terms.tools) == {"snapshot", "own_account", "own_journal"}
    )
    log = attention(db, agent_id)
    check(log and log.mandate == head.digest)
    active = log.state["active"]
    check(active and active["wake"] == body.wake and not active.get("invalidated"))
    review = db.scalar(
        select(AttentionLog).where(
            AttentionLog.agent_id == agent_id,
            AttentionLog.mandate == head.digest,
            AttentionLog.event["wake"].as_string() == body.wake,
            AttentionLog.event["status"].as_string() == "review",
        )
    )
    entry, frame = arm_a.latest_frame(db)
    now = int(arm_a.now_utc().timestamp() * 1000)
    check(
        review
        and entry.digest == review.frame
        and log.at_ms <= now < active["deadline"]
        and frame.as_of <= now
        and set(frame.inventory.values()) == {"ok"}
    )
    check(
        body.reconciled
        and 0 <= now - body.as_of_ms <= terms.max_quote_age_ms
        and body.remaining_exposure_cents <= terms.max_exposure_usdt_cents
        and body.remaining_daily_loss_cents <= terms.daily_drawdown_usdt_cents
        and body.remaining_total_loss_cents <= terms.total_drawdown_usdt_cents
        and set(body.rules) == set(terms.listings)
        and set(body.positions) <= set(body.rules)
        and all(
            o.listing in body.rules and o.remaining_signed_cents for o in body.orders
        )
        and len({o.id for o in body.orders}) == len(body.orders)
    )
    history = select(DecisionEvent).where(
        DecisionEvent.agent_id == agent_id,
        DecisionEvent.record["mandate"].as_string() == head.digest,
    )
    spent = db.scalar(
        select(
            func.coalesce(
                func.sum(DecisionEvent.record["reserved_cents"].as_integer()), 0
            )
        ).where(
            DecisionEvent.agent_id == agent_id,
            DecisionEvent.kind == "reserve",
            DecisionEvent.record["mandate"].as_string() == head.digest,
        )
    )
    cost = int(os.getenv("ARM_A_CALL_CEILING_CENTS", "0"))
    check(
        0 < cost <= terms.max_cost_usd_cents - spent
        and log.state["calls"] <= terms.max_calls
    )
    prior = [
        {"id": str(r.id), "answer": r.record["answer"]}
        for r in db.scalars(
            history.where(
                DecisionEvent.kind == "finish",
                DecisionEvent.record["status"].as_string() == "journaled",
            )
            .order_by(DecisionEvent.sequence.desc())
            .limit(3)
        )
    ]
    context = {
        "prompt_version": VERSION,
        "terms": terms.model_dump(mode="json"),
        "snapshot": entry.digest,
        "market": review.event["seen"],
        "account": body.model_dump(mode="json"),
        "prior": prior,
        "cutoff_ms": now,
        "deadline_ms": min(
            active["deadline"], body.as_of_ms + terms.max_quote_age_ms + 1
        ),
        "horizon_ms": active["horizon_ms"],
        "remaining_calls": terms.max_calls - log.state["calls"],
        "remaining_cost_cents": terms.max_cost_usd_cents - spent - cost,
    }
    publish(
        db,
        row,
        agent,
        body.episode_id,
        head.digest,
        now,
        body.wake,
        wake=body.wake,
        context=context,
        context_digest=_digest(context),
        reserved_cents=cost,
        evidence=[entry.digest, row.request_digest],
    )
    return response(row) | {"first_delivery": True}


def grounded(answer, c, now):
    quotes = {m["listing"]: m["view"] for m in c["market"]}
    view = quotes.get(answer.listing, {})
    acct = c["account"]
    before = acct["positions"].get(answer.listing, 0)
    target = answer.target_signed_cents
    action = answer.action
    intended = action in ("enter", "resize", "cancel", "exit")
    if intended:
        if not answer.expires_ms or not now < answer.expires_ms <= c["deadline_ms"]:
            return False
    elif answer.expires_ms is not None:
        return False
    if (answer.cancel_order is not None) != (action == "cancel"):
        return False
    if action == "cancel" and not any(
        o["id"] == str(answer.cancel_order) and o["listing"] == answer.listing
        for o in acct["orders"]
    ):
        return False
    if not {
        "enter": not before and target,
        "resize": before * target > 0 and target != before,
        "exit": before and not target,
        "hold": before and before == target,
        "cancel": before == target,
        "abstain": before == target,
    }[action]:
        return False
    if abs(target) > abs(before) and (
        abs(target) - abs(before) > acct["remaining_exposure_cents"]
        or abs(target) > c["terms"]["max_exposure_usdt_cents"]
        or not min(
            acct["remaining_daily_loss_cents"], acct["remaining_total_loss_cents"]
        )
    ):
        return False
    if not (
        answer.horizon_ms == c["horizon_ms"]
        and answer.evidence_field != answer.contrary_field
        and view.get(answer.evidence_field) == answer.evidence_value
        and view.get(answer.contrary_field) == answer.contrary_value
    ):
        return False

    def cites(note, field, value):
        return field in note.split() and value in note.split()

    return (
        cites(answer.strongest_objection, answer.contrary_field, answer.contrary_value)
        and cites(answer.opportunity_case, answer.evidence_field, answer.evidence_value)
        and answer.opportunity in answer.opportunity_case.lower().split()
        and answer.opportunity in answer.why_now.lower().split()
        and any(f in answer.invalidation.split() for f in view)
        and len(
            {
                v.lower()
                for v in [
                    answer.strongest_objection,
                    answer.alternative_explanation,
                    answer.why_now,
                    answer.opportunity_case,
                    answer.invalidation,
                ]
            }
        )
        == 5
    )


@router.post("/finish")
def finish(agent_id: UUID, body: Finish, db: arm_a.Database, signature: Signature):
    agent, row = begin(db, agent_id, "finish", str(body.reservation), body, signature)
    if row.record:
        return response(row)
    reservation = db.get(DecisionEvent, body.reservation)
    check(
        reservation
        and reservation.agent_id == agent_id
        and reservation.kind == "reserve"
    )
    r = reservation.record
    c = r["context"]
    check(body.context_digest == r["context_digest"] == _digest(c))
    log = attention(db, agent_id)
    head = current(db, agent_id)
    check(c["cutoff_ms"] <= body.observed_ms <= int(arm_a.now_utc().timestamp() * 1000))
    status = "expired"
    if (
        head
        and head.digest == r["mandate"]
        and log
        and log.mandate == head.digest
        and (log.state["active"] or {}).get("wake") == r["wake"]
    ):
        entry, frame = arm_a.latest_frame(db)
        now = int(arm_a.now_utc().timestamp() * 1000)
        check(now >= log.at_ms and c["cutoff_ms"] <= body.observed_ms <= now)
        mandate = Mandate.model_validate(head.contract)
        check(mandate.digest() == head.digest)
        if now < int(mandate.terms.end.timestamp() * 1000):
            state, event = advance(
                mandate, frame, entry.digest, Decision(wake=r["wake"]), log.state, now
            )
            db.add(
                AttentionLog(
                    agent_id=agent_id,
                    revision=log.revision + 1,
                    at_ms=now,
                    mandate=head.digest,
                    frame=entry.digest,
                    state=state,
                    event=event | {"decision_id": str(row.id)},
                )
            )
            if (
                event["status"] == "reviewed"
                and now < c["deadline_ms"]
                and entry.digest == c["snapshot"]
            ):
                status = body.outcome
                if status == "answer":
                    try:
                        answer = Answer.model_validate(body.answer)
                        status = "journaled" if grounded(answer, c, now) else "invalid"
                    except ValidationError:
                        status = "invalid"
    publish(
        db,
        row,
        agent,
        r["episode_id"],
        r["mandate"],
        body.observed_ms,
        str(reservation.id),
        status=status,
        decision_id=str(row.id),
        intent_id=str(uuid4())
        if status == "journaled"
        and answer.action in {"enter", "exit", "resize", "cancel"}
        else None,
        wake=r["wake"],
        model=c["terms"]["model"],
        model_version=c["terms"]["model_version"],
        prompt_version=c["prompt_version"],
        cutoff_ms=c["cutoff_ms"],
        evidence=r["evidence"],
        answer=answer.model_dump(mode="json") if status == "journaled" else None,
    )
    return response(row)


@router.post("/protect")
def protect(agent_id: UUID, body: Protection, db: arm_a.Database, signature: Signature):
    agent, row = begin(db, agent_id, "protect", str(body.event_id), body, signature)
    if not row.record:
        approval = db.get(Approval, body.mandate)
        check(
            approval
            and approval.agent_id == agent_id
            and body.listing in Mandate.model_validate(approval.contract).terms.listings
            and body.observed_ms <= arm_a.now_utc().timestamp() * 1000
        )
        publish(
            db,
            row,
            agent,
            body.episode_id,
            body.mandate,
            body.observed_ms,
            str(body.event_id),
            protection=body.model_dump(mode="json"),
            evidence=[body.evidence],
        )
    return response(row)
