"""Only an authenticated, pinned Bulletproof producer can publish market observations."""

import hmac
import os
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from app.core.config import read_secret
from app.schemas.arm_a import Contract, Digest
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate

Key = Annotated[
    str, Field(pattern=r"^bybit:(linear|spot|inverse|option):[a-zA-Z0-9_.-]{1,80}$")
]
Category = Literal["linear", "spot", "inverse", "option"]
Clock = Annotated[int, Field(gt=0, strict=True)]
Number = Annotated[
    str, Field(pattern=r"^-?\d+(?:\.\d+)?(?:E[+-]?\d+)?$", max_length=64)
]
Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")]


class Quote(Contract):
    exchange_time: Clock
    source_time: Clock
    receive_time: Clock
    sequence: int | None
    view: dict[
        Literal[
            "bid",
            "ask",
            "bid_size",
            "ask_size",
            "spread",
            "markPrice",
            "indexPrice",
            "lastPrice",
            "fundingRate",
        ],
        Number,
    ]


class ResearchWindow(Contract):
    state: Literal["ok", "incomplete", "gap"]
    from_ms: Clock | None = Field(default=None, exclude_if=lambda v: v is None)
    change_bp: tuple[Number, Number | None, Number | None, Number] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class MarketMetrics(Contract):
    mid: Number
    volume24h: Number | None
    open_interest: Number | None
    depth_usdt: Number
    spread_bp: Number
    basis_bp: Number
    funding_bp: Number
    imbalance: Number


class ResearchPoint(Contract):
    at: Clock
    point: MarketMetrics
    windows: dict[str, ResearchWindow]

    @model_validator(mode="after")
    def asof(self) -> Self:
        if set(self.windows) != {
            "10",
            "30",
            "60",
            "300",
            "900",
            "3600",
            "14400",
            "86400",
        }:
            raise ValueError("Invalid horizons")
        for seconds, window in self.windows.items():
            if window.state == "ok":
                age = self.at - int(seconds) * 1000
                tolerance = (
                    3000
                    if int(seconds) <= 60
                    else 20000
                    if int(seconds) <= 900
                    else 120000
                )
                if (
                    not window.from_ms
                    or not 0 <= age - window.from_ms <= tolerance
                    or window.change_bp is None
                ):
                    raise ValueError("Invalid baseline")
            elif window.from_ms is not None or window.change_bp is not None:
                raise ValueError("Invalid missing history")
        return self


class LiquidationSample(Contract):
    at_ms: Clock
    from_ms: Clock
    long_bankruptcy_usdt: Number
    short_bankruptcy_usdt: Number
    evidence: Digest


class Listing(Contract):
    liquidations: LiquidationSample | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    research: ResearchPoint | None = Field(default=None, exclude_if=lambda v: v is None)
    stream_ms: Clock | None = Field(default=None, exclude_if=lambda v: v is None)
    venue_id: Literal["bybit"]
    listing_id: Key
    instrument_id: Key
    category: Category
    symbol: Label
    product: Label
    revision: Digest
    status: Label
    available_at: Clock
    observed_at: Clock
    stream: Label
    event: Label | None
    quote: Quote | None
    bars: list[tuple[int, Number, Number, Number, Number]] = Field(max_length=10)
    reason: Label
    state: Literal["fresh", "stale", "unobserved", "excluded"]


class Counts(Contract):
    listed: int
    supported: int
    subscribed: int
    fresh: int
    stale: int
    excluded: int
    unobserved: int
    reasons: dict[Label, int]


class Discovery(Contract):
    stamp: Clock
    groups: dict[
        Literal["gainers", "losers", "volatility", "anomalies", "liquidity"], list[Key]
    ]
    eligible: list[Key] = Field(max_length=50000)
    monitored: list[Key] = Field(max_length=100)


class Catalyst(Contract):
    source: Label
    identity: Digest
    version: Digest
    published: Clock
    seen: Clock
    scheduled: Clock | None
    kind: Literal["macro", "announcement", "news"]
    symbols: list[Label] = Field(max_length=32)
    title: str = Field(min_length=1, max_length=320)


class Calendar(Contract):
    as_of: Clock
    events: list[Catalyst] = Field(max_length=20)


