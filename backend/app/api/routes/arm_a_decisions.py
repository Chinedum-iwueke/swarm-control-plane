"""VM2 journal. VM1 signs a restricted paper envelope, never a dispatch grant."""

import hmac
import logging
import os
import sys
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select

from app.api.routes import arm_a
from app.core.config import read_secret
from app.models.arm_a import Approval, AttentionLog, DecisionEvent, Standby
from app.schemas.arm_a import Mandate
from app.schemas.arm_a_coverage import Decision
from app.schemas.arm_a_decision import (
    Answer,
    Attempt,
    Debate,
    ExperimentalAnswer,
    Finish,
    Objection,
    Seal,
    View,
    Protection,
    Reconsidered,
    ResearchAnswer,
    ResearchDebate,
    ResearchRevision,
    Reserve,
)
from app.services.arm_a_attention import advance, current, project
from app.services.arm_a_fleet import lanes, session_scope
from app.services.quantitative_receipt import _digest

router = APIRouter(
    prefix="/v1/arm-a/{agent_id}/session", dependencies=[Depends(session_scope)]
)
Signature = Annotated[str, Header(alias="X-Arm-Signature")]
VERSION = "arm-a-004/v1"


def check(ok):
    if not ok:
        logging.getLogger(__name__).warning(
            "Decision check failed at line %d", sys._getframe(1).f_lineno
        )
        raise HTTPException(409, "Unconfirmed decision input")


def analysis_frame(db, terms, review, origin):
    # A sibling can publish between wake and reserve. Timed discovery reviews
    # retain the signed observation that passed attention's freshness gate.
    exp = terms.experiment
    pinned = bool(exp and exp.timing and len(terms.listings) > 8)
    check(review)
    entry, frame = (
        arm_a.latest_frame(db, review.frame) if pinned else arm_a.latest_frame(db)
    )
    now = int(arm_a.now_utc().timestamp() * 1000)
    if exp and exp.timing:
        cutoff = review.at_ms if pinned else now
        check(0 <= cutoff - origin <= terms.max_quote_age_ms)
        if pinned:
            check(0 <= cutoff - frame.as_of <= terms.max_quote_age_ms)
            check(0 <= now - cutoff <= terms.max_quote_age_ms)
    return entry, frame, now


def begin(db, agent_id, kind, source, body, signature):
    key = read_secret(os.getenv("ARM_A_DECISION_KEY_FILE"))
    payload = body.model_dump(mode="json")
    if kind == "finish" and "starts" not in body.model_fields_set:
        payload.pop("starts")
    digest = _digest([VERSION, str(agent_id), kind, payload])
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


def answer_type(context):
    if "board" in context:
        return ResearchAnswer
    return ExperimentalAnswer if "cohort" in context else Answer


