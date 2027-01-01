"""Operator-only paper comparison and redacted episode replay."""

from collections import Counter
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field, ValidationError
from sqlalchemy import select

from app.api.routes import arm_a
from app.api.routes import arm_a_pilot as pilot
from app.models.arm_a import Approval, AttentionLog, DecisionEvent, RiskEvent, Standby
from app.schemas.arm_a import Contract, Digest, Mandate, Objective
from app.services.arm_a_activity import activity
from app.services import arm_a_campaign as matched
from app.models.arm_a import ComparisonEvent
from app.services.arm_a_attention import current
from app.services.arm_a_experiment import compile_experiment
from app.services.arm_a_fleet import lanes
from app.services.arm_a_reflection import queue
from app.services.quantitative_receipt import _digest

router = APIRouter(prefix="/v1/arm-a/pilot", dependencies=pilot.controls)
DB = arm_a.Database


def classify(s):
    if not s.get("mandate"):
        return "standby"
    if s["now_ms"] >= s["end_ms"]:
        return "expired"
    if s["action"] in ("stop", "drain"):
        return "blocked"
    if s["now_ms"] < s["start_ms"]:
        return "waiting"
    if not s["configured"]:
        return "standby"
    if not s["online"]:
        return "disconnected"
    h = s["health"]
    if (
        h.get("halt")
        or h.get("fault")
        or (
            h.get("competency_ok") is not None
            and (not h["competency_ok"] or (h.get("specs_until") or 0) <= s["now_ms"])
        )
        or not h.get("journal")
        or not h.get("watchdog")
        or not h.get("capacity")
        or s["calls"] >= s["limit"]
    ):
        return "blocked"
    if s["action"] != "start" or h.get("revision") != s["revision"]:
        return "waiting"
    if not 0 <= s["now_ms"] - h.get("quote_ms", 0) <= s["max_age"]:
        return "blocked"
    return "active"


def decisions(agent, mandate):
    return select(DecisionEvent.record).where(
        DecisionEvent.agent_id == agent,
        DecisionEvent.record["mandate"].as_string() == mandate,
    )


def risks(agent, mandate):
    return select(RiskEvent.projection).where(
        RiskEvent.agent_id == agent,
        RiskEvent.projection["mandate"].as_string() == mandate,
    )


def pick(data, *keys):
    return {k: data[k] for k in keys if k in data}


