"""Mandate-scoped paper supervisor. Commands are separate from execution evidence."""

import gzip
import hmac
import io
import json
import os
from app.services import arm_a_registry
import sqlite3
import time
import zlib
from contextlib import closing, contextmanager
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from pydantic import Field
from sqlalchemy import func, select

from app.api.routes import arm_a
from app.core.config import read_secret
from app.core.security import require_orchestrator
from app.models.arm_a import Approval, AttentionLog, DecisionEvent
from app.models.provider_capacity import ProviderCapacityCircuit
from app.schemas.arm_a import Contract, Digest, Label, Mandate
from app.schemas.arm_a_coverage import Frame, Watch
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
from app.services.arm_a_attention import current
from app.services.arm_a_fleet import authenticate, lanes
from app.services.quantitative_receipt import (
    QuantitativeReceiptConflict,
    _digest,
    register_receipt,
)

router = APIRouter(prefix="/v1/arm-a/pilot", tags=["arm-a"])
DB = arm_a.Database


def check_secret(role, value):
    secret = read_secret(os.getenv("ARM_A_" + role + "_FILE"))
    if (
        not secret
        or len(secret) < 32
        or not hmac.compare_digest(value.encode(), secret.encode())
    ):
        raise HTTPException(403, "Pilot credential required")


def operator(x_pilot_control: str = Header(default="")):
    check_secret("CONTROL", x_pilot_control)


def worker(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(403, "Worker authentication required")
    if os.getenv("ARM_A_FLEET_FILE"):
        return authenticate(authorization)
    check_secret("SUPERVISOR", authorization[7:])
    return os.getenv("ARM_A_PILOT_DIGEST")


controls = [Depends(require_orchestrator), Depends(operator)]
workers = [Depends(worker)]


def budget(db, m):
    from app.services.arm_a_resilience import allowance

    return allowance(
        m, calls(db, m), millis(), int(os.getenv("ARM_A_CALL_CEILING_CENTS", "0"))
    )


def millis():
    return time.time_ns() // 1000000


@contextmanager
def store():
    path = os.environ["ARM_A_PILOT_STORE"]
    with closing(sqlite3.connect(path, timeout=3)) as con, con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS commands (id INTEGER PRIMARY KEY, mandate TEXT, action TEXT, stamp INTEGER)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS heartbeats (mandate TEXT PRIMARY KEY, stamp INTEGER, payload TEXT)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS grants (decision TEXT PRIMARY KEY, frame TEXT NOT NULL)"
        )
        con.execute("""CREATE TABLE IF NOT EXISTS competency_attempts(
            attempt TEXT PRIMARY KEY, agent TEXT, model TEXT, revision TEXT,
            issued INTEGER, exam TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS leverage_approvals(
            mandate TEXT PRIMARY KEY, agent TEXT NOT NULL, leverage INTEGER NOT NULL, stamp INTEGER NOT NULL)""")
        con.execute(
            "CREATE TABLE IF NOT EXISTS continuity(mandate TEXT PRIMARY KEY,stamp INTEGER,down INTEGER,gaps INTEGER,outage INTEGER,failures INTEGER,peak INTEGER)"
        )
        con.execute("BEGIN IMMEDIATE")
        yield con


class Onboarding(Contract):
    agent: UUID
    model: Label
    revision: Digest
    attempt: UUID
    stamp: int = Field(strict=True)
    exam: Digest | None


@router.post("/onboarding")
def onboarding(body: Onboarding, db: DB, x_arm_signature: str = Header(default="")):
    """An authenticated capacity check and pass receipt before a mandate exists."""
    scope = "arm-a-onboarding/v1:" + _digest(body.model_dump(mode="json"))
    expected = arm_a.signature("ARM_A_RISK_KEY_FILE", scope)
    if not hmac.compare_digest(expected.encode(), x_arm_signature.encode()):
        raise HTTPException(403, "VM1 onboarding signature required")
    now = millis()
    if abs(now - body.stamp) > 15000 or not db.get(arm_a.Standby, body.agent):
        raise HTTPException(409, "Registered agent and current request required")
    identity = (str(body.attempt), str(body.agent), body.model, body.revision)
    if not body.exam and not capacity(db):
        raise HTTPException(409, "Subscription unavailable")
    with store() as con:
        if not body.exam:
            saved = con.execute(
                "INSERT OR IGNORE INTO competency_attempts VALUES(?,?,?,?,?,NULL)",
                (*identity, now),
            )
            if not saved.rowcount:
                raise HTTPException(409, "Onboarding call already reserved")
        else:
            saved = con.execute(
                """UPDATE competency_attempts SET exam=?
                WHERE attempt=? AND agent=? AND model=? AND revision=?
                AND (exam IS NULL OR exam=?)""",
                (body.exam, *identity, body.exam),
            )
            if not saved.rowcount:
                raise HTTPException(409, "No matching onboarding reservation")
    return {"attempt": body.attempt, "exam": body.exam, "allowed": body.exam is None}


