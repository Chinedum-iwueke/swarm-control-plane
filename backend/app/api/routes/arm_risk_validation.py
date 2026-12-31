"""Q06. Separate reviewer key, immutable assignments and expiring paper eligibility."""

import os
from typing import Annotated, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select

from app.api.routes import arm_risk as reg, arm_risk_exam as exam
from app.api.routes.arm_risk import DB, Event, check
from app.core.config import read_secret
from app.core.security import require_founder_channel
from app.schemas.arm_a import Contract, Digest
from app.schemas.arm_a_coverage import Label
from app.services.quantitative_receipt import _digest

router = APIRouter(
    prefix="/v1/arm-a/risk/validation", dependencies=[Depends(require_founder_channel)]
)
VERSION = "arm-risk-q06/v1"
DAY = 86400000
TTL = 30 * DAY
NOTICE = 7 * DAY
Text = Annotated[str, Field(min_length=20, max_length=600)]


class Release(Contract):
    candidate: exam.Candidate
    validator: Digest
    identity: Label
    runner: Digest
    engine: Annotated[str, Field(pattern="^[a-f0-9]{40}$")]
    historical_context: dict = Field(default_factory=dict)


class Request(Contract):
    grade: Digest
    previous: Digest | None


class Opinion(Contract):
    verdict: Literal["eligible", "research_only", "reject"]
    competence: Text
    limitations: Text
    drift: Text
    reassessment: Text


class Payload(Contract):
    version: Literal["arm-risk-q06/v1"]
    assignment: Digest
    opinion: Opinion


class Response(Contract):
    payload: Payload
    signature: Annotated[str, Field(pattern="^[0-9a-f]{128}$")]


def release(db):
    try:
        config = Release.model_validate_json(
            read_secret(os.getenv("ARM_RISK_VALIDATION_FILE")) or ""
        )
        keys = [
            bytes.fromhex(read_secret(os.getenv(f"ARM_A_{role}_PUBLIC_FILE")) or "")
            for role in ("ARCHITECT", "REVIEWER")
        ]
        keys.append(bytes.fromhex(config.validator))
    except (ValueError, OSError, TypeError) as error:
        raise HTTPException(409, "Validation configuration unavailable") from error
    check(
        len(set(keys)) == 3 and all(len(k) == 32 for k in keys),
        "Conflicting validator key",
    )
    identities = {
        config.candidate.architect.casefold(),
        *(s.identity.casefold() for s in db.scalars(select(reg.Standby))),
    }
    check(
        config.identity.casefold() not in identities, "Conflicting validator identity"
    )
    check(
        config.engine == os.getenv("ARM_A_BULLETPROOF_COMMIT"), "Engine release changed"
    )
    return config, _digest([k.hex() for k in keys])


def evidence(db, grade):
    """Use the most recent 30 signed cohorts for this revision, never client summaries."""
    rows = db.scalars(
        select(Event)
        .where(Event.kind == "q05_result")
        .order_by(Event.observed_ms.desc(), Event.digest.desc())
    )
    samples = []
    for row in rows:
        report = reg.load(db, row.digest, "q05_result").record
        plan = reg.load(db, report["plan"], "q05_plan")
        if plan.record["qualification"] != grade.digest:
            continue
        check(
            row.stream == plan.stream
            and plan.record["authority"] is False
            and report["orders"] is False,
            "Invalid shadow evidence",
        )
        samples.append(
            dict(
                receipt=row.digest,
                at=row.observed_ms,
                forecast_worker=plan.record["worker"],
                expected=report["expected"],
                locked=report["locked_answers"],
                recent_windows=report["rows"] if len(samples) < 2 else [],
                calibration=report["calibration"],
                arms=report["arms"],
                guided_minus_stress=report["primary_delta"],
            )
        )
        if len(samples) == 30:
            break
    return samples


def diagnostics(samples):
    n = covered = breaches = expected = 0
    for sample in samples:
        expected += sample["expected"]
        c = sample["calibration"]
        if c:
            n += c["n"]
            covered += round(c["coverage"] * c["n"])
        breaches += sample["arms"].get("guided", {}).get("adverse_breaches", 0)
    flags = []
    if n < 30:
        flags.append("limited calibration evidence")
    if expected > n:
        flags.append("incomplete observations")
    if breaches:
        flags.append("guided budget breach")
    if n >= 30 and covered * 100 < 80 * n:
        flags.append("coverage below 80 percent")
    return dict(
        scored=n,
        covered=covered,
        expected=expected,
        flags=flags,
        repeat_exam=bool(breaches or (n >= 30 and covered * 100 < 80 * n)),
    )


