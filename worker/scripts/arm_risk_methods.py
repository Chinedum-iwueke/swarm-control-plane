"""VM1 Q02A. Offline research on chronological paired net basis-point returns."""

from decimal import Decimal, localcontext
from fractions import Fraction
from math import ceil
from random import Random


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("integer outside method domain")
    return value


def tail_loss(returns, confidence_bps):
    """Empirical expected shortfall, splitting the boundary observation exactly."""
    mass = len(returns) * (10000 - integer(confidence_bps, 5000, 9999))
    if mass < 10000:
        raise ValueError("less than one tail observation")
    whole, remainder = divmod(mass, 10000)
    ordered = sorted(returns)
    return Fraction(-10000 * sum(ordered[:whole]) - remainder * ordered[whole], mass)


def dependence(x, y):
    n = len(x)

    def spread(a):
        return n * sum(v * v for v in a) - sum(a) ** 2

    product = spread(x) * spread(y)
    if not product:
        return None
    cross = n * sum(a * b for a, b in zip(x, y, strict=True)) - sum(x) * sum(y)
    with localcontext() as ctx:
        ctx.prec = 40
        return int(Decimal(cross) * 1000000 / Decimal(product).sqrt())


def bootstrap(x, block, seed):
    """Fixed circular blocks, 200 draws, nearest-rank interval on mean return."""
    n = len(x)
    integer(block, 1, n // 2)
    rng = Random(integer(seed, 0, 2**32 - 1))
    means = []
    for _ in range(200):
        sample = []
        while len(sample) < n:
            i = rng.randrange(n)
            sample.extend((x + x)[i : i + block] if i + block > n else x[i : i + block])
        means.append(Fraction(sum(sample[:n]), n))
    means.sort()
    return [str(means[9]), str(means[189])]


def study(
    rows,
    *,
    loss_cents,
    collateral_cents,
    leverage,
    shocks_bps,
    cost_bps,
    confidence_bps,
    block,
    seed,
):
    """One linear USDT notional. Shock is adverse magnitude, including shorts."""
    if not isinstance(rows, (list, tuple)) or not 2 <= len(rows) <= 10000:
        raise ValueError("invalid paired history")
    prior = -1
    x, y = [], []
    for stamp, a, b in rows:
        prior = integer(stamp, prior + 1, 2**63 - 1)
        x.append(integer(a, -1000000, 1000000))
        y.append(integer(b, -1000000, 1000000))
    integer(loss_cents, 0, 10**12)
    integer(collateral_cents, 0, 10**12)
    integer(leverage, 1, 100)
    integer(cost_bps, 0, 10000)
    if not isinstance(shocks_bps, list) or not 2 <= len(shocks_bps) <= 32:
        raise ValueError("sensitivity requires 2 to 32 scenarios")
    shocks = [integer(s, 1, 1000000) for s in shocks_bps]
    if shocks != sorted(set(shocks)):
        raise ValueError("use distinct increasing shocks")
    tail = tail_loss(x, confidence_bps)
    cases = []
    for shock in shocks:
        # Historical returns already include costs. Charge scenario costs once.
        rate = max(tail, shock + cost_bps)
        size = min(collateral_cents * leverage, int(loss_cents * 10000 // rate))
        cases.append(
            {
                "shock_bps": shock,
                "notional_cents": size,
                "loss_cents": ceil(Fraction(size, 10000) * rate),
                "initial_margin_cents": ceil(Fraction(size, leverage)),
            }
        )
    return {
        "order_rights": False,
        "observations": len(x),
        "mean_bps": str(Fraction(sum(x), len(x))),
        "es_bps": str(tail),
        "correlation_ppm": dependence(x, y),
        "seed": seed,
        "block": block,
        "mean_interval_bps": bootstrap(x, block, seed),
        "scenarios": cases,
        "capacity_cents": cases[-1]["notional_cents"],
    }


def margin_with_close(notional, leverage, fee_ppm, side):
    """Linear mark equals entry. Round the combined margin up once in cents."""
    integer(notional, 0, 10**14)
    integer(leverage, 1, 100)
    integer(fee_ppm, 0, 1000000)
    if side not in ("long", "short"):
        raise ValueError("unknown side")
    factor = 1 + Fraction(1 if side == "short" else -1, leverage)
    fee = notional * factor * fee_ppm / 1000000
    return ceil(Fraction(notional, leverage) + fee)


def drawdown_bps(returns):
    """Conservative ceiling of compounded peak-to-trough drawdown."""
    if not 1 <= len(returns) <= 10000:
        raise ValueError("invalid path")
    peak = wealth = Fraction(1)
    worst = Fraction(0)
    for r in returns:
        wealth *= Fraction(10000 + integer(r, -10000, 1000000), 10000)
        peak = max(peak, wealth)
        worst = max(worst, 1 - wealth / peak)
    return ceil(10000 * worst)


def portfolio(rows, weight_bps):
    """Constant weight, rebalanced per observation, no incremental fees."""
    integer(weight_bps, 0, 10000)
    if not 2 <= len(rows) <= 10000:
        raise ValueError("invalid sample")
    net = []
    last = -1
    for stamp, a, b in rows:
        last = integer(stamp, last + 1, 2**63 - 1)
        net.append(
            (
                integer(a, -10000, 1000000) * weight_bps
                + integer(b, -10000, 1000000) * (10000 - weight_bps)
            )
            // 10000
        )
    return {
        "drawdown_bps": drawdown_bps(net),
        "worst_bps": min(net),
        "loss_count": sum(v < 0 for v in net),
    }