def require_competency(agent_id, terms):
    with store() as con:
        if not con.execute(
            """SELECT 1 FROM competency_attempts
            WHERE agent=? AND model=? AND revision=? AND exam=?""",
            (
                str(agent_id),
                terms.model_version,
                terms.experiment.competency_revision,
                terms.paper_risk.exam,
            ),
        ).fetchone():
            raise HTTPException(409, "Require a matching VM1 model competency pass")


class Command(Contract):
    mandate: Digest
    revision: int = Field(strict=True, ge=0)
    action: Literal["start", "pause", "drain", "stop"]


class PublicStorage(Contract):
    ok: bool = Field(strict=True)
    used: int | None = Field(default=None, ge=0)
    free: int | None = Field(default=None, ge=0)
    floor: int | None = Field(default=None, ge=0)
    limit: int | None = Field(default=None, gt=0)
    last: int | None = None
    oldest_reader: int | None = None
    forecast: int | None = Field(default=None, ge=0)


class Health(Contract):
    public_storage: PublicStorage | None = None
    competency_ok: bool | None = Field(default=None, strict=True)
    specs_until: int | None = Field(default=None, strict=True, ge=0)
    mandate: Digest
    revision: int = Field(strict=True, ge=0)
    stamp: int
    quote_ms: int = Field(ge=0)
    watchdog: bool = Field(strict=True)
    journal: bool = Field(strict=True)
    capacity: bool = Field(strict=True)
    pending: int = Field(ge=0)
    decision: Literal[
        "idle",
        "waiting",
        "preflight",
        "revalidating",
        "calling",
        "journaled",
        "expired",
        "invalid",
        "failed",
        "capacity",
        "timeout",
        "interrupted",
        "exhausted",
        "blocked",
        "syncing",
    ]
    fault: str = Field(max_length=96, pattern="^[a-zA-Z0-9 _.-]*$")
    halt: str = Field(max_length=48, pattern="^[a-z_]*$")
    quantity: str = Field(pattern=r"^-?\d+(\.\d+)?$", max_length=48)
    net: str = Field(pattern=r"^-?\d+(\.\d+)?$", max_length=64)


def configured(db, digest=None):
    configured_lanes = lanes()
    digest = (
        digest or os.getenv("ARM_A_PILOT_DIGEST") or next(iter(configured_lanes), None)
    )
    if digest not in configured_lanes:
        raise HTTPException(409, "Unconfigured paper mandate")
    record = db.get(Approval, digest)
    if not record:
        raise HTTPException(409, "Configured approval unavailable")
    m = Mandate.model_validate(record.contract)
    if (
        not m.terms.experiment
        or m.digest() != record.digest
        or m.agent_id != record.agent_id
    ):
        raise HTTPException(409, "Mandate mismatch")
    return m


def state(con, digest):
    rev, action, changed = con.execute(
        "SELECT id,action,stamp FROM commands WHERE mandate=? ORDER BY id DESC LIMIT 1",
        (digest,),
    ).fetchone() or (0, "pause", 0)
    seen, raw = con.execute(
        "SELECT stamp,payload FROM heartbeats WHERE mandate=?", (digest,)
    ).fetchone() or (0, "{}")
    health = json.loads(raw)
    return {
        "revision": rev,
        "action": action,
        "changed_ms": changed,
        "seen_ms": seen,
        "online": 0 <= millis() - seen <= 4000,
        "health": health,
    }


def transition(con, cmd, active):
    s = state(con, cmd.mandate)
    if s["action"] == "drain" and cmd.action not in ("drain", "stop"):
        raise HTTPException(409, "Drain is latched for this mandate")
    if s["action"] == "stop" and cmd.action != "stop":
        raise HTTPException(409, "Emergency stop is latched for this mandate")
    if cmd.action == "start" and (
        not active
        or not arm_a_registry.status()["ok"]
        or not (s["health"].get("public_storage") or {"ok": True})["ok"]
        or not s["online"]
        or s["health"].get("halt")
        or s["health"].get("competency_ok") is False
        or (
            s["health"].get("specs_until") is not None
            and s["health"]["specs_until"] <= millis()
        )
        or not s["health"].get("watchdog")
        or not s["health"].get("journal")
    ):
        raise HTTPException(409, "Require active mandate and healthy VM1 supervision")
    if cmd.action != "stop" and cmd.revision != s["revision"]:
        raise HTTPException(409, "Control changed. Refresh health.")
    if s["action"] != cmd.action:
        con.execute(
            "INSERT INTO commands(mandate,action,stamp) VALUES(?,?,?)",
            (cmd.mandate, cmd.action, millis()),
        )