def card(db, row, pins):
    approval = current(db, row.id)
    basic = {
        "slot": row.slot,
        "agent_id": row.id,
        "identity": row.identity,
        "endowment": row.virtual_usdt_cents,
        "configured": False,
        "mandate": None,
        "state": "standby",
    }
    if row.slot == 6:
        from app.services.arm_a_daily import daily

        basic.update(cohort="hyro_one_step", one_step=daily(row.virtual_usdt_cents))
    if not approval:
        return basic
    m = Mandate.model_validate(approval.contract)
    if m.agent_id != row.id or m.digest() != approval.digest:
        raise HTTPException(409, "Mandate integrity failure")
    if m.continuation:
        from app.services.arm_a_lineage import last_execution

        ledger = last_execution(db, row.id, m.terms.paper_risk.portfolio) or {}
        basic["lineage"] = {
            **m.continuation.model_dump(),
            "latest": pick(
                ledger,
                "fees",
                "funding",
                "net",
                "realized",
                "peak",
                "sequence",
                "event_id",
            ),
        }
    t = m.terms
    digest = approval.digest
    s = pilot.snapshot(db, m)
    query = decisions(row.id, digest).order_by(DecisionEvent.sequence.desc())
    last = db.scalar(query.where(DecisionEvent.kind == "finish").limit(1))
    reserve = db.scalar(query.where(DecisionEvent.kind == "reserve").limit(1))
    as_of = reserve["context"]["account"] if reserve else {}
    execution = db.scalar(query.where(DecisionEvent.kind == "execution").limit(1))
    risk = list(db.scalars(risks(row.id, digest).order_by(RiskEvent.sequence.desc())))
    latest = risk[0] if risk else {}
    log = db.scalar(
        select(AttentionLog)
        .where(
            AttentionLog.agent_id == row.id,
            AttentionLog.mandate == digest,
            AttentionLog.event["status"].as_string() == "review",
        )
        .order_by(AttentionLog.revision.desc())
        .limit(1)
    )
    episodes = list(
        dict.fromkeys(
            db.scalars(
                select(DecisionEvent.record["episode_id"].as_string())
                .where(
                    DecisionEvent.agent_id == row.id,
                    DecisionEvent.record["mandate"].as_string() == digest,
                    DecisionEvent.kind == "reserve",
                )
                .order_by(DecisionEvent.sequence.desc())
            )
        )
    )
    jobs = queue(db, approval, s["now_ms"])
    reviews = Counter(item["state"] for item in jobs)
    if row.slot == 6:
        records = db.scalars(
            decisions(row.id, digest)
            .where(DecisionEvent.kind.in_(("finish", "execution")))
            .order_by(DecisionEvent.sequence)
        )
        basic["one_step"] = daily(
            row.virtual_usdt_cents,
            approval.contract["terms"],
            s["now_ms"],
            records,
            risk,
            jobs,
        )
    data = (
        basic
        | s
        | {
            "activity": activity(db, row.id, digest),
            "campaign": t.experiment.campaign if t.experiment else None,
            "configured": digest in pins and bool(t.experiment),
            "leverage": t.paper_risk.leverage if t.paper_risk else 1,
            "cohort": t.experiment.cohort if t.experiment else "research",
            "start_ms": int(t.start.timestamp() * 1000),
            "end_ms": int(t.end.timestamp() * 1000),
            "max_age": t.max_quote_age_ms,
            "objective": t.objective,
            "universe": t.listings,
            "episodes": episodes,
            "reviews": dict(reviews),
            "coverage": [item["listing"] for item in log.event.get("seen", [])]
            if log
            else [],
            "coverage_ms": log.at_ms if log else None,
            "findings": as_of.get("findings") or [],
            "used_findings": (last.get("answer") or {}).get("used_findings", [])
            if last
            else [],
            "exclusions": dict(Counter((log.event.get("skipped") or {}).values()))
            if log
            else {},
            "discovery": {
                k: v
                for k, v in (log.event.get("discovery") or {}).items()
                if k in ("stamp", "groups", "requested")
            }
            if log
            else None,
            "last": pick(last["answer"] or {}, "action", "listing", "forecast")
            if last
            else None,
            "execution": pick(
                execution["execution"],
                "kind",
                "listing",
                "quantity",
                "fees",
                "funding",
                "net",
                "observed_ms",
                "halt",
                "remaining",
                "valuation",
                "book",
                "side",
            )
            if execution
            else None,
            "margin": pick(
                latest.get("metrics", {}),
                "initial_margin",
                "maintenance",
                "headroom",
                "costs",
                "gross",
            ),
            "risk_ms": latest.get("observed_ms"),
            "registry": t.experiment.policy.registry
            if t.experiment and t.experiment.policy
            else None,
            "sizing": latest.get("sizing"),
            "remaining": pick(
                as_of,
                "as_of_ms",
                "remaining_exposure_cents",
                "remaining_daily_loss_cents",
                "remaining_total_loss_cents",
            ),
            "risk_reasons": dict(
                Counter(
                    reason
                    for r in risk
                    if r["status"] == "veto"
                    for reason in r["reasons"]
                )
            ),
            "vetoes": sum(r["status"] == "veto" for r in risk),
            "veto_reasons": next(
                (r["reasons"] for r in risk if r["status"] == "veto"), []
            ),
        }
    )
    data["state"] = classify(data)
    return data