def portfolio_evidence(db, revision, now):
    """Include expired trials only. An open trial must not revoke its own protection."""
    from decimal import Decimal
    from app.models.arm_a import Approval, DecisionEvent
    from app.schemas.arm_a import Mandate

    trials = []
    for row in db.scalars(select(Approval).order_by(Approval.digest)):
        exp = row.contract["terms"].get("experiment") or {}
        if exp.get("cohort") != "architect":
            continue
        m = Mandate.model_validate(row.contract)
        if int(m.terms.end.timestamp() * 1000) > now:
            continue
        check(
            m.digest() == row.digest and m.agent_id == row.agent_id,
            "Changed portfolio mandate",
        )
        policy = m.terms.experiment.policy
        if not policy.registry:
            continue
        review = reg.load(db, policy.registry, "review")
        proposal = reg.load(db, review.parent, "proposal")
        authority, _ = reg.ancestry(db, proposal)
        if (
            not authority.record.get("evidence_only")
            or authority.record["architect_revision"] != revision
        ):
            continue
        check(
            str(row.agent_id) in authority.record["agents"]
            and authority.record["contract"] == "paper"
            and row.contract["mode"] == "paper_only",
            "Invalid experimental book",
        )
        records = db.scalars(
            select(DecisionEvent.record)
            .where(
                DecisionEvent.agent_id == row.agent_id,
                DecisionEvent.record["mandate"].as_string() == row.digest,
                DecisionEvent.kind.in_(("finish", "execution")),
            )
            .order_by(DecisionEvent.sequence)
        )
        last = None
        fills = closes = decisions = abstained = 0
        stops = set()
        for record in records:
            if record["kind"] == "finish":
                answer = record.get("answer") or {}
                decisions += bool(answer)
                abstained += answer.get("action") == "abstain"
                continue
            event = record["execution"]
            check(
                event["previous"] == (last["event_id"] if last else "0" * 64)
                and event["mandate"] == row.digest
                and event["mode"] == "paper"
                and event["order_rights"] is False,
                "Invalid paper journal",
            )
            fills += bool(Decimal(event["fill_quantity"]))
            closes += event["kind"] == "closed"
            if event["halt"]:
                stops.add(event["halt"])
            last = event
        flat = (
            last
            and not last.get("book", {}).get("legs")
            and not Decimal(last["quantity"])
            and not Decimal(last["remaining"])
        )
        trials.append(
            dict(
                mandate=row.digest,
                authority=authority.digest,
                review=review.digest,
                qualification=authority.record["qualification"],
                allocation_bps=policy.allocation_bps,
                start=authority.record["start_ms"],
                end=authority.record["end_ms"],
                virtual_cents=m.registration.virtual_usdt_cents,
                decisions=decisions,
                abstained=abstained,
                fills=fills,
                closed=closes,
                stops=sorted(stops),
                last=last and last["event_id"],
                result="unobserved"
                if not decisions and not last
                else "no exposure"
                if not fills
                else "flat"
                if flat
                else "unsettled",
                net_usdt=last["net"] if flat and closes else None,
                fees=last and last["fees"],
                funding=last and last["funding"],
            )
        )
    return trials


def snapshot(db):
    current = reg.head(db, exam.stream())
    check(current and current.kind == "q01_grade", "Fresh blind exam required")
    grade = reg.load(db, current.digest, "q01_grade")
    candidate = exam.replay(db, grade)["candidate"]
    check(grade.record["score"]["passed"], "Failed blind exam")
    pin, keys = release(db)
    check(pin.candidate.model_dump() == candidate, "Material candidate change")
    now = reg.now()
    graded = grade.record["graded_ms"]
    expiry = graded + TTL
    check(graded <= now < expiry, "Blind qualification expired")
    samples = evidence(db, grade)
    trials = portfolio_evidence(db, candidate["revision"], now)
    return dict(
        version=VERSION,
        grade=grade.digest,
        candidate=candidate,
        score=grade.record["score"],
        graded=graded,
        expires=expiry,
        renew_from=expiry - NOTICE,
        validator=pin.validator,
        identity=pin.identity,
        model="gpt-6.3-astra",
        runner=pin.runner,
        engine=pin.engine,
        role_keys=keys,
        historical_context=pin.historical_context,
        cohorts=samples,
        **({"experimental_paper_books": trials} if trials else {}),
        drift=diagnostics(samples),
    )


def verify(doc, packet):
    check(packet.payload.version == VERSION, "Invalid attestation protocol")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(doc["validator"])).verify(
            bytes.fromhex(packet.signature),
            _digest(packet.payload.model_dump()).encode(),
        )
    except (InvalidSignature, ValueError) as error:
        raise HTTPException(409, "Independent validator signature required") from error


def stream():
    return _digest([VERSION, exam.stream()])


