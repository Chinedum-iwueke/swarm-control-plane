"""Founder-only, retrospective paper evidence. A certificate never enables a service."""

import hmac
import os
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import select

from app.api.routes import arm_risk as registry
from app.api.routes import arm_risk_pool as pool
from app.api.routes.arm_risk import check
from app.core.security import require_founder_channel
from app.models.arm_a import RiskEvent
from app.schemas.arm_a import Contract, Digest
from app.schemas.arm_a_coverage import Clock, Number
from app.services.arm_a_comparison import journal, match_controls, plan_for
from app.services.arm_a_risk import signature
from app.services.quantitative_receipt import _digest

router = APIRouter(
    prefix="/v1/arm-a/risk", dependencies=[Depends(require_founder_channel)]
)


class Drill(Contract):
    path: list[str] = Field(min_length=4, max_length=4)
    head: Digest
    journal: Digest


class Shutdown(Contract):
    mandate: Digest
    at: Clock
    commit: str = Field(pattern="^[0-9a-f]{40}$")
    head: Digest
    sequence: int = Field(ge=0, strict=True)
    net: Number
    stopped: Literal[True]
    order_rights: Literal[False]
    drills: dict[str, Drill] = Field(min_length=5, max_length=5)


class Packet(Contract):
    body: Shutdown
    signature: Digest


def validate(packet, plan, at):
    b = packet.body
    check(
        b.mandate == plan["mandate"]
        and plan["end"] <= b.at <= at
        and b.commit == plan["commit"] == os.getenv("ARM_A_BULLETPROOF_COMMIT")
        and set(b.drills) == {"manual_stop", "journal", "disconnect", "quota", "stale"}
        and all(
            d.path == ["working", "partial", "halt", "closed"]
            for d in b.drills.values()
        )
        and len({d.head for d in b.drills.values()})
        == len({d.journal for d in b.drills.values()})
        == 5,
        "Incomplete fault injection or shutdown evidence",
    )
    check(
        hmac.compare_digest(
            packet.signature,
            signature(
                "ARM_A_EXECUTION_KEY_FILE",
                "shutdown:" + _digest(b.model_dump(mode="json")),
            ),
        ),
        "Unverified VM1 shutdown",
    )


def inspect(rows, risks, packet):
    blockers = []
    executions = [x.record["execution"] for x in rows if x.kind == "execution"]
    if not any(
        x.kind == "finish" and x.record.get("status") == "journaled" for x in rows
    ):
        blockers.append("missing decisions")
    if not any(x.kind == "reserve" for x in rows) or {
        str(x.id) for x in rows if x.kind == "reserve"
    } != {str(x.record["parent_event_id"]) for x in rows if x.kind == "finish"}:
        blockers.append("unreconciled decisions")
    if set(risks) != {e["risk"] for e in executions}:
        blockers.append("unreconciled risk journal")
    previous = "0" * 64
    for i, e in enumerate(executions, 1):
        check(
            e["previous"] == previous
            and e["sequence"] == i
            and _digest({k: v for k, v in e.items() if k != "event_id"})
            == e["event_id"],
            "Broken canonical execution history",
        )
        previous = e["event_id"]
    last = executions[-1] if executions else {}
    if (
        Decimal(last.get("quantity", "0"))
        or Decimal(last.get("remaining", "0"))
        or last.get("protecting")
    ):
        blockers.append("open exposure")
    for e in executions:
        if e["kind"] == "closed" and not Decimal(e["fill_quantity"]):
            blockers.append("empty closure")
    if not packet:
        blockers.append("missing stopped VM1 seal")
    elif (packet.body.head, packet.body.sequence, Decimal(packet.body.net)) != (
        previous,
        len(executions),
        Decimal(last.get("net", "0")),
    ):
        blockers.append("VM1 and VM2 disagree")
    return {
        "head": previous,
        "executions": len(executions),
        "closures": sum(e["kind"] == "closed" for e in executions),
        "seal": _digest(packet.model_dump(mode="json")) if packet else None,
        "shutdown_ms": packet.body.at if packet else None,
        "net": last.get("net", "0"),
        "fault_evidence": packet.body.model_dump(mode="json")["drills"]
        if packet
        else {},
        "interruptions": sorted(packet.body.drills) if packet else [],
        "blockers": blockers,
    }


def stream(control):
    return _digest(["arm-risk-cert/v1", control])


@router.post("/certify/{control}")
def certify(control: Digest, packets: list[Packet], db: registry.DB):
    registry.locked(db)
    c = plan_for(db, control)
    check(c["factor"] == "self_managed", "Use an isolated registered control")
    first = plan_for(db, c["parent"])
    second = plan_for(db, c["challenged_peer"])
    match_controls(c, first, second)
    plans = [first, second, c]
    at = registry.now()
    reports = {p.body.mandate: p for p in packets}
    check(
        len(reports) == len(packets)
        and reports.keys() <= {p["mandate"] for p in plans},
        "Unexpected or duplicate book",
    )
    result = {}
    blockers = []
    for p in plans:
        packet = reports.get(p["mandate"])
        if packet:
            validate(packet, p, at)
        risks = db.scalars(
            select(RiskEvent.receipt).where(
                RiskEvent.agent_id == UUID(p["agent"]),
                RiskEvent.projection["mandate"].as_string() == p["mandate"],
            )
        )
        data = inspect(list(db.scalars(journal(db, p))), risks, packet)
        if at < p["end"]:
            data["blockers"].append("active window")
        if p != c and not data["closures"]:
            data["blockers"].append("no managed closed episode")
        result[p["mandate"]] = data
        blockers.extend(data["blockers"])
    if first["architect"].get("pool"):
        pooled = pool.projection(db, first["policy"])
        if (
            not pooled
            or any(
                pooled["members"].get(p["agent"], {}).get("event")
                != result[p["mandate"]]["head"]
                for p in (first, second)
            )
            or pooled["gross_cents"]
            or pooled["loss_cents"]
            or any(
                Decimal(x["remaining"]) or Decimal(x["quantity"])
                for x in pooled["members"].values()
            )
        ):
            blockers.append("unreconciled portfolio")
    record = {
        "control": control,
        "shared_limits": bool(first["architect"].get("pool")),
        "books": result,
        "blockers": sorted(set(blockers)),
        "status": "blocked" if blockers else "paper_reconciled",
        "order_rights": False,
        "promote_control": False,
        "automatic_promotion": False,
        "outstanding": [
            "separate VPS1 qualification",
            "new demo approval",
            "LIVE-001 approval",
        ],
    }
    key = stream(control)
    prior = registry.head(db, key)
    if prior and registry.load(db, prior.digest, "certification").record == record:
        return record | {"digest": prior.digest}
    ref = pool.store(db, "certification", key, prior, record)
    db.commit()
    return record | {"digest": ref}