@router.get("/surveillance")
def surveillance(db: DB):
    latest = pilot.displayed()
    if latest:
        ref, frame = latest
    else:
        entry, frame = arm_a.latest_frame(db)
        ref = entry.digest
    now = pilot.millis()
    rows = []
    for row in frame.rows:
        if row.product != "linear_usdt_perpetual" or row.status != "Trading":
            continue
        quote = row.quote
        rows.append(
            dict(
                symbol=row.symbol,
                stream=row.stream,
                reason=row.reason,
                tick_lag_ms=frame.as_of - row.stream_ms if row.stream_ms else None,
                quote_lag_ms=frame.as_of - quote.exchange_time if quote else None,
                history=row.research.model_dump(mode="json") if row.research else None,
            )
        )
    return dict(
        receipt=ref,
        display_only=bool(latest),
        as_of=frame.as_of,
        age_ms=now - frame.as_of,
        order_rights=False,
        catalysts=frame.catalysts,
        supported=len(rows),
        subscribed=sum(x["stream"] == "subscribed" for x in rows),
        fresh=sum(x["stream"] == "subscribed" and x["reason"] == "fresh" for x in rows),
        stale=sum(x["reason"] == "stale" for x in rows),
        missing=sum(
            x["stream"] != "subscribed" or x["quote_lag_ms"] is None for x in rows
        ),
        rows=rows,
    )


@router.get("/fleet")
def fleet(db: DB):
    pins = lanes()
    agents = [
        card(db, r, pins) for r in db.scalars(select(Standby).order_by(Standby.slot))
    ]
    ledgers = [row["execution"] for row in agents if row.get("execution")]
    totals = Counter()
    for agent in agents:
        totals.update(agent.get("activity", {}).get("counts", {}))
    return {
        "mode": "paper_only",
        "storage": pilot.arm_a_registry.status(),
        "agents": agents,
        "aggregate": {
            "activity": dict(totals),
            "states": dict(Counter(r["state"] for r in agents)),
            "reported_books": len(ledgers),
            "realized_net": str(sum(Decimal(e["net"]) for e in ledgers))
            if ledgers
            else None,
            "fees": str(sum(Decimal(e["fees"]) for e in ledgers)) if ledgers else None,
            "open_books": sum(
                bool(e.get("book", {}).get("legs") or Decimal(e["quantity"]))
                for e in ledgers
            ),
            "calls": sum(r.get("calls", 0) for r in agents),
            "vetoes": sum(r.get("vetoes", 0) for r in agents),
            "pending": sum(
                sum(
                    r.get("reviews", {}).get(k, 0)
                    for k in ("missing", "late", "failed", "quarantined", "pending")
                )
                for r in agents
            ),
        },
        "now_ms": pilot.millis(),
    }


class Campaign(Contract):
    cash: Digest | None = None


@router.post("/campaign-preview")
def preview_campaign(body: Campaign, db: DB):
    plan = matched.prepare(db, body.cash)
    matched.check(
        pilot.millis() < plan["common"]["start"], "Prospective registration required"
    )
    return dict(plan=plan, digest=_digest(plan), order_rights=False)


@router.post("/campaign-register/{digest}")
def register_campaign(digest: Digest, body: Campaign, db: DB):
    list(db.scalars(select(Standby).order_by(Standby.slot).with_for_update()))
    plan = preview_campaign(body, db)
    matched.check(plan["digest"] == digest, "Changed design")
    p = plan["plan"]
    if not db.get(ComparisonEvent, digest):
        arm_a.save(
            db,
            ComparisonEvent(
                digest=digest,
                cohort=p["common"]["campaign"],
                kind="fleet30",
                subject="root",
                record=p,
                mandate=p["slots"]["1"]["mandate"],
                observed_ms=pilot.millis(),
            ),
        )
    return dict(digest=digest, order_rights=False, activated=False)


def commissioning_evidence():
    from pathlib import Path
    import json

    path = Path(__file__).with_name("arm_a_commission.json")
    if not path.is_file():
        return None
    record = json.loads(path.read_text())
    matched.check(
        record["performance"] is False
        and record["order_rights"] is False
        and Decimal(record["quantity"]) == 0
        and record["kinds"][-1] == "closed",
        "Invalid engineering evidence",
    )
    return record