def state(db):
    key = stream()
    prior = reg.head(db, key)
    result = dict(
        status="review required",
        eligible=False,
        order_rights=False,
        previous=prior.digest if prior else None,
    )
    info = snapshot(db)
    result.update(
        {
            k: info[k]
            for k in (
                "grade",
                "graded",
                "renew_from",
                "expires",
                "drift",
                "identity",
                "model",
            )
        }
    )
    if "experimental_paper_books" in info:
        result["experimental_paper_books"] = info["experimental_paper_books"]
    result["renewal_due"] = reg.now() >= info["renew_from"]
    if info["drift"]["repeat_exam"]:
        result["status"] = "drift requires fresh blind exam"
        return result, info
    if prior is None:
        return result, info
    prior = reg.load(db, prior.digest)
    issue = (
        reg.load(db, prior.parent, "q06_issue") if prior.kind == "q06_review" else prior
    )
    check(issue.kind == "q06_issue" and issue.stream == key, "Invalid review chain")
    doc = issue.record
    if doc["grade"] != info["grade"]:
        return result, info
    if any(
        doc[k] != info[k]
        for k in (
            "version",
            "candidate",
            "engine",
            "role_keys",
            "runner",
            "identity",
            "model",
            "validator",
        )
    ):
        result["status"] = "material change, repeat blind exam"
        return result, info
    if prior.kind == "q06_review":
        packet = Response.model_validate(prior.record["packet"])
        check(
            packet.payload.assignment == issue.digest
            and doc["issued"] <= prior.record["at"] < doc["deadline"],
            "Stale attestation",
        )
        verify(doc, packet)
        result["opinion"] = packet.payload.opinion.model_dump()
        if result["opinion"]["verdict"] == "reject":
            result["status"] = "rejected, repeat blind exam"
            return result, info
    if {k: v for k, v in doc.items() if k not in ("issued", "deadline")} != info:
        result["status"] = "evidence changed"
    elif prior.kind == "q06_issue":
        result["status"] = (
            "review open" if reg.now() < doc["deadline"] else "review expired"
        )
    else:
        result.update(
            status=result["opinion"]["verdict"],
            eligible=result["opinion"]["verdict"] == "eligible",
            experimental_paper_review=result["opinion"]["verdict"] == "research_only",
            real_capital=False,
        )
    return result, info


def permitted(report, authority):
    if authority.get("evidence_only") is True:
        return (
            report["status"] == "research_only"
            and authority["contract"] == "paper"
            and bool(authority.get("controls"))
            and authority["end_ms"] <= report["expires"]
        )
    return report["eligible"]


def require(db, authority):
    report, _ = state(db)
    check(
        permitted(report, authority)
        and reg.now() < report["expires"]
        and report["previous"] == authority.get("validation")
        and report["grade"] == authority["qualification"]
        and report["identity"].casefold()
        not in (authority["architect"].casefold(), authority["reviewer"].casefold())
        and authority["start_ms"] < report["expires"],
        "Current independent Q06 eligibility required",
    )


@router.get("")
def status(db: DB):
    try:
        return state(db)[0]
    except (HTTPException, ValueError, KeyError, TypeError, OSError) as exc:
        return dict(
            eligible=False,
            order_rights=False,
            renewal_due=True,
            status=exc.detail
            if isinstance(exc, HTTPException)
            else "unverified validation",
        )


@router.post("/issue")
def issue(body: Request, db: DB):
    reg.locked(db)
    report, info = state(db)
    check(
        report["status"] in {"review required", "review expired", "evidence changed"}
        and report["previous"] == body.previous
        and info["grade"] == body.grade,
        "Review unavailable or stale",
    )
    prior = reg.load(db, body.previous) if body.previous else None
    at = reg.now()
    check(at < info["expires"], "Blind qualification expired")
    return reg.append(
        db,
        stream(),
        prior,
        "q06_issue",
        info | dict(issued=at, deadline=min(at + 1200000, info["expires"])),
    )


@router.post("/submit")
def submit(body: Response, db: DB):
    reg.locked(db)
    data = body.model_dump()
    prior = reg.head(db, stream())
    if prior and prior.kind == "q06_review" and prior.record["packet"] == data:
        return status(db)
    report, _ = state(db)
    check(
        report["status"] == "review open"
        and body.payload.assignment == report["previous"],
        "Review expired or superseded",
    )
    verify(prior.record, body)
    at = reg.now()
    check(prior.record["issued"] <= at < prior.record["deadline"], "Expired review")
    reg.append(db, stream(), prior, "q06_review", dict(packet=data, at=at))
    return status(db)


@router.post("/requalify")
def requalify(body: exam.Issue, db: DB):
    """Only a deliberate founder request opens an exam. No model calls here."""
    reg.locked(db)
    config, _ = release(db)
    report = status(db)
    check(
        body.candidate == config.candidate
        and (
            report.get("renewal_due")
            or report["status"]
            in {
                "drift requires fresh blind exam",
                "material change, repeat blind exam",
                "rejected, repeat blind exam",
            }
        ),
        "Candidate not pinned or renewal not due",
    )
    return exam.issue(body, db)


def checkpoint(db):
    """Store status transitions once. Enforcement always reads current evidence."""
    reg.locked(db)
    result = status(db)
    key = _digest([VERSION, "monitor"])
    previous = reg.head(db, key)
    grade = reg.head(db, exam.stream())
    entry = {"state": result, "exam": grade.digest if grade else None}
    if previous:
        saved = reg.load(db, previous.digest, "q06_check")
        if saved.record == entry:
            return previous.digest
    return reg.append(db, key, previous, "q06_check", entry)["digest"]
