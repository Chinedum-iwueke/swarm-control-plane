"""Founder-only previews and approvals. No workers, credentials or dispatch."""

import hmac
import os
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import read_secret
from app.core.security import require_founder_channel, require_orchestrator
from app.db.session import get_db
from app.models.arm_a import (
    Approval,
    AttentionLog,
    DecisionEvent,
    MarketFrame,
    RiskEvent,
    Standby,
)
from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.schemas.arm_a import Confirmation, Mandate, Objective, Registration
from app.schemas.arm_a_coverage import Decision, Watch, verify_frame
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
from app.services.arm_a_attention import advance, current, fresh
from app.services.arm_a_experiment import authorize, compile_experiment
from app.services.arm_a_fleet import lanes, parallel_allowed
from app.services.arm_a_reflection import summary as reflection_summary
from app.services.arm_a_risk import decision_parent, signature
from app.services.quantitative_receipt import _digest

Database = Annotated[Session, Depends(get_db)]
router = APIRouter(
    prefix="/v1/arm-a", tags=["arm-a"], dependencies=[Depends(require_founder_channel)]
)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def decision_reason(db, event):
    record = event.record
    if record.get("reason") or record["status"] != "expired":
        return record.get("reason", record["status"])
    # Older finishes lost the outcome on expiry. Only recover an exact
    # authenticated request match. Never infer a timeout from age alone.
    reservation = db.get(DecisionEvent, UUID(record["parent_event_id"]))
    if reservation:
        for outcome in ("timeout", "capacity"):
            body = {
                "reservation": record["parent_event_id"],
                "context_digest": reservation.record["context_digest"],
                "observed_ms": record["observed_ms"],
                "answer": None,
                "outcome": outcome,
            }
            if (
                _digest([record["schema"], record["agent_id"], "finish", body])
                == event.request_digest
            ):
                return outcome
    return "expired"


def mandate_state(
    terms: Objective, now: datetime, *, open_risk: bool | None = None
) -> str:
    if now < terms.start:
        return "scheduled"
    if now < terms.end:
        return "in_window"
    return "expired" if open_risk is False else "expired_monitor_until_reconciled"


def save(db: Session, row: Approval | Standby | AttentionLog) -> None:
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "Slot, identity or mandate revision already occupied"
        ) from exc


def snapshot(db: Session, row: Standby) -> dict:
    head = current(db, row.id)
    result = {
        "agent_id": row.id,
        "identity": row.identity,
        "slot": row.slot,
        "virtual_usdt_cents": row.virtual_usdt_cents,
        "session_id": row.session_id,
        "context_id": row.context_id,
        "journal_id": row.journal_id,
        "status": "standby",
        "model_enabled": False,
        "order_rights": False,
        "mandate": None,
    }
    if head:
        mandate = Mandate.model_validate(head.contract)
        if mandate.digest() != head.digest or mandate.agent_id != row.id:
            raise HTTPException(409, "Mandate integrity check failed")
        result["mandate"] = {
            "proposal": mandate,
            "digest": head.digest,
            "approved_at": head.approved_at,
            "state": mandate_state(mandate.terms, now_utc()),
        }
    return result


@router.post("/roster", status_code=201)
def register(body: Registration, db: Database):
    row = Standby(**body.model_dump())
    save(db, row)
    return snapshot(db, row)


@router.get("/roster")
def roster(db: Database):
    return [
        snapshot(db, row) for row in db.scalars(select(Standby).order_by(Standby.slot))
    ]


