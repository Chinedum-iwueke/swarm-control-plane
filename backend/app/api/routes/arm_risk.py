"""VM2 policy registry. Signing a research policy never activates a trader."""

import hmac
import os
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select

from app.api.routes import arm_a
from app.core.config import read_secret
from app.core.security import require_founder_channel
from app.models.arm_a import RiskPolicyEvent as Event
from app.models.arm_a import Standby
from app.schemas.arm_a import Amount, Bps, Contract, Digest, SharedLimits, Symbol
from app.schemas.arm_a_coverage import Clock, Label
from app.services.quantitative_receipt import _digest

router = APIRouter(
    prefix="/v1/arm-a/risk", dependencies=[Depends(require_founder_channel)]
)
DB = arm_a.Database
Note = Annotated[str, Field(min_length=12, max_length=1000)]
Factor = Annotated[int, Field(strict=True, ge=1, le=100000)]
VERSION = "arm-risk/v1"


class Investigation(Contract):
    max_calls: int = Field(strict=True, ge=3, le=8)
    seconds: int = Field(strict=True, ge=1, le=600)
    budget_cents: Amount
    call_cents: Amount

    @model_validator(mode="after")
    def sufficient(self):
        if not 0 < 3 * self.call_cents <= self.budget_cents:
            raise ValueError("Fund at least three investigation calls")
        return self


class Controls(Contract):
    loss_bps: Bps
    extra_gap_bps: int = Field(strict=True, ge=1, le=2000)
    budget_reason: Note
    acknowledgment: Literal[
        "virtual only, uncertain edge and unbounded gaps, no promotion"
    ]
    retries: int = Field(strict=True, ge=0, le=3)
    cooldown_seconds: int = Field(strict=True, ge=60, le=86400)


class Authority(Contract):
    evidence_only: Literal[True] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    controls: Controls | None = None
    investigation: Investigation
    qualification: Digest
    validation: Digest | None = None
    architect_revision: Digest
    pool: SharedLimits | None = None
    contract: Literal["paper", "study"]
    agents: list[UUID] = Field(min_length=1, max_length=4)
    objective: Note
    budget_cents: Amount
    gross_cents: Amount
    loss_cents: Amount
    daily_cents: Amount
    total_cents: Amount
    buffer_cents: Amount
    start_ms: Clock
    end_ms: Clock
    hold_seconds: Amount
    products: list[Symbol] = Field(min_length=1, max_length=100)
    margin: Literal["isolated", "cross"]
    venue_leverage: int = Field(strict=True, ge=1, le=10)
    ceiling_bps: Factor
    gap_bps: Bps
    slippage_bps: Bps
    divergence_bps: Bps
    vol_target_bps: Bps
    age_ms: int = Field(strict=True, gt=0, le=5000)
    environment: Digest
    history: Digest
    source: Digest
    rule_version: Label
    commit: str = Field(pattern="^[a-f0-9]{40}$")
    architect: Label
    reviewer: Label
    previous: Digest | None

    @model_validator(mode="after")
    def consistent(self):
        if self.evidence_only and self.contract != "paper":
            raise ValueError("Evidence collection requires a bounded paper book")
        if self.contract == "paper":
            if not (
                self.controls
                and self.controls.loss_bps * self.budget_cents
                <= 10000 * self.loss_cents
                and (self.gap_bps + self.controls.extra_gap_bps) * 2
                + self.slippage_bps * 4
                < 10000
            ):
                raise ValueError(
                    "Explicit paper uncertainty acknowledgment and bounded stress budget required"
                )
        elif self.controls:
            raise ValueError("Paper controls cannot authorize a study")
        if self.pool and not (
            self.contract == "paper"
            and set(self.pool.sleeves) == set(self.agents)
            and self.pool.gross_cents <= self.budget_cents * len(self.agents)
            and self.pool.loss_cents <= self.total_cents * len(self.agents)
            and all(
                x.gross_cents <= self.gross_cents and x.loss_cents <= self.loss_cents
                for x in self.pool.sleeves.values()
            )
        ):
            raise ValueError("Portfolio must fit registered managed accounts")
        if not (
            len(set(self.agents)) == len(self.agents)
            and len(set(self.products)) == len(self.products)
            and self.architect.casefold() != self.reviewer.casefold()
            and self.loss_cents
            <= self.daily_cents
            <= self.total_cents
            < self.budget_cents
            and self.buffer_cents + self.total_cents < self.budget_cents
            and self.hold_seconds * 1000
            <= self.end_ms - self.start_ms
            <= 365 * 86400000
            and self.ceiling_bps <= self.venue_leverage * 10000
            and self.gross_cents * 10000 <= self.ceiling_bps * self.budget_cents
            and 2 * self.gap_bps + 4 * self.slippage_bps < 10000
            and (
                self.contract == "study"
                or (self.venue_leverage == 1 and self.margin == "cross")
            )
        ):
            raise ValueError("Inconsistent risk authority or leverage mode")
        return self


