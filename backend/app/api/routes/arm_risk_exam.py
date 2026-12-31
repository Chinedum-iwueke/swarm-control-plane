"""Founder-mediated blind exam. Only the public challenge leaves VM2."""

import os
from secrets import token_hex
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select

from app.api.routes import arm_risk as registry
from app.api.routes.arm_risk import DB, Event, check
from app.core.config import read_secret
from app.core.security import require_founder_channel
from app.schemas.arm_a import Contract, Digest
from app.schemas.arm_a_coverage import Label
from app.services import arm_risk_exam as exam
from app.services.quantitative_receipt import _digest

router = APIRouter(
    prefix="/v1/arm-a/risk/exams", dependencies=[Depends(require_founder_channel)]
)


class Candidate(Contract):
    architect: Label
    model: Label
    release: Label
    revision: Digest

    @model_validator(mode="after")
    def pinned(self):
        if self.release.lower() in {"auto", "latest", "current"}:
            raise ValueError("Pin the model revision")
        return self


class Issue(Contract):
    candidate: Candidate
    previous: Digest | None


class Answer(Contract):
    action: Literal["accept", "reduce", "reject", "abstain"]
    value: int = Field(strict=True, ge=-(10**9), le=10**9)
    diagnosis: Literal["A", "B", "C", "D"]
    remedy: Literal["A", "B", "C"]


class Submission(Contract):
    attempt: Digest
    answers: dict[str, Answer] = Field(min_length=1, max_length=20)
    signature: str = Field(pattern=r"^[a-f0-9]{128}$")


def stream():
    try:
        keys = [
            bytes.fromhex(read_secret(os.getenv(f"ARM_A_{role}_PUBLIC_FILE")) or "")
            for role in ("ARCHITECT", "REVIEWER")
        ]
    except (ValueError, OSError) as exc:
        raise HTTPException(409, "Unavailable policy keys") from exc
    check(
        all(len(k) == 32 for k in keys) and keys[0] != keys[1],
        "Separate policy keys required",
    )
    return _digest(["arm-risk-architect", keys[0].hex()])


def public(row):
    doc = row.record
    return {"attempt": row.digest, "paper": doc["paper"], "parent": row.parent}


@router.post("/issue")
def issue(body: Issue, db: DB):
    registry.locked(db)
    key = stream()
    prior = registry.head(db, key)
    at = registry.now()
    check(
        body.previous == (prior.digest if prior else None),
        "Stale examination predecessor",
    )
    if prior:
        registry.load(db, prior.digest)
        check(
            prior.kind == "q01_grade" or prior.record["paper"]["deadline_ms"] <= at,
            "Attempt still open",
        )
    cases, answers = exam.generate()
    salt = token_hex(32)
    paper = {
        "version": exam.VERSION,
        "candidate": body.candidate.model_dump(mode="json"),
        "issued_ms": at,
        "deadline_ms": at + exam.RUBRIC["deadline_ms"],
        "rubric": _digest(exam.RUBRIC),
        "commitment": _digest([salt, answers]),
        "directions": exam.DIRECTIONS,
        "cases": cases,
    }
    # The event digest also commits the withheld answer key. Never return append's raw record.
    saved = registry.append(
        db,
        key,
        prior,
        "q01_issue",
        {"paper": paper, "salt": salt, "answers": answers, "rubric": exam.RUBRIC},
    )
    return public(registry.load(db, saved["digest"], "q01_issue"))


def evaluate(row, body):
    doc = row.record
    paper = doc["paper"]
    check(
        row.stream == stream()
        and body.attempt == row.digest
        and paper["version"] == exam.VERSION
        and doc["rubric"] == exam.RUBRIC
        and paper["rubric"] == _digest(exam.RUBRIC)
        and paper["commitment"] == _digest([doc["salt"], doc["answers"]]),
        "Wrong examination or rubric",
    )
    answers = body.model_dump(mode="json")["answers"]
    check(
        answers.keys() == paper["cases"].keys()
        and all(
            r[k] in paper["cases"][case][k]
            for case, r in answers.items()
            for k in ("diagnosis", "remedy")
        ),
        "Require one valid answer per case",
    )
    registry.verify(
        "proposal", _digest([exam.VERSION, public(row), answers]), body.signature
    )
    return exam.grade(answers, doc["answers"])