@router.get("/campaign")
def campaign(db: DB):
    roster = fleet(db)["agents"]
    last = db.scalar(
        select(ComparisonEvent)
        .where(ComparisonEvent.kind == "fleet30")
        .order_by(ComparisonEvent.observed_ms.desc())
        .limit(1)
    )
    readiness = []
    by_slot = {r["slot"]: r for r in roster}
    for slot in range(1, 7):
        r = by_slot.get(slot, {})
        readiness.append(
            dict(
                slot=slot,
                role=matched.ROLES[slot - 1],
                state=r.get("state", "unregistered"),
                assigned=bool(r.get("campaign")),
                online=bool(r.get("online")),
                configured=bool(r.get("configured")),
                watchdog=bool(r.get("health", {}).get("watchdog")),
                journal=bool(r.get("health", {}).get("journal")),
            )
        )
    out = dict(readiness=readiness, registered=bool(last), order_rights=False)
    out["engineering_probe"] = commissioning_evidence()
    if last:
        plan = matched.registered(db, last.digest)
        out.update(
            digest=last.digest,
            plan=plan,
            report=matched.report(db, plan, roster, pilot.millis()),
        )
    return out


class GroupCommand(Contract):
    campaign: Digest | None = None
    action: Literal["start", "pause", "drain"]
    revisions: dict[Digest, Annotated[int, Field(strict=True, ge=0)]] = Field(
        min_length=1, max_length=6
    )


@router.post("/group")
def group(body: GroupCommand, db: DB):
    pins = lanes()
    if not set(body.revisions) <= set(pins):
        raise HTTPException(409, "Refresh the roster")
    commands = []
    if body.action == "start" and body.campaign:
        list(db.scalars(select(Standby).order_by(Standby.slot).with_for_update()))
        matched.eligibility(db, body.revisions, body.campaign, pilot.millis())
        matched.check(pilot.capacity(db), "Subscription unavailable")
    for digest, rev in body.revisions.items():
        m = pilot.configured(db, digest)
        if body.action == "start":
            if m.terms.experiment.campaign:
                matched.check(
                    body.campaign and pilot.budget(db, m)["review_allowed"],
                    "Explicit matched activation and available budget required",
                )
            arm_a.admission(m)
            if not pilot.valid(db, m) or pilot.calls(db, m) >= m.terms.max_calls:
                raise HTTPException(409, "Ineligible paper mandate")
        commands.append(pilot.Command(mandate=digest, action=body.action, revision=rev))
    with pilot.store() as con:
        for cmd in commands:
            if body.action == "start" and body.campaign:
                health = pilot.state(con, cmd.mandate)["health"]
                matched.check(
                    health.get("capacity")
                    and not health.get("pending")
                    and not health.get("fault")
                    and health.get("competency_ok")
                    and health.get("specs_until", 0) > pilot.millis(),
                    "Unhealthy campaign book",
                )
            pilot.transition(con, cmd, body.action == "start")
    return {"mode": "paper_only", "updated": len(commands)}


@router.post("/stop-all")
def stop_all():
    pins = lanes()
    with pilot.store() as con:
        for digest in pins:
            pilot.transition(
                con, pilot.Command(mandate=digest, revision=0, action="stop"), False
            )
    return {"mode": "paper_only", "stopped": len(pins)}


class Preview(Contract):
    agent_id: UUID
    terms: Objective


class SelfPreview(Contract):
    agent_id: UUID
    template: Digest
    objective: str = Field(min_length=1, max_length=1000)
    portfolio: UUID
    exam: Digest