def valid(db, m):
    head = current(db, m.agent_id)
    return bool(
        head
        and head.digest == m.digest()
        and m.terms.start <= arm_a.now_utc() < m.terms.end
    )


def review_calls(db, agent_id, mandate):
    return db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(
                        DecisionEvent.record["context"]["review_calls"].as_integer(), 2
                    )
                ),
                0,
            )
        )
        .select_from(DecisionEvent)
        .where(
            DecisionEvent.agent_id == agent_id,
            DecisionEvent.kind == "reserve",
            DecisionEvent.record["mandate"].as_string() == mandate,
            DecisionEvent.record["context"]["challenge_ms"].as_integer() > 0,
        )
    )


def calls(db, m):
    log = db.scalar(
        select(AttentionLog)
        .where(AttentionLog.agent_id == m.agent_id, AttentionLog.mandate == m.digest())
        .order_by(AttentionLog.revision.desc())
        .limit(1)
    )
    count = log.state["calls"] if log else 0
    if m.terms.experiment and m.terms.experiment.challenge:
        count += review_calls(db, m.agent_id, m.digest())
    return count


def observation_status(db, m):
    if not getattr(m.terms.experiment, "observation", None):
        return {}
    log = db.scalar(
        select(AttentionLog)
        .where(AttentionLog.agent_id == m.agent_id, AttentionLog.mandate == m.digest())
        .order_by(AttentionLog.revision.desc())
        .limit(1)
    )
    state = log.state if log else {}
    return {"board": state.get("board", {}), "last_scan": state.get("last_scan")}


def snapshot(db, m):
    with store() as con:
        s = state(con, m.digest())
        from app.services.arm_a_resilience import continuity

        s["continuity"] = continuity(
            con, m.digest(), min(millis(), int(m.terms.end.timestamp() * 1000))
        )
    last = db.scalar(
        select(DecisionEvent)
        .where(
            DecisionEvent.agent_id == m.agent_id,
            DecisionEvent.kind == "finish",
            DecisionEvent.record["mandate"].as_string() == m.digest(),
        )
        .order_by(DecisionEvent.sequence.desc())
        .limit(1)
    )
    return s | {
        "budget": budget(db, m),
        **observation_status(db, m),
        "mandate": m.digest(),
        "identity": m.registration.identity,
        "model": m.terms.model_version,
        "end": m.terms.end,
        "active": valid(db, m),
        "mode": "paper_only",
        "symbol": ", ".join(m.terms.bybit_linear_perpetual),
        "calls": calls(db, m),
        "limit": m.terms.max_calls,
        "now_ms": millis(),
        "outcome": arm_a.decision_reason(db, last) if last else None,
    }


@router.get("/status", dependencies=controls)
def status(db: DB):
    return snapshot(db, configured(db))


@router.post("/command", dependencies=controls)
def command(cmd: Command, db: DB):
    m = configured(db, cmd.mandate)
    if cmd.mandate != m.digest():
        raise HTTPException(409, "Refresh the mandate")
    active = False
    if cmd.action == "start":
        if m.terms.experiment.campaign:
            raise HTTPException(409, "Matched study requires explicit group activation")
        arm_a.admission(m)
        active = valid(db, m) and calls(db, m) < m.terms.max_calls
    with store() as con:
        transition(con, cmd, active)
    return snapshot(db, m)


def capacity(db):
    circuit = db.scalar(
        select(ProviderCapacityCircuit).where(
            ProviderCapacityCircuit.provider == "codex"
        )
    )
    return not circuit or circuit.state == "closed"


@router.post("/heartbeat", dependencies=workers)
def heartbeat(body: Health, db: DB, digest: str = Depends(worker)):
    m = configured(db, digest)
    if m.terms.experiment.competency_revision and (
        body.competency_ok is None or body.specs_until is None
    ):
        raise HTTPException(409, "Qualification status required")
    if body.mandate != m.digest() or abs(body.stamp - millis()) > 4000:
        raise HTTPException(409, "Invalid heartbeat")
    with store() as con:
        con.execute(
            "INSERT INTO heartbeats VALUES (?,?,?) ON CONFLICT(mandate) DO UPDATE SET stamp=excluded.stamp,payload=excluded.payload WHERE excluded.stamp>heartbeats.stamp",
            (body.mandate, body.stamp, body.model_dump_json()),
        )
        from app.services.arm_a_resilience import heartbeat as track

        track(con, body.mandate, body.stamp, body.model_dump())
        s = state(con, body.mandate)
    from app.api.routes.arm_risk_pool import periodic

    return {
        **periodic(db, m),
        **({"budget": budget(db, m)} if m.terms.experiment.paced else {}),
        **observation_status(db, m),
        "action": s["action"],
        "revision": s["revision"],
        "active": valid(db, m),
        "capacity": capacity(db),
        "calls": calls(db, m),
        "storage": arm_a_registry.status()["ok"],
    }