def response(row):
    result = row.record | {"committed_at": row.committed_at}
    if row.kind == "reserve":
        schema = answer_type(row.record["context"])
        result["output_schema"] = schema.model_json_schema()
        if row.record["context"].get("challenge_ms"):
            result.update(
                review_schema=(
                    View if row.record["context"].get("seats") else Objection
                ).model_json_schema(),
                final_schema=(
                    ResearchRevision if schema is ResearchAnswer else Reconsidered
                ).model_json_schema(),
            )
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
    entry, frame, now = analysis_frame(db, terms, review, active["origin"])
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
    if terms.experiment and terms.experiment.observation:
        findings = body.findings
        check(
            findings is not None
            and [f.request.model_dump(mode="json") for f in findings]
            == review.event.get("investigations", [])
        )
        for f in findings:
            check(
                f.at == frame.as_of
                and f.receipt == entry.digest
                and f.within_mandate == (f.request.listing in terms.listings)
                and f.id == _digest(f.model_dump(mode="json", exclude={"id"}))
            )
    else:
        check(body.findings is None)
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
    experiment = terms.experiment
    challenge_ms = 0
    calls = log.state["calls"]
    if experiment:
        if head.digest in lanes():
            from app.api.routes.arm_a_pilot import running

            running(db, mandate)
        arm_a.admission(mandate)
        proof = body.model_dump(
            mode="json",
            include={
                "rules",
                "as_of_ms",
                "equity_cents",
                "margin_book",
                "positions",
                "orders",
                "qualified_until",
                "spec_validation",
                "eligible_listings",
            },
        )
        scope = _digest([head.digest, entry.digest, proof])
        check(
            bool(experiment.positions) == bool(body.margin_book)
            and bool(experiment.competency_revision) == bool(body.spec_validation)
            and body.qualification
            and body.qualified_until
            and now < body.qualified_until
            and hmac.compare_digest(
                body.qualification,
                arm_a.signature("ARM_A_RISK_KEY_FILE", "paper-exam/v1:" + scope),
            )
        )

        if len(terms.listings) > 8:
            eligible = set(body.eligible_listings or ())
            check(
                eligible <= set(terms.listings)
                and eligible
                == set(review.event["watch"].get("eligible_listings") or ())
                and {m["listing"] for m in review.event["seen"]} <= eligible
                and (bool(body.positions) or len(review.event["seen"]) >= 10)
            )
        if experiment.flat_scan_seconds:
            check(
                (experiment.positions or len(body.positions) <= 1)
                and set(body.positions) == set(review.event["watch"]["positions"])
                and (
                    experiment.positions
                    or set(body.positions)
                    <= {m["listing"] for m in review.event["seen"]}
                )
                and (
                    len(terms.listings) > 8
                    or {m["listing"] for m in review.event["seen"]}
                    == set(terms.listings)
                )
            )
        if experiment.paced and not body.positions:
            from app.api.routes.arm_a_pilot import budget

            remaining = budget(db, mandate)
            check(remaining["used"] <= remaining["released"])
        challenge = experiment.challenge
        if challenge:
            from app.api.routes.arm_a_pilot import review_calls

            calls += review_calls(db, agent_id, head.digest)
            # Select before the model sees the case. No draw during position
            # management, and no fall back to a cheaper arm on budget failure.
            if not body.positions and not body.orders:
                draw = arm_a.signature(
                    "ARM_A_EXPERIMENT_KEY_FILE", "challenge:" + head.digest + body.wake
                )
                if int(draw, 16) % 10000 < challenge.sample_bps:
                    extra = 1 + len(challenge.seats or ("critic",))
                    check(cost * extra <= challenge.extra_cost_cents)
                    challenge_ms = challenge.timeout_ms
                    calls += extra
                    cost *= 1 + extra
    if experiment and experiment.paced and not body.positions:
        check(calls <= remaining["released"])
    check(0 < cost <= terms.max_cost_usd_cents - spent and calls <= terms.max_calls)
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
        "remaining_calls": terms.max_calls - calls,
        "remaining_cost_cents": terms.max_cost_usd_cents - spent - cost,
    }
    if experiment and len(terms.listings) > 8:
        context["discovery"] = review.event.get("discovery", {})
        allowed = set(terms.listings)
        context["comparison_market"] = [
            project(x, "depth")
            for x in frame.rows
            if x.listing_id in allowed
            and x.state == "fresh"
            and x.stream == "subscribed"
        ]
    if experiment:
        if experiment.timing:
            context["deadline_ms"] = active["deadline"]
            context["intent_deadline_ms"] = min(
                active["origin"] + active["horizon_ms"],
                int(terms.end.timestamp() * 1000),
            )
        else:
            context["deadline_ms"] = min(context["deadline_ms"], body.qualified_until)
        context["prompt_version"] = "arm-a-experiment/v1"
        context["challenge_ms"] = challenge_ms
        if challenge_ms and challenge.seats:
            context.update(seats=list(challenge.seats), review_calls=extra)
        if challenge:
            context["audit_group"] = (
                "management"
                if body.positions or body.orders
                else "challenge"
                if challenge_ms
                else "self"
            )
        context["endowment_cents"] = agent.virtual_usdt_cents
        context["terms"].pop("experiment")
        context["cohort"] = experiment.cohort
        if experiment.observation:
            context["board"] = log.state.get("board", {})
            context["triggers"] = review.event.get("triggers", [])
            context["catalysts"] = (
                frame.catalysts.model_dump(mode="json") if frame.catalysts else None
            )
        if experiment.positions:
            context["positions_policy"] = experiment.positions.model_dump()
        if experiment.policy:
            context["policy"] = experiment.policy.model_dump(
                include={"allocation_bps", "stressed_loss_bps"}
            )
        if experiment.cohort in ("self_managed", "hyro_one_step"):
            last = db.scalar(
                history.where(DecisionEvent.kind == "execution")
                .order_by(DecisionEvent.sequence.desc())
                .limit(1)
            )
            if last:
                e = last.record["execution"]
                context["own_ledger"] = {
                    key: e[key]
                    for key in (
                        "listing",
                        "quantity",
                        "entry",
                        "fees",
                        "funding",
                        "realized",
                        "net",
                        "opened_ms",
                        "observed_ms",
                    )
                }
            if experiment.cohort == "hyro_one_step":
                from app.services.arm_a_onestep import RULES, classification

                context["evaluation"] = {
                    "rules": RULES,
                    "classification": {
                        k: classification(head.contract["terms"], k, now)
                        for k in terms.bybit_linear_perpetual
                    },
                    "progress": last.record["execution"]["one_step"] if last else {},
                }
            context["simulation"] = {
                "impact_bps": experiment.impact_bps,
                "latency_ms": experiment.latency_ms,
            }
            for name in (
                "paper_risk",
                "daily_drawdown_usdt_cents",
                "total_drawdown_usdt_cents",
                "max_hold_seconds",
            ):
                context["terms"].pop(name)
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
        observation_ms=frame.as_of,
        reserved_cents=cost,
        evidence=[entry.digest, row.request_digest],
    )
    return response(row) | {"first_delivery": True}