def checkpoint(db, head, terms, now):
    from decimal import Decimal
    from app.schemas.arm_a import Continuation

    if not head or not terms.experiment:
        return None
    prior = Mandate.model_validate(head.contract)
    old = prior.terms
    if not old.experiment or old.paper_risk.portfolio != terms.paper_risk.portfolio:
        return None
    if (
        head.digest != prior.digest()
        or old.end > now
        or terms.start < old.end
        or old.experiment.cohort != terms.experiment.cohort
        or (old.experiment.positions and not terms.experiment.positions)
        or any(x.policy and x.policy.pool for x in (old.experiment, terms.experiment))
    ):
        raise HTTPException(
            409, "Require expired matching book without an outstanding shared pool"
        )
    from app.services.arm_a_lineage import last_execution

    state = last_execution(db, head.agent_id, old.paper_risk.portfolio) or {}
    if state and (
        Decimal(state["remaining"])
        or Decimal(state["quantity"])
        or state.get("book", {}).get("legs")
        or state["halt"]
    ):
        raise HTTPException(409, "Prior watchdog retains open exposure or halt")
    pending = select(RiskEvent).where(
        RiskEvent.agent_id == head.agent_id,
        RiskEvent.projection["mandate"].as_string() == head.digest,
        RiskEvent.projection["status"].as_string() == "reserved",
    )
    for risk in db.scalars(pending):
        if not db.scalar(
            select(DecisionEvent)
            .where(
                DecisionEvent.agent_id == head.agent_id,
                DecisionEvent.kind == "execution",
                DecisionEvent.record["execution"]["risk"].as_string() == risk.receipt,
            )
            .limit(1)
        ):
            raise HTTPException(409, "Reconcile outstanding reservation")
    return Continuation(
        parent=head.digest,
        event=state.get("event_id", "0" * 64),
        sequence=state.get("sequence", 0),
        account=_digest(
            [
                str(head.agent_id),
                prior.registration.model_dump(),
                str(old.paper_risk.portfolio),
            ]
        ),
    )


@router.post("/{agent_id}/preview")
def preview(agent_id: UUID, body: Objective, db: Database) -> Confirmation:
    row = db.get(Standby, agent_id)
    if not row:
        raise HTTPException(404, "Unknown standby identity")
    if body.end <= now_utc():
        raise HTTPException(422, "Mandate already expired")
    head = current(db, agent_id)
    try:
        carry = checkpoint(db, head, body, now_utc())
        proposal = Mandate(
            continuation=carry,
            agent_id=agent_id,
            registration=Registration.model_validate(row, from_attributes=True),
            previous=head.digest if head else None,
            terms=body,
            interpretation=Mandate.interpret(body)
            + (
                f" Continue the same account at event {carry.event}, sequence {carry.sequence}. Preserve all capital, costs, rule history and drawdown."
                if carry
                else ""
            ),
        )
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()[0]["msg"]) from exc
    return Confirmation(proposal=proposal, digest=proposal.digest())


@router.post("/{agent_id}/confirm", status_code=201)
def confirm(agent_id: UUID, body: Confirmation, db: Database):
    # Lock all slots in a fixed order. Two different agents cannot
    # race a portfolio binding or the default single pilot window.
    list(db.scalars(select(Standby).order_by(Standby.slot).with_for_update()))
    existing = db.get(Approval, body.digest)
    if (
        existing
        and existing.agent_id == agent_id
        and existing.contract == body.proposal.model_dump(mode="json")
        and body.proposal.continuation
    ):
        if current(db, agent_id) != existing:
            raise HTTPException(409, "Superseded renewal")
        return {
            "digest": body.digest,
            "approved_at": existing.approved_at,
            "status": "standby",
        }
    expected = preview(agent_id, body.proposal.terms, db)
    if body != expected:
        raise HTTPException(409, "Changed proposal or stale digest. Preview again.")
    terms = expected.proposal.terms
    approved_at = now_utc()
    if terms.experiment:
        if not terms.experiment.competency_revision:
            raise HTTPException(
                409,
                "New experimental mandates require model competency and automatic specification checks",
            )
        from app.api.routes.arm_a_pilot import require_competency

        require_competency(agent_id, terms)
        if terms.paper_risk.leverage > 1:
            from app.api.routes.arm_a_pilot import store

            with store() as con:
                if not con.execute(
                    "SELECT 1 FROM leverage_approvals WHERE mandate=? AND agent=? AND leverage=?",
                    (body.digest, str(agent_id), terms.paper_risk.leverage),
                ).fetchone():
                    raise HTTPException(
                        409, "Approve the exact leverage draft in Mission Control first"
                    )
        if terms.experiment.policy:
            from app.api.routes.arm_risk import require_policy

            require_policy(db, agent_id, terms)
        admission(expected.proposal)
    for old in db.scalars(select(Approval)):
        previous = Mandate.model_validate(old.contract)
        prior = previous.terms
        if not (terms.experiment or prior.experiment):
            continue
        if (
            prior.paper_risk
            and terms.paper_risk
            and prior.paper_risk.portfolio == terms.paper_risk.portfolio
        ):
            if not (
                expected.proposal.continuation
                and old.agent_id == agent_id
                and prior.end <= approved_at
            ):
                raise HTTPException(409, "Virtual book already bound")
            continue
        if (
            prior.experiment
            and prior.experiment.cohort in ("self_managed", "hyro_one_step")
            and old.agent_id == agent_id
        ):
            raise HTTPException(
                409, "Self-managed endowment cannot be reset, including One-Step"
            )
        if (
            prior.experiment
            and prior.end > approved_at
            and (
                old.agent_id == agent_id
                or (
                    terms.experiment
                    and terms.start < prior.end
                    and prior.start < terms.end
                    and not parallel_allowed(previous, expected.proposal)
                )
            )
        ):
            raise HTTPException(409, "Experimental pilot already reserved")
    if approved_at >= body.proposal.terms.end:
        raise HTTPException(409, "Expired during confirmation")
    save(
        db,
        Approval(
            digest=body.digest,
            agent_id=agent_id,
            parent=body.proposal.previous or "root",
            contract=body.proposal.model_dump(mode="json"),
            approved_at=approved_at,
        ),
    )
    return {"digest": body.digest, "approved_at": approved_at, "status": "standby"}


