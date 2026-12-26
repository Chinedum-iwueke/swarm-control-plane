"""Founder-only previews and approvals. No workers, credentials or dispatch."""

from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.core.security import require_founder_channel
from app.db.session import get_db
from app.models.arm_a import Approval, Standby
from app.schemas.arm_a import Confirmation, Mandate, Objective, Registration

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


def save(db: Session, row: Approval | Standby) -> None:
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "Slot, identity or mandate revision already occupied"
        ) from exc


def current(db: Session, agent_id: UUID) -> Approval | None:
    child = aliased(Approval)
    return db.scalars(
        select(Approval)
        .outerjoin(
            child,
            (child.agent_id == Approval.agent_id) & (child.parent == Approval.digest),
        )
        .where(Approval.agent_id == agent_id, child.digest.is_(None))
    ).one_or_none()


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
