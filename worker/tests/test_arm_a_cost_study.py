"""Offline diagnostic tests. No provider invocation or execution."""

from decimal import Decimal as D

import pytest

pytest.importorskip("bt.institutional.arm_a_risk")
from arm_a_cost_study import BOUND, matched, summarize


def test_forward_returns_preclude_past_bars_and_gaps():
    prices = {i: D(i + 99) for i in range(18)}
    assert matched(prices, 60000, "long")[2] == 200
    assert matched(prices, 61000, "short")[15] == -1500
    del prices[9]
    assert matched(prices, 61000, "short") is None
    with pytest.raises(ValueError):
        matched(prices, 61000, "other")


def test_both_fees_and_no_credit_for_breakeven():
    row = {
        "sequence": 1,
        "friction": D(3),
        "bound": D(14),
        "moves": {2: D(15), 5: D(14), 10: D(-16), 15: D(30)},
    }
    result = summarize([row, row | {"sequence": 2, "bound": None, "moves": None}])
    assert result["excluded_sequences"] == [2]
    assert result["forecast_ceiling_above_cost"] == {"10": 0, "5.5": 0, "0": 1}
    grid = result["sensitivity"]
    assert grid[2]["10"]["above_cost"] == 0
    assert grid[2]["5.5"]["above_cost"] == 1
    assert grid[5]["5.5"]["above_cost"] == 0
    assert grid[10]["5.5"]["either_direction"] == 1
    assert grid[10]["5.5"]["above_cost"] == 0


def test_no_parsing_costs_or_past_moves_as_forecasts():
    assert (
        BOUND.search(
            "forecast upside reaches only 11.20 basis points against 20 basis points"
        ).group(1)
        == "11.20"
    )
    assert not BOUND.search("sampled decline of 13 basis points below 20 basis points")
