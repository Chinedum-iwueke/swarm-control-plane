import pytest
from app.services import arm_risk_forward as f

T = 600000


def row(t):
    return dict(
        start=t,
        end=t + 59999,
        exchange=t + 60001,
        received=t + 60300,
        symbol="BTCUSDT",
        prices=["100", "101", "98", "101"],
    )


def test_precommit_horizon_and_failed_call():
    history = [row(t) for t in range(T - 240000, T - 60000, 60000)]
    context = f.inputs(history, T)
    with pytest.raises(ValueError):
        f.inputs(history[1:] + [row(T - 60000)], T)
    plan = f.PLAN | dict(start=T)
    answer = dict(loss_bp=200, method="fixed")
    f.validate_answer(context, answer)
    for bad in (True, -1, 10001):
        with pytest.raises(ValueError):
            f.validate_answer(context, answer | dict(loss_bp=bad))
    rec = dict(target=T, locked=T - 5000, context=context, answer=answer)
    bars = {str(t): row(t) for t in (T, T + 60000)}
    report = f.summarize(
        plan, {T: rec, T + 60000: rec | dict(target=T + 60000, answer=None)}, bars
    )
    assert (
        report["calibration"]["coverage"] == 1 and report["calibration"]["mae_bp"] == 0
    )
    assert report["arms"]["guided"]["mean_net_bp"] == 10.625
    assert report["arms"]["guided"]["cash"] == 1 and report["locked_answers"] == 1
    assert report["rows"][-1]["status"] == "missing_outcome"
    assert not report["orders"]
    with pytest.raises(ValueError):
        f.summarize(plan, {T: rec | dict(locked=T)}, bars)
    report = f.summarize(
        plan, {T: rec | dict(answer=answer | dict(loss_bp=5000))}, bars
    )
    assert (
        report["rows"][0]["status"] == "veto" and report["arms"]["guided"]["cash"] == 1
    )


def test_bad_quote():
    with pytest.raises(ValueError):
        f.bar(row(T) | dict(prices=["1", "1", "2", "1"]), T)
    with pytest.raises(ValueError):
        f.bar(row(T) | dict(exchange=T), T)