def grounded(answer, c, now):
    quotes = {m["listing"]: m["view"] for m in c["market"]}
    view = quotes.get(answer.listing, {})
    acct = c["account"]
    if "board" in c:
        ids = {f["id"] for f in acct["findings"] if "unavailable" not in f["result"]}
        visible = set(c.get("discovery", {}).get("eligible", [])) | {
            x["listing"].split(":")[-1] for x in c["market"]
        }
        if not set(answer.used_findings) <= ids or any(
            i.listing.split(":")[-1] not in visible for i in answer.investigations
        ):
            return False
    before = acct["positions"].get(answer.listing, 0)
    target = answer.target_signed_cents
    action = answer.action
    if c.get("positions_policy"):
        before = (
            acct["margin_book"]["legs"]
            .get(answer.listing + "/" + answer.opportunity, {})
            .get("signed_cents", 0)
        )
        if target and (target > 0) != (answer.opportunity == "long"):
            return False
    elif (
        len(c["terms"].get("bybit_linear_perpetual", [])) > 1
        and acct["positions"]
        and answer.listing not in acct["positions"]
    ):
        return False
    intended = action in ("enter", "resize", "cancel", "exit")
    if intended:
        if not answer.expires_ms or not now < answer.expires_ms <= c.get(
            "intent_deadline_ms", c["deadline_ms"]
        ):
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
        or c.get("cohort") not in ("self_managed", "hyro_one_step")
        and not min(
            acct["remaining_daily_loss_cents"], acct["remaining_total_loss_cents"]
        )
    ):
        return False
    if isinstance(answer, ExperimentalAnswer) and (
        (target and not answer.downside_usdt_cents)
        or answer.risk_plan.casefold() == answer.allocation_case.casefold()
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


def supported(review, original, context):
    view = next(
        (m["view"] for m in context["market"] if m["listing"] == original.listing), {}
    )
    return view.get(review.field) == review.value and {
        review.field,
        review.value,
    } <= set(review.explanation.split())


def reviewed_answer(raw, context, now):
    if not context.get("challenge_ms"):
        schema = answer_type(context)
        return schema.model_validate(raw), None
    debate = (ResearchDebate if "board" in context else Debate).model_validate(raw)
    review = debate.review
    original = debate.original
    final = answer_type(context).model_validate(
        debate.final.model_dump(exclude={"response", "disposition"})
    )
    changed = (
        original.action,
        original.target_signed_cents,
        original.cancel_order,
    ) != (final.action, final.target_signed_cents, final.cancel_order)
    if (
        not grounded(original, context, now)
        or original.listing != final.listing
        or changed != (debate.final.disposition == "revise")
        or not supported(review, original, context)
    ):
        raise ValueError("Unbound challenge")
    return final, debate.model_dump(mode="json")


@router.post("/seal")
def seal(agent_id: UUID, body: Seal, db: arm_a.Database, signature: Signature):
    """Commit the independent views and original hash before disclosing either to revision."""
    agent, row = begin(db, agent_id, "seal", str(body.reservation), body, signature)
    if row.record:
        return response(row)
    r = db.get(DecisionEvent, body.reservation)
    check(
        r
        and r.agent_id == agent_id
        and r.kind == "reserve"
        and r.record["mandate"] == body.mandate
    )
    c = r.record["context"]
    at = int(arm_a.now_utc().timestamp() * 1000)
    check(
        at < c["deadline_ms"]
        and len(c.get("seats", [])) == len(body.views)
        and body.evidence == c["snapshot"]
    )
    check(
        not db.scalar(
            select(DecisionEvent).where(
                DecisionEvent.agent_id == agent_id,
                DecisionEvent.kind == "finish",
                DecisionEvent.source_id == str(body.reservation),
            )
        )
    )
    for view in body.views:
        check(supported(view, body, c))
    publish(
        db,
        row,
        agent,
        r.record["episode_id"],
        body.mandate,
        at,
        str(r.id),
        seats=c["seats"],
        commitment=body.model_dump(mode="json"),
    )
    return response(row)


def disclosed(db, agent_id, reservation, seal_id, raw, starts):
    from app.schemas.arm_a_decision import Seal

    if (
        not isinstance(seal_id, str)
        or not starts
        or not isinstance(raw.get("original"), dict)
    ):
        raise ValueError("Missing sealed review")
    saved = db.get(DecisionEvent, UUID(seal_id))
    if (
        not saved
        or saved.agent_id != agent_id
        or saved.kind != "seal"
        or saved.source_id != str(reservation)
    ):
        raise ValueError("Foreign review")
    packet = Seal.model_validate(saved.record["commitment"])
    if (
        packet.original != _digest(raw["original"])
        or packet.listing != raw["original"].get("listing")
        or starts.get("revision", 0) < saved.record["observed_ms"]
    ):
        raise ValueError("Premature reveal or changed original")
    if raw.get("review") != packet.views[0].model_dump(exclude={"direction"}):
        raise ValueError("Different challenge")
    original = raw["original"]
    direction = original["opportunity"] if original["action"] == "enter" else "abstain"
    return dict(
        seal=seal_id,
        committed_ms=saved.record["observed_ms"],
        revealed_ms=starts["revision"],
        seats=saved.record["seats"],
        views=[v.model_dump() for v in packet.views],
        agreement=[v.direction == direction for v in packet.views],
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
    if body.starts is not None:
        roles = (
            [
                "decision",
                "critic",
                *(["critic2", "critic3"][: max(0, len(c.get("seats", [])) - 1)]),
                "revision",
            ]
            if c.get("challenge_ms")
            else ["decision"]
        )
        check(set(body.starts) == set(roles[: len(body.starts)]))
        stamps = [
            c["cutoff_ms"],
            *(body.starts[k] for k in roles if k in body.starts),
            body.observed_ms,
        ]
        check(stamps == sorted(stamps))
    # Keep validated public evidence even when a later call fails or expires.
    partial = {}
    stages = {}
    raw = body.answer.copy() if body.answer else {}
    if c.get("challenge_ms"):
        stamps = raw.pop("stages", {})
        previous = c["cutoff_ms"]
        for k in ("original_ms", "review_start_ms", "review_ms", "final_ms"):
            value = stamps.get(k) if isinstance(stamps, dict) else None
            if type(value) is not int or not previous <= value <= body.observed_ms:
                break
            stages[k] = previous = value
        if (
            "review_ms" in stages
            and stages["review_ms"] - stages["review_start_ms"] >= c["challenge_ms"]
        ):
            stages.pop("final_ms", None)
            stages.pop("review_ms")
    if c.get("challenge_ms") and body.answer:
        for name, schema in (
            ("original", answer_type(c)),
            ("review", Objection),
            ("final", ResearchRevision if "board" in c else Reconsidered),
        ):
            try:
                partial[name] = schema.model_validate(body.answer.get(name)).model_dump(
                    mode="json"
                )
            except ValueError:
                break
    debate = None
    panel = None
    status = "expired"
    now = int(arm_a.now_utc().timestamp() * 1000)
    end = int(
        Mandate.model_validate(
            db.get(Approval, r["mandate"]).contract
        ).terms.end.timestamp()
        * 1000
    )
    if (
        head
        and head.digest == r["mandate"]
        and log
        and log.mandate == head.digest
        and (log.state["active"] or {}).get("wake") == r["wake"]
    ):
        entry, frame = arm_a.latest_frame(
            db, c["snapshot"] if "intent_deadline_ms" in c else None
        )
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
                        if c.get("challenge_ms") and "final_ms" not in stages:
                            raise ValueError("Missing or late review")
                        if c.get("seats"):
                            panel = disclosed(
                                db,
                                agent_id,
                                body.reservation,
                                raw.pop("seal", None),
                                raw,
                                body.starts,
                            )
                        answer, debate = reviewed_answer(raw, c, now)
                        status = "journaled" if grounded(answer, c, now) else "invalid"
                        if status == "journaled" and "board" in c:
                            from app.services.arm_a_triggers import revise

                            state["board"]["ideas"] = revise(
                                state["board"].get("ideas", {}),
                                [
                                    u.model_dump(mode="json")
                                    for u in answer.watch_updates
                                ],
                                c["market"],
                                now,
                                str(row.id),
                                c["snapshot"],
                            )
                            state["board"]["requested"] = [
                                i.model_dump(mode="json") for i in answer.investigations
                            ]
                        if status == "journaled" and c.get("discovery"):
                            name, separator, _ = answer.review_trigger.partition(" | ")
                            symbol = name.removeprefix("Inspect ")
                            if (
                                separator
                                and name.startswith("Inspect ")
                                and symbol in c["discovery"]["eligible"]
                            ):
                                state["investigate"] = "bybit:linear:" + symbol
                    except ValueError:
                        status = "invalid"
    audit = {}
    if "audit_group" in c:
        audit = {"group": c["audit_group"], "stages": stages, "snapshot": c["snapshot"]}
        if "original" in partial:
            original = answer_type(c).model_validate(partial["original"])
            audit["original_valid"] = "original_ms" in stages and grounded(
                original, c, stages["original_ms"]
            )
            if "review" in partial:
                audit["citation_valid"] = supported(
                    Objection.model_validate(partial["review"]), original, c
                )
    publish(
        db,
        row,
        agent,
        r["episode_id"],
        r["mandate"],
        body.observed_ms,
        str(reservation.id),
        **(
            {
                "cohort": c["cohort"],
                "debate": debate or partial or None,
                "review_status": "completed"
                if debate
                else "incomplete"
                if c["challenge_ms"]
                else "not_selected",
            }
            if "cohort" in c
            else {}
        ),
        **({"audit": audit} if audit else {}),
        **({"panel": panel} if panel else {}),
        status=status,
        starts=body.starts,
        finished_ms=now,
        reason=(
            "mandate_expired"
            if now >= end
            else "capacity"
            if body.outcome == "capacity"
            else "timeout"
            if body.outcome == "timeout" or now >= c["deadline_ms"]
            else "observation_invalidated"
            if status == "expired"
            else status
        ),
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


@router.post("/attempt")
def attempt(agent_id: UUID, body: Attempt, db: arm_a.Database, signature: Signature):
    """One immutable, non-authorizing terminal observation per actionable finish."""
    agent, row = begin(db, agent_id, "attempt", str(body.decision), body, signature)
    if row.record:
        return response(row)
    finish = db.get(DecisionEvent, body.decision)
    check(finish and finish.agent_id == agent_id and finish.kind == "finish")
    record = finish.record
    check(
        record["mandate"] == body.mandate
        and record["status"] == "journaled"
        and record["answer"]["action"] in ("enter", "resize", "exit")
    )
    names = (
        "refresh",
        "validated",
        "requested",
        "granted",
        "checked",
        "risk",
        "submitted",
    )
    stamps = [
        record["finished_ms"],
        *(body.times[k] for k in names if k in body.times),
        body.observed_ms,
    ]
    check(
        stamps == sorted(stamps)
        and body.observed_ms <= arm_a.now_utc().timestamp() * 1000
    )
    if "quote" in body.times:
        check(
            record["finished_ms"]
            < body.times["quote"]
            <= body.times.get("validated", body.observed_ms)
        )
    if body.conditions:
        check(
            body.conditions.observation == record["evidence"][0]
            and "quote" in body.times
            and body.conditions.refreshed != body.conditions.observation
        )
    if body.reason in ("working", "expired", "veto"):
        check(
            body.stage == "submit"
            and "submitted" in body.times
            and "granted" in body.times
        )
    publish(
        db,
        row,
        agent,
        record["episode_id"],
        body.mandate,
        body.observed_ms,
        str(body.decision),
        decision_id=str(body.decision),
        conditions=body.conditions.model_dump() if body.conditions else None,
        stage=body.stage,
        reason=body.reason,
        times=body.times,
        http_status=body.http_status,
        listing=record["answer"]["listing"],
    )
    return response(row)