def self_terms(body, db):
    agent = db.get(Standby, body.agent_id)
    source = db.get(Approval, body.template)
    if not agent or agent.slot != 5 or current(db, agent.id) or not source:
        raise HTTPException(
            409, "An unused slot five and confirmed paper template are required"
        )
    m = Mandate.model_validate(source.contract)
    t = m.terms
    if not (
        m.digest() == source.digest
        and current(db, m.agent_id) == source
        and t.experiment
        and t.experiment.timing
        and t.experiment.competency_revision
        and t.experiment.cohort == "architect"
        and not t.experiment.challenge
        and arm_a.now_utc() < t.start
        and t.paper_risk.portfolio != body.portfolio
        and t.paper_risk.exam != body.exam
        and m.registration.virtual_usdt_cents == agent.virtual_usdt_cents
    ):
        raise HTTPException(
            409,
            "Use a future Architect baseline, equal endowment, independent portfolio and agent competency digest",
        )
    data = t.model_dump(mode="json")
    amount = agent.virtual_usdt_cents
    data.update(
        objective=body.objective,
        max_hold_seconds=int((t.end - t.start).total_seconds()),
        max_exposure_usdt_cents=amount,
        daily_drawdown_usdt_cents=amount,
        total_drawdown_usdt_cents=amount,
    )
    data["paper_risk"].update(
        portfolio=str(body.portfolio),
        exam=body.exam,
        gross_cents=amount,
        net_cents=amount,
        cluster_cents=amount,
        loss_cents=amount,
    )
    data["experiment"].update(cohort="self_managed", policy=None, challenge=None)
    try:
        return Objective.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "Invalid self-managed terms") from exc


@router.post("/objective-preview")
def preview(body: Preview | SelfPreview, db: DB):
    terms = self_terms(body, db) if isinstance(body, SelfPreview) else body.terms
    if terms.experiment:
        policy, _ = compile_experiment(terms)
        terms = terms.model_copy(
            update={
                "paper_risk": terms.paper_risk.model_copy(
                    update={"candidate": _digest(policy)}
                )
            }
        )
    result = arm_a.preview(body.agent_id, terms, db)
    return {
        "digest": result.digest,
        **(
            {"terms": terms.model_dump(mode="json")}
            if isinstance(body, SelfPreview)
            else {}
        ),
        "interpretation": result.proposal.interpretation,
        "mode": "paper_only",
        "approved": False,
    }


class LeverageApproval(Preview):
    digest: Digest
    leverage: int = Field(strict=True, ge=2, le=150)


@router.post("/leverage")
def leverage(body: LeverageApproval, db: DB):
    """Consent covers this exact draft only. It cannot confirm the mandate or start a worker."""
    result = preview(body, db)
    if not (
        body.terms.experiment
        and body.terms.experiment.positions
        and body.terms.paper_risk.leverage == body.leverage
        and result["digest"] == body.digest
    ):
        raise HTTPException(409, "Refresh the leverage preview")
    with pilot.store() as con:
        con.execute(
            "INSERT OR IGNORE INTO leverage_approvals VALUES(?,?,?,?)",
            (body.digest, str(body.agent_id), body.leverage, pilot.millis()),
        )
    return {
        "digest": body.digest,
        "leverage": body.leverage,
        "order_rights": False,
        "mandate_confirmed": False,
    }


@router.get("/settings/{agent_id}")
def settings(agent_id: UUID, db: DB):
    head = current(db, agent_id)
    if not head:
        return {"terms": None}
    terms = Mandate.model_validate(head.contract).terms.model_dump(mode="json")
    return {"terms": terms}