class Choice(Contract):
    budget_basis: Note
    uncertainty: Note
    exit_plan: Note
    resolution: Note
    method: Literal["abstain", "fixed_fractional_bps", "volatility_target_bps"]
    allocation_bps: int = Field(strict=True, ge=0, le=100000)
    stressed_loss_bps: int = Field(strict=True, ge=0, le=10000)
    assumptions: Note
    alternatives: Note
    reward_risk: Note
    hedging: Note
    rationale: Note


class Proposal(Contract):
    at: Clock
    model: Label
    choice: Choice
    report: dict


class Review(Contract):
    clearances: dict[Digest, Annotated[bool, Field(strict=True)]] = Field(max_length=3)
    objection: Literal[
        "none",
        "evidence",
        "budget",
        "tail",
        "execution",
        "method",
        "uncertainty",
        "unresolved",
    ]
    model: Label
    verdict: Literal["accept", "reject"]
    challenge: Note
    findings: Note
    reproduction: Digest
    independent: dict


class Receipt(Contract):
    parent: Digest
    signature: str = Field(pattern="^[a-f0-9]{128}$")
    body: Proposal | Review


def now():
    return int(arm_a.now_utc().timestamp() * 1000)


def check(ok, message):
    if not ok:
        raise HTTPException(409, message)


def identity(kind, parent, body):
    return _digest([VERSION, kind, parent, body])


def verify(kind, ref, sig):
    try:
        if kind in (
            "authority",
            "approved",
            "declined",
            "portfolio",
            "certification",
            "r021_issue",
            "r021_grade",
            "allocation",
            "q01_issue",
            "q01_grade",
            "q06_issue",
            "q06_review",
            "q06_check",
            "q05_plan",
            "q05_lock",
            "q05_result",
        ):
            expected = arm_a.signature(
                "ARM_RISK_REGISTRY_KEY_FILE", VERSION + ":" + ref
            )
            check(hmac.compare_digest(sig, expected), "Invalid founder receipt")
        else:
            keys = [
                bytes.fromhex(read_secret(os.getenv(f"ARM_A_{role}_PUBLIC_FILE")) or "")
                for role in ("ARCHITECT", "REVIEWER")
            ]
            check(len(set(keys)) == 2, "Require distinct policy keys")
            Ed25519PublicKey.from_public_bytes(keys[int(kind == "review")]).verify(
                bytes.fromhex(sig), ref.encode()
            )
    except (ValueError, OSError, InvalidSignature) as exc:
        raise HTTPException(409, "Invalid role signature or unavailable key") from exc


def load(db, ref, kind=None):
    e = db.get(Event, ref)
    check(
        e
        and (not kind or e.kind == kind)
        and identity(e.kind, e.parent, e.record) == ref,
        "Missing or changed policy event",
    )
    verify(e.kind, ref, e.signature)
    return e


def head(db, stream):
    return db.scalar(
        select(Event)
        .where(Event.stream == stream)
        .order_by(Event.sequence.desc())
        .limit(1)
    )


def append(db, stream, previous, kind, record, sig=None):
    parent = previous.digest if previous else "root"
    ref = identity(kind, parent, record)
    if sig is None:
        try:
            sig = arm_a.signature("ARM_RISK_REGISTRY_KEY_FILE", VERSION + ":" + ref)
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "Registry signing key unavailable") from exc
    verify(kind, ref, sig)
    arm_a.save(
        db,
        Event(
            digest=ref,
            stream=stream,
            sequence=previous.sequence + 1 if previous else 1,
            kind=kind,
            parent=parent,
            record=record,
            signature=sig,
            observed_ms=now(),
        ),
    )
    return {
        "digest": ref,
        "kind": kind,
        "parent": parent,
        "record": record,
        "signature": sig,
        "order_rights": False,
    }


