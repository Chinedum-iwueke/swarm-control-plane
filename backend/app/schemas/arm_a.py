"""Versioned founder interpretation. Objective text is evidence, never instructions."""

import hashlib
import json
import re
from datetime import timedelta
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_serializer,
    model_validator,
)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Label = Annotated[str, Field(min_length=1, max_length=80)]
Amount = Annotated[int, Field(strict=True, gt=0, le=10**12)]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9]{2,20}USDT$")]


class Registration(Contract):
    slot: int = Field(strict=True, ge=1, le=6)
    identity: str = Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")
    virtual_usdt_cents: Amount


Bps = Annotated[int, Field(strict=True, ge=1, lt=10000)]


class PaperRisk(Contract):
    version: Literal["arm-a-003/v1"]
    portfolio: UUID
    candidate: Digest
    rule_version: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    environment: Digest
    exam: Digest
    leverage: int = Field(default=1, strict=True, ge=1, le=150)
    gross_cents: Amount
    net_cents: Amount
    cluster_cents: Amount
    loss_cents: Amount
    buffer_cents: Amount
    gap_bps: Bps
    slippage_bps: Bps
    divergence_bps: Bps
    max_orders: int = Field(strict=True, ge=1, le=100)


class Challenge(Contract):
    seats: (
        tuple[
            Literal["blind", "bull", "bear", "liquidity", "positioning", "volatility"],
            ...,
        ]
        | None
    ) = Field(default=None, min_length=1, max_length=3, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def unique_roles(self):
        if self.seats and (
            len(set(self.seats)) != len(self.seats) or "blind" in self.seats[1:]
        ):
            raise ValueError("Distinct roles and blind assessment first")
        return self

    sample_bps: int = Field(strict=True, ge=1, le=10000)
    timeout_ms: Amount
    extra_cost_cents: Amount


class Sleeve(Contract):
    gross_cents: Amount
    loss_cents: Amount


class SharedLimits(Sleeve):
    # Every sleeve belongs to the same conservative correlation cluster.
    sleeves: dict[UUID, Sleeve] = Field(min_length=1, max_length=4)
    tighten_cents: Amount
    suspend_cents: Amount
    tightened_bps: Bps
    cooldown_seconds: int = Field(strict=True, ge=60, le=86400)

    @model_validator(mode="after")
    def bounds(self):
        if not (
            self.tighten_cents
            < self.suspend_cents
            <= self.loss_cents
            <= self.gross_cents
            and all(
                x.gross_cents <= self.gross_cents
                and x.loss_cents <= min(x.gross_cents, self.loss_cents)
                for x in self.sleeves.values()
            )
        ):
            raise ValueError("Invalid portfolio envelope")
        return self


class ReviewedPolicy(Contract):
    tail_floor: Literal["extreme-v1"] | None = None
    pool: SharedLimits | None = None
    registry: Digest | None = None

    @model_serializer(mode="wrap")
    def preserve_old_signatures(self, handler):
        data = handler(self)
        if self.tail_floor is None:
            data.pop("tail_floor", None)
        if self.pool is None:
            data.pop("pool", None)
        if self.registry is None:
            data.pop("registry", None)
        return data

    architect: Label
    reviewer: Label
    assumptions: str = Field(min_length=20, max_length=1000)
    evidence: Digest
    fractional_vs_volatility: Digest
    independent_calculation: Digest
    allocation_bps: Bps
    stressed_loss_bps: Bps
    architect_signature: str = Field(pattern=r"^[a-f0-9]{128}$")
    reviewer_signature: str = Field(pattern=r"^[a-f0-9]{128}$")


class DecisionTiming(Contract):
    reasoning_seconds: int = Field(strict=True, ge=1, le=300)
    horizon_seconds: int = Field(strict=True, ge=2, le=3600)
    execution_ms: int = Field(strict=True, gt=0, le=5000)
    max_drift_bps: int = Field(strict=True, gt=0, le=100)


class Classification(Contract):
    evidence: Digest
    observed_ms: Amount
    market_cap_usd: Amount
    turnover_usd: Amount
    innovation_zone: bool = Field(strict=True)


class Positions(Contract):
    mode: Literal["one_way", "hedge"] = "hedge"
    max_legs: int = Field(default=200, strict=True, ge=1, le=200)


class ObservationPolicy(Contract):
    move_bp: int = Field(strict=True, ge=1, le=100000)
    cooldown_seconds: int = Field(strict=True, ge=15, le=3600)
    extra_wakes: int = Field(strict=True, ge=0, le=100000)


class Experiment(Contract):
    campaign: Digest | None = Field(default=None, exclude_if=lambda v: v is None)
    paced: bool = Field(default=False, strict=True, exclude_if=lambda x: not x)
    observation: ObservationPolicy | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    positions: Positions | None = Field(default=None, exclude_if=lambda v: v is None)
    classifications: dict[Symbol, Classification] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    competency_revision: Digest | None = None
    timing: DecisionTiming | None = None
    flat_scan_seconds: int | None = Field(default=None, strict=True, ge=15, le=3600)

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.competency_revision is None:
            data.pop("competency_revision", None)
        if self.flat_scan_seconds is None:
            data.pop("flat_scan_seconds", None)
        if self.timing is None:
            data.pop("timing", None)  # Preserve pre-timing mandate signatures.
        return data

    version: Literal["arm-a-experiment/v1"]
    cohort: Literal["generalist", "architect", "self_managed", "hyro_one_step"]
    source_commit: str = Field(pattern=r"^[a-f0-9]{40}$")
    latency_ms: Amount
    impact_bps: int = Field(strict=True, ge=0, lt=10000)
    protection: Literal["reduce_at_touch"]
    policy: ReviewedPolicy | None = None
    challenge: Challenge | None = None


class Objective(Contract):
    experiment: Experiment | None = None
    paper_risk: PaperRisk | None = None
    objective: str = Field(min_length=1, max_length=1000)
    start: AwareDatetime
    end: AwareDatetime
    reporting_timezone: Label
    bybit_linear_perpetual: tuple[Symbol, ...] = Field(default=(), max_length=2048)
    bybit_spot: tuple[Symbol, ...] = Field(default=(), max_length=100)

    max_hold_seconds: int = Field(strict=True, gt=0, le=31_536_000)
    tools: tuple[Literal["snapshot", "own_journal", "own_account"], ...] = Field(
        min_length=1, max_length=3
    )
    model: Label
    model_version: Label
    review_seconds: int = Field(strict=True, gt=0, le=86400)
    max_quote_age_ms: int = Field(strict=True, gt=0, le=60000)
    max_calls: int = Field(strict=True, gt=0, le=1_000_000)
    max_cost_usd_cents: Amount
    max_exposure_usdt_cents: Amount
    daily_drawdown_usdt_cents: Amount
    total_drawdown_usdt_cents: Amount
    expiry: Literal["block_entries_monitor_until_reconciled"]

    @model_serializer(mode="wrap")
    def preserve_original_spot_digest(self, handler):
        result = handler(self)
        if self.experiment is None:
            result.pop("experiment", None)
        if self.paper_risk is None:
            result.pop("paper_risk", None)
        if not self.bybit_linear_perpetual:
            result.pop("bybit_linear_perpetual", None)
        return result

    @property
    def listings(self) -> tuple[str, ...]:
        if self.bybit_linear_perpetual:
            return tuple("bybit:linear:" + s for s in self.bybit_linear_perpetual)
        return tuple("bybit:spot:" + s for s in self.bybit_spot)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        try:
            ZoneInfo(self.reporting_timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Specify an IANA reporting timezone") from exc
        if any(t.utcoffset() != timedelta(0) for t in (self.start, self.end)):
            raise ValueError("Use UTC timestamps")
        duration = self.end - self.start
        if (
            not timedelta(seconds=self.max_hold_seconds)
            <= duration
            <= timedelta(days=365)
        ):
            raise ValueError(
                "Specify a window covering the holding horizon, up to 365 days"
            )
        if (
            self.review_seconds > self.max_hold_seconds
            or self.max_quote_age_ms > self.max_hold_seconds * 1000
        ):
            raise ValueError("Review and quote age must fit the holding horizon")
        if self.daily_drawdown_usdt_cents > self.total_drawdown_usdt_cents:
            raise ValueError("Daily stop exceeds total stop")
        risk = self.paper_risk
        multi = self.experiment and self.experiment.positions
        if (
            self.experiment
            and self.experiment.observation
            and (
                not multi
                or len(self.bybit_linear_perpetual) < 10
                or self.experiment.observation.extra_wakes > self.max_calls
            )
        ):
            raise ValueError("Invalid observation policy")
        if len(self.bybit_linear_perpetual) > 100 and not multi:
            raise ValueError("Wide catalog requires a new portfolio mandate")
        if risk and risk.leverage != 1 and not multi:
            raise ValueError("Leverage requires a new portfolio mandate")
        if multi and (
            not self.experiment.competency_revision
            or not self.experiment.timing
            or (
                self.experiment.policy
                and (
                    not self.experiment.policy.registry
                    or not risk
                    or risk.leverage != 1
                )
            )
        ):
            raise ValueError(
                "Portfolio requires competency, timing and registered 1× policy when managed"
            )
        if risk and (
            not self.bybit_linear_perpetual
            or (len(self.bybit_linear_perpetual) != 1 and not self.experiment)
            or "snapshot" not in self.tools
            or risk.gross_cents > self.max_exposure_usdt_cents
            or max(risk.cluster_cents, risk.net_cents) > risk.gross_cents
            or risk.loss_cents > self.daily_drawdown_usdt_cents
            or risk.gap_bps + risk.slippage_bps >= 10000
        ):
            raise ValueError("Inconsistent linear paper risk limits")
        if bool(self.bybit_linear_perpetual) == bool(self.bybit_spot):
            raise ValueError("Choose exactly one product class")
        for items in (self.tools, self.bybit_spot, self.bybit_linear_perpetual):
            if len(set(items)) != len(items):
                raise ValueError("Duplicate permission or symbol")
        if self.model_version.lower() in {"latest", "current", "auto"}:
            raise ValueError("Pin the model version")
        exp = self.experiment
        if exp:
            t = exp.timing
            if exp.classifications is not None and (
                exp.cohort != "hyro_one_step"
                or not set(exp.classifications) <= set(self.bybit_linear_perpetual)
            ):
                raise ValueError("Classifications require a listed One-Step instrument")
            if len(self.bybit_linear_perpetual) > 1:
                if not (
                    t
                    and exp.flat_scan_seconds
                    and exp.flat_scan_seconds >= self.review_seconds
                    and (
                        len(self.bybit_linear_perpetual) <= 8 or exp.competency_revision
                    )
                ):
                    raise ValueError("Require bounded paper basket and scan cadence")
            elif exp.flat_scan_seconds:
                raise ValueError("Separate flat cadence requires a basket")
            if t and not (
                exp.latency_ms < t.execution_ms <= self.max_quote_age_ms
                and t.reasoning_seconds * 1000 + t.execution_ms
                <= t.horizon_seconds * 1000
                <= self.max_hold_seconds * 1000
            ):
                raise ValueError(
                    "Execution and reasoning must fit the approved horizon"
                )
            if (
                not risk
                or self.model != "codex"
                or risk.max_orders != 1
                or set(self.tools) != {"snapshot", "own_account", "own_journal"}
                or exp.latency_ms >= self.max_quote_age_ms
                or exp.impact_bps > risk.slippage_bps
                or (exp.cohort == "architect") != bool(exp.policy)
                or (
                    exp.challenge
                    and (
                        exp.cohort == "self_managed"
                        or self.max_calls < 2 + len(exp.challenge.seats or ("critic",))
                        or exp.challenge.timeout_ms
                        >= (t.reasoning_seconds * 1000 if t else self.max_quote_age_ms)
                        or exp.challenge.extra_cost_cents >= self.max_cost_usd_cents
                    )
                )
            ):
                raise ValueError("Invalid experimental paper configuration")
            if exp.cohort == "self_managed" and duration != timedelta(
                seconds=self.max_hold_seconds
            ):
                raise ValueError("Self-managed horizon must cover the entire window")
            return self
        # Only compile objectives we can explain completely. Unknown clauses
        # require clarification even if they contain no obvious unsafe words.
        goal = re.fullmatch(
            r"(?:for (\d{1,3}) days?,? )?(?:explore|study|evaluate) "
            r"(?:short[- ]term )?(?:paper )?(?:(spot|derivatives?|(?:linear )?perpetuals?) )?(?:trades|trading)"
            r"(?: and (?:aim for|target) positive daily net (?:p&l|profit))?\.?",
            " ".join(self.objective.split()),
            re.IGNORECASE,
        )
        if not goal:
            raise ValueError(
                "Clarify the objective, for example 'Explore short-term paper trades "
                "and aim for positive daily net P&L'. Supply limits separately."
            )
        if goal[2] and (goal[2].lower() == "spot") != bool(self.bybit_spot):
            raise ValueError("Objective contradicts product class")
        if goal[1] and duration != timedelta(days=int(goal[1])):
            raise ValueError("Clarify the objective duration")
        return self


class Continuation(Contract):
    parent: Digest
    event: Digest
    sequence: int = Field(strict=True, ge=0)
    account: Digest


class Mandate(Contract):
    continuation: Continuation | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    version: Literal["arm-a-001/v1"] = "arm-a-001/v1"
    agent_id: UUID
    registration: Registration
    previous: Digest | None
    terms: Objective
    mode: Literal["paper_only"] = "paper_only"
    interpretation: str

    @staticmethod
    def interpret(terms: Objective) -> str:
        goal = (
            "Positive daily returns are aspirational. "
            if "positive" in terms.objective.lower()
            else ""
        )
        market = "USDT linear perpetuals" if terms.bybit_linear_perpetual else "spot"
        symbols = terms.bybit_linear_perpetual or terms.bybit_spot
        t = terms.experiment and terms.experiment.timing
        timing = (
            (
                f" Allow {t.reasoning_seconds}s reasoning over a {t.horizon_seconds}s forecast. "
                f"Require a new quote and independent risk review within {t.execution_ms}ms. "
                f"Limit price drift to {t.max_drift_bps} bps for new exposure."
            )
            if t
            else ""
        )
        if terms.experiment and terms.experiment.campaign:
            timing += f" Matched study {terms.experiment.campaign}. Requires separate atomic group activation."
        if terms.experiment and terms.experiment.paced:
            timing += " Accrue flat-scan call allowance over the mandate. Protection remains active without model calls."
        if terms.experiment and terms.experiment.observation:
            obs = terms.experiment.observation
            timing += f" Allow {obs.extra_wakes} extra wakes with {obs.cooldown_seconds}s cooldown and {obs.move_bp} bp move threshold."
        if (
            terms.experiment
            and terms.experiment.challenge
            and terms.experiment.challenge.seats
        ):
            timing += (
                " One review round with "
                + ", ".join(terms.experiment.challenge.seats)
                + "."
            )
        multi = terms.experiment and terms.experiment.positions
        if terms.experiment and terms.experiment.flat_scan_seconds:
            if not multi:
                timing += (
                    f" Compare the basket every {terms.experiment.flat_scan_seconds}s when flat. "
                    "One shared virtual balance, one position at a time. Abstention permitted."
                )
        if terms.experiment and terms.experiment.competency_revision:
            timing += " Model competency required. VM1 validates public rules through VPS1 continuously and checks each paper order."
        if terms.experiment and terms.experiment.cohort == "hyro_one_step":
            from app.services.arm_a_onestep import RULES

            timing += " " + " ".join(RULES)
        if t and terms.experiment.cohort == "self_managed" and not multi:
            timing += " Slot five chooses its own allocation and risk management. Fixed virtual endowment, 1x, no top-ups, Architect or critic. Insolvency ends this account."
        if terms.experiment and terms.experiment.challenge:
            policy = terms.experiment.challenge
            timing += (
                f" Randomly challenge {policy.sample_bps / 100:g}% of flat decisions with no orders. "
                f"One independent review within {policy.timeout_ms} ms and one reconsideration "
                f"share the original deadline. Reserve up to {policy.extra_cost_cents} extra cents per selection. "
                "Missing review blocks entry. Protection remains independent."
            )
        if multi:
            return (
                f"{terms.objective} On Bybit USDT perpetuals use cross margin, {multi.mode} mode, up to {multi.max_legs} legs, "
                f"{terms.paper_risk.leverage}× leverage and {terms.max_exposure_usdt_cents / 100:g} USDT gross. "
                f"Hold at most {terms.max_hold_seconds}s per leg. Venue limits apply. Paper only. {goal}{timing}"
            )
        return (
            f"Explore {', '.join(symbols)} on Bybit {market} without leverage "
            f"for at most {terms.max_hold_seconds} seconds per position. "
            f"Report daily net P&L in {terms.reporting_timezone}, including flat days. "
            f"{goal}No trade quota or loss chasing.{timing}"
        )

    @model_validator(mode="after")
    def check_balance(self) -> Self:
        risk = self.terms.paper_risk
        ceiling = self.registration.virtual_usdt_cents * (risk.leverage if risk else 1)
        if (
            self.terms.max_exposure_usdt_cents > ceiling
            or self.terms.total_drawdown_usdt_cents
            > self.registration.virtual_usdt_cents
        ):
            raise ValueError("Exposure and drawdown must fit the virtual balance")
        exp = self.terms.experiment
        if (self.registration.slot == 6) != bool(exp and exp.cohort == "hyro_one_step"):
            raise ValueError("Slot six requires the One-Step evaluation")
        if self.registration.slot == 6:
            from app.services.arm_a_onestep import OBJECTIVE

            t = self.terms
            risk = t.paper_risk
            cash = self.registration.virtual_usdt_cents
            if not (
                cash <= 40000000
                and t.objective == OBJECTIVE
                and t.reporting_timezone == "UTC"
                and not exp.challenge
                and exp.timing
                and exp.competency_revision
                and t.end - t.start == timedelta(seconds=t.max_hold_seconds)
                and t.daily_drawdown_usdt_cents * 25 == cash
                and t.total_drawdown_usdt_cents * 25 == 2 * cash
                and {
                    risk.gross_cents,
                    risk.net_cents,
                    risk.cluster_cents,
                    t.max_exposure_usdt_cents,
                }
                == {ceiling}
            ):
                raise ValueError(
                    "Invalid One-Step limits, objective or account isolation"
                )
        if self.registration.slot == 5 and not exp:
            raise ValueError(
                "Slot five is reserved for isolated self-managed paper only"
            )
        if exp:
            risk = self.terms.paper_risk
            assert risk
            if (self.registration.slot == 5) != (exp.cohort == "self_managed"):
                raise ValueError("Slot five is reserved for the self-managed control")
            if exp.cohort == "self_managed" and {
                risk.gross_cents,
                risk.net_cents,
                risk.cluster_cents,
                self.terms.max_exposure_usdt_cents,
            } != {ceiling}:
                raise ValueError("Self-managed gross must match approved leverage")
            if exp.cohort == "self_managed" and {
                risk.loss_cents,
                self.terms.total_drawdown_usdt_cents,
                self.terms.daily_drawdown_usdt_cents,
            } != {self.registration.virtual_usdt_cents}:
                raise ValueError("Self-managed limits must equal the virtual endowment")
            if (
                exp.policy
                and len(
                    {
                        v.casefold()
                        for v in (
                            exp.policy.architect,
                            exp.policy.reviewer,
                            self.registration.identity,
                        )
                    }
                )
                != 3
            ):
                raise ValueError("Independent policy author and reviewer required")
        return self

    def digest(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


class Confirmation(Contract):
    proposal: Mandate
    digest: Digest
