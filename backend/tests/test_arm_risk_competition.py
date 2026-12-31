import importlib
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature


@pytest.fixture
def contest(tmp_path, monkeypatch):
    base = Path(__file__).parents[2]
    for path in ["worker/scripts", "backend/app/services"]:
        monkeypatch.syspath_prepend(str(base / path))
    m = importlib.import_module("arm_risk_contest")
    monkeypatch.chdir(tmp_path)
    m.init()
    m.write("peer.json", m.read("identity.json"))
    return m


def test_signed_schedule(contest, monkeypatch):
    m = contest
    archive = dict(
        instrument="BTCUSDT",
        interval="UTC day",
        parquet_sha256="f" * 64,
        bars=[
            [
                1609459200 + i * 86400,
                10000,
                10500,
                5000 if i in (25, 160, 275) else 9900,
                10000 + i,
            ]
            for i in range(1550)
        ],
    )
    for row in archive["bars"]:
        row[2] = 12000
    batch = m.freeze(archive)
    assert len({m.digest(j) for j in batch["jobs"]}) == 24
    pin = m.digest(batch)
    m.write("batch.json", m.signed(batch))

    class Answer(dict):
        usage = {"input_tokens": 1}

    def ask(ctx, shape, prompt):
        assert set(ctx) <= {"days", "menu"}
        fields = dict(method="stress") if "menu" in ctx else {}
        return Answer(
            loss_bp=500, exposure_bp=1000, regime="ordinary", recognized=False, **fields
        )

    monkeypatch.setattr(m.runner, "session", ask)
    with pytest.raises(ValueError):
        m.runner.run("0" * 64)
    m.runner.run(pin)
    result = m.grade(archive, pin)
    assert result["usage_records"] == 24 and not result["authority"]
    assert result["summary"]["stress"]["ties"] == 12
    assert result["summary"]["cash"]["costs_bp"] == 0
    with pytest.raises(FileExistsError):
        m.runner.run(pin)
    archive["bars"][-1][-1] += 1
    with pytest.raises(ValueError):
        m.grade(archive, pin)


def test_allocations(contest):
    days = [dict(low=-100, close=0) for _ in range(10)]
    w = contest.allocations(days, 2500, contest.DESIGN)
    assert w == dict(
        cash=0,
        fixed_fractional=2500,
        volatility_target=5000,
        stress=1000,
        architect=2500,
        hybrid=1000,
    )
    days[-1]["low"] = -3500
    w = contest.allocations(days, 0, contest.DESIGN)
    assert w["stress"] == 0 and max(w.values()) == 1000
    with pytest.raises(ValueError):
        contest.allocations(days, True, contest.DESIGN)


def test_untrusted_report(contest):
    from arm_risk_competition import compete

    with pytest.raises(InvalidSignature):
        compete(contest.signed({"authority": False}), {})