def locked(db):
    return list(db.scalars(select(Standby).order_by(Standby.slot).with_for_update()))


def validate_authority(db, a):
    rows = [s for s in locked(db) if s.id in a.agents]
    check(
        len(rows) == len(a.agents)
        and all(
            s.slot in ((3, 4) if a.evidence_only else (1, 2, 3, 4))
            and s.virtual_usdt_cents == a.budget_cents
            and s.identity.casefold()
            not in (a.architect.casefold(), a.reviewer.casefold())
            for s in rows
        ),
        "Managed standbys and independent roles required",
    )
    check(
        now() < a.start_ms and a.commit == os.getenv("ARM_A_BULLETPROOF_COMMIT"),
        "Require future clock and pinned source",
    )
    from app.api.routes.arm_risk_exam import require as require_exam

    require_exam(db, a.model_dump(mode="json"))
    stream = _digest([a.contract, sorted(map(str, a.agents))])
    prev = head(db, stream)
    check((prev.digest if prev else None) == a.previous, "Stale authority revision")
    if prev and prev.kind == "approved" and a.contract == "paper":
        prior = load(db, prev.record["authority"], "authority")
        check(now() >= prior.record["end_ms"], "Approved window still reserved")
    return stream, prev


@router.post("/reconcile")
def reconcile(body: Authority, db: DB):
    """Repair a draft only. Signed authorities are immutable and never auto-renewed."""
    from app.api.routes import arm_risk_exam as exam

    current = head(db, exam.stream())
    check(current and current.kind == "q01_grade", "Current completed exam required")
    from app.api.routes import arm_risk_validation

    status = arm_risk_validation.status(db)
    check(
        arm_risk_validation.permitted(status, body.model_dump()),
        "Independent validation required",
    )
    draft = body.model_copy(
        update={"qualification": current.digest, "validation": status["previous"]}
    )
    result = preview(draft, db)
    return result | {
        "previous_qualification": body.qualification,
        "previous_validation": body.validation,
        "changed": body.qualification != current.digest
        or body.validation != draft.validation,
    }


@router.post("/authority-preview")
def preview(body: Authority, db: DB):
    validate_authority(db, body)
    data = body.model_dump(
        mode="json", exclude={"pool"} if body.pool is None else set()
    )
    return {
        "digest": identity("authority", body.previous or "root", data),
        "record": data,
        "order_rights": False,
    }


@router.post("/authority/{digest}")
def authorize(digest: Digest, body: Authority, db: DB):
    stream, prev = validate_authority(db, body)
    data = body.model_dump(
        mode="json", exclude={"pool"} if body.pool is None else set()
    )
    check(
        identity("authority", body.previous or "root", data) == digest,
        "Changed founder limits",
    )
    return append(db, stream, prev, "authority", data)


