from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as Obj
from uuid import uuid4
from copy import deepcopy
import pytest
from fastapi import HTTPException
from app.services.arm_a_campaign import protocol, ROLES
from app.schemas.arm_a import ObservationPolicy, Challenge, Positions, DecisionTiming


def six():
    slots = {}
    start = datetime(2027, 1, 2, tzinfo=timezone.utc)
    for i, name in enumerate(ROLES, 1):
        c = (
            Challenge(sample_bps=5000, timeout_ms=15000, extra_cost_cents=100)
            if i in (2, 4)
            else None
        )
        exp = Obj(
            paced=True,
            positions=Positions(),
            observation=ObservationPolicy(
                extra_wakes=10, move_bp=50, cooldown_seconds=90
            ),
            timing=DecisionTiming(
                reasoning_seconds=60,
                horizon_seconds=900,
                execution_ms=5000,
                max_drift_bps=10,
            ),
            campaign="1" * 64,
            cohort=name,
            challenge=c,
            policy=Obj(allocation_bps=300) if i in (3, 4) else None,
            source_commit="f" * 40,
            latency_ms=250,
            impact_bps=1,
            flat_scan_seconds=180,
        )

        def capture(mode):
            return {
                "paper_risk": {"portfolio": None, "candidate": None, "exam": None},
                "experiment": {"policy": None, "challenge": None},
            }

        t = Obj(
            experiment=exp,
            start=start,
            end=start + timedelta(days=30),
            reporting_timezone="UTC",
            model_version="a",
            bybit_linear_perpetual=["ETHUSDT"],
            paper_risk=Obj(portfolio=uuid4(), environment="a" * 64),
            max_calls=10000,
            max_cost_usd_cents=500000,
            review_seconds=15,
            max_quote_age_ms=5000,
            model_dump=capture,
        )
        slots[i] = Obj(
            agent_id=uuid4(),
            registration=Obj(slot=i, virtual_usdt_cents=100000 if i != 6 else 500000),
            terms=t,
            continuation=None,
            digest=lambda i=i: str(i) * 64,
        )
    return slots


def test_matched_and_cash():
    books = six()
    p = protocol(books)
    assert not p["order_rights"] and p["slots"]["6"]["capital_cents"] == 500000
    del books[3], books[4]
    with pytest.raises(HTTPException):
        protocol(books)
    assert (
        protocol(books, {"3": {"mandate": None}, "4": {"mandate": None}})["slots"]["4"][
            "mandate"
        ]
        is None
    )


def test_refuse_unequal_and_foreign():
    for key, value in (
        ("max_calls", 123),
        ("reporting_timezone", "Europe/London"),
        ("max_quote_age_ms", 10),
    ):
        books = deepcopy(six())
        setattr(books[6].terms, key, value)
        with pytest.raises(HTTPException):
            protocol(books)
    books = six()
    books[2].terms.paper_risk.portfolio = books[1].terms.paper_risk.portfolio
    with pytest.raises(HTTPException):
        protocol(books)
