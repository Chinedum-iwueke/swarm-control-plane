"""Independent arithmetic specifications. These never use the grader or model outputs."""

from decimal import ROUND_CEILING
from decimal import Decimal as D
from fractions import Fraction
from random import Random
from statistics import correlation

import arm_risk_methods as m


def test_es_integral_and_dependence():
    rng = Random(5401)
    for n in (20, 40, 80):
        for _ in range(12):
            x = [rng.randrange(-2000, 2000) for _ in range(n)]
            y = [rng.randrange(-2000, 2000) for _ in range(n)]
            # Expand each observation into equally probable sub-observations.
            losses = sorted([-v for v in x] * (10000 // n), reverse=True)
            for confidence in (5000, 8523, 9377, 9500):
                mass = 10000 - confidence
                assert m.tail_loss(x, confidence) == Fraction(sum(losses[:mass]), mass)
            assert abs(m.dependence(x, y) / 1000000 - correlation(x, y)) <= 0.000001


def test_block_draws_against_circular_indexing():
    for length in (1, 2, 4):
        x = [-99, -1, 5, 9, 100, 35, -1, -7, 21]
        rng = Random(187)
        sums = []
        for _ in range(200):
            total = 0
            for index in range(len(x)):
                if index % length == 0:
                    start = rng.randrange(len(x))
                total += x[(start + index % length) % len(x)]
            sums.append(total)
        sums.sort()
        assert m.bootstrap(x, length, 187) == [
            str(Fraction(sums[j], len(x))) for j in (9, 189)
        ]


def test_peak_loss_against_every_contiguous_period():
    rng = Random(8844)
    for _ in range(60):
        history = [rng.randint(-1250, 1250) for _ in range(14)]
        # Independent peak/trough enumeration using every interval, no peak state.
        worst = 0
        for i in range(len(history)):
            gain = 1
            for j in range(i, len(history)):
                gain *= 10000 + history[j]
                scale = 10000 ** (j - i + 1)
                worst = max(worst, 10000 - gain * 10000 // scale)
        assert m.drawdown_bps(history) == worst


def test_close_fee_and_sizing_boundaries():
    rng = Random(113)
    for _ in range(300):
        # Powers of two keep this decimal oracle exact.
        lever = rng.choice([1, 2, 4, 8, 16])
        notional = rng.randint(1, 10**8)
        fee = rng.randint(1, 5000)
        base = D(notional) / lever
        for side, close in [("short", notional + base), ("long", notional - base)]:
            expected = (base + close * fee / 1000000).to_integral_value(
                rounding=ROUND_CEILING
            )
            assert m.margin_with_close(notional, lever, fee, side) == expected


def test_capacity_by_exhaustive_cent_search():
    rng = Random(880)
    for _ in range(60):
        limit = rng.randint(1, 250)
        cash = rng.randint(1, 200)
        leverage = rng.randint(1, 5)
        shock = rng.randint(250, 14000)
        cost = rng.randint(0, 100)
        report = m.study(
            [[0, -400, 1], [1, 200, -1]],
            loss_cents=limit,
            collateral_cents=cash,
            leverage=leverage,
            shocks_bps=[100, shock],
            cost_bps=cost,
            confidence_bps=5000,
            block=1,
            seed=42,
        )
        assert report["capacity_cents"] == max(
            c
            for c in range(cash * leverage + 1)
            if c * 400 <= limit * 10000 and c * (shock + cost) <= limit * 10000
        )
