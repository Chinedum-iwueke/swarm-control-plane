import arm_risk_lab as lab
import pytest


def run(tmp_path, clock, reason):
    a = {
        "investigation": dict(seconds=5, call_cents=10, budget_cents=30, max_calls=5),
        "start_ms": 8000,
    }
    facts = dict(alternatives={"test": 1}, input_digest="a" * 64, rules_until=7000)
    return lab.run(
        a,
        {},
        100,
        None,
        facts,
        reason,
        {},
        "",
        clock,
        lab.Workspace(tmp_path, "f" * 64),
    )


def decline(ctx, shape, prompt, deadline):
    assert deadline == 5100 and ctx["calls_after_this"] == 2
    return dict.fromkeys(lab.NUMBERS, 0) | dict(
        tool="abstain",
        expression="",
        next="conclude",
        hypothesis="The edge has decayed.",
        rival="Costs are overstated.",
        finding="No robust evidence available.",
    )


def test_decline_and_reuse(tmp_path):
    choice, log = run(tmp_path, lambda: 100, decline)
    assert choice["method"] == "abstain" and log["reserved_cents"] == 10
    with pytest.raises(FileExistsError):
        run(tmp_path, lambda: 100, decline)


def test_timeout_burns_reservation(tmp_path):
    with pytest.raises(ValueError, match="timeout"):
        run(tmp_path, iter([100, 5100]).__next__, decline)
    folder = tmp_path / ("f" * 64)
    assert (folder / "1.reserved").exists() and not (folder / "1.completed").exists()


def test_workspace_access(tmp_path):
    with pytest.raises(ValueError):
        lab.Workspace(tmp_path, "../elsewhere")
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        lab.Workspace(tmp_path, "f" * 64)


def test_unsupported_experiments_force_abstention(tmp_path, monkeypatch):
    monkeypatch.setattr(lab, "history", lambda *a: {"error": "invalid_expression"})
    calls = []

    def ask(ctx, shape, prompt, deadline):
        calls.append(ctx["calls_after_this"])
        return dict.fromkeys(lab.NUMBERS, 0) | dict(
            tool="history",
            stop=1,
            expression="1/0",
            next="continue",
            hypothesis="Losses are correlated.",
            rival="Returns are independent.",
            finding="Test paired outcomes first.",
        )

    a = {
        "investigation": dict(seconds=5, call_cents=10, budget_cents=30, max_calls=8),
        "start_ms": 8000,
    }
    facts = dict(alternatives={"test": 1}, input_digest="a" * 64, rules_until=7000)
    choice, log = lab.run(
        a,
        {"history": []},
        100,
        None,
        facts,
        ask,
        {},
        "",
        lambda: 100,
        lab.Workspace(tmp_path, "f" * 64),
    )
    assert (
        calls == [2, 1]
        and choice["method"] == "abstain"
        and log["reserved_cents"] == 20
    )
