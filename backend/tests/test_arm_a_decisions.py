import importlib.util
import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.api.routes import arm_a, arm_a_decisions, arm_a_execution
from app.core.security import require_orchestrator
from app.models.arm_a import Standby
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
from app.services.quantitative_receipt import register_receipt
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests import test_arm_a
from tests.arm_a_onboarding import record_pass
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
    "case",
    [
        pytest.param(
            "experimental",
            marks=pytest.mark.skipif(
                not os.getenv("ARM_A_EXPERIMENT_REPLAY"),
                reason="Requires experimental replay",
            ),
        ),
        pytest.param(
            "self_managed",
            marks=pytest.mark.skipif(
                not os.getenv("ARM_A_SELF_REPLAY"),
                reason="Requires isolated control replay",
            ),
        ),
        *(["false_premise"] if os.getenv("ARM_A_REFLECTION_REPLAY") else []),
        pytest.param(
            "fleet",
            marks=pytest.mark.skipif(
                not os.getenv("ARM_A_EXPERIMENT_REPLAY"),
                reason="Requires paper fixture",
            ),
        ),
        "basket",
        "timed",
        *(
            [
                "certification",
                "certification_drift",
                "certification_pause",
                "certification_denied",
                "certification_timeout",
                "certification_watchdog",
                "certification_account",
                "certification_stale",
            ]
            if os.getenv("ARM_A_CERT_REPLAY")
            else []
        ),
        "challenge",
        "challenge_panel",
        "challenge_missing",
        "challenge_timeout",
        "challenge_self",
        "challenge_revise",
        "challenge_bad_citation",
        "challenge_basket",
        "accepted",
        "enter",
        "late",
        "missing",
        "circuit",
        "interrupted",
        pytest.param(
            "execution",
            marks=pytest.mark.skipif(
                not os.getenv("ARM_A_EXECUTION_REPLAY"),
                reason="Requires native execution replay",
            ),
        ),
    ],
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
        certify = case.startswith("certification")
        control = case == "self_managed"
        experiment = case in ("experimental", "fleet") or control
        challenged = case.startswith("challenge")
        false_premise = case == "false_premise"
        reflection = (case == "execution" or false_premise) and os.getenv(
            "ARM_A_REFLECTION_REPLAY"
        )
        execution = case == "execution" or false_premise or experiment
        fleet = case == "fleet"
        if execution:
            case = "enter"
            client.app.include_router(arm_a_execution.router)
        bundle = json.loads(
            Path(
                os.environ[
                    "ARM_A_CERT_REPLAY"
                    if certify
                    else "ARM_A_SELF_REPLAY"
                    if control
                    else "ARM_A_EXPERIMENT_REPLAY"
                    if experiment
                    else "ARM_A_EXECUTION_REPLAY"
                    if execution
                    else "ARM_A_RISK_REPLAY"
                ]
            ).read_text()
        )
        for name, value in (
            ("ARM_A_EXPERIMENT_KEY_FILE", "experiment" * 5),
            ("ARM_A_SIGNING_KEY_FILE", "feed" * 12),
            ("ARM_A_RISK_KEY_FILE", "risk" * 12),
            ("ARM_A_EXECUTION_KEY_FILE", "execution" * 6),
            ("ARM_A_AUTHORITY_KEY_FILE", "authority" * 12),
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
        if fleet:
            from tests.arm_a_fleet_replay import replay

            replay(
                client,
                coverage_db,
                tmp_path,
                monkeypatch,
                bundle,
                worker,
                KEY,
                NOW,
                ANSWER,
            )
            return
        basket = case in ("basket", "challenge_basket")
        selected = "bybit:linear:ETHUSDT" if basket else LISTING
        if basket:
            doc = bundle["frame"]["receipt"]
            del doc["receipt_digest"]
            rows = doc["result"]["rows"]
            row = next(r for r in rows if r["listing_id"] == LISTING)
            rows.append(
                row
                | {
                    "symbol": "ETHUSDT",
                    "listing_id": selected,
                    "instrument_id": selected,
                }
            )
            doc["result_digest"] = worker.digest(doc["result"])
            doc["receipt_digest"] = worker.digest(doc)
            bundle["frame"]["signature"] = arm_a.signature(
                "ARM_A_SIGNING_KEY_FILE", doc["receipt_digest"]
            )
        if not experiment:
            with Session(coverage_db) as db:
                register_receipt(
                    db,
                    QuantitativeReceiptCreate(**bundle["frame"], registered_by="test"),
                )
                db.commit()
        if execution or certify:
            contract = bundle["contract"]
            with Session(coverage_db) as db:
                db.add(
                    Standby(id=UUID(contract["agent_id"]), **contract["registration"])
                )
                db.commit()
            agent = client.get("/v1/arm-a/roster").json()[0]
        else:
            agent = client.post(
                "/v1/arm-a/roster", json=bundle["contract"]["registration"]
            ).json()
        ident = agent["agent_id"]
        base = "/v1/arm-a/" + ident
        terms = bundle["contract"]["terms"] | {
            "tools": ["snapshot", "own_journal", "own_account"],
            "model": "codex",
        }
        timed = case == "timed" or basket or certify
        if timed or challenged:
            terms["max_cost_usd_cents"] = 30
            terms["paper_risk"]["max_orders"] = 1
            terms["experiment"] = {
                "version": "arm-a-experiment/v1",
                "cohort": "generalist",
                "competency_revision": "a" * 64,
                "source_commit": bundle["frame"]["receipt"]["source_commit"],
                "latency_ms": 50,
                "impact_bps": 1,
                "protection": "reduce_at_touch",
                "challenge": {
                    "sample_bps": 10000,
                    "timeout_ms": 300,
                    "extra_cost_cents": 20,
                },
            }
            if case == "challenge_panel":
                terms["max_calls"] = 5
                terms["max_cost_usd_cents"] = 50
                terms["experiment"]["challenge"].update(
                    seats=["blind", "bull", "bear"], extra_cost_cents=40
                )
            if case == "challenge_self":
                terms["experiment"]["challenge"]["sample_bps"] = 5000
                original_signature = arm_a.signature
                monkeypatch.setattr(
                    arm_a,
                    "signature",
                    lambda key, value: (
                        format(5000, "064x")
                        if value.startswith("challenge:")
                        else original_signature(key, value)
                    ),
                )
            if timed:
                terms["max_cost_usd_cents"] = 10
                terms["experiment"].update(
                    challenge=None,
                    timing={
                        "reasoning_seconds": 60,
                        "horizon_seconds": 120,
                        "execution_ms": 900,
                        "max_drift_bps": 10,
                    },
                )
            if basket:
                if challenged:
                    terms["max_cost_usd_cents"] = 30
                    terms["experiment"]["challenge"] = {
                        "sample_bps": 10000,
                        "timeout_ms": 15000,
                        "extra_cost_cents": 20,
                    }
                terms["bybit_linear_perpetual"].append("ETHUSDT")
                assert client.post(base + "/preview", json=terms).status_code == 422
                terms["experiment"]["flat_scan_seconds"] = 180
            compiled = client.post(base + "/experiment/compile", json=terms).json()
            terms["paper_risk"]["candidate"] = compiled["candidate"]
        proposal = client.post(base + "/preview", json=terms).json()
        if timed or challenged:
            record_pass(client, monkeypatch, tmp_path, ident, terms)
        if experiment:
            # Previously signed replay fixtures remain readable. They cannot
            # authorize a new legacy experiment after the qualification upgrade.
            assert client.post(base + "/confirm", json=proposal).status_code == 409
            with Session(coverage_db) as db:
                db.add(
                    arm_a.Approval(
                        digest=proposal["digest"],
                        agent_id=UUID(ident),
                        parent="root",
                        contract=proposal["proposal"],
                        approved_at=arm_a.now_utc(),
                    )
                )
                db.commit()
        else:
            assert client.post(base + "/confirm", json=proposal).status_code == 201, (
                proposal
            )
        if experiment:
            assert (
                client.get(base + "/experiment").json()["admission"]
                == bundle["grant"]["admission"]
            )
            second = client.post(
                "/v1/arm-a/roster",
                json={"identity": "second", "slot": 2, "virtual_usdt_cents": 30000},
            ).json()
            other = "/v1/arm-a/" + second["agent_id"]
            other_terms = terms | {
                "paper_risk": terms["paper_risk"] | {"portfolio": str(uuid4())}
            }
            if control:
                other_terms["experiment"] = terms["experiment"] | {
                    "cohort": "generalist"
                }
            draft = client.post(other + "/preview", json=other_terms).json()
            assert client.post(other + "/confirm", json=draft).status_code == 409
        if certify:
            from tests.arm_a_certification import Certification

            cert = Certification(
                client, monkeypatch, tmp_path, bundle, proposal, base, START, NOW, KEY
            )
        watch = {
            "positions": [],
            "mandate": proposal["digest"],
            "horizon_ms": 120000 if timed else 900,
            "view": "all",
        }
        if experiment:
            import gzip

            from app.api.routes import arm_a_pilot as pilot

            client.app.include_router(pilot.router)
            monkeypatch.setenv("ARM_A_PILOT_DIGEST", proposal["digest"])
            monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "pilot.db"))
            monkeypatch.setenv(
                "ARM_A_SUPERVISOR_FILE", str(tmp_path / "ARM_A_DECISION_KEY_FILE")
            )
            monkeypatch.setattr(pilot, "capacity", lambda db: True)
            monkeypatch.setattr(pilot, "millis", lambda: NOW)
            with pilot.store() as con:
                health = json.dumps(
                    {"watchdog": True, "journal": True, "revision": 1, "quote_ms": NOW}
                )
                con.execute(
                    "INSERT INTO heartbeats VALUES(?,?,?)",
                    (proposal["digest"], NOW, health),
                )
                pilot.transition(
                    con,
                    pilot.Command(
                        mandate=proposal["digest"], revision=0, action="start"
                    ),
                    True,
                )
            raw = json.dumps(
                {
                    "watch": watch,
                    "observation": bundle["frame"]
                    | {"registered_by": "arm-a-coverage"},
                }
            ).encode()
            resp = client.post(
                "/v1/arm-a/pilot/wake",
                content=gzip.compress(raw),
                headers={
                    "Content-Type": "application/octet-stream",
                    "Authorization": "Bearer " + KEY.decode(),
                },
            )
            assert resp.status_code == 200, resp.text[:300]
            review = resp.json()
            assert (
                review["digest"]
                == review["receipt"]
                == bundle["frame"]["receipt"]["receipt_digest"]
            )
        else:
            review = client.post(base + "/attention", json=watch).json()
        risk = terms["paper_risk"]
        account = {
            "mandate": proposal["digest"],
            "wake": review["wake"],
            "session_id": agent["session_id"],
            "episode_id": bundle["grant"]["episode"] if execution else str(uuid4()),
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
            "remaining_exposure_cents": 15000,
            "remaining_daily_loss_cents": 2000,
            "remaining_total_loss_cents": 3000,
        }
        if experiment or challenged or timed:
            assert (
                client.post(
                    base + "/session/reserve",
                    **worker.envelope(ident, "reserve", account, KEY),
                ).status_code
                == 409
            )
            if certify:
                account.update(cert.preflight())
            elif experiment:
                account.update(bundle["preflight"])
            else:
                if basket:
                    account["rules"][selected] = account["rules"][LISTING]
                account["qualified_until"] = NOW + 1000
                account["spec_validation"] = "b" * 64
                proof = {
                    k: account[k]
                    for k in (
                        "rules",
                        "as_of_ms",
                        "equity_cents",
                        "positions",
                        "orders",
                        "qualified_until",
                        "spec_validation",
                    )
                }
                scope = worker.digest(
                    [
                        proposal["digest"],
                        bundle["frame"]["receipt"]["receipt_digest"],
                        proof,
                    ]
                )
                account["qualification"] = arm_a.signature(
                    "ARM_A_RISK_KEY_FILE", "paper-exam/v1:" + scope
                )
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

        assert client.get(base + "/paper-risk/input").status_code == 409
        calls = []
        expected = (
            ANSWER.copy()
            if not certify
            and case not in ("enter", "timed", "basket", "challenge_basket")
            else ANSWER
            | {
                "action": "enter",
                "target_signed_cents": -600,
                "expires_ms": NOW + 800,
                "why_now": "The short benefits from downward pressure on bids",
                "forecast": "Bid depth will decrease before the next review",
            }
        )

        if execution:
            expected.update(
                target_signed_cents=10100,
                opportunity="long",
                opportunity_case="A long could profit if ask_size 4 gets absorbed",
                why_now="A long captures expected upside after offer absorption",
            )
            ids = iter(
                [
                    uuid4(),
                    UUID(bundle["grant"]["parent"]),
                    UUID(bundle["grant"]["intent_id"]),
                    uuid4(),
                ]
            )
            monkeypatch.setattr(arm_a_decisions, "uuid4", lambda: next(ids))

        if reflection:
            expected.update(
                forecast="mid > 100 | midpoint stays above support",
                assumptions="bid > 110 | demand holds the bid"
                if false_premise
                else "bid >= 100 | demand holds the bid",
                invalidation="bid < 99 | support breaks below threshold",
            )
        if timed:
            expected.update(
                listing=selected, horizon_ms=120000, expires_ms=NOW + 110000
            )
        if certify:
            expected.update(
                action="enter",
                target_signed_cents=-10100,
                why_now="The short benefits from downward pressure on bids",
            )
        if experiment or challenged or timed:
            expected = expected | {
                "allocation_case": "Retain most virtual equity while depth is thin",
                "risk_plan": "Reassess if the current offer disappears",
                "downside_usdt_cents": 100 if experiment or timed else 0,
            }

        async def permit():
            return case != "circuit"

        def fake(context, timeout, schema, prompt):
            worker.process_started.get()()
            if case == "challenge_panel" and "finding" in schema["required"]:
                calls.append(timeout)
                assert set(context) - {"original"} == {
                    "cutoff_ms",
                    "snapshot",
                    "listing",
                    "view",
                    "revision",
                    "horizon_ms",
                }
                assert ("original" in context) == (len(calls) > 2)
                return dict(
                    direction="abstain",
                    finding="objection",
                    field="ask_size",
                    value="4",
                    explanation="Thin depth at ask_size 4 weakens the forecast",
                )
            if basket:
                assert {m["listing"] for m in context["market"]} == {LISTING, selected}
                assert "finding" in schema["required"] or "Abstain freely" in prompt
            if control:
                assert "policy" not in context and "paper_risk" not in context["terms"]
                assert "remaining_daily_loss_cents" not in context["account"]
                assert context["endowment_cents"] == 30000
            assert "qualification" not in context["account"]
            assert context["prior"] == []
            if control:
                assert set(context["terms"]) == {
                    "objective",
                    "start",
                    "end",
                    "bybit_linear_perpetual",
                    "review_seconds",
                    "reporting_timezone",
                }
                assert set(context["account"]) == {
                    "as_of_ms",
                    "equity_cents",
                    "positions",
                    "orders",
                    "rules",
                }
                assert "You alone choose" in prompt and "remaining_calls" not in context
            elif challenged:
                assert (
                    not {
                        "challenge_ms",
                        "audit_group",
                        "remaining_cost_cents",
                        "remaining_calls",
                    }
                    & context.keys()
                )
            else:
                assert context["remaining_cost_cents"] == 0
            if "finding" in schema["required"]:
                calls.append(timeout)
                assert context["original"] == expected and timeout <= (
                    15 if timed else 0.3
                )
                if case == "challenge_timeout":
                    monkeypatch.setattr(worker, "now_ms", lambda: NOW + 300)
                    monkeypatch.setattr(
                        arm_a, "now_utc", lambda: START + timedelta(milliseconds=300)
                    )
                if case == "challenge_missing":
                    return {}
                return {
                    "finding": "objection",
                    "field": "ask_size",
                    "value": "9" if case == "challenge_bad_citation" else "4",
                    "explanation": "Thin depth at ask_size 4 weakens the forecast",
                }
            if "disposition" in schema["required"]:
                calls.append(timeout)
                if case == "challenge_revise":
                    return expected | {
                        "action": "enter",
                        "target_signed_cents": -600,
                        "expires_ms": NOW + 800,
                        "downside_usdt_cents": 10,
                        "disposition": "revise",
                        "response": "The quoted depth now favors a small short",
                    }
                return expected | {
                    "disposition": "maintain",
                    "response": "Thin depth reinforces waiting for confirmation",
                }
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
            if timed:
                assert timeout == 60 and context["intent_deadline_ms"] == NOW + 120000
                monkeypatch.setattr(
                    arm_a, "now_utc", lambda: START + timedelta(seconds=35)
                )
                monkeypatch.setattr(worker, "now_ms", lambda: NOW + 35000)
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
        if case == "challenge_panel":
            assert record["panel"]["agreement"] == [True] * 3
            assert record["status"] == "journaled" and len(calls) == 5
            assert record["panel"]["committed_ms"] <= record["panel"]["revealed_ms"]
            return
        if timed:
            assert record["status"] == "journaled" and record["answer"] == expected
            if certify:
                cert.exercise(record, coverage_db, case)
                return
            if challenged:
                from app.api.routes.arm_a_pilot import calls as reserved_calls
                from app.schemas.arm_a import Mandate

                with Session(coverage_db) as db:
                    assert (
                        reserved_calls(db, Mandate.model_validate(proposal["proposal"]))
                        == 3
                    )
                assert set(record["starts"]) == {"decision", "critic", "revision"}
                assert len(calls) == 3 and record["audit"]["citation_valid"]
                assert record["audit"]["stages"]["review_ms"] == NOW + 35000

            def grant_at(ms):
                monkeypatch.setattr(
                    arm_a, "now_utc", lambda: START + timedelta(milliseconds=ms)
                )
                return client.get(
                    base + "/paper-risk/input",
                    params={"decision_id": record["event_id"]},
                )

            assert grant_at(35000).status_code == 409

            def publish(ms, bid=None):
                doc = json.loads(json.dumps(bundle["frame"]["receipt"]))
                del doc["receipt_digest"]
                result = doc["result"]
                result["as_of"] = NOW + ms
                for row in result["rows"]:
                    if row["quote"]:
                        row["quote"].update(
                            exchange_time=NOW + ms, receive_time=NOW + ms
                        )
                        if row["listing_id"] == selected and bid:
                            row["quote"]["view"]["bid"] = bid
                doc["result_digest"] = worker.digest(result)
                ref = worker.digest(doc)
                doc["receipt_digest"] = ref
                with Session(coverage_db) as db:
                    register_receipt(
                        db,
                        QuantitativeReceiptCreate(
                            receipt=doc,
                            registered_by="test",
                            signature=arm_a.signature("ARM_A_SIGNING_KEY_FILE", ref),
                        ),
                    )
                    db.commit()
                return ref

            publish(35000)
            assert grant_at(35001).status_code == 409
            publish(35100, "1")
            assert grant_at(35150).status_code == 409
            ref = publish(35200)
            grant = grant_at(35250).json()
            assert grant["frame"] == ref and grant["deadline_ms"] == NOW + 35900
            if basket:
                assert grant["listing"] == selected
                assert (
                    client.post(base + "/attention", json=watch).json()["status"]
                    == "idle"
                )
            assert grant_at(35900).status_code == 409
            return
        if case == "late":
            assert record["reason"] == "timeout"
        with pytest.raises(ValueError, match="already delivered"):
            worker.run(client, tmp_path / "replacement", ident, account, KEY)
        assert len(calls) == {
            "challenge": 3,
            "challenge_missing": 2,
            "challenge_timeout": 2,
            "challenge_bad_citation": 3,
            "challenge_revise": 3,
        }.get(case, int(case != "circuit"))
        if case == "challenge_self":
            assert record["audit"]["group"] == "self" and record["answer"] == expected
            assert (
                record["debate"] is None and record["review_status"] == "not_selected"
            )
            return
        if challenged:
            assert record["debate"]["original"] == expected
            if case == "challenge_revise":
                assert record["answer"]["action"] == "enter" and record["intent_id"]
                assert record["debate"]["final"]["disposition"] == "revise"
                grant = client.get(
                    base + "/paper-risk/input",
                    params={"decision_id": record["event_id"]},
                ).json()
                assert (
                    grant["intent_id"] == record["intent_id"]
                    and not grant["dispatch_authority"]
                )
                return
            if case == "challenge_bad_citation":
                assert not record["audit"]["citation_valid"]
            if case != "challenge":
                assert record["intent_id"] is None
            assert record["review_status"] == (
                "completed" if case == "challenge" else "incomplete"
            )
        assert (
            record["status"]
            == {
                "challenge": "journaled",
                "challenge_missing": "invalid",
                "challenge_bad_citation": "invalid",
                "challenge_timeout": "timeout",
                "accepted": "journaled",
                "enter": "journaled",
                "late": "expired",
                "missing": "invalid",
                "circuit": "capacity",
                "interrupted": "interrupted",
            }[case]
        )
        assert record["answer"] == (
            expected if case in {"accepted", "enter", "challenge"} else None
        )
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
        if execution:
            assert {
                k: v
                for k, v in grant.json().items()
                if k not in ("dispatch_authority", "signature")
            } == {k: v for k, v in bundle["grant"].items() if k != "signature"}
            assert grant.json()["signature"] == bundle["grant"]["signature"]
            replay_execution(client, coverage_db, monkeypatch, base, bundle)
            if reflection:
                from tests.arm_a_reflection_replay import replay

                replay(
                    client, monkeypatch, base, bundle, tmp_path, START, false_premise
                )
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