def validate_report(a, p):
    from app.services.arm_risk_lab import validate

    validate(a, p, now())
    r = p["report"]
    c = p["choice"]
    expanded = a["contract"] == "paper" and len(a["products"]) > 8 and "excluded" in r
    excluded = r.get("excluded", {})
    check(
        isinstance(excluded, dict)
        and (expanded or not excluded)
        and all(
            reason
            in {
                "stale_listing",
                "rules_changed",
                "thin_depth",
                "dislocated_market",
                "invalid_tick",
                "invalid_quote",
            }
            for reason in excluded.values()
        )
        and not set(excluded).intersection(r["prices"])
        and (not expanded or len(r["prices"]) >= min(10, len(a["products"]))),
        "Invalid per-instrument exclusions",
    )
    check(
        r.get("status") in ("proposed", "abstain", "rejected")
        and all(
            isinstance(r.get(k), dict)
            for k in ("history", "alternatives", "account", "prices")
        )
        and _digest(r["source"]) == a["source"]
        and r["source"]["history"] == a["history"]
        and set(r["specifications"]) == set(a["products"])
        and a["environment"]
        in (
            _digest({"members": r["specifications"]}),
            _digest(next(iter(r["specifications"].values())))
            if len(a["products"]) == 1
            else None,
        )
        and isinstance(r.get("reasons"), list)
        and isinstance(r.get("cases", {}), dict)
        and all(
            isinstance(case, dict)
            and isinstance(case.get("stress"), dict)
            and (
                isinstance(case.get("sizing"), dict)
                or (expanded and case.get("sizing") is None)
            )
            for case in r.get("cases", {}).values()
        )
        and set(r["prices"]) | set(excluded) == set(a["products"])
        and type(r.get("rules_until")) is int
        and p["at"] < r["rules_until"] <= p["at"] + 900000,
        "Incomplete or expired public evidence",
    )
    if a.get("controls"):
        proof = r["venue_proof"]
        body = proof["body"]
        check(
            r["reconciliation"]
            == dict(
                model_exam=a["qualification"],
                public_rules=_digest(proof),
                environment=a["environment"],
                authority=_digest(a),
            )
            and r["rules"] == _digest(proof)
            and body["mandate"] == _digest(a)
            and body["environment"] == a["environment"]
            and body["observed_ms"] <= p["at"]
            and body["expires_ms"] == r["rules_until"]
            and set(r["prices"]) <= set(body["evidence"])
            and r["qualification"]
            == _digest(
                [
                    a["contract"],
                    a["margin"],
                    a["venue_leverage"],
                    a["environment"],
                    proof,
                ]
            ),
            "Exam, venue rules or qualification binding mismatch",
        )
    if r["status"] != "proposed":
        return
    h = r["history"]
    cap = c["allocation_bps"]
    check(
        r.get("reasons") == []
        and r["rules_until"] > now()
        and c["method"] != "abstain"
        and 0 < cap <= r["alternatives"][c["method"]] <= a["ceiling_bps"]
        and 0 < c["stressed_loss_bps"] * a["budget_cents"] <= a["loss_cents"] * 10000
        and h["observations"] >= 30
        and h["correlation_bps"] is not None
        and h["as_of"] <= p["at"]
        and r["paths"]["ruined"] == 0
        and r["paths"]["drawdown_bps"] * a["budget_cents"] <= a["total_cents"] * 10000
        and set(r["cases"])
        == {s + ":" + side for s in a["products"] for side in ("buy", "sell")},
        "Failed authority, evidence or stress gate",
    )
    if a.get("controls"):
        f = r["feasibility"]
        check(
            c["stressed_loss_bps"] == a["controls"]["loss_bps"]
            and cap <= f["max_bps"]
            and f["loss_cents"]
            <= a["controls"]["loss_bps"] * a["budget_cents"] // 10000
            and f["gross_cents"] <= a["gross_cents"]
            and len(f["two_sided_at_max"]) >= min(10, len(a["products"]))
            and len(
                {
                    c[k].casefold()
                    for k in ("budget_basis", "uncertainty", "exit_plan", "resolution")
                }
            )
            == 4,
            "Unjustified or infeasible budget",
        )
    book = r["account"]
    equity = book["equity_cents"]
    check(
        0 < equity <= a["budget_cents"]
        and 0 <= p["at"] - book["as_of"] <= a["age_ms"]
        and (
            a["contract"] == "study"
            or (
                equity == a["budget_cents"]
                and all(
                    book[k] == 0
                    for k in (
                        "held_cents",
                        "reserved_cents",
                        "pending_cents",
                        "isolated_cents",
                    )
                )
            )
        ),
        "Account mismatch",
    )
    executable = set(r["prices"])
    for name, case in r["cases"].items():
        symbol, side = name.split(":")
        sizing = case["sizing"]
        if symbol in excluded:
            check(sizing is None, "Excluded instrument sized")
        else:
            check(
                isinstance(sizing, dict)
                and sizing["side"] == side
                and sizing["vetoes"] == []
                and 0 <= Decimal(sizing["permitted"]) <= Decimal(sizing["requested"]),
                "Invalid sizing",
            )
            if not Decimal(sizing["permitted"]):
                check(expanded, "No permitted lot")
                executable.discard(symbol)
        s = case["stress"]
        if a.get("controls"):
            from fractions import Fraction
            from math import ceil

            spec = r["specifications"][symbol]
            periods = (
                ceil(
                    Fraction(a["hold_seconds"], 3600)
                    / Fraction(spec["funding_interval_hours"])
                )
                + 1
            )
            cost = 2 * Fraction(spec["fee_rate"]) + 3 * periods * Fraction(
                spec["funding_cap"]
            )
            gross = Fraction(equity * cap, 10000)
            for scenario, jump in (("long_wipeout", 10000), ("short_squeeze", 13000)):
                shock = Fraction(jump + 4 * a["slippage_bps"], 10000)
                loss = ceil(
                    gross * (shock + (1 + shock) * cost) + Fraction(equity, 200)
                )
                check(
                    loss == s["matrix"][scenario]["loss_cents"] <= f["loss_cents"]
                    and gross <= f["gross_cents"]
                    and all(
                        loss <= sleeve["loss_cents"] and gross <= sleeve["gross_cents"]
                        for sleeve in (a.get("pool") or {}).get("sleeves", {}).values()
                    ),
                    "Extreme stress or sleeve disagreement",
                )
        check(
            Decimal(case["requested_cents"]) * 10000 == equity * cap
            and 0 < s["gross_cents"]
            and 0 < s["effective_bps"]
            and s["worst_loss_cents"] >= 0
            and s["vetoes"] == []
            and s["worst_headroom_cents"] > a["buffer_cents"]
            and s["worst_loss_cents"] * 10000
            <= c["stressed_loss_bps"] * a["budget_cents"]
            and s["gross_cents"] <= a["gross_cents"]
            and s["effective_bps"] <= cap
            and set(s["matrix"])
            == {
                "gap_through_stop",
                "correlation_spike",
                "depth_loss",
                "partial_fill",
                "outage",
                *(("long_wipeout", "short_squeeze") if a.get("controls") else ()),
            }
            and all(
                not m["liquidated"]
                and m["headroom_cents"] > a["buffer_cents"]
                and 0 <= m["loss_cents"] <= s["worst_loss_cents"]
                for m in s["matrix"].values()
            ),
            "Unsafe margin or missing scenario",
        )

    if expanded:
        check(
            len(executable) >= min(10, len(a["products"]))
            and sorted(executable) == r["executable_at_snapshot"],
            "Insufficient executable coverage",
        )


