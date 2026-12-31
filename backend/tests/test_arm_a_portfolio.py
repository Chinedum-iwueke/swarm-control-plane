from uuid import uuid4
from decimal import Decimal as D

import pytest
from fastapi import HTTPException
from app.api.routes import arm_a, arm_a_console as console, arm_a_pilot as pilot
from app.schemas.arm_a import Mandate
from app.services.arm_a_portfolio import value, gate, transition, evaluation
from tests.test_arm_a_one_step import setup_book


def setup():
    data = setup_book()
    t = data["terms"]
    t["experiment"]["positions"] = {"mode": "hedge", "max_legs": 5}
    t["paper_risk"].update(
        leverage=3, gross_cents=1500000, net_cents=1500000, cluster_cents=1500000
    )
    t["max_exposure_usdt_cents"] = 1500000
    return data


def test_draft_binding_and_scope(tmp_path, monkeypatch):
    data = setup()
    m = Mandate.model_validate(data)
    one = setup_book()
    del one["terms"]["paper_risk"]["leverage"]
    assert Mandate.model_validate(one).terms.paper_risk.leverage == 1
    for change in [True, 0, 151, 2]:
        data["terms"]["paper_risk"]["leverage"] = change
        with pytest.raises(ValueError):
            Mandate.model_validate(data)
    del data["terms"]["experiment"]["positions"]
    with pytest.raises(ValueError):
        Mandate.model_validate(data)
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "state"))
    from app.schemas.arm_a import Confirmation

    def preview(agent_id, body, db):
        candidate = m.model_copy(update={"agent_id": agent_id, "terms": body})
        return Confirmation(proposal=candidate, digest=candidate.digest())

    monkeypatch.setattr(arm_a, "preview", preview)
    body = console.Preview(agent_id=m.agent_id, terms=m.terms)
    digest = console.preview(body, None)["digest"]
    request = console.LeverageApproval(**body.model_dump(), leverage=3, digest=digest)
    assert not console.leverage(request, None)["order_rights"]
    for altered in ({"leverage": 4}, {"digest": "a" * 64}, {"agent_id": uuid4()}):
        with pytest.raises(HTTPException):
            console.leverage(request.model_copy(update=altered), None)
    with pilot.store() as con:
        assert con.execute(
            "select mandate,agent,leverage from leverage_approvals"
        ).fetchall() == [(digest, str(m.agent_id), 3)]


def test_cross_margin_tier_hedge_funding_and_liquidation():
    t = setup()["terms"]
    listing = "bybit:linear:BTCUSDT"
    tier = dict(
        notional_cap="200",
        maximum_leverage="10",
        maintenance_margin_rate="0.05",
        maintenance_amount="0",
    )
    marks = {
        listing: dict(
            mark="100",
            fee="0.001",
            period=1000,
            rate="0.001",
            stamp=1000,
            category="low",
            tiers=[
                tier,
                tier
                | dict(
                    notional_cap="500",
                    maximum_leverage="2",
                    maintenance_margin_rate="0.1",
                    maintenance_amount="10",
                ),
            ],
        )
    }

    def leg(q):
        return dict(quantity=q, listing=listing, entry="90", funded_ms=0, funding="0")

    positions = {listing + "/long": leg("1"), listing + "/short": leg("-1")}
    before = dict(book=dict(legs=positions, day=0, anchor="5000"))
    event = dict(
        listing=listing,
        side="long",
        observed_ms=1000,
        fill_quantity="0",
        fill_price="0",
        quantity="1",
        entry="90",
        realized="0",
        fees="0",
    )
    book = transition(t, 5000, before, event, marks)
    assert D(book["gross"]) == 200 and D(book["net_exposure"]) == 0
    assert D(book["maintenance"]) == D("10.2")
    assert D(book["funding"]) == 0
    assert D(book["legs"][listing + "/short"]["funding"]) == D("-.1")
    assert (
        gate(t, D(5000), book | dict(equity="10.2"), {}, 1000, increase=False)
        == "liquidation"
    )
    t["experiment"]["positions"]["mode"] = "one_way"
    assert gate(t, D(5000), book, {}, 1000, increase=True) == "opposite_position"
    positions[listing + "/short"] = leg("-2")
    raised = value(positions, marks, 3)
    assert not raised["tier_ok"] and D(raised["maintenance"]) == D("20.3")
    assert gate(t, D(5000), book | raised, {}, 1000, increase=True) == "venue_tier"
    assert (
        gate(t, D(5000), book | dict(low="251"), {}, 1000, increase=True)
        == "one_step_low_cap"
    )
    assert (
        gate(t, D(5000), book | dict(unknown="51"), {}, 1000, increase=True)
        == "one_step_unverified_cap"
    )
    assert (
        gate(t, D(5000), book | dict(available="-1"), {}, 1000, increase=True)
        == "opposite_position"
    )
    t["experiment"]["positions"]["mode"] = "hedge"
    assert (
        gate(t, D(5000), book | dict(available="-1"), {}, 1000, increase=True)
        == "initial_margin"
    )
    report = evaluation(
        t,
        D(5000),
        {},
        event | dict(book=book | dict(legs={}, equity="4599")),
    )
    assert set(report["breaches"]) == {"daily_loss", "maximum_loss"}


def test_simulator_replay():
    import os, json
    from pathlib import Path
    from app.api.routes.arm_a_execution import Execution, check_transition
    from app.services.arm_a_portfolio import select_leg

    if not (source := os.getenv("ARM_A_PORTFOLIO_REPLAY")):
        pytest.skip("Supply signed-frame simulator fixture")
    data = json.loads(Path(source).read_text())
    prior = None
    for event in data["events"]:
        e = Execution.model_validate(event)
        assert (
            transition(data["terms"], data["cash"], prior, event, e.book["marks"])
            == e.book
        )
        before = select_leg(prior, e.listing, e.side) if prior else None
        check_transition(
            e, before, not prior or prior["intent_id"] != event["intent_id"]
        )
        prior = event
    assert prior["halt"] and not prior["book"]["legs"]