def admission(contract):
    try:
        return authorize(contract)
    except (OSError, ValueError) as exc:
        raise HTTPException(
            409, "Paper admission or independent policy verification failed"
        ) from exc


@router.post("/{agent_id}/experiment/compile")
def compile_policy(agent_id: UUID, body: Objective, db: Database):
    if not body.experiment:
        raise HTTPException(422, "Expected experimental paper terms")
    proposal = preview(agent_id, body, db).proposal
    policy, data = compile_experiment(body)
    return {
        "policy": policy,
        "candidate": _digest(policy),
        "signing_scopes": {
            role: _digest(
                [
                    body.experiment.version,
                    role,
                    str(agent_id),
                    proposal.registration.model_dump(),
                    data,
                ]
            )
            for role in ("architect", "reviewer")
        },
    }


@router.get("/{agent_id}/experiment")
def experiment(agent_id: UUID, db: Database):
    head = current(db, agent_id)
    if not head:
        raise HTTPException(409, "Founder approval required")
    contract = Mandate.model_validate(head.contract)
    if (
        contract.agent_id != agent_id
        or contract.digest() != head.digest
        or now_utc() >= contract.terms.end
    ):
        raise HTTPException(409, "Invalid experimental approval")
    token = admission(contract)
    return {
        "contract": head.contract,
        "policy": compile_experiment(contract.terms)[0],
        "admission": token,
        "dossier": None,
    }


def latest_frame(db: Session, receipt: str | None = None):
    entry = (
        db.get(MarketFrame, receipt)
        if receipt
        else db.scalar(select(MarketFrame).order_by(MarketFrame.as_of.desc()).limit(1))
    )
    if not entry:
        raise HTTPException(404, "No signed inventory")
    verified = db.info.get("pilot_observation")
    if verified and receipt is None:
        if entry.digest != verified[0] or entry.as_of != verified[1].as_of:
            raise HTTPException(409, "Observation superseded")
        return entry, verified[1]
    record = db.scalar(
        select(QuantitativeProducerReceipt).where(
            QuantitativeProducerReceipt.receipt_digest == entry.digest
        )
    )
    if not record:
        raise HTTPException(409, "Missing market receipt")
    from app.services.arm_a_registry import resolve

    try:
        evidence = resolve(record, entry.signature)
    except ValueError as exc:
        raise HTTPException(409, "Market archive unavailable") from exc
    document = dict(evidence)
    if (
        document.pop("receipt_digest", None) != entry.digest
        or _digest(document) != entry.digest
        or document["milestone"] != "ARM-A-002"
        or document["result"]["as_of"] != entry.as_of
    ):
        raise HTTPException(409, "Market receipt integrity failure")
    try:
        frame = verify_frame(
            QuantitativeReceiptCreate(
                receipt=evidence,
                signature=entry.signature,
                registered_by=record.registered_by,
            )
        )
    except ValueError as exc:
        raise HTTPException(409, "Market receipt unavailable") from exc
    return entry, frame


