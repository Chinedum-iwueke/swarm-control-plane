"""VM2 verifies VM1 evidence and records the operator projection. No risk math."""

import hmac
import os
from decimal import Decimal
from typing import Literal, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import read_secret
from app.models.arm_a import Approval, DecisionEvent, MarketFrame, RiskEvent, Standby
from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.schemas.arm_a import Contract, Digest, Mandate
from app.schemas.arm_a_coverage import Clock, Key, Label, Number
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate


class Metrics(Contract):
    requested: Number | None = None
    gross: Number | None = None
    net_bound: Number | None = None
    maximum: Number | None = None
    initial_margin: Number | None = None
    maintenance: Number | None = None
    headroom: Number | None = None
    costs: Number | None = None
    stress_loss: Number | None = None
    venue_receipt: Digest | None = None
    risk_receipt: Digest | None = None


class LotSizing(Contract):
    requested: Number
    permitted: Number
    binding: Label
    effective_bps: int
    distance_bps: int | None
    worst_headroom_cents: int
    worst_loss_cents: int


class PaperDecision(Contract):
    sizing: LotSizing | None = None
    version: Literal["arm-a-003/v1"] = Field(alias="schema")
    mode: Literal["paper"]
    host: Literal["VM1"]
    role: Literal["bulletproof"]
    agent_id: UUID
    mandate: Digest
    intent_id: UUID
    order_digest: Digest
    episode: UUID
    parent: UUID
    frame: Digest
    observed_ms: Clock
    expires_ms: Clock
    listing_id: Key
    environment: Digest
    exam: Digest
    spec_validation: Digest | None = None
    rule_version: Label
    portfolio: UUID
    leverage: int = Field(strict=True, ge=1, le=150)
    side: Literal["long", "short"] | None = None
    status: Literal["reserved", "veto"]
    reasons: list[Label] = Field(max_length=64)
    experiment: Digest | None = None
    metrics: Metrics
    order_rights: Literal[False]

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.status == "veto":
            if not self.reasons:
                raise ValueError("Missing veto reason")
        elif (
            self.reasons
            or self.observed_ms >= self.expires_ms
            or None in self.metrics.model_dump().values()
        ):
            raise ValueError("Incomplete reservation")
        return self


def signature(setting, value):
    secret = read_secret(os.getenv(setting))
    if not secret or len(secret.encode()) < 32:
        raise ValueError("Missing signing configuration")
    return hmac.digest(secret.encode(), value.encode(), "sha256").hex()


def decision_parent(
    db, agent_id, parent, mandate, frame, observed_ms, *, observation=None
):
    event = db.get(DecisionEvent, parent) if parent else None
    if not event or event.agent_id != agent_id or event.kind != "finish":
        raise ValueError("Committed decision required")
    record = event.record
    if (
        record["mandate"] != mandate
        or record["status"] != "journaled"
        or record["answer"]["action"] not in {"enter", "resize", "exit"}
        or not record["observed_ms"] <= observed_ms < record["answer"]["expires_ms"]
    ):
        raise ValueError("Decision does not cover this evaluation")
    terms = Mandate.model_validate(db.get(Approval, mandate).contract).terms
    timing = terms.experiment and terms.experiment.timing
    if not timing:
        if record["evidence"][0] != frame:
            raise ValueError("Original evidence required")
        return record
    if observation is None:
        from app.api.routes.arm_a import latest_frame

        _, observation = latest_frame(db, frame)
    context = db.get(DecisionEvent, UUID(record["parent_event_id"])).record["context"]
    deadline = validate_execution(record, context, observation, terms, observed_ms)
    return record | {"execution_deadline_ms": deadline}


def validate_execution(record, context, observation, terms, now):
    from app.services.arm_a_attention import fresh

    timing = terms.experiment.timing
    answer = record["answer"]
    listing = answer["listing"]
    row = next((r for r in observation.rows if r.listing_id == listing), None)
    original = next((m for m in context["market"] if m["listing"] == listing), None)
    finished = record["finished_ms"]
    deadline = min(
        answer["expires_ms"],
        finished + timing.execution_ms,
        context["intent_deadline_ms"],
    )
    if not (
        original
        and row
        and row.stream == "subscribed"
        and set(observation.inventory.values()) == {"ok"}
        and row.revision == original["revision"]
        and fresh(row, terms, now)
        and finished < row.quote.exchange_time <= observation.as_of <= now < deadline
    ):
        raise ValueError("Fresh post-decision observation required")
    before = context["account"]["positions"].get(listing, 0)
    if context.get("positions_policy"):
        before = (
            context["account"]["margin_book"]["legs"]
            .get(listing + "/" + answer["opportunity"], {})
            .get("signed_cents", 0)
        )
    if abs(answer["target_signed_cents"]) > abs(before):
        for key in ("bid", "ask", "markPrice"):
            old = Decimal(original["view"].get(key) or "0")
            new = Decimal(row.quote.view.get(key) or "0")
            if (
                min(old, new) <= 0
                or abs(new - old) * 10000 > old * timing.max_drift_bps
            ):
                raise ValueError("Market moved outside decision tolerance")
    return deadline