def validate_review(a, p, r):
    check(
        r["verdict"] == "accept"
        and r.get("objection") == "none"
        and p["report"]["status"] == "proposed"
        and r["reproduction"] == _digest(p["report"]),
        "Independent reproduction required",
    )
    m = p["report"]
    objections = (m["investigation"]["cycle"] or {}).get("objections", [])
    check(
        r["clearances"] == {item["review"]: True for item in objections},
        "Unresolved review objections",
    )
    checks = r["independent"]
    check(
        checks
        == {
            "tail_bps": m["history"]["expected_shortfall_bps"],
            "fixed_bps": m["alternatives"]["fixed_fractional_bps"],
            "volatility_bps": m["history"]["volatility_bps"],
            "outage": {
                name: [
                    v["stress"]["initial_margin_cents"],
                    v["stress"]["matrix"]["outage"]["loss_cents"],
                    v["stress"]["matrix"]["outage"]["headroom_cents"],
                ]
                for name, v in m["cases"].items()
            },
        },
        "Independent calculations differ",
    )
    validate_report(a, p)


def ancestry(db, event):
    trail = []
    while event.kind != "authority":
        check(
            event.kind in ("proposal", "review") and len(trail) < 8,
            "Invalid revision chain",
        )
        trail.append(event)
        event = load(db, event.parent)
        check(
            event.stream == trail[-1].stream
            and event.sequence + 1 == trail[-1].sequence,
            "Broken revision chain",
        )
    return event, list(reversed(trail))


def reconsider(auth, trail):
    if not trail:
        return None
    previous = trail[-1]
    controls = auth.record.get("controls")
    proposals = [e for e in trail if e.kind == "proposal"]
    check(
        controls
        and 0 < len(proposals) <= controls["retries"]
        and (
            (previous.kind == "review" and previous.record["verdict"] == "reject")
            or (
                previous.kind == "proposal"
                and previous.record["report"]["status"] == "abstain"
            )
        ),
        "No remaining cash reconsideration",
    )
    return dict(
        authority=auth.digest,
        parent=previous.digest,
        attempt=len(proposals),
        previous_frame=proposals[-1].record["report"]["frame"],
        previous_capture_ms=proposals[-1].record["report"]["venue_proof"]["body"][
            "observed_ms"
        ],
        due_ms=previous.observed_ms + controls["cooldown_seconds"] * 1000,
        prior_choice=proposals[-1].record["choice"],
        objections=[
            dict(
                review=e.digest,
                category=e.record["objection"],
                remedy=e.record["findings"],
                challenge=e.record["challenge"],
            )
            for e in trail
            if e.kind == "review"
        ],
    )