@router.get("/coverage")
def coverage(db: Database):
    entry, frame = latest_frame(db)
    now = int(now_utc().timestamp() * 1000)
    return {
        "receipt": entry.digest,
        "as_of": frame.as_of,
        "age_ms": now - frame.as_of,
        "snapshot_expired": not 0 <= now - frame.as_of <= 15000,
        "inventory": frame.inventory,
        "counts_at_observation": frame.groups,
        "order_rights": False,
    }


@router.post("/{agent_id}/attention")
def attention(agent_id: UUID, body: Watch | Decision, db: Database):
    # Serialize against other wake requests and mandate amendments.
    db.scalar(select(Standby).where(Standby.id == agent_id).with_for_update())
    head = current(db, agent_id)
    if not head:
        raise HTTPException(409, "Approval required")
    mandate = Mandate.model_validate(head.contract)
    if mandate.digest() != head.digest or mandate.agent_id != agent_id:
        raise HTTPException(409, "Mandate integrity failure")
    entry, frame = latest_frame(db)
    last = db.scalar(
        select(AttentionLog)
        .where(AttentionLog.agent_id == agent_id)
        .order_by(AttentionLog.revision.desc())
        .limit(1)
    )
    now = int(now_utc().timestamp() * 1000)
    if last and now < last.at_ms:
        raise HTTPException(409, "Clock regression")
    prior = last.state if last and last.mandate == head.digest else {}
    try:
        state, event = advance(mandate, frame, entry.digest, body, prior, now)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    revision = last.revision + 1 if last else 1
    save(
        db,
        AttentionLog(
            agent_id=agent_id,
            revision=revision,
            at_ms=now,
            mandate=head.digest,
            frame=entry.digest,
            state=state,
            event=event,
        ),
    )
    return event | {"revision": revision}


@router.get("/{agent_id}/attention")
def history(agent_id: UUID, db: Database, after: int = 0):
    events = db.scalars(
        select(AttentionLog)
        .where(AttentionLog.agent_id == agent_id, AttentionLog.revision > after)
        .order_by(AttentionLog.revision)
        .limit(50)
    )
    return [
        row.event | {"revision": row.revision, "mandate": row.mandate} for row in events
    ]


@router.get("/coverage/listings")
def listings(
    db: Database,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    product: str | None = None,
    receipt: str | None = None,
):
    entry, frame = latest_frame(db, receipt)
    rows = [row for row in frame.rows if not product or row.product == product]
    return {
        "receipt": entry.digest,
        "as_of": frame.as_of,
        "total": len(rows),
        "listings": [
            row.model_dump(exclude={"quote", "bars"})
            for row in rows[offset : offset + limit]
        ],
    }