def risk_parent(db, result, frame, terms):
    """Replay a signed zero-duration denial against its existing grant only."""
    timing = terms.experiment and terms.experiment.timing
    late_denial = (
        result.status == "veto"
        and result.expires_ms == result.observed_ms
        and timing
        and (event := db.get(DecisionEvent, result.parent)) is not None
        and event.kind == "finish"
        and "finished_ms" in event.record
        and result.observed_ms >= event.record["finished_ms"] + timing.execution_ms
    )
    at = result.observed_ms
    if late_denial:
        from app.api.routes.arm_a_pilot import store

        with store() as con:
            grant = con.execute(
                "SELECT frame FROM grants WHERE decision=?", (str(result.parent),)
            ).fetchone()
        if (
            not grant
            or grant[0] != result.frame
            or not (frame.as_of <= at <= arm_a_clock_ms())
        ):
            raise ValueError("Unbound denial")
        # Validate the original granted observation. The signed late denial
        # retains its real timestamp and can only produce a no-fill event.
        at = frame.as_of
    parent = decision_parent(
        db, result.agent_id, result.parent, result.mandate, result.frame, at
    )
    if (
        parent["intent_id"] != str(result.intent_id)
        or parent["episode_id"] != str(result.episode)
        or (
            getattr(result, "side", None)
            and parent["answer"]["opportunity"] != result.side
        )
        or parent["answer"]["listing"] != result.listing_id
        or (
            not late_denial
            and result.expires_ms
            > parent.get("execution_deadline_ms", parent["answer"]["expires_ms"])
        )
    ):
        raise ValueError("Risk receipt outside decision")
    return parent


def arm_a_clock_ms():
    from app.api.routes.arm_a import now_utc

    return int(now_utc().timestamp() * 1000)


def verify_risk(db: Session, payload: QuantitativeReceiptCreate) -> PaperDecision:
    doc = payload.receipt
    if (
        doc.source_commit != os.getenv("ARM_A_BULLETPROOF_COMMIT")
        or doc.producer_version != "1.0.0"
        or not payload.signature
        or not hmac.compare_digest(
            payload.signature, signature("ARM_A_RISK_KEY_FILE", doc.receipt_digest)
        )
    ):
        raise ValueError("Untrusted risk producer")
    result = PaperDecision.model_validate(doc.result)
    approved = db.get(Approval, result.mandate)
    frame = db.get(MarketFrame, result.frame)
    if not approved or not frame or approved.agent_id != result.agent_id:
        raise ValueError("Unbound evidence")
    mandate = Mandate.model_validate(approved.contract)
    risk = mandate.terms.paper_risk
    source = db.scalar(
        select(QuantitativeProducerReceipt).where(
            QuantitativeProducerReceipt.receipt_digest == result.frame
        )
    )
    if (
        result.experiment != (result.mandate if mandate.terms.experiment else None)
        or bool(result.spec_validation)
        != bool(
            result.status == "reserved"
            and mandate.terms.experiment
            and mandate.terms.experiment.competency_revision
        )
        or not source
        or source.dataset_digest != doc.dataset_digest
        or source.source_commit != doc.source_commit
        or mandate.digest() != result.mandate
        or not risk
        or result.leverage != risk.leverage
        or bool(result.side)
        != bool(mandate.terms.experiment and mandate.terms.experiment.positions)
        or result.listing_id not in mandate.terms.listings
        or (result.environment, result.exam, result.portfolio, result.rule_version)
        != (risk.environment, risk.exam, risk.portfolio, risk.rule_version)
    ):
        raise ValueError("Different environment or mandate")
    if mandate.terms.model == "codex":
        risk_parent(db, result, frame, mandate.terms)
    if result.status == "reserved" and not (
        max(
            frame.as_of,
            approved.approved_at.timestamp() * 1000,
            mandate.terms.start.timestamp() * 1000,
        )
        <= result.observed_ms
        < result.expires_ms
        <= mandate.terms.end.timestamp() * 1000
    ):
        raise ValueError("Reservation outside authority")
    return result


def journal_risk(db: Session, result: PaperDecision, receipt: str, mac: str):
    db.scalar(select(Standby).where(Standby.id == result.agent_id).with_for_update())
    sequence = (
        db.scalar(
            select(func.max(RiskEvent.sequence)).where(
                RiskEvent.agent_id == result.agent_id
            )
        )
        or 0
    ) + 1
    projection = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    db.add(
        RiskEvent(
            id=uuid5(NAMESPACE_URL, "arm-a-003:" + receipt),
            agent_id=result.agent_id,
            intent_id=result.intent_id,
            sequence=sequence,
            receipt=receipt,
            signature=mac,
            projection=projection
            | {"access": "founder", "stage": "risk", "dispatch_authority": False},
        )
    )
