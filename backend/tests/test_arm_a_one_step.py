from decimal import Decimal as D

import pytest
from app.api.routes import arm_risk_validation as validation
from app.schemas.arm_a import Mandate
from app.services.arm_a_daily import daily
from app.services.arm_a_onestep import DAY, OBJECTIVE, advance, block, start_ms
from fastapi import HTTPException

from tests.test_arm_a_experiment import inputs


def setup_book():
    data = inputs()
    data["registration"].update(slot=6, virtual_usdt_cents=500000)
    terms = data["terms"]
    terms.update(
        objective=OBJECTIVE,
        max_hold_seconds=30 * 86400,
        max_exposure_usdt_cents=500000,
        daily_drawdown_usdt_cents=20000,
        total_drawdown_usdt_cents=40000,
    )
    terms["paper_risk"].update(
        gross_cents=500000, net_cents=500000, cluster_cents=500000
    )
    terms["experiment"].update(
        cohort="hyro_one_step",
        competency_revision="a" * 64,
        timing={
            "execution_ms": 900,
            "reasoning_seconds": 30,
            "horizon_seconds": 90,
            "max_drift_bps": 10,
        },
    )
    return data


def test_mandate():
    data = setup_book()
    assert Mandate.model_validate(data).registration.slot == 6
    for key, val in (
        ("daily_drawdown_usdt_cents", 20100),
        ("objective", "profit"),
        ("reporting_timezone", "Europe/Berlin"),
    ):
        with pytest.raises(ValueError):
            Mandate.model_validate(data | {"terms": data["terms"] | {key: val}})
    data["registration"]["slot"] = 1
    with pytest.raises(ValueError):
        Mandate.model_validate(data)


def event(t, prev, at, qty, delta, mark, net):
    e = {
        "kind": "closed" if not qty else "filled",
        "listing": "bybit:linear:BTCUSDT",
        "decision_id": "entry",
        "observed_ms": at,
        "last_quote_ms": at,
        "quantity": str(qty),
        "fill_quantity": str(delta),
        "fill_price": str(mark),
        "entry": "250",
        "net": str(net),
        "funding": "0",
        "fee": "0",
        "realized": str(net),
        "valuation": {"mark": str(mark)},
        "event_id": str(at),
    }
    e["one_step"] = advance(t, prev, e)
    return e


def test_realized_ledger_and_closure_review():
    t = setup_book()["terms"]
    at = start_ms(t)
    events = []
    prev = None
    result = 0
    for day, change in [(0, 300), (0, -10), (1, -8), (2, 220)]:
        a = event(t, prev, at + day * DAY, 1, 1, 250, result)
        result += change
        prev = event(t, a, at + day * DAY + 1, 0, -1, 250 + change, result)
        events.extend([a, prev])
    x = prev["one_step"]
    assert x["days"] == 3 and D(x["credit"]) == 392 and x["breaches"] == []
    reviews = [
        {
            "job": {"phase": "close", "decision_id": "entry"},
            "current": None,
            "state": "late",
        }
    ]
    out = daily(
        500000,
        t,
        at + 3 * DAY,
        [{"kind": "execution", "execution": e} for e in events],
        [],
        reviews,
    )
    assert out["days"][-1]["credited"] == "200"
    assert out["days"][1]["trades"][1]["review"]["state"] == "late"
    assert len(out["days"]) == 4
    assert daily(500000, t, at + 30 * DAY)["breaches"][0]["rule"] == "inactivity"


def test_midnight_floors_and_protection():
    t = setup_book()["terms"]
    at = start_ms(t)
    first = event(t, None, at, 1, 1, 250, 0)
    midnight = event(t, first, at + DAY, 1, 0, 240, 0)
    assert D(midnight["one_step"]["floor"]) == 4790
    breach = event(t, midnight, at + DAY + 1000, 1, 0, 39, 0)
    assert breach["one_step"]["breaches"] == ["daily_loss"]
    assert event(t, breach, at + DAY + 2000, 1, 0, 249, 0)["one_step"]["breaches"] == [
        "daily_loss"
    ]
    assert event(t, first, at + DAY + 9000, 1, 0, 240, 0)["one_step"][
        "missing_midnight"
    ]
    assert block(t, first, at, 251, 5000, "BTCUSDT") == "one_step_unverified_cap"
    assert (
        block(
            t,
            {"one_step": {"last_net": "-1", "last_size": "40"}},
            at,
            80,
            5000,
            "BTCUSDT",
        )
        == "one_step_martingale_review"
    )


def test_experimental_path_still_requires_bound_current_review(monkeypatch):
    state = {
        "status": "research_only",
        "eligible": False,
        "expires": 300,
        "previous": "v",
        "grade": "q",
        "identity": "validator",
    }
    monkeypatch.setattr(validation, "state", lambda db: (state, {}))
    monkeypatch.setattr(validation.reg, "now", lambda: 100)
    authority = {
        "evidence_only": True,
        "contract": "paper",
        "controls": {"loss_bps": 1},
        "start_ms": 200,
        "end_ms": 300,
        "validation": "v",
        "qualification": "q",
        "architect": "a",
        "reviewer": "r",
    }
    validation.require(None, authority)
    for change in [
        {"evidence_only": False},
        {"validation": "old"},
        {"contract": "study"},
        {"controls": None},
        {"end_ms": 301},
    ]:
        with pytest.raises(HTTPException):
            validation.require(None, authority | change)
    for status in [
        "reject",
        "evidence changed",
        "review open",
        "drift requires fresh blind exam",
    ]:
        state.update(status=status)
        with pytest.raises(HTTPException):
            validation.require(None, authority)


def test_classification_expiry_and_known_breach():
    t = setup_book()["terms"]
    at = start_ms(t)
    info = {
        "evidence": "b" * 64,
        "observed_ms": at,
        "market_cap_usd": 100000000,
        "turnover_usd": 9000000,
        "innovation_zone": False,
    }
    t["experiment"]["classifications"] = {"BTCUSDT": info}
    assert not block(t, None, at, 300, 5000, "BTCUSDT")
    assert block(t, None, at + DAY, 300, 5000, "BTCUSDT") == "one_step_unverified_cap"
    info["innovation_zone"] = True
    assert block(t, None, at, 300, 5000, "BTCUSDT") == "one_step_low_cap"
    assert event(t, None, at, 1, 1, 300, 0)["one_step"]["breaches"] == [
        "low_cap_exposure"
    ]


def test_prevent_old_engine_grants(monkeypatch):
    from app.services.arm_a_experiment import authorize

    m = Mandate.model_validate(setup_book())
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", m.terms.experiment.source_commit)
    monkeypatch.delenv("ARM_A_ONE_STEP_COMMIT", raising=False)
    with pytest.raises(ValueError, match="simulator release"):
        authorize(m)
