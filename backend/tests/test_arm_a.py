"""Offline by default. ARM_A_TEST_SOCKET selects a disposable PostgreSQL socket."""

import importlib
import importlib.util
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.routes import arm_a
from app.core.security import require_founder_channel
from app.db.session import get_db
from app.models.arm_a import Approval
from app.schemas.arm_a import Objective

spec = importlib.util.spec_from_file_location(
    "arm_migration",
    Path(__file__).parents[1] / "alembic/versions/ae001ace0001_arm_a.py",
)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

START = datetime(2030, 1, 1, tzinfo=UTC)
END = START + timedelta(days=30)
TERMS = {
    "objective": "For 30 days explore short-term trades and aim for positive daily net P&L.",
    "start": START.isoformat(),
    "end": END.isoformat(),
    "reporting_timezone": "UTC",
    "bybit_spot": ["BTCUSDT"],
    "max_hold_seconds": 3600,
    "review_seconds": 60,
    "max_quote_age_ms": 1000,
    "tools": ["snapshot", "own_account"],
    "model": "codex",
    "model_version": "fixture-v1",
    "max_calls": 200,
    "max_cost_usd_cents": 500,
    "max_exposure_usdt_cents": 5000,
    "daily_drawdown_usdt_cents": 100,
    "total_drawdown_usdt_cents": 300,
    "expiry": "block_entries_monitor_until_reconciled",
}
ROSTER = "/v1/arm-a/roster"


@pytest.fixture
def engine(tmp_path):
    socket = os.getenv("ARM_A_TEST_SOCKET")
    if socket:
        schema = "arm_test_" + uuid4().hex
        db = create_engine(
            "postgresql+psycopg://postgres@/postgres",
            connect_args={"host": socket, "options": f"-csearch_path={schema}"},
        )
    else:
        db = create_engine(f"sqlite:///{tmp_path}/test.db")
    try:
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            if socket:
                conn.execute(text(f"CREATE SCHEMA {schema}"))
            migration.upgrade()
        yield db
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
            assert not inspect(conn).has_table("arm_a_approvals")
            assert not inspect(conn).has_table("arm_a_standby")
    finally:
        if socket:
            with db.begin() as conn:
                conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        db.dispose()


@pytest.fixture
def client(engine, monkeypatch):
    def sessions():
        with Session(engine) as db:
            yield db

    monkeypatch.setattr(arm_a, "now_utc", lambda: START)
    api = FastAPI()
    api.include_router(arm_a.router)
    api.dependency_overrides[get_db] = sessions
    with TestClient(api) as client:
        assert client.get(ROSTER).status_code == 401
        api.dependency_overrides[require_founder_channel] = lambda: None
        yield client


def register(client, slot=1):
    return client.post(
        ROSTER,
        json={"slot": slot, "identity": f"pilot-{slot}", "virtual_usdt_cents": 10000},
    )


def test_capacity_and_isolation(client, engine):
    spec = importlib.util.spec_from_file_location(
        "slot_migration",
        Path(__file__).parents[1] / "alembic/versions/ae006ace0006_one_step.py",
    )
    extension = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extension)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        extension.upgrade()
    rows = [register(client, i).json() for i in range(1, 7)]
    assert register(client, 7).status_code == 422
    assert register(client).status_code == 409
    assert len(client.get(ROSTER).json()) == 6
    for key in ("session_id", "context_id", "journal_id", "agent_id"):
        assert len({r[key] for r in rows}) == 6
    assert all(
        not r["model_enabled"] and not r["order_rights"] and r["status"] == "standby"
        for r in rows
    )