@router.get("/episode/{agent_id}/{mandate}/{episode_id}")
def episode(agent_id: UUID, mandate: Digest, episode_id: UUID, db: DB):
    approval = db.get(Approval, mandate)
    if not approval or approval.agent_id != agent_id:
        raise HTTPException(404, "Unknown agent mandate")
    eid = str(episode_id)
    rows = list(
        db.scalars(
            decisions(agent_id, mandate)
            .where(DecisionEvent.record["episode_id"].as_string() == eid)
            .order_by(DecisionEvent.sequence)
        )
    )
    if not any(r["kind"] == "reserve" for r in rows):
        raise HTTPException(404, "Unknown episode")
    timeline = []
    for r in rows:
        item = pick(
            r,
            "event_id",
            "parent_event_id",
            "decision_id",
            "observed_ms",
            "sequence",
            "kind",
            "intent_id",
            "fill_id",
        )
        if r["kind"] == "reserve":
            item.update(
                stage="Trigger",
                frame=r["context"].get("snapshot"),
                qualification=pick(
                    r["context"].get("account", {}),
                    "spec_validation",
                    "qualified_until",
                    "as_of_ms",
                    "remaining_exposure_cents",
                    "remaining_daily_loss_cents",
                    "remaining_total_loss_cents",
                ),
                wake=r["wake"],
                listings=[m["listing"] for m in r["context"]["market"]],
            )
        elif r["kind"] == "finish":
            item.update(
                stage="Decision",
                **pick(
                    r,
                    "answer",
                    "cutoff_ms",
                    "starts",
                    "finished_ms",
                    "status",
                    "reason",
                    "review_status",
                    "audit",
                    "debate",
                    "panel",
                    "evidence",
                ),
            )
        elif r["kind"] == "seal":
            item.update(
                stage="Independent assessment",
                seats=r["seats"],
                commitment=r["commitment"],
            )
        elif r["kind"] == "attempt":
            item.update(
                stage="Attempt",
                gate=r["stage"],
                **pick(r, "reason", "http_status", "times", "listing", "conditions"),
            )
        elif r["kind"] == "execution":
            item.update(
                stage="Execution",
                execution=pick(
                    r["execution"],
                    "gate",
                    "kind",
                    "listing",
                    "quantity",
                    "entry",
                    "net",
                    "fees",
                    "funding",
                    "fill_price",
                    "fill_quantity",
                    "fee",
                    "halt",
                    "protecting",
                    "valuation",
                ),
            )
        elif r["kind"] == "protect":
            item.update(stage="Risk", **pick(r, "rule", "action"))
        elif r["kind"] in (
            "assessment",
            "assess_failed",
            "assess_review",
            "assess_fix",
        ):
            item.update(
                stage="Assessment",
                **pick(r, "phase", "subject", "due"),
                **pick(r["body"], "verdict", "failure", "fill", "fill_price", "fee"),
            )
            if r["kind"] == "assessment":
                item["report"] = pick(
                    r["body"]["report"],
                    "assessment",
                    "net_usdt",
                    "forecast",
                    "forecast_status",
                    "claims",
                    "unresolved",
                    "anomalies",
                    "price_path",
                    "follow_up",
                    "costs",
                    "favorable",
                    "adverse",
                )
        else:
            continue
        timeline.append(item)
    for r in db.scalars(
        risks(agent_id, mandate).where(
            RiskEvent.projection["episode"].as_string() == eid
        )
    ):
        timeline.append(
            dict(
                stage="Risk",
                kind="risk",
                **pick(
                    r,
                    "observed_ms",
                    "parent",
                    "intent_id",
                    "status",
                    "reasons",
                    "listing_id",
                    "sizing",
                    "spec_validation",
                    "frame",
                ),
                metrics=pick(
                    r["metrics"], "initial_margin", "maintenance", "headroom", "costs"
                ),
            )
        )
    timeline.sort(key=lambda x: x["observed_ms"])
    exp = approval.contract["terms"].get("experiment") or {}
    return {
        "mode": "paper_only",
        "agent_id": agent_id,
        "mandate": mandate,
        "episode_id": eid,
        "policy": (exp.get("policy") or {}).get("registry"),
        "timeline": timeline,
    }


