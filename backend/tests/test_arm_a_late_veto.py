from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from app.api.routes import arm_a_pilot
from app.services import arm_a_risk as risk


def test_late_denial_only_for_original_grant(tmp_path, monkeypatch):
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "control.sqlite"))
    monkeypatch.setattr(risk, "arm_a_clock_ms", lambda: 9000)
    terms = NS(experiment=NS(timing=NS(execution_ms=5000)))
    event = NS(kind="finish", record={"finished_ms": 1000})
    db = NS(get=lambda model, key: event)
    result = NS(
        status="veto",
        observed_ms=6666,
        expires_ms=6666,
        agent_id=uuid4(),
        parent=uuid4(),
        intent_id=uuid4(),
        episode=uuid4(),
        mandate="a" * 64,
        frame="b" * 64,
        listing_id="bybit:linear:ICNTUSDT",
    )
    frame = NS(as_of=2441)

    def parent(db, agent, parent, mandate, receipt, at):
        if not 1000 < at < 6000:
            raise ValueError("expired")
        return {
            "intent_id": str(result.intent_id),
            "episode_id": str(result.episode),
            "answer": {"listing": result.listing_id, "expires_ms": 10000},
            "execution_deadline_ms": 6000,
        }

    monkeypatch.setattr(risk, "decision_parent", parent)
    with pytest.raises(ValueError, match="Unbound"):
        risk.risk_parent(db, result, frame, terms)
    with arm_a_pilot.store() as con:
        con.execute(
            "INSERT INTO grants VALUES (?,?)", (str(result.parent), result.frame)
        )
    assert risk.risk_parent(db, result, frame, terms)["execution_deadline_ms"] == 6000
    for change in (
        {"status": "reserved"},
        {"frame": "c" * 64},
        {"expires_ms": 6667},
        {"observed_ms": 9999, "expires_ms": 9999},
        {"episode": uuid4()},
        {"intent_id": uuid4()},
        {"listing_id": "other"},
    ):
        with pytest.raises(ValueError):
            risk.risk_parent(db, NS(**(vars(result) | change)), frame, terms)
    with pytest.raises(ValueError):
        risk.risk_parent(db, result, NS(as_of=6001), terms)
