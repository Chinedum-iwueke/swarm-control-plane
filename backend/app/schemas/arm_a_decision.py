"""Typed VM1 attestations and public, single-response decision contract."""

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_serializer

from app.schemas.arm_a import Amount, Contract, Digest

Listing = Annotated[str, Field(pattern=r"^bybit:linear:[A-Z0-9]{2,20}USDT$")]
Signed = Annotated[int, Field(strict=True, ge=-(10**12), le=10**12)]
Natural = Annotated[int, Field(strict=True, ge=0, le=10**12)]
Millis = Annotated[int, Field(strict=True, gt=0, le=10**14)]
Note = Annotated[str, Field(min_length=20, max_length=240)]
Metric = Literal[
    "bid",
    "ask",
    "spread",
    "lastPrice",
    "bid_size",
    "ask_size",
    "fundingRate",
    "indexPrice",
    "markPrice",
]


class WorkingOrder(Contract):
    id: UUID
    listing: Listing
    remaining_signed_cents: Signed
    limit_ticks: Amount


class Venue(Contract):
    tick_nanos: Amount
    lot_nanos: Amount
    minimum_cents: Amount
    taker_fee_ppm: Natural
    maintenance_ppm: Amount | None = None
    funding_cap_ppm: Amount | None = None
    funding_period_ms: Amount | None = None

    @model_serializer(mode="wrap")
    def signed_fields(self, handler):
        return {k: v for k, v in handler(self).items() if v is not None}


class Investigation(Contract):
    brief: Note
    listing: Listing
    method: Literal[
        "trend",
        "reversal",
        "depth",
        "candles",
        "structure",
        "relative",
        "positioning",
        "liquidity",
        "volatility",
        "execution",
    ]
    seconds: Literal[10, 30, 60, 300, 900, 3600, 14400, 86400]


class Finding(Contract):
    request: Investigation
    version: Literal["arm-a-study/1"]
    id: Digest
    receipt: Digest
    at: Millis
    within_mandate: bool = Field(strict=True)
    order_rights: Literal[False]
    result: dict[str, str | int | bool | None] = Field(max_length=16)


class Reserve(Contract):
    findings: list[Finding] | None = Field(default=None, max_length=4)
    margin_book: dict | None = None
    eligible_listings: tuple[Listing, ...] | None = Field(default=None, max_length=2048)
    spec_validation: Digest | None = None
    qualification: Digest | None = None
    qualified_until: Millis | None = None

    @model_serializer(mode="wrap")
    def legacy(self, handler):
        return {k: v for k, v in handler(self).items() if v is not None}

    mandate: Digest
    wake: Digest
    session_id: UUID
    episode_id: UUID
    environment: Digest
    portfolio: UUID
    as_of_ms: Millis
    reconciled: bool = Field(strict=True)
    equity_cents: Natural
    positions: dict[Listing, Signed] = Field(max_length=200)
    orders: list[WorkingOrder] = Field(max_length=100)
    rules: dict[Listing, Venue] = Field(min_length=1, max_length=2048)
    remaining_exposure_cents: Natural
    remaining_daily_loss_cents: Natural
    remaining_total_loss_cents: Natural


class Answer(Contract):
    action: Literal["enter", "hold", "resize", "cancel", "exit", "abstain"]
    listing: Listing
    target_signed_cents: Signed
    cancel_order: UUID | None
    expires_ms: Millis | None
    forecast: Note
    horizon_ms: Amount
    assumptions: Note
    evidence_field: Metric
    evidence_value: str = Field(min_length=1, max_length=64)
    strongest_objection: Note
    contrary_field: Metric
    contrary_value: str = Field(min_length=1, max_length=64)
    alternative_explanation: Note
    opportunity: Literal["long", "short"]
    opportunity_case: Note
    why_now: Note
    invalidation: Note
    expected_cost_usdt_cents: Natural
    uncertainty: Note
    exit_trigger: Note
    review_trigger: Note

    @field_validator("*")
    @classmethod
    def public_only(cls, value, info):
        if Answer.__annotations__.get(
            info.field_name
        ) is not Note and info.field_name not in {
            "explanation",
            "response",
            "allocation_case",
            "risk_plan",
        }:
            return value
        if len(set(re.findall("[a-z]+", value.lower()))) < 4 or re.search(
            r"(?i)chain.of.thought|private reasoning|system prompt|api.key|password|bearer |https?://|sk-|[\x00-\x1f]",
            value,
        ):
            raise ValueError("Expected a concise public observation")
        return value