@pytest.mark.parametrize(
    "change",
    [
        {"objective": "For 3 days explore trades"},
        {"objective": "Use live capital"},
        {"tools": ["shell"]},
        {"reporting_timezone": "Nowhere/Null"},
        {"end": START.isoformat()},
        {"max_calls": 0},
        {"max_cost_usd_cents": 1.5},
        {"daily_drawdown_usdt_cents": 301},
        {"max_exposure_usdt_cents": 10001},
        {"model_version": "latest"},
        {"order_rights": True},
        {"bybit_spot": []},
        {"expiry": "ignore"},
        {"start": "2030-01-01T00:00:00"},
    ],
)
def test_clarification(client, change):
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    assert client.post(path + "/preview", json=TERMS | change).status_code == 422
    missing = client.post(path + "/preview", json={"objective": TERMS["objective"]})
    assert any(error["loc"][-1] == "start" for error in missing.json()["detail"])


def test_digest_lineage_and_expiry(client, engine, monkeypatch):
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    other = "/v1/arm-a/" + register(client, 2).json()["agent_id"]
    first = client.post(path + "/preview", json=TERMS).json()
    assert client.get(ROSTER).json()[0]["mandate"] is None
    assert client.post(other + "/confirm", json=first).status_code == 409
    assert (
        client.post(path + "/confirm", json=first | {"digest": "0" * 64}).status_code
        == 409
    )
    assert client.post(path + "/confirm", json=first).status_code == 201
    assert client.post(path + "/confirm", json=first).status_code == 409
    second = client.post(path + "/preview", json=TERMS | {"max_calls": 100}).json()
    assert second["proposal"]["previous"] == first["digest"]
    assert client.post(path + "/confirm", json=second).status_code == 201
    with Session(engine) as db:
        assert db.get(Approval, first["digest"]).contract == first["proposal"]
        if engine.dialect.name == "postgresql":
            with pytest.raises(DBAPIError, match="immutable"):
                db.execute(text("UPDATE arm_a_approvals SET parent='edited'"))
    monkeypatch.setattr(arm_a, "now_utc", lambda: END)
    assert client.post(path + "/confirm", json=second).status_code == 422
    row, peer = client.get(ROSTER).json()
    assert peer["mandate"] is None
    assert row["mandate"]["digest"] == second["digest"]
    assert row["mandate"]["state"] == "expired_monitor_until_reconciled"
    terms = Objective(**TERMS)
    assert (
        arm_a.mandate_state(terms, END, open_risk=True)
        == "expired_monitor_until_reconciled"
    )
    assert arm_a.mandate_state(terms, END, open_risk=False) == "expired"
    assert arm_a.mandate_state(terms, START - timedelta(seconds=1)) == "scheduled"


def test_simultaneous_confirmations(client, engine):
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    proposals = [
        client.post(path + "/preview", json=TERMS | {"max_calls": n}).json()
        for n in (1, 2)
    ]
    barrier = Barrier(2, timeout=10)

    def simultaneous(proposal):
        barrier.wait()
        return client.post(path + "/confirm", json=proposal).status_code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(simultaneous, proposals))
    assert sorted(results) == [201, 409]
    with Session(engine) as db:
        assert db.scalars(select(Approval)).one().digest in {
            p["digest"] for p in proposals
        }


def test_interpretation_is_bound_to_confirmation(client):
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    preview = client.post(path + "/preview", json=TERMS).json()
    explanation = preview["proposal"]["interpretation"]
    assert "BTCUSDT" in explanation and "aspirational" in explanation
    assert "flat days" in explanation
    preview["proposal"]["interpretation"] = "Trade every day"
    assert client.post(path + "/confirm", json=preview).status_code == 409
    plain = client.post(
        path + "/preview", json=TERMS | {"objective": "Study paper spot trading."}
    ).json()
    assert "aspirational" not in plain["proposal"]["interpretation"]


def test_product_scoping_and_compatibility(client):
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    spot = client.post(path + "/preview", json=TERMS).json()
    assert "bybit_linear_perpetual" not in spot["proposal"]["terms"]
    assert client.post(path + "/confirm", json=spot).status_code == 201
    combined = TERMS | {"bybit_linear_perpetual": ["BTCUSDT"]}
    assert client.post(path + "/preview", json=combined).status_code == 422
    combined.pop("bybit_spot")
    assert (
        client.post(
            path + "/preview", json=combined | {"objective": "Study spot trades"}
        ).status_code
        == 422
    )
    perp = client.post(
        path + "/preview", json=combined | {"objective": "Study perpetual trades"}
    ).json()
    assert perp["proposal"]["previous"] == spot["digest"]
    assert "USDT linear perpetuals" in perp["proposal"]["interpretation"]
    assert client.post(path + "/confirm", json=perp).status_code == 201


