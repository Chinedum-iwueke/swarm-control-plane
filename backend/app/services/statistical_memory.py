"""ASD-006: reviewed descriptions, never qualification results or authority."""
import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import BigInteger, Column, JSON, String, Table, select
from sqlalchemy.exc import IntegrityError

from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.models import Agent, PackageDeployment, RolePackage
from app.db.session import Base
from app.services.agents import calculate_presence
from app.services.research import record_digest

ROLE = "disc010-observation-reviewer"
CAPABILITY = "disc010-observation-review"


def reviewer_ready(db, slug):
    row = db.execute(select(Agent, RolePackage)
                     .join(PackageDeployment, PackageDeployment.agent_id == Agent.id)
                     .join(RolePackage, RolePackage.id == PackageDeployment.package_id)
                     .where(Agent.slug == slug, RolePackage.name == ROLE,
                            PackageDeployment.is_active.is_(True),
                            PackageDeployment.revoked_at.is_(None))).first()
    return bool(row and calculate_presence(row[0]) == "online"
                and row[0].status not in {"offline", "revoked"}
                and CAPABILITY in row[0].capabilities
                and CAPABILITY in row[1].manifest.get("required_capabilities", []))

observations = Table(
    "statistical_observations", Base.metadata,
    Column("pin", String(64), primary_key=True),
    Column("packet", JSON, nullable=False),
    Column("expires", BigInteger, nullable=False),
    Column("reviewer", String(150), nullable=False),
    Column("verdict", String(20)),
    Column("decision", JSON, nullable=True, default=None),
    Column("revocation", JSON(none_as_null=True)),
)
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]{1,150}$")]
Reason = Annotated[str, Field(min_length=20, max_length=500)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Decision(Strict):
    verdict: Literal["accept", "reject"]
    reason: Reason


class Revocation(Strict):
    reason: Reason


class Measurement(Strict):
    action: Name
    method: Name
    outcome: Literal["supports_primary", "supports_rival", "inconclusive"]
    verdict: Literal["primary", "rival", "indeterminate", "missing_analogue"]
    evidence: Digest
    primary: str = Field(min_length=1, max_length=200)
    rival: str = Field(min_length=1, max_length=200)


class Memory(Strict):
    schema_id: Literal["disc010-memory-v1"] = Field(alias="schema")
    review: Digest
    trial: Digest
    checkpoint: Digest
    sample: Digest
    binding: dict
    frame: Name
    contract: dict
    observations: list[Measurement] = Field(min_length=1, max_length=3)
    counterevidence: list[Digest] = Field(max_length=64)
    prerequisites: list[Name] = Field(min_length=1, max_length=16)
    limitation: str = Field(min_length=15, max_length=500)
    expires_at: int
    scope: Literal["descriptive_exploration_only"]
    execution_authority: Literal[False]
    promotion_authority: Literal[False]


class Sample(Strict):
    population: Digest
    snapshot: Digest
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Replay(Strict):
    # The authenticated publisher attests the local replay and catalog clearance.
    memory: dict
    memory_digest: Digest
    investigator: Name
    review_json: str = Field(max_length=8192)
    reviewer: Name
    venue: Name
    required_columns: list[Name] = Field(min_length=1, max_length=32)
    cleared_until: int
    sample: dict


def _validate(p):
    m, r = p.memory, json.loads(p.review_json)
    Memory.model_validate(m)
    Sample.model_validate(p.sample)
    for key in ("parent", "assessment_hash", "diagnostic_hash", "science", "policy"):
        TypeAdapter(Digest).validate_python(m["binding"][key])
    if len(json.dumps(p.memory)) > 32000 or len({o["action"] for o in m["observations"]}) != len(m["observations"]):
        raise ValueError("invalid observation size or repeated measurements")
    if (record_digest(m) != p.memory_digest or m["schema"] != "disc010-memory-v1"
            or m["scope"] != "descriptive_exploration_only"
            or m["execution_authority"] is not False or m["promotion_authority"] is not False
            or hashlib.sha256(p.review_json.encode()).hexdigest() != m["review"]
            or r["version"] != "disc010-review-v1" or r["decision"] != "accept_observation"
            or p.reviewer != r["reviewer"] or p.reviewer == p.investigator
            or any(r[k] != m[k] for k in ("checkpoint", "trial", "sample", "prerequisites",
                                          "limitation", "expires_at"))
            or record_digest(p.sample) != m["sample"]
            or not 0 <= p.sample["start"] < p.sample["end"]
            or not 0 < p.cleared_until <= m["expires_at"]
            or not 1 <= len(m["observations"]) <= 3):
        raise ValueError("invalid observation")
    for row in m["observations"]:
        expected = {"primary": "supports_primary", "rival": "supports_rival",
                    "indeterminate": "inconclusive", "missing_analogue": "inconclusive"}
        if row["outcome"] != expected[row["verdict"]]:
            raise ValueError("inconsistent observation")


def _source(db, m):
    return db.scalar(select(QuantitativeProducerReceipt).where(
        QuantitativeProducerReceipt.milestone == "DISC-010",
        QuantitativeProducerReceipt.receipt_digest == m["binding"]["parent"]))


def _bound(source, m):
    if source is None:
        return False
    result = source.receipt["result"]
    return (result["final_oos_opened"] is False and result["research_timeframe"] == m["frame"]
            and any(t["trial_digest"] == m["trial"] and t["trial_contract"] == m["contract"]
                    and t["question_candidate"] is True for t in result["trials"]))


def submit(db, packet):
    try:
        _validate(packet)
        source = _source(db, packet.memory)
        if (not _bound(source, packet.memory) or source.registered_by == packet.reviewer
                or packet.cleared_until <= datetime.now(UTC).timestamp()):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, "Invalid or expired DISC-010 replay binding") from exc
    data = packet.model_dump(mode="json")
    pin = record_digest(data)
    existing = db.scalar(select(observations.c.packet).where(observations.c.pin == pin))
    if existing == data:
        return {"pin": pin}
    if not reviewer_ready(db, packet.reviewer):
        raise HTTPException(409, "No online authorized DISC-010 observation reviewer")
    try:
        db.execute(observations.insert().values(pin=pin, packet=data,
                   expires=packet.cleared_until, reviewer=packet.reviewer))
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.scalar(select(observations.c.packet).where(observations.c.pin == pin)) != data:
            raise
    return {"pin": pin}