def running(db, m):
    with store() as con:
        s = state(con, m.digest())
    h = s["health"]
    if not (
        valid(db, m)
        and arm_a_registry.status()["ok"]
        and (h.get("public_storage") or {"ok": True})["ok"]
        and s["online"]
        and s["action"] == "start"
        and h.get("revision") == s["revision"]
        and (
            not m.terms.experiment.competency_revision
            or (
                h.get("competency_ok") is True
                and (h.get("specs_until") or 0) > millis()
            )
        )
        and h.get("watchdog")
        and h.get("journal")
        and not h.get("halt")
        and 0 <= millis() - h.get("quote_ms", 0) <= m.terms.max_quote_age_ms
    ):
        raise HTTPException(409, "Pilot is not ready")


@router.get("/permit", dependencies=workers)
def permit(db: DB, digest: str = Depends(worker)):
    m = configured(db, digest)
    # A large discovery receipt can delay the next heartbeat. Wait only for
    # quote recovery and never follow a transition to a different command.
    if m.terms.experiment.timing and len(m.terms.listings) > 8:
        revision = None
        for _ in range(16):
            with store() as con:
                s = state(con, digest)
            if revision is None:
                revision = s["revision"]
            h = s["health"]
            if s["revision"] != revision or s["action"] != "start":
                raise HTTPException(409, "Pilot command changed")
            if (
                not s["online"]
                or h.get("halt")
                or not h.get("watchdog")
                or not h.get("journal")
                or millis() - h.get("quote_ms", 0) <= m.terms.max_quote_age_ms
            ):
                break
            time.sleep(0.25)
    running(db, m)
    return {"allowed": capacity(db)}


def shared_receipt(db, payload):
    """A simultaneous sibling wake can win insertion of the same public frame."""
    try:
        return register_receipt(db, payload)
    except QuantitativeReceiptConflict:
        if payload.receipt.milestone != "ARM-A-002" or db.is_active:
            raise
        db.rollback()
        # Replay verification and digest lookup. A conflicting timestamp with
        # different content still fails the unique market-frame constraint.
        return register_receipt(db, payload)


class ObservedWake(Contract):
    watch: Watch
    observation: QuantitativeReceiptCreate


def unpack(data, schema=ObservedWake):
    try:
        if len(data) > 4 * 1024**2:
            raise ValueError("Compressed frame too large")
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            raw = f.read(16 * 1024**2 + 1)
        if len(raw) > 16 * 1024**2:
            raise ValueError("Frame too large")
        return schema.model_validate_json(raw)
    except (ValueError, EOFError, OSError, zlib.error) as exc:
        raise HTTPException(422, "Invalid observation") from exc


@router.post("/wake", dependencies=workers)
def wake(
    db: DB,
    digest: str = Depends(worker),
    data: bytes = Body(media_type="application/octet-stream"),
):
    m = configured(db, digest)
    running(db, m)
    bundle = unpack(data)
    body = bundle.watch
    obs = bundle.observation
    if (
        m.terms.experiment.paced
        and not budget(db, m)["review_allowed" if body.positions else "flat_allowed"]
    ):
        raise HTTPException(409, "Paced call budget unavailable")
    if (
        body.follow
        or body.mandate != m.digest()
        or not capacity(db)
        or obs.receipt.milestone != "ARM-A-002"
        or obs.registered_by != "arm-a-coverage"
    ):
        raise HTTPException(409, "Wake not permitted")
    # Register and schedule in a single transaction. Only reuse the verified
    # inventory inside this request, and only while it is still the latest.
    try:
        record = shared_receipt(db, obs)
    except QuantitativeReceiptConflict as exc:
        raise HTTPException(409, "Observation rejected") from exc
    ref = record.receipt_digest
    db.info["pilot_observation"] = (ref, Frame.model_validate(obs.receipt.result))
    try:
        event = arm_a.attention(m.agent_id, body, db)
    finally:
        db.info.pop("pilot_observation", None)
    return event | {"digest": ref}