class Conditions(Contract):
    observation: Digest
    refreshed: Digest
    depth_cents: Natural
    sigma_millibp: Natural | None
    drift_millibp: Natural


class Attempt(Contract):
    conditions: Conditions | None = Field(default=None, exclude_if=lambda v: v is None)
    mandate: Digest
    decision: UUID
    observed_ms: Millis
    stage: Literal["control", "refresh", "grant", "recheck", "risk", "submit"]
    reason: Literal[
        "working",
        "veto",
        "expired",
        "control_changed",
        "account_changed",
        "observer_unavailable",
        "quote_timeout",
        "stale",
        "dislocated_market",
        "invalid_depth",
        "invalid_tick",
        "thin_depth",
        "unqualified_symbol",
        "unrepresentable_target",
        "qualification_expired",
        "qualification_mismatch",
        "no_permitted_lot",
        "drift",
        "superseded",
        "not_ready",
        "grant_mismatch",
        "bound",
        "coverage",
        "decision_invalid",
        "http_error",
        "transport_timeout",
        "transport_error",
        "storage_error",
        "invalid_input",
        "internal_error",
        "interrupted",
        "deadline",
        "rules_changed",
        "risk_changed",
    ]
    http_status: Annotated[int, Field(strict=True, ge=400, le=599)] | None
    times: dict[
        Literal[
            "refresh",
            "quote",
            "validated",
            "requested",
            "granted",
            "checked",
            "risk",
            "submitted",
        ],
        Millis,
    ]


class Finish(Contract):
    starts: (
        dict[Literal["decision", "critic", "critic2", "critic3", "revision"], Millis]
        | None
    ) = None
    reservation: UUID
    context_digest: Digest
    observed_ms: Millis
    outcome: Literal[
        "answer", "invalid", "interrupted", "capacity", "timeout", "failed"
    ]
    answer: dict | None


class Protection(Contract):
    event_id: UUID
    episode_id: UUID
    mandate: Digest
    observed_ms: Millis
    listing: Listing
    rule: Literal["drawdown", "margin", "stale_quote", "mandate_expiry", "kill_switch"]
    action: Literal["freeze", "cancel", "reduce", "close"]
    measured: Signed
    threshold: Signed
    units: Literal["usdt_cents", "ms", "flag", "bps"]
    evidence: Digest


class Objection(Contract):
    finding: Literal["objection", "none_supported"]
    field: Metric
    value: str = Field(min_length=1, max_length=64)
    explanation: Note

    @field_validator("explanation")
    @classmethod
    def public_note(cls, value, info):
        return Answer.public_only(value, info)


class View(Objection):
    direction: Literal["long", "short", "abstain"]


class Seal(Contract):
    mandate: Digest
    reservation: UUID
    original: Digest
    listing: Listing
    views: list[View] = Field(min_length=1, max_length=3)
    evidence: Digest


class ExperimentalAnswer(Answer):
    allocation_case: Note
    risk_plan: Note
    downside_usdt_cents: Natural


class Reconsidered(ExperimentalAnswer):
    disposition: Literal["maintain", "revise"]
    response: Note


class Debate(Contract):
    original: ExperimentalAnswer
    review: Objection
    final: Reconsidered


class Condition(Contract):
    metric: Literal[
        "bid",
        "ask",
        "markPrice",
        "mid",
        "move_60_bp",
        "open_interest",
        "depth_usdt",
        "spread_bp",
        "basis_bp",
        "funding_bp",
        "imbalance",
        "time",
    ]
    op: Literal["gte", "lte"]
    threshold: str = Field(pattern=r"^-?[0-9]{1,18}(?:\.[0-9]{1,18})?$")


class Idea(Contract):
    id: str = Field(pattern=r"^[a-z0-9_-]{1,32}$")
    listing: Listing
    state: Literal["watching", "cancelled", "invalidated", "closed"]
    kind: Literal["opportunity", "invalidation", "scheduled"]
    thesis: Note
    reassessment: Note
    ttl_seconds: int = Field(strict=True, ge=30, le=2592000)
    conditions: list[Condition] = Field(max_length=4)


class ResearchAnswer(ExperimentalAnswer):
    failure_scenario: Note
    alternative_scenario: Note
    investigations: list[Investigation] = Field(max_length=4)
    used_findings: list[Digest] = Field(max_length=4)
    watch_updates: list[Idea] = Field(max_length=5)


class ResearchRevision(ResearchAnswer):
    disposition: Literal["maintain", "revise"]
    response: Note


class ResearchDebate(Contract):
    original: ResearchAnswer
    review: Objection
    final: ResearchRevision
