"""Canonical VM2 paper-event sink. Reuse the immutable ARM-A journal and outbox."""

import hmac
import os
from decimal import Decimal, localcontext
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select

from app.api.routes import arm_a, arm_risk_pool
from app.api.routes.arm_a_decisions import check, publish
from app.models.arm_a import Approval, DecisionEvent, RiskEvent, Standby
from app.models.governance import FounderNotification
from app.schemas.arm_a import Contract, Digest, Mandate
from app.schemas.arm_a_coverage import Clock, Key, Number
from app.services.arm_a_fleet import session_scope
from app.services.arm_a_risk import signature
from app.services.quantitative_receipt import _digest

router = APIRouter(
    prefix="/v1/arm-a/{agent_id}/session", dependencies=[Depends(session_scope)]
)


class Valuation(Contract):
    mark: Number
    maintenance_rate: Number


class Execution(Contract):
    book: dict | None = None
    side: Literal["long", "short"] | None = None
    one_step: dict | None = None
    gate: (
        Literal[
            "initial_margin",
            "venue_tier",
            "position_limit",
            "opposite_position",
            "gross_limit",
            "net_limit",
            "loss_budget",
            "settlement_gap",
            "liquidation",
            "loss",
            "one_step_review",
            "one_step_inactive",
            "one_step_loss",
            "one_step_target_review",
            "one_step_low_cap",
            "one_step_unverified_cap",
            "one_step_martingale_review",
            "missing_anchor",
            "drift",
            "invalid_tick",
            "thin_depth",
            "dislocated_market",
            "invalid_depth",
        ]
        | None
    ) = None
    valuation: Valuation | None = None
    version: Literal["arm-a-005/v1"] = Field(alias="schema")
    mode: Literal["paper"]
    order_rights: Literal[False]
    agent_id: UUID
    portfolio: UUID
    episode: UUID
    intent_id: UUID
    decision_id: UUID
    mandate: Digest
    risk: Digest
    order_digest: Digest
    candidate: Digest
    source_commit: str = Field(pattern="^[a-f0-9]{40}$")
    listing: Key
    event_id: Digest
    sequence: Clock
    previous: Digest
    kind: Literal[
        "working",
        "veto",
        "partial",
        "no_fill",
        "expired",
        "halt",
        "mark",
        "filled",
        "closed",
    ]
    halt: (
        Literal[
            "one_step",
            "manual_stop",
            "expiry",
            "holding_limit",
            "quota",
            "disconnect",
            "journal",
            "stale",
            "rules_expired",
            "loss",
            "liquidation",
            "margin",
        ]
        | None
    )
    protecting: bool = Field(strict=True)
    frame: Digest | None
    observed_ms: Clock
    eligible_ms: Clock
    expires_ms: Clock
    last_quote_ms: int = Field(ge=0, strict=True)
    opened_ms: int = Field(ge=0, strict=True)
    quantity: Number
    remaining: Number
    limit: Number
    entry: Number
    fill_quantity: Number
    fill_price: Number
    fee: Number
    fees: Number
    realized: Number
    funding: Number
    net: Number
    peak: Number


class Packet(Contract):
    event: Execution
    signature: Digest


def proof(prefix, event_id):
    try:
        return signature("ARM_A_EXECUTION_KEY_FILE", prefix + event_id)
    except ValueError as exc:
        raise HTTPException(503, "Execution verifier unavailable") from exc


def check_transition(e: Execution, before: dict | None, new: bool):
    """Check signed ledger identities without pricing the trade on VM2."""

    def prior(key):
        return Decimal(before[key]) if before else Decimal(0)

    with localcontext() as ctx:
        ctx.prec = 60
        qty = Decimal(e.quantity)
        delta = Decimal(e.fill_quantity)
        remaining = Decimal(e.remaining)
        check(
            qty == prior("quantity") + delta
            and Decimal(e.fees) == prior("fees") + Decimal(e.fee)
            and (e.book is not None or Decimal(e.funding) >= prior("funding"))
            and Decimal(e.net)
            == Decimal(e.realized) - Decimal(e.fees) - Decimal(e.funding)
        )
        if not delta:
            check(
                Decimal(e.realized) == prior("realized")
                and Decimal(e.entry) == prior("entry")
            )
        if e.kind == "halt":
            check(
                remaining == (-qty if e.protecting else 0) and (not e.protecting or qty)
            )
        elif new:
            check(not e.protecting and not e.halt)
        else:
            check(
                e.protecting == bool(before["protecting"] and qty)
                and e.halt == before["halt"]
                and e.eligible_ms == before["eligible_ms"]
                and e.limit == before["limit"]
            )
            if e.kind == "veto":
                check(not remaining and not delta)
            elif e.kind != "expired":
                check(remaining == prior("remaining") - delta)
            else:
                check(not before["protecting"] and e.observed_ms >= e.expires_ms)
        if delta:
            check((e.kind == "closed") == (not qty))
            if not before["protecting"]:
                check(
                    Decimal(e.fill_price) <= Decimal(e.limit)
                    if delta > 0
                    else Decimal(e.fill_price) >= Decimal(e.limit)
                )