@router.get("/{agent_id}/paper-risk/input")
def paper_input(agent_id: UUID, db: Database, decision_id: UUID | None = None):
    """Bind a paper evaluation to the exact current mandate and public observation."""
    db.scalar(select(Standby).where(Standby.id == agent_id).with_for_update())
    approval = current(db, agent_id)
    if not approval:
        raise HTTPException(409, "Approval required")
    contract = Mandate.model_validate(approval.contract)
    if (
        not contract.terms.paper_risk
        or contract.digest() != approval.digest
        or contract.agent_id != agent_id
    ):
        raise HTTPException(409, "Paper limits required")
    entry, frame = latest_frame(db)
    now = now_utc()
    if not contract.terms.start <= now < contract.terms.end:
        raise HTTPException(409, "Outside paper mandate")
    selected = contract.terms.listings[0]
    if len(contract.terms.listings) > 1:
        decision = db.get(DecisionEvent, decision_id) if decision_id else None
        if (
            not decision
            or decision.agent_id != agent_id
            or decision.kind != "finish"
            or not decision.record.get("answer")
        ):
            raise HTTPException(409, "Basket decision required")
        selected = decision.record["answer"]["listing"]
        if selected not in contract.terms.listings:
            raise HTTPException(409, "Outside basket")
    row = next((r for r in frame.rows if r.listing_id == selected), None)
    if (
        set(frame.inventory.values()) != {"ok"}
        or row is None
        or row.stream != "subscribed"
        or frame.as_of > now.timestamp() * 1000
        or not fresh(row, contract.terms, int(now.timestamp() * 1000))
    ):
        raise HTTPException(
            409, "VPS1 coverage degraded. Require a fresh complete observation."
        )
    if approval.digest in lanes():
        from app.api.routes.arm_a_pilot import running

        running(db, contract)
    binding = {}
    if contract.terms.model == "codex":
        try:
            parent = decision_parent(
                db,
                agent_id,
                decision_id,
                approval.digest,
                entry.digest,
                int(now.timestamp() * 1000),
                observation=frame,
            )
        except ValueError as exc:
            if str(exc) in {
                "Market moved outside decision tolerance",
                "Fresh post-decision observation required",
            }:
                raise HTTPException(409, str(exc)) from exc
            raise HTTPException(
                409, "Current committed order decision required"
            ) from exc
        binding = {
            **({"listing": selected} if len(contract.terms.listings) > 1 else {}),
            **(
                {"side": parent["answer"]["opportunity"]}
                if contract.terms.experiment and contract.terms.experiment.positions
                else {}
            ),
            "parent": parent["event_id"],
            "intent_id": parent["intent_id"],
            "episode": parent["episode_id"],
            "deadline_ms": parent.get(
                "execution_deadline_ms", parent["answer"]["expires_ms"]
            ),
            "target_signed_cents": parent["answer"]["target_signed_cents"],
            "action": parent["answer"]["action"],
        }
        if (
            contract.terms.experiment
            and contract.terms.experiment.timing
            and approval.digest in lanes()
        ):
            from app.api.routes.arm_a_pilot import state, store

            with store() as con:
                s = state(con, approval.digest)
                if s["action"] != "start" or s["changed_ms"] > parent["cutoff_ms"]:
                    raise HTTPException(409, "Control changed during decision")
                con.execute(
                    "INSERT OR IGNORE INTO grants VALUES (?,?)",
                    (str(decision_id), entry.digest),
                )
                if (
                    con.execute(
                        "SELECT frame FROM grants WHERE decision=?", (str(decision_id),)
                    ).fetchone()[0]
                    != entry.digest
                ):
                    raise HTTPException(409, "Decision already bound")
    try:
        scope = approval.digest + entry.digest
        if binding:
            scope += _digest(binding)
        mac = signature("ARM_A_AUTHORITY_KEY_FILE", scope)
    except ValueError as exc:
        raise HTTPException(503, "Paper signing unavailable") from exc
    return {
        **({"admission": admission(contract)} if contract.terms.experiment else {}),
        "proposal": approval.contract,
        "signature": mac,
        **binding,
        "frame": entry.digest,
        "dispatch_authority": False,
    }


@router.get("/{agent_id}/paper-risk")
def paper_history(agent_id: UUID, db: Database, after: Annotated[int, Query(ge=0)] = 0):
    rows = db.scalars(
        select(RiskEvent)
        .where(RiskEvent.agent_id == agent_id, RiskEvent.sequence > after)
        .order_by(RiskEvent.sequence)
        .limit(50)
    )
    return [
        row.projection
        | {
            "event_id": row.id,
            "sequence": row.sequence,
            "committed_at": row.committed_at,
            "evidence": row.receipt,
        }
        for row in rows
    ]


# A separate read-only credential lets hosted Mission Control see a redacted
# projection without giving the dashboard founder-channel write access.
projection_router = APIRouter(
    prefix="/v1/arm-a", dependencies=[Depends(require_orchestrator)]
)


