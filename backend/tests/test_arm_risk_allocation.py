from app.services import arm_risk_selection as exam
from app.services.arm_risk_allocation import validate
import pytest


def test_selection():
    for _ in range(12):
        forms, key = exam.generate()
        assert len(forms) == 6
        assert exam.grade(key, key)["passed"]
        wrong = {k: dict(v) for k, v in key.items()}
        next(iter(wrong.values()))["value"] += 1
        assert not exam.grade(wrong, key)["passed"]


def test_vm2_independent_checks():
    from bt.institutional.arm_risk_allocation import compare

    case = fixture()
    data = dict(
        inputs=case,
        report=compare(case),
        choice=dict(selected="equal", alternative="cash"),
    )
    validate(data, 120000)
    for key in ["cost_bp", "stress_bp", "mean_double_cost_bp", "mean_net_bp"]:
        rec = data["report"]["methods"]["equal"]
        rec[key] += 1
        with pytest.raises(ValueError):
            validate(data, 120000)
        rec[key] -= 1
    data["report"]["methods"]["equal"]["lots"][1] = 1
    with pytest.raises(ValueError):
        validate(data, 120000)


def fixture():
    return dict(
        legs=[
            dict(
                symbol=s,
                cluster="market",
                beta_bp={"index": 10000},
                side=side,
                lot_cents=10,
                min_lots=1,
                max_lots=40000,
                initial_bp=5000,
                maintenance_bp=1000,
                roundtrip_bp=4,
                gap_bp=500,
                current_lots=0,
            )
            for s, side in zip(["A", "B"], [1, -1])
        ],
        cutoff_ms=120000,
        interval_ms=1000,
        source="1" * 64,
        equity_cents=100000,
        gross_bp=10000,
        target_bp=20,
        loss_bp=550,
        rows=[
            dict(
                end_ms=i * 1000,
                available_ms=i * 1000,
                bp=[30 * (-1) ** i, 60 * (-1) ** (i // 2)],
            )
            for i in range(1, 121)
        ],
    )