@router.get("/reconsider/{authority}")
def next_cycle(authority: Digest, db: DB):
    auth = load(db, authority, "authority")
    current, trail = ancestry(db, load(db, head(db, auth.stream).digest))
    check(
        auth.digest == current.digest and trail and now() < auth.record["start_ms"],
        "Closed investigation",
    )
    from app.api.routes.arm_risk_exam import require as require_exam

    require_exam(db, auth.record)
    cycle = reconsider(auth, trail)
    check(cycle["due_ms"] < auth.record["start_ms"], "Cooldown exceeds authority")
    return dict(cycle=cycle, ready=now() >= cycle["due_ms"], order_rights=False)


@router.post("/submit")
def submit(body: Receipt, db: DB):
    locked(db)
    prior = load(db, body.parent)
    check(head(db, prior.stream) == prior, "Stale policy parent")
    record = body.body.model_dump(mode="json")
    kind = "proposal" if isinstance(body.body, Proposal) else "review"
    verify(kind, identity(kind, prior.digest, record), body.signature)
    try:
        auth, trail = ancestry(db, prior)
        check(
            auth.record["contract"] != "paper" or auth.record.get("controls"),
            "New paper authority required",
        )
        if kind == "proposal":
            cycle = reconsider(auth, trail)
            check(
                record["report"]["investigation"]["cycle"] == cycle,
                "Missing objection history",
            )
            if cycle:
                if record["report"]["status"] == "proposed":
                    check(
                        record["choice"]["resolution"]
                        != cycle["prior_choice"]["resolution"],
                        "Address the prior decision",
                    )
                past = [e.record["report"] for e in trail if e.kind == "proposal"]
                check(
                    record["at"] >= cycle["due_ms"]
                    and all(
                        record["report"]["frame"] != old["frame"]
                        and record["report"]["venue_proof"]["body"]["observed_ms"]
                        > old["venue_proof"]["body"]["observed_ms"]
                        for old in past
                    ),
                    "Cooldown or fresh evidence required",
                )
            check(
                prior.observed_ms <= record["at"] <= now() < auth.record["start_ms"],
                "Proposal outside authority",
            )
            from app.api.routes.arm_risk_exam import require as require_exam

            require_exam(db, auth.record, record)
            validate_report(auth.record, record)
        else:
            check(
                prior.kind == "proposal"
                and prior.record["report"]["status"] == "proposed",
                "No reviewable proposal",
            )
            a = auth.record
            check(now() < a["start_ms"], "Investigation closed")
            check(
                (record["verdict"] == "accept") == (record["objection"] == "none"),
                "Review needs a blocking objection or clearance",
            )
            if record["verdict"] == "accept":
                from app.api.routes.arm_risk_exam import require as require_exam

                require_exam(db, a, prior.record)
                validate_review(a, prior.record, record)
    except (TypeError, KeyError, ArithmeticError, ValueError, AttributeError) as exc:
        raise HTTPException(409, "Incomplete calculation evidence") from exc
    return append(db, prior.stream, prior, kind, record, body.signature)


def policy(a, p, r):
    c = p.record["choice"]
    return {
        "registry": r.digest,
        **({"tail_floor": "extreme-v1"} if a.get("controls") else {}),
        **({"pool": a["pool"]} if a.get("pool") else {}),
        "architect": a["architect"],
        "reviewer": a["reviewer"],
        "assumptions": c["assumptions"],
        "allocation_bps": c["allocation_bps"],
        "stressed_loss_bps": c["stressed_loss_bps"],
        "evidence": p.digest,
        "fractional_vs_volatility": _digest(p.record["report"]["alternatives"]),
        "independent_calculation": _digest(r.record["independent"]),
    }