@router.get("/risk-policies")
def risk_policies(db: DB):
    """Read-only projection. Missing signatures remain visible and never confer authority."""
    from app.api.routes import (
        arm_risk,
        arm_risk_exam,
        arm_risk_pool,
        arm_risk_validation,
    )

    event = arm_risk.Event
    at = pilot.millis()
    output = []
    for a in db.scalars(
        select(event)
        .where(event.kind == "authority")
        .order_by(event.observed_ms.desc(), event.digest)
        .limit(50)
    ):
        trail = []
        verified = True
        previous = a.parent
        for e in db.scalars(
            select(event)
            .where(event.stream == a.stream, event.sequence >= a.sequence)
            .order_by(event.sequence)
            .limit(10)
        ):
            if e.kind == "authority" and e.digest != a.digest:
                break
            try:
                arm_risk.load(db, e.digest)
                verified = verified and e.parent == previous
            except HTTPException:
                verified = False
            previous = e.digest
            row = {
                "kind": e.kind,
                "digest": e.digest,
                "parent": e.parent,
                "recorded_ms": e.observed_ms,
            }
            if e.kind == "proposal":
                report = e.record["report"]
                row.update(
                    choice=e.record["choice"],
                    model=e.record["model"],
                    at=e.record["at"],
                    report=pick(
                        report,
                        "status",
                        "investigation",
                        "input_digest",
                        "frame",
                        "qualification",
                        "rules",
                        "rules_until",
                        "excluded",
                        "executable_at_snapshot",
                        "reconciliation",
                        "feasibility",
                        "history",
                        "alternatives",
                        "paths",
                        "reasons",
                    ),
                    cases={
                        k: {
                            "sizing": pick(
                                v["sizing"] or {},
                                "requested",
                                "permitted",
                                "binding",
                                "distance_bps",
                                "effective_bps",
                            ),
                            "stress": pick(
                                v["stress"],
                                "gross_cents",
                                "initial_margin_cents",
                                "worst_headroom_cents",
                                "matrix",
                            ),
                        }
                        for k, v in report.get("cases", {}).items()
                    },
                )
            elif e.kind == "review":
                row.update(
                    pick(
                        e.record,
                        "verdict",
                        "objection",
                        "clearances",
                        "challenge",
                        "findings",
                        "model",
                        "reproduction",
                        "independent",
                    )
                )
            trail.append(row)
        state = trail[-1]["kind"]
        if not verified:
            state = "unverified"
        elif at >= a.record["end_ms"]:
            state = "expired"
        elif arm_risk.head(db, a.stream).digest != previous:
            state = "superseded"
        elif state == "review":
            state = (
                "awaiting founder" if trail[-1]["verdict"] == "accept" else "rejected"
            )
        elif state == "proposal":
            state = (
                "awaiting reviewer"
                if trail[-1]["report"]["status"] == "proposed"
                else trail[-1]["report"]["status"]
            )
        elif state == "authority":
            state = "awaiting architect"
        if state.startswith("awaiting"):
            if at >= a.record["start_ms"] or (
                any(e["kind"] == "proposal" for e in trail)
                and at
                >= next(
                    e["report"]["rules_until"]
                    for e in reversed(trail)
                    if e["kind"] == "proposal"
                )
            ):
                state = "expired evidence"
        output.append(
            {
                "portfolio": arm_risk_pool.projection(db, trail[-2]["digest"])
                if verified and a.record.get("pool") and state == "approved"
                else None,
                "cash_outcome": {
                    "agents": a.record["agents"],
                    "allocation_bps": 0,
                    "benchmark_net_usdt": "0",
                    "evidence": trail[-1]["digest"],
                    "order_rights": False,
                }
                if verified
                and a.record["contract"] == "paper"
                and (
                    (
                        trail[-1]["kind"] == "proposal"
                        and trail[-1]["report"]["status"] == "abstain"
                        and trail[-1]["choice"]["allocation_bps"] == 0
                    )
                    or (
                        trail[-1]["kind"] == "review"
                        and trail[-1]["verdict"] == "reject"
                    )
                )
                else None,
                "authority": a.record,
                "state": state,
                "verified": verified,
                "events": trail,
            }
        )
    certs = []
    seen = set()
    for item in db.scalars(
        select(event)
        .where(event.kind == "certification")
        .order_by(event.observed_ms.desc(), event.sequence.desc())
        .limit(50)
    ):
        if item.stream not in seen:
            seen.add(item.stream)
            certs.append(
                arm_risk.load(db, item.digest, "certification").record
                | {"digest": item.digest, "at": item.observed_ms}
            )
    return {
        "as_of": at,
        "policies": output,
        "certifications": certs,
        "allocation_studies": arm_risk.allocation_studies(db),
        "architect_exams": arm_risk_exam.recent(db)
        + arm_risk_exam.recent(db, arm_risk_exam.selection),
        "model_validation": arm_risk_validation.status(db),
        "forward_reports": [
            {"digest": x.digest, **arm_risk.load(db, x.digest, "q05_result").record}
            for x in db.scalars(
                select(event)
                .where(event.kind == "q05_result")
                .order_by(event.observed_ms.desc())
                .limit(5)
            )
        ],
        "order_rights": False,
    }
