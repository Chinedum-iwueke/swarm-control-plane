from fractions import Fraction

import arm_risk_methods as m
import arm_risk_references as refs
import pytest

ROWS = [[0, -100, 20], [1, -40, 8], [2, 0, 0], [3, 60, -12]]
ARGS = {
    "loss_cents": 3200,
    "collateral_cents": 100000,
    "leverage": 1,
    "shocks_bps": [500, 13000],
    "cost_bps": 33,
    "confidence_bps": 6250,
    "block": 2,
    "seed": 42,
}


def test_tail_fraction_and_short_shock():
    report = m.study(ROWS, **ARGS)
    assert report["es_bps"] == "80"
    assert report["correlation_ppm"] == -1000000
    assert report["capacity_cents"] == 2455
    assert Fraction(2455 * 13033, 10000) <= 3200 < Fraction(2456 * 13033, 10000)
    assert report["scenarios"][-1]["loss_cents"] == 3200
    assert report["order_rights"] is False


def test_margin_rounding_dependence_and_bootstrap():
    report = m.study(ROWS, **(ARGS | {"collateral_cents": 43, "leverage": 3}))
    assert report["capacity_cents"] == 129
    assert report["scenarios"][0]["initial_margin_cents"] == 43
    assert m.dependence([1, 1], [1, 2]) is None
    assert m.bootstrap([3] * 10, 2, 55) == ["3", "3"]
    assert (
        m.study(ROWS, **ARGS)["mean_interval_bps"]
        == m.study(ROWS, **ARGS)["mean_interval_bps"]
    )
    assert m.study(ROWS, **(ARGS | {"loss_cents": 0}))["capacity_cents"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"block": 3},
        {"seed": True},
        {"confidence_bps": 9750},
        {"shocks_bps": [100, 100]},
        {"leverage": 0},
        {"cost_bps": -1},
    ],
)
def test_domains(bad):
    with pytest.raises(ValueError):
        m.study(ROWS, **(ARGS | bad))


def test_time_and_data_integrity():
    for rows in (ROWS[::-1], ROWS + ROWS, [[0, float("nan"), 3], *ROWS[1:]]):
        with pytest.raises(ValueError):
            m.study(rows, **ARGS)


@pytest.mark.parametrize("topic", refs.CARDS)
def test_citations(topic):
    card = refs.lookup(topic, "2026-12-30")
    refs.verify(card, "2026-12-30")
    assert callable(getattr(m, card["method"]))
    with pytest.raises(ValueError):
        refs.verify(card | {"source": "changed"}, "2026-12-30")
    for stamp in ("2010-01-01", refs.REVIEW_BY):
        with pytest.raises(ValueError):
            refs.verify(card, stamp)


def test_margin_and_drawdown():
    # Published 0.5 BTC at 50,000 USDT, 10x, 0.055% with mark held at entry.
    assert m.margin_with_close(2500000, 10, 550, "long") == 251238
    assert m.margin_with_close(2500000, 10, 550, "short") == 251513
    assert m.drawdown_bps([1000, -1000, -1000, 3000]) == 1900
    assert m.drawdown_bps([0, -10000, 1000]) == 10000
    assert m.portfolio([[0, -300, 100], [1, -100, -100]], 5000) == {
        "loss_count": 2,
        "worst_bps": -100,
        "drawdown_bps": 199,
    }
    with pytest.raises(ValueError):
        m.margin_with_close(100, 0, 1, "short")