@projection_router.get("/projection")
def projection(
    db: Database, token: Annotated[str | None, Header(alias="X-Arm-Projection")] = None
):
    secret = read_secret(os.getenv("ARM_A_PROJECTION_TOKEN_FILE"))
    if (
        not token
        or not secret
        or len(secret) < 32
        or not hmac.compare_digest(token.encode(), secret.encode())
    ):
        raise HTTPException(403, "Projection unavailable")
    now = now_utc()
    result = {
        "mode": "paper",
        "generated_at": now,
        "positions": None,
        "feed": "unknown",
        "latest": None,
    }
    try:
        frame_id, frame = latest_frame(db)
    except HTTPException as exc:
        if exc.status_code != 404:
            result["feed"] = "degraded"
    else:
        result["as_of"] = frame_id.as_of
        group = frame.groups.get("linear_usdt_perpetual")
        result["counts"] = group
        fresh_frame = 0 <= now.timestamp() * 1000 - frame.as_of <= 15000
        result["feed"] = (
            "observed"
            if fresh_frame
            and set(frame.inventory.values()) == {"ok"}
            and group
            and group.fresh
            and any(
                r.stream == "subscribed"
                and r.state == "fresh"
                and r.product == "linear_usdt_perpetual"
                for r in frame.rows
            )
            else "degraded"
        )
    decision = db.scalar(
        select(DecisionEvent)
        .where(DecisionEvent.kind == "finish")
        .order_by(DecisionEvent.committed_at.desc(), DecisionEvent.id.desc())
        .limit(1)
    )
    if decision:
        rec = decision.record
        debate = rec.get("debate") or {}
        result["decision"] = {
            "event_id": decision.id,
            "committed_at": decision.committed_at,
            "cohort": rec.get("cohort"),
            "review": rec.get("review_status"),
            "original_action": debate.get("original", {}).get("action"),
            "review_finding": debate.get("review", {}).get("finding"),
            "disposition": debate.get("final", {}).get("disposition"),
            "status": rec["status"],
            "reason": decision_reason(db, decision),
            "cutoff_ms": rec["cutoff_ms"],
            **{
                k: v
                for k, v in (rec["answer"] or {}).items()
                if k
                in {
                    "allocation_case",
                    "risk_plan",
                    "downside_usdt_cents",
                    "forecast",
                    "horizon_ms",
                    "evidence_field",
                    "evidence_value",
                    "expected_cost_usdt_cents",
                    "exit_trigger",
                    "action",
                    "listing",
                    "why_now",
                    "assumptions",
                    "strongest_objection",
                    "alternative_explanation",
                    "opportunity_case",
                    "invalidation",
                    "uncertainty",
                    "review_trigger",
                }
            },
        }
    execution = db.scalar(
        select(DecisionEvent)
        .where(DecisionEvent.kind == "execution")
        .order_by(DecisionEvent.committed_at.desc(), DecisionEvent.id.desc())
        .limit(1)
    )
    if execution:
        data = execution.record["execution"]
        entries = db.scalars(
            select(DecisionEvent)
            .where(
                DecisionEvent.agent_id == execution.agent_id,
                DecisionEvent.kind == "execution",
                DecisionEvent.record["episode_id"].as_string() == data["episode"],
                DecisionEvent.record["execution"]["kind"].as_string() != "mark",
            )
            .order_by(DecisionEvent.sequence.desc())
            .limit(20)
        )
        timeline = [
            {
                k: row.record["execution"][k]
                for k in (
                    "kind",
                    "intent_id",
                    "fill_quantity",
                    "fill_price",
                    "fee",
                    "observed_ms",
                )
            }
            for row in entries
        ]
        result["execution"] = {
            "timeline": timeline[::-1],
            "committed_at": execution.committed_at,
            **{
                key: data[key]
                for key in (
                    "episode",
                    "decision_id",
                    "intent_id",
                    "listing",
                    "kind",
                    "quantity",
                    "entry",
                    "remaining",
                    "fees",
                    "funding",
                    "net",
                    "halt",
                    "protecting",
                    "observed_ms",
                )
            },
        }
    latest = db.scalar(
        select(RiskEvent)
        .order_by(RiskEvent.committed_at.desc(), RiskEvent.id.desc())
        .limit(1)
    )
    if latest:
        data = latest.projection
        result["latest"] = {
            key: data[key]
            for key in (
                "status",
                "listing_id",
                "rule_version",
                "leverage",
                "reasons",
                "observed_ms",
                "expires_ms",
            )
        }
        result["latest"]["metrics"] = {
            k: v
            for k, v in data["metrics"].items()
            if k not in {"risk_receipt", "venue_receipt"}
        }
        result["latest"]["event_id"] = latest.id
    result["assessments"] = reflection_summary(db, int(now.timestamp() * 1000))
    return result


@router.get("/{agent_id}/journal")
def journal(agent_id: UUID, db: Database, after: Annotated[int, Query(ge=0)] = 0):
    rows = db.scalars(
        select(DecisionEvent)
        .where(DecisionEvent.agent_id == agent_id, DecisionEvent.sequence > after)
        .order_by(DecisionEvent.sequence)
        .limit(100)
    )
    return [r.record | {"committed_at": r.committed_at} for r in rows]
