import importlib.util
import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.routes import arm_a, arm_a_decisions
from app.core.security import require_orchestrator
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
from app.services.quantitative_receipt import register_receipt
from tests import test_arm_a
from tests.test_arm_a import START

engine = test_arm_a.engine
client_fixture = pytest.fixture(name="client")(test_arm_a.client.__wrapped__)
coverage_fixture = pytest.fixture(name="coverage_db")(
    test_arm_a.coverage_db.__wrapped__
)

NOW = int(START.timestamp() * 1000)
LISTING = "bybit:linear:BTCUSDT"
KEY = b"d" * 40
ANSWER = {
    "action": "abstain",
    "listing": LISTING,
    "target_signed_cents": 0,
    "cancel_order": None,
    "expires_ms": None,
    "forecast": "The midpoint will remain inside the current spread",
    "horizon_ms": 900,
    "assumptions": "Displayed sizes persist through the next update",
    "evidence_field": "ask_size",
    "evidence_value": "4",
    "contrary_field": "bid_size",
    "contrary_value": "2",
    "strongest_objection": "Only bid_size 2 supports the lower quote and may vanish",
    "alternative_explanation": "The larger offer may reflect inventory rotation",
    "opportunity": "short",
    "opportunity_case": "A short could benefit from ask_size 4 suppressing upside",
    "why_now": "The short would pay more spread than the predicted move",
    "invalidation": "Reconsider if bid_size falls below one unit",
    "expected_cost_usdt_cents": 1,
    "uncertainty": "Queue cancellations cannot be estimated from one snapshot",
    "exit_trigger": "Close on reversal of displayed imbalance",
    "review_trigger": "Review when the next quote arrives",
}


def test_evidence_and_actions():
    from app.api.routes.arm_a_decisions import grounded
    from app.schemas.arm_a_decision import Answer

    c = {
        "horizon_ms": 900,
        "deadline_ms": NOW + 900,
        "market": [{"listing": LISTING, "view": {"ask_size": "4", "bid_size": "2"}}],
        "terms": {"max_exposure_usdt_cents": 100},
        "account": {
            "positions": {},
            "orders": [],
            "remaining_exposure_cents": 50,
            "remaining_total_loss_cents": 10,
            "remaining_daily_loss_cents": 10,
        },
    }

    def valid(**changes):
        return grounded(Answer(**(ANSWER | changes)), c, NOW)

    assert valid()
    assert not valid(strongest_objection="There are many different risks to consider")
    assert not valid(opportunity_case="There is no reason to act right now")
    assert not valid(why_now="Wait until more data is available")
    assert not valid(contrary_value="3")
    assert not valid(horizon_ms=901)
    expiry = NOW + 700
    assert valid(action="enter", target_signed_cents=-40, expires_ms=expiry)
    assert not valid(action="enter", target_signed_cents=60, expires_ms=expiry)
    assert not valid(action="enter", target_signed_cents=30, expires_ms=NOW)
    c["account"]["positions"][LISTING] = 30
    assert valid(action="hold", target_signed_cents=30)
    assert valid(action="resize", target_signed_cents=10, expires_ms=expiry)
    assert valid(action="exit", expires_ms=expiry)
    order = str(uuid4())
    assert not valid(
        action="cancel", target_signed_cents=30, cancel_order=order, expires_ms=expiry
    )
    c["account"]["orders"] = [{"id": order, "listing": LISTING}]
    assert valid(
        action="cancel", target_signed_cents=30, cancel_order=order, expires_ms=expiry
    )


