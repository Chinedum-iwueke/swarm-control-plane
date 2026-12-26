"""Founder-only previews and approvals. No workers, credentials or dispatch."""

from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import require_founder_channel
from app.db.session import get_db
from app.models.arm_a import Approval, AttentionLog, MarketFrame, Standby
from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.schemas.arm_a import Confirmation, Mandate, Objective, Registration
from app.schemas.arm_a_coverage import Decision, Watch, verify_frame
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
from app.services.arm_a_attention import advance, current
from app.services.quantitative_receipt import _digest

Database = Annotated[Session, Depends(get_db)]
router = APIRouter(
    prefix="/v1/arm-a", tags=["arm-a"], dependencies=[Depends(require_founder_channel)]
)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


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


@router.post("/{agent_id}/preview")
def preview(agent_id: UUID, body: Objective, db: Database) -> Confirmation:
    row = db.get(Standby, agent_id)
    if not row:
        raise HTTPException(404, "Unknown standby identity")
    if body.end <= now_utc():
        raise HTTPException(422, "Mandate already expired")
    head = current(db, agent_id)
    try:
        proposal = Mandate(
            agent_id=agent_id,
            registration=Registration.model_validate(row, from_attributes=True),
            previous=head.digest if head else None,
            terms=body,
            interpretation=Mandate.interpret(body),
        )
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()[0]["msg"]) from exc
    return Confirmation(proposal=proposal, digest=proposal.digest())


@router.post("/{agent_id}/confirm", status_code=201)
def confirm(agent_id: UUID, body: Confirmation, db: Database):
    db.scalar(select(Standby).where(Standby.id == agent_id).with_for_update())
    expected = preview(agent_id, body.proposal.terms, db)
    if body != expected:
        raise HTTPException(409, "Changed proposal or stale digest. Preview again.")
    approved_at = now_utc()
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


def latest_frame(db: Session, receipt: str | None = None):
    entry = (
        db.get(MarketFrame, receipt)
        if receipt
        else db.scalar(select(MarketFrame).order_by(MarketFrame.as_of.desc()).limit(1))
    )
    if not entry:
        raise HTTPException(404, "No signed inventory")
    record = db.scalar(
        select(QuantitativeProducerReceipt).where(
            QuantitativeProducerReceipt.receipt_digest == entry.digest
        )
    )
    if not record:
        raise HTTPException(409, "Missing market receipt")
    document = dict(record.receipt)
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
                receipt=record.receipt,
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
