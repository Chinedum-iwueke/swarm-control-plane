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


def test_capacity_and_isolation(client):
    rows = [register(client, i).json() for i in range(1, 6)]
    assert register(client, 6).status_code == 422
    assert register(client).status_code == 409
    assert len(client.get(ROSTER).json()) == 5
    for key in ("session_id", "context_id", "journal_id", "agent_id"):
        assert len({r[key] for r in rows}) == 5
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


def test_simultaneous_confirmations(client, engine, monkeypatch):
    path = "/v1/arm-a/" + register(client).json()["agent_id"]
    proposals = [
        client.post(path + "/preview", json=TERMS | {"max_calls": n}).json()
        for n in (1, 2)
    ]
    barrier = Barrier(2, timeout=10)
    save = arm_a.save

    def simultaneous(db, row):
        barrier.wait()
        save(db, row)

    monkeypatch.setattr(arm_a, "save", simultaneous)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda p: client.post(path + "/confirm", json=p).status_code, proposals
            )
        )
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