@pytest.mark.skipif(
    not os.getenv("ARM_A_RISK_REPLAY"), reason="Requires signed derivatives replay"
)
@pytest.mark.parametrize(
    "case", ["accepted", "enter", "late", "missing", "circuit", "interrupted"]
)
def test_vm1_to_vm2(coverage_db, client, monkeypatch, tmp_path, case):
    root = Path(__file__).parents[1]
    for path in ("src", "scripts"):
        monkeypatch.syspath_prepend(str(root.parent / "worker" / path))
    import arm_a_decide as worker

    def migrate(name):
        spec = importlib.util.spec_from_file_location(
            "revision", next((root / "alembic/versions").glob(name + "*.py"))
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    outbox = migrate("b6a482ef0901")
    outbox.SOURCES = {}
    risk_migration = migrate("ae003ace0003")
    decisions = migrate("ae005ace0005")
    with (
        coverage_db.begin() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        outbox.upgrade()
        risk_migration.upgrade()
        decisions.upgrade()
    try:
        client.app.include_router(arm_a_decisions.router)
        client.app.include_router(arm_a.projection_router)
        client.app.dependency_overrides[require_orchestrator] = lambda: None
        bundle = json.loads(Path(os.environ["ARM_A_RISK_REPLAY"]).read_text())
        for name, value in (
            ("ARM_A_SIGNING_KEY_FILE", "feed" * 12),
            ("ARM_A_DECISION_KEY_FILE", KEY.decode()),
            ("ARM_A_PROJECTION_TOKEN_FILE", "p" * 32),
        ):
            file = tmp_path / name
            file.write_text(value)
            monkeypatch.setenv(name, str(file))
        for name, value in {
            "ARM_A_BULLETPROOF_COMMIT": bundle["frame"]["receipt"]["source_commit"],
            "ARM_A_CALL_CEILING_CENTS": "10",
            "SWARM_CODEX_MODEL": "offline",
            "SWARM_AGENT_TOKEN": "test",
            "SWARM_API_URL": "https://test.invalid",
            "SWARM_OPENAI_BILLING_LANE": "subscription",
        }.items():
            monkeypatch.setenv(name, value)
        with Session(coverage_db) as db:
            register_receipt(
                db, QuantitativeReceiptCreate(**bundle["frame"], registered_by="test")
            )
            db.commit()
        agent = client.post(
            "/v1/arm-a/roster", json=bundle["contract"]["registration"]
        ).json()
        ident = agent["agent_id"]
        base = "/v1/arm-a/" + ident
        terms = bundle["contract"]["terms"] | {
            "tools": ["own_journal", "snapshot", "own_account"],
            "model": "codex",
        }
        proposal = client.post(base + "/preview", json=terms).json()
        assert client.post(base + "/confirm", json=proposal).status_code == 201, (
            proposal
        )
        review = client.post(
            base + "/attention",
            json={
                "positions": [],
                "mandate": proposal["digest"],
                "horizon_ms": 900,
                "view": "all",
            },
        ).json()
        risk = terms["paper_risk"]
        account = {
            "mandate": proposal["digest"],
            "wake": review["wake"],
            "session_id": agent["session_id"],
            "episode_id": str(uuid4()),
            "environment": risk["environment"],
            "portfolio": risk["portfolio"],
            "as_of_ms": NOW,
            "reconciled": True,
            "equity_cents": 10000,
            "positions": {},
            "orders": [],
            "rules": {
                LISTING: {
                    "tick_nanos": 100000,
                    "lot_nanos": 1000,
                    "minimum_cents": 500,
                    "taker_fee_ppm": 550,
                }
            },
            "remaining_exposure_cents": 10000,
            "remaining_daily_loss_cents": 2000,
            "remaining_total_loss_cents": 3000,
        }
        for key, changes, code in [
            (b"other", {}, 403),
            (KEY, {"as_of_ms": NOW + 1}, 409),
            (KEY, {"session_id": str(uuid4())}, 409),
            (KEY, {"reconciled": False}, 409),
        ]:
            assert (
                client.post(
                    base + "/session/reserve",
                    **worker.envelope(ident, "reserve", account | changes, key),
                ).status_code
                == code
            )
        monkeypatch.setenv(
            "ARM_A_AUTHORITY_KEY_FILE", str(tmp_path / "ARM_A_SIGNING_KEY_FILE")
        )
        assert client.get(base + "/paper-risk/input").status_code == 409
        calls = []
        expected = (
            ANSWER
            if case != "enter"
            else ANSWER
            | {
                "action": "enter",
                "target_signed_cents": -600,
                "expires_ms": NOW + 800,
                "why_now": "The short benefits from downward pressure on bids",
                "forecast": "Bid depth will decrease before the next review",
            }
        )

        async def permit():
            return case != "circuit"

        def fake(context, timeout, schema, prompt):
            assert context["remaining_cost_cents"] == 0 and context["prior"] == []
            assert "strongest_objection" in schema["required"] and "untrusted" in prompt
            calls.append(timeout)
            if case == "accepted":
                with coverage_db.begin() as conn:
                    conn.execute(
                        text(
                            "ALTER TABLE mission_control_outbox ADD CONSTRAINT outage CHECK(source <> 'arm_a_decision_events') NOT VALID"
                        )
                    )
            if case == "interrupted":
                raise KeyboardInterrupt()
            if case == "late":
                monkeypatch.setattr(
                    arm_a, "now_utc", lambda: START + timedelta(seconds=1)
                )
            if case == "missing":
                return ANSWER | {"strongest_objection": None}
            return expected

        monkeypatch.setattr(worker, "structured_call", fake)
        monkeypatch.setattr(worker, "model_call_allowed", permit)
        monkeypatch.setattr(worker, "now_ms", lambda: NOW)

        def run():
            return worker.run(client, tmp_path, ident, account, KEY)

        if case == "interrupted":
            with pytest.raises(KeyboardInterrupt):
                run()
        if case == "accepted":
            with pytest.raises(DBAPIError):
                run()
            assert len(client.get(base + "/journal").json()) == 1
            with coverage_db.begin() as conn:
                conn.execute(
                    text("ALTER TABLE mission_control_outbox DROP CONSTRAINT outage")
                )
        record = run()
        assert record == run()
        with pytest.raises(ValueError, match="already delivered"):
            worker.run(client, tmp_path / "replacement", ident, account, KEY)
        assert len(calls) == int(case != "circuit")
        assert (
            record["status"]
            == {
                "accepted": "journaled",
                "enter": "journaled",
                "late": "expired",
                "missing": "invalid",
                "circuit": "capacity",
                "interrupted": "interrupted",
            }[case]
        )
        assert record["answer"] == (expected if case in {"accepted", "enter"} else None)
        grant = client.get(
            base + "/paper-risk/input", params={"decision_id": record["event_id"]}
        )
        if case == "enter":
            assert (
                grant.json()["intent_id"] == record["intent_id"]
                and not grant.json()["dispatch_authority"]
            )
        else:
            assert grant.status_code == 409
        visible = client.get(
            "/v1/arm-a/projection", headers={"X-Arm-Projection": "p" * 32}
        ).json()["decision"]
        assert visible["status"] == record["status"] and ident not in json.dumps(
            visible
        )
        packet = worker.envelope(
            ident,
            "finish",
            {
                "reservation": record["parent_event_id"],
                "context_digest": worker.digest({}),
                "answer": None,
                "outcome": "failed",
                "observed_ms": NOW,
            },
            KEY,
        )
        assert client.post(base + "/session/finish", **packet).status_code == 409
        protection = {
            "event_id": str(uuid4()),
            "episode_id": account["episode_id"],
            "mandate": account["mandate"],
            "observed_ms": NOW,
            "listing": LISTING,
            "rule": "margin",
            "action": "freeze",
            "measured": 200,
            "threshold": 500,
            "units": "usdt_cents",
            "evidence": "a" * 64,
        }
        file = worker.buffer_protection(tmp_path, ident, protection, KEY)
        assert worker.flush(client, ident, file) == worker.flush(client, ident, file)
        rows = client.get(base + "/journal").json()
        assert [r["sequence"] for r in rows] == [1, 2, 3]
        with coverage_db.begin() as conn:
            assert set(
                conn.scalars(text("select source_event_id from mission_control_outbox"))
            ) == {r["event_id"] for r in rows}
        with pytest.raises(DBAPIError), coverage_db.begin() as conn:
            conn.execute(text("DELETE FROM arm_a_decision_events"))
    finally:
        with (
            coverage_db.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            decisions.downgrade()
            risk_migration.downgrade()
            outbox.downgrade()