@pytest.fixture
def coverage_db(engine):
    from app.models.quantitative_receipt import QuantitativeProducerReceipt

    assert engine.dialect.name == "postgresql"
    spec = importlib.util.spec_from_file_location(
        "coverage_migration",
        Path(__file__).parents[1] / "alembic/versions/ae002ace0002_coverage.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        QuantitativeProducerReceipt.__table__.create(conn)
        module.upgrade()
    try:
        yield engine
    finally:
        with (
            engine.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            module.downgrade()
            assert not inspect(conn).has_table("arm_a_attention")
            QuantitativeProducerReceipt.__table__.drop(conn)


@pytest.mark.skipif(
    not os.environ.get("ARM_A_REPLAY"), reason="Requires native Bulletproof replay"
)
def test_signed_cross_repo_replay(coverage_db, client, monkeypatch, tmp_path):
    import json

    engine = coverage_db
    from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
    from app.services.quantitative_receipt import (
        QuantitativeReceiptConflict,
        register_receipt,
    )

    bundle = json.loads(Path(os.environ["ARM_A_REPLAY"]).read_text())
    first = bundle[0]
    key = tmp_path / "key"
    key.write_text("b" * 32)
    monkeypatch.setenv("ARM_A_SIGNING_KEY_FILE", str(key))
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", first["receipt"]["source_commit"])
    payload = QuantitativeReceiptCreate(**first, registered_by="replay")
    with Session(engine) as db:
        with pytest.raises(QuantitativeReceiptConflict):
            register_receipt(db, payload.model_copy(update={"signature": "0" * 64}))
        record = register_receipt(db, payload)
        assert record.id == register_receipt(db, payload).id
        db.commit()
    assert (
        client.get("/v1/arm-a/coverage").json()["receipt"]
        == first["receipt"]["receipt_digest"]
    )
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    terms = TERMS.copy()
    terms["bybit_linear_perpetual"] = terms.pop("bybit_spot")
    proposal = client.post(path + "/preview", json=terms).json()
    assert client.post(path + "/confirm", json=proposal).status_code == 201
    request = {
        "mandate": proposal["digest"],
        "positions": [],
        "follow": True,
        "horizon_ms": 900,
        "view": "all",
    }
    url = path + "/attention"
    with ThreadPoolExecutor(2) as pool:
        events = list(
            pool.map(lambda _: client.post(url, json=request).json(), range(2))
        )
    assert sorted(e["status"] for e in events) == ["busy", "review"]
    review = next(e for e in events if e["status"] == "review")
    assert review["seen"][0]["view"]["fundingRate"] == "0.0001"
    assert not review["order_rights"]
    monkeypatch.setattr(
        "app.services.arm_a_attention.time_ns",
        lambda: int(START.timestamp()) * 10**9 + 100000000,
    )
    with Session(engine) as db:
        register_receipt(
            db, QuantitativeReceiptCreate(**bundle[1], registered_by="replay")
        )
        db.commit()
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(milliseconds=200))
    outcome = client.post(url, json={"wake": review["wake"]}).json()
    assert outcome["status"] == "expired" and outcome["latency_ms"] == 200
    assert client.post(url, json={"wake": review["wake"]}).status_code == 409
    audit = client.get(url).json()
    assert len(audit) == 4 and audit[2]["invalidated_wake"] == review["wake"]
    assert client.post(url, json=request).json()["status"] == "idle"


@pytest.mark.skipif(
    not os.environ.get("ARM_A_REPLAY"), reason="Requires native Bulletproof replay"
)
def test_burst_quiet_rotation_latency_and_budget():
    import json

    from app.schemas.arm_a import Mandate, Registration
    from app.schemas.arm_a_coverage import Decision, Frame, Watch
    from app.services.arm_a_attention import advance

    frame = Frame.model_validate(
        json.loads(Path(os.environ["ARM_A_REPLAY"]).read_text())[0]["receipt"]["result"]
    )
    terms = TERMS.copy()
    terms.pop("bybit_spot")
    obj = Objective(
        **(
            terms
            | {"bybit_linear_perpetual": [r.symbol for r in frame.rows], "max_calls": 2}
        )
    )
    mandate = Mandate(
        agent_id=uuid4(),
        registration=Registration(slot=1, identity="pilot", virtual_usdt_cents=10000),
        terms=obj,
        interpretation=Mandate.interpret(obj),
        previous=None,
    )
    ids = obj.listings
    req = Watch(
        mandate=mandate.digest(),
        positions=[ids[-1]],
        priorities=ids[:8],
        horizon_ms=700,
    )
    now = frame.as_of
    state, review = advance(mandate, frame, "a" * 64, req, {}, now)
    assert len(review["seen"]) == 8 and review["seen"][0]["listing"] == ids[-1]
    assert len(review["skipped"]) == 4 and set(review["skipped"].values()) == {
        "batch_limit"
    }
    assert review["seen"][1]["listing"] == ids[8]
    state, done = advance(
        mandate, frame, "a" * 64, Decision(wake=review["wake"]), state, now + 150
    )
    assert done["status"] == "reviewed" and done["latency_ms"] == 150
    quiet = frame.model_copy(
        update={"rows": [row.model_copy(update={"event": None}) for row in frame.rows]}
    )
    _, idle = advance(
        mandate,
        quiet,
        "a" * 64,
        req.model_copy(update={"priorities": ()}),
        state,
        now + 200,
    )
    assert idle["status"] == "idle" and set(idle["skipped"].values()) == {
        "quiet",
        "duplicate",
    }
    _, stale = advance(mandate, frame, "b" * 64, req, state, now + 1100)
    assert stale["monitor_required"] == [ids[-1]] and stale["status"] == "idle"
    with pytest.raises(ValueError, match="Outside"):
        advance(
            mandate,
            frame,
            "a" * 64,
            req.model_copy(update={"nominations": ("bybit:spot:BTCUSDT",)}),
            state,
            now,
        )
    later = now + 60000
    shifted = quiet.model_dump(by_alias=True)
    shifted["as_of"] = later
    for row in shifted["rows"]:
        row["quote"].update(exchange_time=later, source_time=later, receive_time=later)
    if shifted.get("discovery"):
        with pytest.raises(ValueError, match="Invalid discovery snapshot"):
            Frame.model_validate(shifted)
        shifted["discovery"]["stamp"] = later
    next_frame = Frame.model_validate(shifted)
    state, next_review = advance(mandate, next_frame, "c" * 64, req, state, later)
    assert next_review["seen"][1]["listing"] == ids[9]
    state, expired = advance(
        mandate,
        next_frame,
        "c" * 64,
        Decision(wake=next_review["wake"]),
        state,
        later + 700,
    )
    assert expired["status"] == "expired"
    _, idle = advance(
        mandate,
        next_frame,
        "c" * 64,
        req.model_copy(update={"priorities": ids, "horizon_ms": 900}),
        state,
        later + 701,
    )
    assert idle["status"] == "idle"
    assert "call_budget" in idle["skipped"].values()
    assert state["calls"] == 2


@pytest.mark.skipif(
    not os.environ.get("ARM_A_OBSERVATION"), reason="Optional VPS1 observation replay"
)
@pytest.mark.parametrize("external", [False, True])
def test_live_observation_publisher(
    coverage_db, client, monkeypatch, tmp_path, external
):
    if external:
        monkeypatch.setenv("ARM_A_EVIDENCE_FILE", str(tmp_path / "public.sqlite"))
    import json

    from app.api.routes.quantitative_receipts import router
    from app.core.security import require_orchestrator

    root = Path(os.environ["ARM_A_OBSERVATION"])
    monkeypatch.setenv("ARM_A_SIGNING_KEY_FILE", str(root / "test-key"))
    monkeypatch.setenv(
        "ARM_A_BULLETPROOF_COMMIT", (root / "commit").read_text().strip()
    )
    client.app.include_router(router)
    client.app.dependency_overrides[require_orchestrator] = lambda: None
    spec = importlib.util.spec_from_file_location(
        "publisher", Path(__file__).parents[2] / "worker/scripts/arm_a_publish.py"
    )
    publisher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(publisher)
    frame = json.loads((root / "frame.json").read_text())
    digest = publisher.publish(client, frame)
    assert digest == publisher.publish(client, frame)
    summary = client.get("/v1/arm-a/coverage").json()
    page = client.get(
        "/v1/arm-a/coverage/listings",
        params={"receipt": digest, "limit": 2, "product": "linear_usdt_perpetual"},
    ).json()
    assert len(page["listings"]) == 2 and "quote" not in page["listings"][0]
    assert summary["receipt"] == digest
    assert summary["counts_at_observation"]["linear_usdt_perpetual"]["subscribed"] > 0
    assert summary["snapshot_expired"]  # fixture clock is 2030
    if external:
        import sqlite3
        from contextlib import closing
        from app.models.quantitative_receipt import QuantitativeProducerReceipt
        from sqlalchemy import select

        with Session(coverage_db) as db:
            saved = db.scalar(
                select(QuantitativeProducerReceipt).where(
                    QuantitativeProducerReceipt.receipt_digest == digest
                )
            )
            assert (
                saved.receipt["ref"] == digest and len(json.dumps(saved.receipt)) < 400
            )
            url = "/v1/research/quantitative-receipts/" + str(saved.id)
        assert client.get(url).json()["receipt"] == frame["receipt"]
        with closing(sqlite3.connect(tmp_path / "public.sqlite")) as vault, vault:
            assert vault.execute("SELECT count(*) FROM signed_frames").fetchone() == (
                1,
            )
            vault.execute("UPDATE signed_frames SET body=x'55'")
        assert client.get(url).status_code == 409
        assert client.get("/v1/arm-a/coverage").status_code == 409
        assert (
            client.post(
                "/v1/research/quantitative-receipts",
                json={**frame, "registered_by": "arm-a-coverage"},
            ).status_code
            == 409
        )


@pytest.mark.skipif(
    not os.environ.get("ARM_A_RISK_REPLAY"),
    reason="Requires signed offline VM1 risk replay",
)
def test_paper_risk_journal(coverage_db, client, tmp_path, monkeypatch):
    import hashlib
    import hmac
    import json
    from uuid import UUID

    from sqlalchemy import text

    from app.api.routes.quantitative_receipts import router
    from app.core.security import require_orchestrator
    from app.models.arm_a import Standby
    from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
    from app.services.quantitative_receipt import register_receipt

    def load_revision(path):
        spec = importlib.util.spec_from_file_location("revision", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    payload = json.loads(Path(os.environ["ARM_A_RISK_REPLAY"]).read_text())
    contract = payload["contract"]
    risk = load_revision(
        Path(__file__).parents[1] / "alembic/versions/ae003ace0003_paper_risk.py"
    )
    decisions = load_revision(
        Path(__file__).parents[1] / "alembic/versions/ae005ace0005_decisions.py"
    )
    outbox = load_revision(
        Path(__file__).parents[1]
        / "alembic/versions/b6a482ef0901_mission_control_outbox.py"
    )
    outbox.SOURCES = {}  # Exercise the exact shared table without unrelated source triggers.
    engine = coverage_db
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        outbox.upgrade()
        risk.upgrade()
        decisions.upgrade()
    try:
        client.app.include_router(router)
        client.app.dependency_overrides[require_orchestrator] = lambda: None
        endpoint = "/v1/research/quantitative-receipts"
        with Session(engine) as db:
            db.add(Standby(id=UUID(contract["agent_id"]), **contract["registration"]))
            db.commit()
        for env, key in (
            ("SIGNING", "feed"),
            ("RISK", "risk"),
            ("AUTHORITY", "authority"),
        ):
            path = tmp_path / key
            path.write_text(key * 12)
            monkeypatch.setenv("ARM_A_" + env + "_KEY_FILE", str(path))
        monkeypatch.setenv(
            "ARM_A_BULLETPROOF_COMMIT", payload["frame"]["receipt"]["source_commit"]
        )
        path = "/v1/arm-a/" + contract["agent_id"]
        terms = contract["terms"]
        for changes in ({"leverage": 2}, {"cluster_cents": 999999}):
            bad = terms | {"paper_risk": terms["paper_risk"] | changes}
            assert client.post(path + "/preview", json=bad).status_code == 422
        preview = client.post(path + "/preview", json=terms).json()
        assert preview["proposal"] == contract
        assert client.post(path + "/confirm", json=preview).status_code == 201
        assert client.get(path + "/paper-risk/input").status_code == 404
        frame = payload["frame"]
        response = client.post(endpoint, json=frame | {"registered_by": "replay"})
        assert response.status_code == 201, response.text[:300]
        grant = client.get(path + "/paper-risk/input").json()
        assert (
            grant["signature"]
            == hmac.new(
                b"authority" * 12,
                (preview["digest"] + frame["receipt"]["receipt_digest"]).encode(),
                hashlib.sha256,
            ).hexdigest()
        )
        first, second = [x | {"registered_by": "replay"} for x in payload["events"]]
        assert (
            client.post(endpoint, json=first | {"signature": "a" * 64}).status_code
            == 409
        )
        with Session(engine) as db:
            register_receipt(db, QuantitativeReceiptCreate(**first))
            assert db.scalar(text("select count(*) from mission_control_outbox")) == 1
            db.rollback()
            assert db.scalar(text("select count(*) from mission_control_outbox")) == 0
        assert client.get(path + "/paper-risk").json() == []
        relay = importlib.util.spec_from_file_location(
            "risk_relay", Path(__file__).parents[2] / "worker/scripts/arm_a_publish.py"
        )
        publisher = importlib.util.module_from_spec(relay)
        relay.loader.exec_module(publisher)
        for item in (first, first, second):
            envelope = {k: item[k] for k in ("receipt", "signature")}
            assert (
                publisher.publish(client, envelope) == item["receipt"]["receipt_digest"]
            )
        a, b = client.get(path + "/paper-risk").json()
        assert [a["status"], b["status"]] == ["reserved", "veto"]
        client.app.include_router(arm_a.projection_router)
        token = "projection-fixture" * 3
        token_file = tmp_path / "projection"
        token_file.write_text(token)
        monkeypatch.setenv("ARM_A_PROJECTION_TOKEN_FILE", str(token_file))
        assert client.get("/v1/arm-a/projection").status_code == 403
        headers = {"X-Arm-Projection": token}
        visible = client.get("/v1/arm-a/projection", headers=headers).json()
        assert visible["latest"]["event_id"] == b["event_id"]
        assert visible["feed"] == "observed" and visible["positions"] is None
        assert contract["agent_id"] not in json.dumps(visible)
        assert b["sequence"] == 2 and "gross_limit" in b["reasons"]
        assert a["metrics"]["headroom"] and not a["dispatch_authority"]
        assert client.get(path + "/paper-risk?after=1").json() == [b]
        with Session(engine) as db:
            ids = set(
                db.scalars(text("select source_event_id from mission_control_outbox"))
            )
            assert ids == {a["event_id"], b["event_id"]}
        monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(seconds=2))
        assert client.get(path + "/paper-risk/input").status_code == 409
        monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(seconds=16))
        assert (
            client.get("/v1/arm-a/projection", headers=headers).json()["feed"]
            == "degraded"
        )
        client.app.dependency_overrides.pop(require_founder_channel)
        assert client.get(path + "/paper-risk").status_code == 401
    finally:
        with (
            engine.begin() as conn,
            Operations.context(MigrationContext.configure(conn)),
        ):
            decisions.downgrade()
            risk.downgrade()
            outbox.downgrade()
