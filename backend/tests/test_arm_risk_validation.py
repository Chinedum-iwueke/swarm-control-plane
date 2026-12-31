from app.api.routes.arm_risk_validation import diagnostics


def test_drift_requires_adequate_sample_except_breaches():
    def sample(n, hits, breaches=0):
        return dict(
            calibration={"n": n, "coverage": hits / n},
            expected=n,
            arms={"guided": {"adverse_breaches": breaches}},
        )

    assert not diagnostics([sample(6, 5)])["repeat_exam"]
    assert diagnostics([sample(6, 6, 1)])["repeat_exam"]
    assert diagnostics([sample(6, 4)] * 5)["repeat_exam"]
    assert not diagnostics([sample(30, 24)])["repeat_exam"]
    assert diagnostics([dict(calibration=None, expected=6, arms={})])["flags"] == [
        "limited calibration evidence",
        "incomplete observations",
    ]