def replay_execution(client, engine, monkeypatch, base, bundle):
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(milliseconds=600))
    packets = bundle["packets"]
    url = base + "/session/execution"
    assert client.post(url, json=packets[0]).status_code == 409
    with Session(engine) as db:
        for raw in [bundle["risk"], *bundle["frames"]]:
            register_receipt(db, QuantitativeReceiptCreate(**raw, registered_by="test"))
            db.commit()
    assert (
        client.post(url, json=packets[0] | {"signature": "0" * 64}).status_code == 403
    )
    assert client.post(url, json=packets[1]).status_code == 409
    import arm_a_publish

    for packet in packets:
        if packet["event"]["kind"] == "partial":
            from app.services.quantitative_receipt import _digest

            for change in (
                {"remaining": "0.8"},
                {"quantity": "0.8"},
                {"net": "100"},
                {"fees": "0"},
                {"protecting": True},
            ):
                event = packet["event"] | change
                event.pop("event_id")
                event["event_id"] = _digest(event)
                signature = arm_a_execution.proof("vm1:", event["event_id"])
                assert (
                    client.post(
                        url, json={"event": event, "signature": signature}
                    ).status_code
                    == 409
                )
        reply = client.post(url, json=packet)
        assert reply.status_code == 200, reply.text
        assert not reply.json()["dispatch_authority"]
        assert reply.json() == arm_a_publish.publish_execution(client, packet)
    events = [
        r for r in client.get(base + "/journal").json() if r["kind"] == "execution"
    ]
    assert [r["execution"]["kind"] for r in events] == [
        "working",
        "partial",
        "filled",
        "halt",
        "closed",
    ]
    assert events[-1]["parent_event_id"] == events[-2]["event_id"]
    with engine.begin() as conn:
        assert set(
            conn.scalars(text("select source_event_id from mission_control_outbox"))
        ) >= {r["event_id"] for r in events}
    visible = client.get(
        "/v1/arm-a/projection", headers={"X-Arm-Projection": "p" * 32}
    ).json()["execution"]
    assert len(visible["timeline"]) == 5
    assert visible["kind"] == "closed" and visible["halt"] == "manual_stop"


def test_discovery_pins_review_but_rejects_stale_frames(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    terms = SimpleNamespace(
        experiment=SimpleNamespace(timing=True),
        listings=range(100),
        max_quote_age_ms=5000,
    )
    review = SimpleNamespace(frame="mine", at_ms=NOW - 500)
    frame = SimpleNamespace(as_of=NOW - 5200)
    monkeypatch.setattr(arm_a, "now_utc", lambda: START)
    monkeypatch.setattr(arm_a, "latest_frame", lambda db, ref="sibling": (ref, frame))
    assert arm_a_decisions.analysis_frame(None, terms, review, NOW - 5400)[0] == "mine"
    with pytest.raises(HTTPException):
        arm_a_decisions.analysis_frame(None, terms, review, NOW - 5501)
    frame.as_of = NOW - 5501
    with pytest.raises(HTTPException):
        arm_a_decisions.analysis_frame(None, terms, review, NOW - 5400)
    terms.listings = range(5)
    with pytest.raises(HTTPException):
        arm_a_decisions.analysis_frame(None, terms, review, NOW - 5400)
