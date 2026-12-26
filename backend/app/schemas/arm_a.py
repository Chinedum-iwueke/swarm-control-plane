"""Versioned founder interpretation. Objective text is evidence, never instructions."""

import hashlib
import json
import re
from datetime import timedelta
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Label = Annotated[str, Field(min_length=1, max_length=80)]
Amount = Annotated[int, Field(strict=True, gt=0, le=10**12)]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9]{2,20}USDT$")]


class Registration(Contract):
    slot: int = Field(strict=True, ge=1, le=5)
    identity: str = Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")
    virtual_usdt_cents: Amount


class Objective(Contract):
    objective: str = Field(min_length=1, max_length=1000)
    start: AwareDatetime
    end: AwareDatetime
    reporting_timezone: Label
    bybit_spot: tuple[Symbol, ...] = Field(min_length=1, max_length=100)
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
        for items in (self.tools, self.bybit_spot):
            if len(set(items)) != len(items):
                raise ValueError("Duplicate permission or symbol")
        if self.model_version.lower() in {"latest", "current", "auto"}:
            raise ValueError("Pin the model version")
        # Only compile objectives we can explain completely. Unknown clauses
        # require clarification even if they contain no obvious unsafe words.
        goal = re.fullmatch(
            r"(?:for (\d{1,3}) days?,? )?(?:explore|study|evaluate) "
            r"(?:short[- ]term )?(?:paper )?(?:spot )?(?:trades|trading)"
            r"(?: and (?:aim for|target) positive daily net (?:p&l|profit))?\.?",
            " ".join(self.objective.split()),
            re.IGNORECASE,
        )
        if not goal:
            raise ValueError(
                "Clarify the objective, for example 'Explore short-term paper trades "
                "and aim for positive daily net P&L'. Supply limits separately."
            )
        if goal[1] and duration != timedelta(days=int(goal[1])):
            raise ValueError("Clarify the objective duration")
        return self


class Mandate(Contract):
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
        return (
            f"Explore {', '.join(terms.bybit_spot)} on Bybit spot without leverage "
            f"for at most {terms.max_hold_seconds} seconds per position. "
            f"Report daily net P&L in {terms.reporting_timezone}, including flat days. "
            f"{goal}No trade quota or loss chasing."
        )

    @model_validator(mode="after")
    def check_balance(self) -> Self:
        if (
            max(
                self.terms.max_exposure_usdt_cents, self.terms.total_drawdown_usdt_cents
            )
            > self.registration.virtual_usdt_cents
        ):
            raise ValueError("Exposure and drawdown must fit the virtual balance")
        return self

    def digest(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


class Confirmation(Contract):
    proposal: Mandate
    digest: Digest