@router.post("/submit")
def submit(body: Submission, db: DB):
    registry.locked(db)
    row = registry.load(db, body.attempt, "q01_issue")
    prior = registry.head(db, row.stream)
    data = body.model_dump(mode="json")
    if prior.kind == "q01_grade" and prior.parent == row.digest:
        check(
            registry.load(db, prior.digest).record["submission"] == data,
            "Already graded",
        )
        return summary(db, prior)
    check(row == prior, "Superseded attempt")
    score = evaluate(row, body)
    at = registry.now()
    check(
        row.record["paper"]["issued_ms"] <= at < row.record["paper"]["deadline_ms"],
        "Expired attempt",
    )
    saved = registry.append(
        db,
        row.stream,
        row,
        "q01_grade",
        {"submission": data, "score": score, "graded_ms": at},
    )
    return summary(db, registry.load(db, saved["digest"]))


def replay(db, result):
    grade = registry.load(db, result.digest, "q01_grade")
    row = registry.load(db, grade.parent, "q01_issue")
    paper = row.record["paper"]
    check(
        row.stream == grade.stream
        and paper["issued_ms"] <= grade.record["graded_ms"] < paper["deadline_ms"]
        and evaluate(row, Submission.model_validate(grade.record["submission"]))
        == grade.record["score"],
        "Grade replay mismatch",
    )
    return paper


def require(db, a, proposal=None):
    result = (
        registry.load(db, a.get("qualification"), "q01_grade")
        if a.get("qualification")
        else None
    )
    check(
        result
        and result == registry.head(db, stream())
        and result.record["score"]["passed"],
        "Current Q01 pass required",
    )
    candidate = replay(db, result)["candidate"]
    check(
        candidate["architect"] == a["architect"]
        and candidate["revision"] == a.get("architect_revision")
        and (proposal is None or proposal.get("model") == candidate["model"]),
        "Q01 architect or model revision mismatch",
    )
    from app.api.routes import arm_risk_validation

    arm_risk_validation.require(db, a)


def summary(db, row):
    result = registry.load(db, row.digest)
    current = result.stream == stream() and registry.head(db, result.stream) == result
    if result.kind == "q01_grade":
        paper = replay(db, result)
        status = "passed" if result.record["score"]["passed"] else "failed"
        attempt = result.parent
    else:
        paper = result.record["paper"]
        status = "open" if registry.now() < paper["deadline_ms"] else "expired"
        attempt = result.digest
    return {
        "attempt": attempt,
        "digest": result.digest,
        "candidate": paper["candidate"],
        "status": status,
        "current": current,
        "issued_ms": paper["issued_ms"],
        "deadline_ms": paper["deadline_ms"],
        "rubric": paper["rubric"],
        "score": result.record.get("score"),
        "order_rights": False,
    }


def recent(db):
    rows = db.scalars(
        select(Event)
        .where(Event.kind.in_(["q01_issue", "q01_grade"]))
        .order_by(Event.observed_ms.desc(), Event.sequence.desc())
        .limit(40)
    )
    output = []
    seen = set()
    for row in rows:
        if row.digest in seen:
            continue
        if row.kind == "q01_grade":
            seen.add(row.parent)
        try:
            item = summary(db, row)
        except HTTPException:
            item = {
                "digest": row.digest,
                "current": False,
                "status": "unverified",
                "order_rights": False,
            }
        output.append(item)
    return output[:20]


@router.get("")
def history(db: DB):
    return recent(db)