def read(db, pin, reviewer):
    c = observations.c
    row = db.execute(select(observations).where(
        c.pin == pin, c.reviewer == reviewer, c.revocation.is_(None),
        c.expires > datetime.now(UTC).timestamp())).mappings().first()
    if not row or record_digest(row["packet"]) != pin:
        raise HTTPException(404, "No eligible observation")
    return row


def pending(db, reviewer):
    c = observations.c
    return list(db.scalars(select(c.pin).where(
        c.reviewer == reviewer, c.revocation.is_(None), c.verdict.is_(None),
        c.expires > datetime.now(UTC).timestamp()).order_by(c.expires, c.pin).limit(32)))


def decide(db, pin, reviewer, decision):
    row = read(db, pin, reviewer)
    if row["packet"]["investigator"] == reviewer:
        raise HTTPException(403, "Independent review required")
    c = observations.c
    now = datetime.now(UTC)
    receipt = dict(pin=pin, reviewer=reviewer, at=now.isoformat(), **decision.model_dump())
    result = db.execute(observations.update().where(
        c.pin == pin, c.verdict.is_(None), c.revocation.is_(None), c.expires > now.timestamp()
    ).values(verdict=decision.verdict, decision=receipt))
    if result.rowcount != 1:
        db.rollback()
        if row["verdict"] == decision.verdict and row["decision"]["reason"] == decision.reason:
            return row["decision"]
        raise HTTPException(409, "Observation unavailable or already decided")
    db.commit()
    return receipt


def revoke(db, pin, request):
    c = observations.c
    result = db.execute(observations.update().where(c.pin == pin, c.revocation.is_(None))
                        .values(revocation=dict(at=datetime.now(UTC).isoformat(), reason=request.reason)))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Missing or already revoked observation")
    db.commit()
    return {"revoked": pin}


def _eligible(db, through):
    c = observations.c
    return select(observations).where(c.verdict == "accept", c.revocation.is_(None),
                                      c.expires > through.timestamp())


def current(db, context, now):
    lessons = context.get("reviewed_observations", [])
    if not lessons:
        return True
    pins = {item["pin"]: item["decision_digest"] for item in lessons}
    query = _eligible(db, now).where(observations.c.pin.in_(pins))
    rows = db.execute(query).mappings()
    return {row["pin"]: record_digest(row["decision"]) for row in rows} == pins


def select_lessons(db, context, through):
    """Select whole lessons only; rotate across contrary and inconclusive evidence."""
    panels = context.get("data_availability", {}).get("panels", [])
    if not panels:
        return []
    focus = set(context.get("founder_context_focus", {}).get("named_instruments", []))
    query = _eligible(db, through).order_by(observations.c.pin)
    pool = {}
    for row in db.execute(query.execution_options(yield_per=32)).mappings():
        packet, pin, decision = row["packet"], row["pin"], row["decision"]
        if (record_digest(packet) != pin or decision["pin"] != pin
                or decision["reviewer"] != packet["reviewer"] or decision["verdict"] != "accept"):
            continue
        m = packet["memory"]
        contract = m["contract"]
        assets = {contract["predictor_instrument"], contract["target_instrument"]}
        if focus and not assets <= focus:
            continue
        fields = set(packet["required_columns"])
        fields.update("close" if k == "returns" else k for k in m["prerequisites"])
        supported = {p["instrument"] for p in panels if p.get("visibility") == "content_admitted"
                     and p.get("venue") == packet["venue"] and p.get("timeframe") == "1m"
                     and fields <= set(p["columns"]) and (p.get("rows") or 0) > 0}
        if not assets <= supported:
            continue
        outcomes = {o["outcome"] for o in m["observations"]}
        bucket = next(k for k in ("supports_rival", "inconclusive", "supports_primary") if k in outcomes)
        if bucket in pool and pool[bucket]["reviewed_at"] >= decision["at"]:
            continue
        source = _source(db, m)
        if not _bound(source, m):
            continue
        lesson = dict(pin=pin, decision_digest=record_digest(decision),
                      reviewed_at=decision["at"], venue=packet["venue"], required_columns=sorted(fields),
                      source_commit=source.source_commit, dataset_digest=source.dataset_digest,
                      receipt_digest=m["binding"]["parent"], review_reason=decision["reason"],
                      sample_window=packet["sample"], independent_replication_verified=False,
                      **{k: m[k] for k in ("trial", "checkpoint", "contract", "frame",
                          "observations", "limitation", "counterevidence", "scope")})
        pool[bucket] = lesson
    return [pool[k] for k in ("supports_rival", "inconclusive", "supports_primary") if k in pool]