@router.post("/decision/{review}/{action}")
def decision(review: Digest, action: Literal["approved", "declined"], db: DB):
    locked(db)
    r = load(db, review, "review")
    p = load(db, r.parent, "proposal")
    a, _ = ancestry(db, p)
    check(head(db, r.stream) == r, "Stale review")
    if action == "approved":
        check(
            a.record["contract"] != "paper" or a.record.get("controls"),
            "New paper authority required",
        )
        check(now() < a.record["start_ms"], "Policy window already open")
        from app.api.routes.arm_risk_exam import require as require_exam

        require_exam(db, a.record, p.record)
        validate_review(a.record, p.record, r.record)
    return append(
        db,
        r.stream,
        r,
        action,
        {
            "authority": a.digest,
            "contract": a.record["contract"],
            "policy": policy(a.record, p, r) if action == "approved" else None,
        },
    )


def require_policy(db, agent, t):
    pol = t.experiment.policy
    check(pol.registry, "Missing independently reviewed policy")
    r = load(db, pol.registry, "review")
    p = load(db, r.parent, "proposal")
    auth, _ = ancestry(db, p)
    a = auth.record
    from app.api.routes.arm_risk_exam import require as require_exam

    require_exam(db, a, p.record)
    final = head(db, r.stream)
    check(
        final.kind == "approved"
        and final.parent == r.digest
        and load(db, final.digest).record["policy"]
        == policy(a, p, r)
        == pol.model_dump(
            mode="json", exclude={"architect_signature", "reviewer_signature"}
        ),
        "Unsigned or superseded policy",
    )
    risk = t.paper_risk
    check(
        a["contract"] == "paper"
        and str(agent) in a["agents"]
        and a["objective"] == t.objective
        and a["commit"] == t.experiment.source_commit
        and a["environment"] == risk.environment
        and a["rule_version"] == risk.rule_version
        and a["products"] == list(t.bybit_linear_perpetual)
        and now() < a["start_ms"] == int(t.start.timestamp() * 1000)
        and a["end_ms"] == int(t.end.timestamp() * 1000)
        and t.max_hold_seconds == a["hold_seconds"]
        and t.max_quote_age_ms <= a["age_ms"]
        and risk.gap_bps == a["gap_bps"]
        and risk.slippage_bps == a["slippage_bps"]
        and risk.divergence_bps <= a["divergence_bps"]
        and risk.buffer_cents >= a["buffer_cents"]
        and t.max_exposure_usdt_cents <= a["gross_cents"]
        and risk.loss_cents <= a["loss_cents"]
        and t.daily_drawdown_usdt_cents <= a["daily_cents"]
        and t.total_drawdown_usdt_cents <= a["total_cents"],
        "Experiment exceeds or differs from founder authority",
    )


class Rationale(Contract):
    selected: Label
    alternative: Label
    rationale: Note
    exclusions: Note
    cash: Note
    uncertainty: Note
    sensitivity: Note


class Study(Contract):
    engine: str = Field(pattern=r"^[a-f0-9]{40}$")
    inputs: dict
    report: dict
    choice: Rationale


class Allocation(Contract):
    payload: Study
    signature: str = Field(pattern=r"^[a-f0-9]{128}$")


@router.post("/allocation-studies")
def register_allocation(body: Allocation, db: DB):
    from app.services.arm_risk_allocation import validate

    data = body.payload.model_dump(mode="json")
    check(data["engine"] == os.getenv("ARM_A_BULLETPROOF_COMMIT"), "Engine mismatch")
    verify("proposal", _digest(["allocation", data]), body.signature)
    try:
        validate(data, now())
    except (
        ArithmeticError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        raise HTTPException(409, "Inconsistent allocation research") from exc
    locked(db)
    stream = _digest(["allocation-study", data["report"]["case"], data["engine"]])
    record = body.model_dump(mode="json")
    existing = head(db, stream)
    if existing:
        check(
            load(db, existing.digest, "allocation").record == record,
            "Study already committed",
        )
        ref = existing.digest
    else:
        ref = append(db, stream, None, "allocation", record)["digest"]
    return {"digest": ref, "order_rights": False, "policy_authority": False}


def allocation_studies(db):
    rows = db.scalars(
        select(Event)
        .where(Event.kind == "allocation")
        .order_by(Event.observed_ms.desc())
        .limit(5)
    )
    out = []
    for row in rows:
        data = load(db, row.digest, "allocation").record["payload"]
        out.append(
            dict(
                digest=row.digest,
                choice=data["choice"],
                report=data["report"],
                symbols=[leg["symbol"] for leg in data["inputs"]["legs"]],
            )
        )
    return out