@router.post("/grant/{decision}", dependencies=workers)
def observed_grant(
    decision: UUID,
    db: DB,
    digest: str = Depends(worker),
    data: bytes = Body(media_type="application/octet-stream"),
):
    """Publish and bind one verified latest frame in one round trip."""
    m = configured(db, digest)
    running(db, m)
    obs = unpack(data, QuantitativeReceiptCreate)
    if obs.receipt.milestone != "ARM-A-002" or obs.registered_by != "arm-a-coverage":
        raise HTTPException(409, "Observation rejected")
    try:
        receipt = shared_receipt(db, obs)
    except QuantitativeReceiptConflict as exc:
        raise HTTPException(409, "Observation rejected") from exc
    ref = receipt.receipt_digest
    # Persist the signed evidence before the independent SQLite grant can bind it.
    db.commit()
    db.info["pilot_observation"] = (ref, Frame.model_validate(obs.receipt.result))
    try:
        return arm_a.paper_input(m.agent_id, db, decision)
    finally:
        db.info.pop("pilot_observation", None)


@router.get("/grant/{decision}", dependencies=workers)
def grant(decision: UUID, db: DB, digest: str = Depends(worker)):
    m = configured(db, digest)
    running(db, m)
    return arm_a.paper_input(m.agent_id, db, decision)


@router.post("/evidence", dependencies=workers)
def evidence(payload: QuantitativeReceiptCreate, db: DB, digest: str = Depends(worker)):
    doc = payload.receipt
    if doc.milestone not in ("ARM-A-002", "ARM-A-003") or (
        doc.milestone == "ARM-A-003" and doc.result.get("mandate") != digest
    ):
        raise HTTPException(403, "Only signed pilot evidence accepted")
    try:
        r = shared_receipt(db, payload)
        digest = r.receipt_digest
        db.commit()
        return {"digest": digest}
    except QuantitativeReceiptConflict as exc:
        raise HTTPException(409, "Conflicting evidence") from exc


@router.post("/observation")
def observation(
    data: bytes = Body(media_type="application/octet-stream"),
    x_arm_signature: str = Header(default=""),
):
    """Bounded live display cache. Does not insert events, grant, reserve or wake."""
    from app.schemas.arm_a_coverage import verify_frame
    import hashlib

    key = read_secret(os.getenv("ARM_A_SIGNING_KEY_FILE"))
    if (
        not key
        or len(key) < 32
        or len(data) > 4 * 1024**2
        or not hmac.compare_digest(
            hmac.digest(key.encode(), b"arm-display-v1:" + data, "sha256")
            .hex()
            .encode(),
            x_arm_signature.encode(),
        )
    ):
        raise HTTPException(403, "Signed display frame required")
    bundle = unpack(data, QuantitativeReceiptCreate)
    try:
        doc = bundle.receipt.model_dump(mode="json")
        ref = doc.pop("receipt_digest")
        if (
            doc["milestone"] != "ARM-A-002"
            or ref != _digest(doc)
            or doc["result_digest"] != _digest(doc["result"])
        ):
            raise ValueError()
        frame = verify_frame(bundle)
        if not 0 <= millis() - frame.as_of <= 15000:
            raise ValueError()
    except (ValueError, KeyError) as exc:
        raise HTTPException(409, "Unverified or delayed surveillance frame") from exc
    with store() as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS display_frame(id INTEGER PRIMARY KEY CHECK(id=1),stamp INTEGER,digest TEXT,data BLOB,checksum TEXT)"
        )
        con.execute(
            "INSERT INTO display_frame VALUES(1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp,digest=excluded.digest,data=excluded.data,checksum=excluded.checksum WHERE excluded.stamp>display_frame.stamp",
            (frame.as_of, ref, data, hashlib.sha256(data).hexdigest()),
        )
    return dict(receipt=ref, order_rights=False)


def displayed():
    import hashlib
    from app.schemas.arm_a_coverage import verify_frame

    if not os.getenv("ARM_A_PILOT_STORE"):
        return None
    with store() as con:
        if not con.execute(
            "SELECT 1 FROM sqlite_master WHERE name='display_frame'"
        ).fetchone():
            return None
        row = con.execute("SELECT digest,data,checksum FROM display_frame").fetchone()
    if not row:
        return None
    ref, data, checksum = row
    try:
        if checksum != hashlib.sha256(data).hexdigest():
            raise ValueError()
        doc = unpack(data, QuantitativeReceiptCreate)
        frame = verify_frame(doc)
        if doc.receipt.receipt_digest != ref:
            raise ValueError()
        return ref, frame
    except ValueError as exc:
        raise HTTPException(409, "Display cache requires refresh") from exc