@router.post("/execution")
def execution(agent_id: UUID, body: Packet, db: arm_a.Database):
    e = body.event
    payload = e.model_dump(mode="json", by_alias=True, exclude_unset=True)
    if not hmac.compare_digest(body.signature, proof("vm1:", e.event_id)):
        raise HTTPException(403, "Signed execution evidence required")
    check(
        e.agent_id == agent_id
        and _digest({k: v for k, v in payload.items() if k != "event_id"}) == e.event_id
    )
    agent = db.scalar(select(Standby).where(Standby.id == agent_id).with_for_update())
    check(agent)
    events = select(DecisionEvent).where(DecisionEvent.agent_id == agent_id)
    history = events.where(DecisionEvent.kind == "execution")
    previous = db.scalar(history.where(DecisionEvent.source_id == e.event_id))
    if not previous:
        check(
            e.source_commit == os.getenv("ARM_A_BULLETPROOF_COMMIT")
            and e.observed_ms <= arm_a.now_utc().timestamp() * 1000
        )
        risk = db.scalar(
            select(RiskEvent).where(
                RiskEvent.receipt == e.risk, RiskEvent.agent_id == agent_id
            )
        )
        approval = db.get(Approval, e.mandate)
        check(risk and approval and approval.agent_id == agent_id)
        mandate = Mandate.model_validate(approval.contract)
        r = risk.projection
        check(
            mandate.digest() == e.mandate
            and mandate.terms.model == "codex"
            and mandate.terms.paper_risk
            and mandate.terms.paper_risk.candidate == e.candidate
            and all(
                r[key] == payload[field]
                for key, field in (
                    ("parent", "decision_id"),
                    ("episode", "episode"),
                    ("mandate", "mandate"),
                    ("portfolio", "portfolio"),
                    ("intent_id", "intent_id"),
                    ("order_digest", "order_digest"),
                    ("listing_id", "listing"),
                    ("expires_ms", "expires_ms"),
                )
            )
            and e.observed_ms >= r["observed_ms"]
        )
        last = db.scalar(
            history.where(DecisionEvent.record["mandate"].as_string() == e.mandate)
            .order_by(DecisionEvent.sequence.desc())
            .limit(1)
        )
        before = last.record["execution"] if last else None
        if mandate.continuation or db.scalar(
            select(Approval).where(
                Approval.agent_id == agent_id, Approval.parent == approval.digest
            )
        ):
            check(arm_a.current(db, agent_id) == approval)
        if not last and mandate.continuation:
            from app.services.arm_a_lineage import last_execution

            before = last_execution(db, agent_id, e.portfolio)
            check(
                (before or {}).get("event_id", "0" * 64) == mandate.continuation.event
                and (before or {}).get("sequence", 0) == mandate.continuation.sequence
            )
        multi = bool(mandate.terms.experiment and mandate.terms.experiment.positions)
        check(bool(e.book) == multi and (e.side is not None) == multi)
        switch = False
        if multi:
            from app.services import arm_a_portfolio as ledger

            check(e.side == r.get("side"))
            terms = approval.contract["terms"]
            capital = Decimal(agent.virtual_usdt_cents) / 100
            try:
                marks = e.book["marks"]
                with localcontext() as precision:
                    precision.prec = 60
                    rebuilt = ledger.transition(terms, capital, before, payload, marks)
                    check(
                        _digest(rebuilt) == _digest(e.book)
                        and Decimal(e.funding) == Decimal(rebuilt["funding"])
                    )
                    if agent.slot == 6:
                        check(
                            _digest(e.one_step)
                            == _digest(
                                ledger.evaluation(terms, capital, before, payload)
                            )
                        )
                    else:
                        check(e.one_step is None)
                    if Decimal(e.fill_quantity):
                        check(
                            e.valuation
                            and Decimal(e.fee)
                            == abs(Decimal(e.fill_quantity))
                            * Decimal(e.fill_price)
                            * Decimal(marks[e.listing]["fee"])
                        )
                        if Decimal(e.quantity) * Decimal(e.fill_quantity) > 0 and abs(
                            Decimal(e.quantity)
                        ) >= abs(Decimal(e.fill_quantity)):
                            check(
                                not ledger.gate(
                                    terms,
                                    capital,
                                    rebuilt,
                                    before or {},
                                    e.observed_ms,
                                    increase=True,
                                )
                            )
                if before:
                    if before["intent_id"] == str(e.intent_id):
                        check(
                            e.side == before["side"] and e.listing == before["listing"]
                        )
                    elif e.kind in ("mark", "halt"):
                        leg = ledger.legs(before)[ledger.key(e.listing, e.side)]
                        check(
                            (
                                (
                                    not Decimal(before["quantity"])
                                    and not Decimal(before["remaining"])
                                )
                                or (
                                    before["halt"]
                                    and before["protecting"]
                                    and e.kind == "halt"
                                    and e.protecting
                                )
                            )
                            and leg["binding"]["intent_id"] == str(e.intent_id)
                            and not Decimal(e.fill_quantity)
                            and (not before["halt"] or e.halt == before["halt"])
                            and (
                                e.kind == "halt"
                                and e.protecting
                                or e.kind == "mark"
                                and not e.halt
                                and not Decimal(e.remaining)
                            )
                        )
                        switch = True
                    before = ledger.select_leg(before, e.listing, e.side)
            except (ArithmeticError, KeyError, ValueError, TypeError) as exc:
                raise HTTPException(409, "Invalid portfolio transition") from exc
        check(
            e.previous == (before["event_id"] if before else "0" * 64)
            and e.sequence == (before["sequence"] + 1 if before else 1)
            and (not before or e.observed_ms >= before["observed_ms"])
            and (
                not before
                or multi
                or not Decimal(before["quantity"])
                or e.listing == before["listing"]
            )
        )
        if not multi and agent.slot == 6:
            from app.services.arm_a_onestep import advance

            check(
                _digest(e.one_step)
                == _digest(advance(approval.contract["terms"], before, payload))
            )
            if Decimal(e.fill_quantity):
                check(e.valuation)
        elif not multi:
            check(
                e.one_step is None
                and e.halt != "one_step"
                and not (e.gate or "").startswith("one_step")
            )
        new = not before or before["intent_id"] != str(e.intent_id)
        if e.gate:
            check(
                not new
                and e.kind == "veto"
                and e.frame
                and mandate.terms.experiment
                and Decimal(before["remaining"]) * Decimal(before["quantity"]) >= 0
            )
        if switch:
            check(new)
        elif new:
            check(
                (
                    not before
                    or (not before["halt"] and not Decimal(before["remaining"]))
                )
                and (
                    e.kind == "veto"
                    if r["status"] == "veto"
                    else e.kind in ("working", "expired")
                )
            )
            check(
                not db.scalar(
                    history.where(
                        DecisionEvent.record["execution"]["intent_id"].as_string()
                        == str(e.intent_id)
                    ).limit(1)
                )
            )
        else:
            check(
                e.kind != "working"
                and (
                    e.kind != "veto"
                    or (
                        (last.record.get("pool_denied") or e.gate)
                        and Decimal(before["remaining"])
                        and not before["protecting"]
                    )
                )
                and e.risk == before["risk"]
                and (not before["halt"] or e.halt == before["halt"])
            )
        if not switch or e.kind == "halt":
            check_transition(e, before, new)
        else:
            check(
                Decimal(e.fees) == Decimal(before["fees"])
                and Decimal(e.realized) == Decimal(before["realized"])
                and Decimal(e.net)
                == Decimal(e.realized) - Decimal(e.fees) - Decimal(e.funding)
            )
        filled = e.kind in ("partial", "filled", "closed")
        check(
            bool(Decimal(e.fill_quantity)) == filled
            and e.last_quote_ms <= e.observed_ms
        )
        if before:
            check(e.last_quote_ms >= before["last_quote_ms"])
        if not filled:
            check(
                Decimal(e.quantity) == Decimal(before["quantity"] if before else "0")
                and not Decimal(e.fee)
                and not Decimal(e.fill_price)
            )
        if e.kind in ("closed", "expired", "filled", "veto"):
            check(not Decimal(e.remaining))
        if e.kind == "closed":
            check(not Decimal(e.quantity))
        if e.kind == "halt":
            check(e.halt and (e.protecting or not Decimal(e.remaining)))
        if e.kind == "partial":
            check(Decimal(e.remaining))
        if e.frame:
            _, frame = arm_a.latest_frame(db, e.frame)
            check(frame.as_of <= e.observed_ms)
            if multi and e.kind != "halt":
                quotes = {v.listing_id: v.quote for v in frame.rows}
                for name, m in marks.items():
                    if (
                        (e.protecting or (before and before["protecting"]))
                        and name != e.listing
                        and before
                        and m == before["book"]["marks"].get(name)
                    ):
                        continue
                    q = quotes.get(name)
                    check(
                        q
                        and q.view["markPrice"] == m["mark"]
                        and q.view["fundingRate"] == m["rate"]
                        and q.exchange_time == m["stamp"]
                        and 0
                        <= e.observed_ms - m["stamp"]
                        <= mandate.terms.max_quote_age_ms
                        and m["category"]
                        == ledger.classification(
                            terms, name.split(":")[-1], e.observed_ms
                        )
                    )
        if e.valuation:
            check(
                e.frame
                and mandate.terms.experiment
                and 0 < Decimal(e.valuation.maintenance_rate) < 1
            )
            quote = next(
                (v.quote for v in frame.rows if v.listing_id == e.listing), None
            )
            check(
                quote
                and quote.view.get("markPrice") == e.valuation.mark
                and Decimal(e.valuation.mark) > 0
            )
        if filled:
            check(
                e.frame
                and before
                and r["status"] == "reserved"
                and Decimal(before["remaining"])
                and e.last_quote_ms >= before["eligible_ms"]
                and e.last_quote_ms > before["last_quote_ms"]
                and (before["protecting"] or e.observed_ms < r["expires_ms"])
            )
            check(
                Decimal(e.fill_price) > 0
                and Decimal(e.fee) >= 0
                and Decimal(e.fill_quantity).is_signed()
                == Decimal(before["remaining"]).is_signed()
                and abs(Decimal(e.fill_quantity)) <= abs(Decimal(before["remaining"]))
            )
            listing = next((v for v in frame.rows if v.listing_id == e.listing), None)
            check(
                listing
                and listing.quote
                and listing.quote.exchange_time == e.last_quote_ms
                and listing.stream == "subscribed"
                and arm_a.fresh(listing, mandate.terms, e.observed_ms)
            )
            if (
                mandate.terms.experiment
                and mandate.terms.experiment.timing
                and not before["protecting"]
                and Decimal(before["quantity"]) * Decimal(e.fill_quantity) >= 0
            ):
                from app.services.arm_a_risk import validate_execution

                decision = db.get(DecisionEvent, e.decision_id).record
                context = db.get(
                    DecisionEvent, UUID(decision["parent_event_id"])
                ).record["context"]
                try:
                    validate_execution(
                        decision, context, frame, mandate.terms, e.observed_ms
                    )
                except ValueError as exc:
                    raise HTTPException(409, "Fill outside decision tolerance") from exc
        head = db.scalar(events.order_by(DecisionEvent.sequence.desc()).limit(1))
        row = DecisionEvent(
            id=uuid4(),
            agent_id=agent_id,
            kind="execution",
            sequence=head.sequence + 1 if head else 1,
            source_id=e.event_id,
            request_digest=e.event_id,
        )
        if os.getenv("ARM_A_EPISODE_ALERTS") == "1" and e.kind in (
            "closed",
            "veto",
            "halt",
        ):
            db.add(
                FounderNotification(
                    kind="arm_a_episode",
                    entity_id=row.id,
                    deduplication_key=f"arm-a:{e.event_id}",
                    state="pending",
                    payload={
                        "agent_id": str(agent_id),
                        "mandate": e.mandate,
                        "episode_id": str(e.episode),
                        "event": e.kind,
                        "slot": agent.slot,
                    },
                )
            )
        publish(
            db,
            row,
            agent,
            e.episode,
            e.mandate,
            e.observed_ms,
            str(risk.id if new else last.id),
            **arm_risk_pool.execution(db, mandate, payload, r),
            execution=payload,
            decision_id=str(e.decision_id),
            intent_id=str(e.intent_id),
            fill_id=e.event_id if filled else None,
            evidence=[e.risk] + ([e.frame] if e.frame else []),
        )
        previous = row
    extra = {}
    if "portfolio_receipt" in previous.record:
        grant = {
            k: previous.record[k]
            for k in ("portfolio_receipt", "pool_denied", "pool_factor")
        }
        extra["pool_ack"] = grant | {
            "signature": proof("pool:", _digest([e.event_id, grant]))
        }
    return {
        **extra,
        "event_id": e.event_id,
        "journal_id": previous.id,
        "proof": proof("vm2:", e.event_id),
        "dispatch_authority": False,
    }
