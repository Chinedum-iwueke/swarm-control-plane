import importlib.util
import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.api.routes import arm_a
from app.api.routes import arm_a_comparison as api
from app.core.security import require_orchestrator
from app.models.arm_a import DecisionEvent, RiskEvent
from app.models.quantitative_receipt import QuantitativeProducerReceipt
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
BASE = "/v1/arm-a/comparisons"
NOW = int(START.timestamp() * 1000)
DAY = 86400000
LISTING = "bybit:linear:BTCUSDT"


@pytest.fixture
def registry(coverage_db, client, monkeypatch, tmp_path):
    root = Path(__file__).parents[1]
    monkeypatch.syspath_prepend(str(root.parent / "worker/scripts"))
    spec = importlib.util.spec_from_file_location(
        "migration", next((root / "alembic/versions").glob("ae008ace*.py"))
    )
    risk_spec = importlib.util.spec_from_file_location(
        "risk_migration", next((root / "alembic/versions").glob("ae009ace*.py"))
    )
    risk_migration = importlib.util.module_from_spec(risk_spec)
    risk_spec.loader.exec_module(risk_migration)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with (
        coverage_db.begin() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        DecisionEvent.__table__.create(conn)
        RiskEvent.__table__.create(conn)
        migration.upgrade()
        risk_migration.upgrade()
    try:
        client.app.include_router(api.router)
        client.app.dependency_overrides[require_orchestrator] = lambda: None
        client.app.dependency_overrides[api.arm_a_pilot.operator] = lambda: None
        monkeypatch.setattr(arm_a, "now_utc", lambda: START - timedelta(hours=1))
        for i, role in enumerate(("EVALUATOR", "REVIEWER", "B", "C")):
            key = tmp_path / role
            key.write_text(role * 40)
            monkeypatch.setenv("ARM_A_COMPARISON_" + role + "_FILE", str(key))
        yield coverage_db
    finally:
        with (
            coverage_db.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            risk_migration.downgrade()
            migration.downgrade()
            RiskEvent.__table__.drop(conn)
            DecisionEvent.__table__.drop(conn)


@pytest.mark.skipif(
    not os.getenv("ARM_A_REFLECTION_REPLAY")
    or not os.getenv("ARM_A_EXPERIMENT_REPLAY"),
    reason="Requires VM1 replay fixture",
)
@pytest.mark.parametrize("critic", [False, True])
def test_prospective_registry(registry, client, monkeypatch, tmp_path, critic):
    import sqlite3

    import arm_a_compare as vm1
    import arm_a_reflect as observer
    from bt.exec.shadow import ProspectiveJournal
    from bt.institutional.receipt import digest

    bundle = json.loads(Path(os.environ["ARM_A_EXPERIMENT_REPLAY"]).read_text())
    t = bundle["contract"]["terms"]
    t["experiment"]["competency_revision"] = "a" * 64
    t["end"] = (START + timedelta(days=30)).isoformat()
    t["experiment"]["timing"] = {
        "reasoning_seconds": 60,
        "horizon_seconds": 900,
        "execution_ms": 900,
        "max_drift_bps": 10,
    }
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", t["experiment"]["source_commit"])
    key = tmp_path / "admission"
    key.write_text("experiment" * 5)
    monkeypatch.setenv("ARM_A_EXPERIMENT_KEY_FILE", str(key))
    agent = client.post(
        "/v1/arm-a/roster", json=bundle["contract"]["registration"]
    ).json()["agent_id"]
    base = "/v1/arm-a/" + agent
    record_pass(client, monkeypatch, tmp_path, agent, t)
    if critic:
        monkeypatch.setattr(arm_a, "now_utc", lambda: START - timedelta(days=32))
        t.update(
            start=(START - timedelta(days=31)).isoformat(),
            end=(START - timedelta(days=1)).isoformat(),
        )
    t["paper_risk"]["candidate"] = client.post(
        base + "/experiment/compile", json=t
    ).json()["candidate"]
    approval = client.post(base + "/preview", json=t).json()
    assert client.post(base + "/confirm", json=approval).status_code == 201
    mandate = approval["digest"]
    src = {"candidate": "b" * 64, "admission": "d" * 64, "start": NOW, "end": NOW + DAY}
    registration = {
        "mandate": mandate,
        "notional_cents": 5000,
        "minimum_coverage_pct": 80,
        "fee_ppm": 1000,
        "sources": {"B": src},
        "policy": "e" * 64,
        "parent": None,
        "factor": "baseline",
    }
    url = BASE + "/protocol-preview"
    assert client.post(url, json=registration).status_code == 409
    with Session(registry) as db:
        result = {
            "requested_capital": 0,
            "candidate_digest": src["candidate"],
            "eligible_for_authority_review": True,
            "recommended_action": "admit",
            "failures": [],
            "automatic_transition": False,
            "known_at": (START - timedelta(days=33)).isoformat(),
            "expires_at": (START + timedelta(days=2)).isoformat(),
        }
        db.add(
            QuantitativeProducerReceipt(
                milestone="RISK-004",
                producer="fixture",
                producer_version="1",
                source_commit="a" * 40,
                dataset_digest="d" * 64,
                result_digest=digest(result),
                receipt_digest=src["admission"],
                receipt={"result": result},
                registered_by="test",
            )
        )
        db.commit()
    if critic:
        old = registration | {
            "sources": {"B": src | {"start": NOW - 31 * DAY, "end": NOW - 30 * DAY}}
        }
        parent = client.post(url, json=old).json()["cohort"]
        assert (
            client.post(BASE + "/" + parent + "/register", json=old).status_code == 200
        )
        monkeypatch.setattr(arm_a, "now_utc", lambda: START - timedelta(hours=1))
        t.update(start=START.isoformat(), end=(START + timedelta(days=30)).isoformat())
        t["paper_risk"]["portfolio"] = str(uuid4())
        t["experiment"]["challenge"] = {
            "sample_bps": 5000,
            "timeout_ms": 15000,
            "extra_cost_cents": 2,
        }
        t["paper_risk"]["candidate"] = client.post(
            base + "/experiment/compile", json=t
        ).json()["candidate"]
        proposal = client.post(base + "/preview", json=t).json()
        assert client.post(base + "/confirm", json=proposal).status_code == 201
        registration.update(
            mandate=proposal["digest"], parent=parent, factor="challenge"
        )
        mandate = proposal["digest"]
        assert (
            client.post(url, json=registration | {"notional_cents": 4900}).status_code
            == 409
        )
    response = client.post(url, json=registration)
    assert response.status_code == 200, response.text[:200]
    cohort = response.json()["cohort"]
    apiurl = BASE + "/" + cohort
    assert (
        client.post(
            apiurl + "/register", json=registration | {"fee_ppm": 0}
        ).status_code
        == 409
    )
    assert client.post(apiurl + "/register", json=registration).status_code == 200
    assert client.post(apiurl + "/register", json=registration).status_code == 200
    with pytest.raises(DBAPIError), registry.begin() as conn:
        conn.execute(text("DELETE FROM arm_a_comparisons"))
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(seconds=1))
    assert client.post(url, json=registration).status_code == 409
    anchor = str(uuid4())
    frame = bundle["frames"][0]["receipt"]["result"]
    market = next(r for r in frame["rows"] if r["listing_id"] == LISTING)
    context = {
        "account": {
            "positions": {},
            "orders": [],
            "rules": bundle["preflight"]["rules"],
        },
        "snapshot": "f" * 64,
        "market": [
            {
                "listing": LISTING,
                "revision": market["revision"],
                "exchange_time": NOW,
                "view": market["quote"]["view"],
            }
        ],
        "cutoff_ms": NOW,
        "deadline_ms": NOW + 60000,
        "horizon_ms": 900000,
    }
    if critic:
        context.update(challenge_ms=15000, audit_group="challenge")
    with Session(registry) as db:
        for i, (kind, fields) in enumerate(
            [
                (
                    "reserve",
                    {"context": context, "reserved_cents": 10, "event_id": anchor},
                ),
                (
                    "finish",
                    {
                        "answer": {
                            "action": "abstain",
                            "listing": LISTING,
                            "forecast": "uncertain",
                            "target_signed_cents": 0,
                        },
                        "parent_event_id": anchor,
                        "finished_ms": NOW + 500,
                        "decision_id": str(uuid4()),
                    },
                ),
            ]
        ):
            if critic and not i:
                fields["reserved_cents"] = 3
            if critic and i:
                fields.update(
                    reason="journaled",
                    audit={
                        "group": "challenge",
                        "snapshot": context["snapshot"],
                        "citation_valid": True,
                        "stages": {
                            "original_ms": NOW + 100,
                            "review_start_ms": NOW + 110,
                            "review_ms": NOW + 250,
                            "final_ms": NOW + 450,
                        },
                        "original_valid": True,
                    },
                    debate={
                        "original": fields["answer"]
                        | {"action": "enter", "target_signed_cents": 500},
                        "review": {"finding": "objection"},
                        "final": {"disposition": "revise"},
                    },
                )
            db.add(
                DecisionEvent(
                    id=UUID(anchor) if not i else uuid4(),
                    agent_id=UUID(agent),
                    sequence=i + 1,
                    kind=kind,
                    source_id="a" * 64,
                    request_digest="a" * 64,
                    committed_at=START + timedelta(milliseconds=i * 500),
                    record=fields | {"mandate": mandate, "observed_ms": NOW + i * 500},
                )
            )
        db.commit()

    def sign(role, kind, body):
        return vm1.signed((role * 40).encode(), cohort, kind, body)

    opportunity = client.get(
        apiurl + "/opportunity?route=B",
        headers=sign("B", "opportunity", {"route": "B"}),
    ).json()
    assert opportunity["anchor"] == anchor and "signals" not in opportunity
    segment = tmp_path / "segment"
    log = ProspectiveJournal(
        segment,
        run_id="test",
        bindings={
            "dataset_digest": context["snapshot"],
            "candidate_digest": src["candidate"],
            "strategy_digest": "1" * 64,
            "cost_model_digest": cohort,
            "source_commit": "a" * 40,
        },
    )
    log.append(
        "comparison_signal",
        {
            "route": "B",
            "anchor": anchor,
            "cohort": cohort,
            "candidate": src["candidate"],
            "snapshot": context["snapshot"],
            "action": "enter",
            "side": 1,
            "listing": LISTING,
            "probability_ppm": 600000,
        },
    )
    log.seal()
    body = vm1.signal(segment, cohort, "B")

    def submit(body, role):
        return client.post(
            apiurl + "/signal", headers=sign(role, "signal", body), json=body
        )

    assert submit(body, "C").status_code == 403
    assert submit(body, "B").status_code == 200
    assert submit(body | {"side": -1}, "B").status_code == 409
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(days=30))
    assert submit(body, "B").status_code == 200
    assert submit(body | {"side": -1}, "B").status_code == 409
    path = tmp_path / "cache.db"
    commit = t["experiment"]["source_commit"]
    with sqlite3.connect(path) as db:
        observer.initialize(db)
        for stamp in (NOW + 60050, NOW + 900000):
            point = {
                "ms": stamp,
                "as_of": stamp,
                "view": market["quote"]["view"] | {"bid_size": "2", "ask_size": "1"},
                "listing": LISTING,
                "revision": market["revision"],
                "frame": digest(stamp),
            }
            db.execute(
                "INSERT INTO points VALUES(?,?,?,?,?)",
                (
                    LISTING,
                    stamp,
                    point["frame"],
                    json.dumps(point),
                    vm1.mac(b"f" * 40, digest([observer.VERSION, commit, point])),
                ),
            )

    def score():
        return vm1.score(
            client,
            cohort,
            b"EVALUATOR" * 40,
            b"f" * 40,
            commit,
            mandate,
            path,
            tmp_path / "book",
        )

    result = score()
    assert result == score()
    report = next(
        row["record"]
        for row in client.get(apiurl + "/history").json()
        if row["kind"] == "report"
    )
    report["pairs"]["A-C"]["overlap"] = 1
    assert (
        client.post(
            apiurl + "/reports",
            json=report,
            headers=sign("EVALUATOR", "reports", report),
        ).status_code
        == 409
    )
    summary = client.get(BASE).json()[0]
    if critic:
        metrics = summary["report"]["challenge"]
        assert metrics["alternatives"]["pairs"] == 1
        assert metrics["challenge"]["revisions"] == 1
        assert "missing_challenge_group" in summary["report"]["blockers"]
    assert summary["report"]["pairs"]["A-B"]["overlap"] == 1
    assert summary["report"]["pairs"]["A-C"]["overlap"] == 0
    assert summary["report"]["paper_account"]["fills"] == 0
    review = {
        "report": result["digest"],
        "evidence": "e" * 64,
        "verdict": "reviewed",
        "note": "Independently checked comparison",
        "previous": None,
    }
    for role, code in (("EVALUATOR", 403), ("REVIEWER", 409)):
        assert (
            client.post(
                apiurl + "/review", json=review, headers=sign(role, "review", review)
            ).status_code
            == code
        )
    review["verdict"] = "reject"
    assert (
        client.post(
            apiurl + "/review", json=review, headers=sign("REVIEWER", "review", review)
        ).status_code
        == 200
    )
    assert (
        client.post(
            apiurl + "/failure",
            json={"reason": "coverage insufficient", "evidence": "9" * 64},
        ).status_code
        == 200
    )
    status = client.get(BASE).json()[0]
    assert status["status"] == "failed" and not status["fresh"]
    assert len(client.get(apiurl + "/history").json()) == 5
    effort = {
        "spend_cents": 10,
        "operator_seconds": 12,
        "interventions": 0,
        "discoveries": [],
    }
    ops = {
        "reconciled": True,
        "shutdown_tested": True,
        "unauthorized_orders": 0,
        "violations": 0,
        "evidence": "1" * 64,
        "effort": {"A": effort, "B": effort},
        "previous": None,
    }
    first = client.post(apiurl + "/operations", json=ops).json()["digest"]
    assert (
        client.post(
            apiurl + "/operations", json=ops | {"previous": first, "violations": 1}
        ).status_code
        == 200
    )
    assert client.post(apiurl + "/operations", json=ops).status_code == 409
    score()
    final = client.get(BASE).json()[0]
    assert final["fresh"] and final["review"] == "pending"
    assert final["report"]["operations"]["violations"] == 1
    assert "failed_variant" in final["report"]["blockers"]