class Frame(Contract):
    catalysts: Calendar | None = Field(default=None, exclude_if=lambda v: v is None)
    discovery: Discovery | None = None
    version: Literal["arm-a-002/v1"] = Field(alias="schema")
    as_of: Clock
    inventory: dict[Category, Label]
    groups: dict[Label, Counts]
    rows: list[Listing] = Field(max_length=50000)

    @model_validator(mode="after")
    def reconcile(self) -> Self:
        if set(self.inventory) != {"linear", "inverse", "spot", "option"}:
            raise ValueError("Missing category")
        if self.catalysts:
            if not 0 <= self.as_of - self.catalysts.as_of <= 180000 or any(
                not x.published <= x.seen <= self.catalysts.as_of
                for x in self.catalysts.events
            ):
                raise ValueError("Invalid catalyst timing")
        seen = set()
        for row in self.rows:
            if (
                row.listing_id in seen
                or row.listing_id != row.instrument_id
                or row.listing_id != f"bybit:{row.category}:{row.symbol}"
                or row.available_at > self.as_of
                or row.product not in self.groups
            ):
                raise ValueError("Identity mismatch")
            seen.add(row.listing_id)
            tape = row.liquidations
            if tape and (
                row.stream != "subscribed"
                or tape.at_ms > self.as_of
                or not 0 <= tape.at_ms - tape.from_ms <= 60000
            ):
                raise ValueError("Invalid liquidation sample")
            if row.research and (
                row.product != "linear_usdt_perpetual"
                or row.stream != "subscribed"
                or not row.quote
                or not row.quote.receive_time <= row.research.at <= self.as_of
            ):
                raise ValueError("Invalid research cutoff")
            if row.state != "fresh":
                continue
            quote = row.quote
            fields = {"bid", "ask", "bid_size", "ask_size", "spread"}
            if row.category == "linear":
                fields.update({"markPrice", "indexPrice", "lastPrice", "fundingRate"})
            if (
                self.inventory[row.category] != "ok"
                or row.status != "Trading"
                or (row.category, row.product)
                not in {("linear", "linear_usdt_perpetual"), ("spot", "spot")}
                or row.stream not in {"subscribed", "off"}
                or not quote
                or not quote.exchange_time <= quote.receive_time <= self.as_of
                or self.as_of - quote.exchange_time > 15000
                or not fields.issubset(quote.view)
            ):
                raise ValueError("Inconsistent fresh listing")
        d = self.discovery
        if d:
            valid = {
                row.listing_id
                for row in self.rows
                if row.product == "linear_usdt_perpetual"
                and row.status == "Trading"
                and row.category == "linear"
            }
            eligible = set(d.eligible)
            if not (
                0 <= self.as_of - d.stamp <= 15000
                and self.inventory["linear"] == "ok"
                and len(d.groups) == 5
                and len(eligible) == len(d.eligible)
                and eligible <= valid
                and d.monitored == d.eligible[:100]
                and all(
                    len(set(group)) == len(group) <= 20 and set(group) <= eligible
                    for group in d.groups.values()
                )
            ):
                raise ValueError("Invalid discovery snapshot")
        return self


def verify_frame(payload: QuantitativeReceiptCreate):
    key = read_secret(os.getenv("ARM_A_SIGNING_KEY_FILE"))
    receipt = payload.receipt
    if (
        not key
        or len(key.encode()) < 32
        or receipt.source_commit != os.getenv("ARM_A_BULLETPROOF_COMMIT")
        or receipt.producer_version != "1.0.0"
        or not payload.signature
        or not hmac.compare_digest(
            payload.signature,
            hmac.digest(key.encode(), receipt.receipt_digest.encode(), "sha256").hex(),
        )
    ):
        raise ValueError("Untrusted producer")
    return Frame.model_validate(receipt.result)


class Watch(Contract):
    eligible_listings: tuple[Key, ...] | None = Field(default=None, max_length=2048)
    follow: bool = False
    mandate: Digest
    positions: tuple[Key, ...] = Field(max_length=200)
    nominations: tuple[Key, ...] = Field(default=(), max_length=20)
    priorities: tuple[Key, ...] = Field(default=(), max_length=20)
    view: Literal["summary", "bars", "depth", "funding", "all"] = "summary"
    horizon_ms: int = Field(strict=True, gt=0, le=86400000)


class Decision(Contract):
    wake: Digest
