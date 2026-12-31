"""Cross-package test; run with backend and worker/src plus both test dirs on PYTHONPATH."""
from datetime import UTC, datetime, timedelta
import os
import runpy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import agent_research, research
from app.contracts.discovery_reasoning import bind_reasoning, PATHS
from app.core.security import get_current_agent, require_orchestrator
from app.db.session import get_db
from app.services import statistical_memory as service
from swarm_worker.executors.alpha_discovery import _schema, _prompt_context
from test_disc010_memory import episode, store
from test_disc010_publish import MODULE as publisher
from test_discovery_reasoning import proposal


@pytest.fixture
def registry(monkeypatch):
    socket = os.getenv("ASD006_TEST_SOCKET")
    if not socket:
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        service.observations.create(engine)
        yield engine
        engine.dispose()
        return
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine = create_engine("postgresql+psycopg://postgres@/postgres",
                           connect_args={"host": socket, "port": 5432})
    migration = runpy.run_path(str(Path(__file__).resolve().parents[1] /
        "backend/alembic/versions/a506dc010001_statistical_memory.py"))
    with engine.connect() as conn, conn.begin() as tx:
        conn.execute(text("SET LOCAL search_path=pg_temp"))
        service.QuantitativeProducerReceipt.__table__.create(conn)
        for model in (service.Agent, service.RolePackage, service.PackageDeployment):
            model.__table__.create(conn)
        with Operations.context(MigrationContext.configure(conn)):
            migration["upgrade"]()
        yield conn
        with Operations.context(MigrationContext.configure(conn)):
            migration["downgrade"]()
        tx.rollback()
    engine.dispose()


@pytest.mark.parametrize("verdict", ["accept", "reject"])
def test_review_to_successor(tmp_path, episode, proposal, monkeypatch, verdict, registry):
    now = datetime.now(UTC)
    expiry = int(now.timestamp()) + 7200
    sample = store.Sample(population="1"*64, snapshot="2"*64, start=100, end=1000)
    _, replay = episode
    inputs = replay(raw=True, sample=sample.key, expires=expiry)
    with store.ledger(tmp_path / "memory.db") as ledger:
        packet = store.institutional_packet(ledger, sample=sample, venue="bybit",
            required_columns=["close"], cleared_until=expiry, **inputs)
    memory = packet["memory"]
    registered = SimpleNamespace(registered_by="publisher", dataset_digest="3"*64,
        source_commit="a"*40, receipt={"result": dict(final_oos_opened=False,
        research_timeframe="5m", trials=[dict(trial_digest=memory["trial"],
        trial_contract=memory["contract"], question_candidate=True)])})
    app = FastAPI()
    app.include_router(research.router)
    app.include_router(agent_research.router)
    reviewer = SimpleNamespace(id=uuid4(), slug="reviewer", capabilities=[])
    base = "/v1/agent/research/statistical-observations"
    admin = "/v1/research/statistical-observations"
    candidate, context = proposal
    context["method_design_policy"].update(discovery_programs=["statistical"],
                                           discovery_choice_paths=list(PATHS))
    context["data_availability"] = {"panels": [
        dict(venue="bybit", instrument=name, columns=["close"], timeframe="1m", rows=500,
             visibility="content_admitted") for name in ("ETHUSDT", "SOLUSDT")]}
    with Session(registry, join_transaction_mode="create_savepoint") as db, TestClient(app) as client:
        if registry.dialect.name == "postgresql":
            db.add(service.QuantitativeProducerReceipt(**vars(registered), milestone="DISC-010",
                   producer="synthetic", producer_version="1", result_digest="4"*64,
                   receipt_digest=memory["binding"]["parent"]))
            db.commit()
        else:
            monkeypatch.setattr(service, "_source", lambda db, m: registered)
        app.dependency_overrides[get_db] = lambda: db
        assert client.post(admin, json=packet).status_code == 401
        app.dependency_overrides[require_orchestrator] = lambda: None
        assert client.post(admin, json=dict(packet, investigator="reviewer")).status_code == 422
        assert client.post(admin, json=dict(packet, memory_digest="c"*64)).status_code == 422
        if registry.dialect.name != "postgresql":
            monkeypatch.setattr(service, "reviewer_ready", lambda db, slug: False)
        assert client.post(admin, json=packet).status_code == 409
        if registry.dialect.name == "postgresql":
            db.add(service.Agent(id=reviewer.id, slug=reviewer.slug, display_name="Tester",
                   role="review", machine="fixture", hermes_profile="test", status="idle",
                   capabilities=[service.CAPABILITY], last_heartbeat_at=now))
            package = service.RolePackage(name=service.ROLE, version="1",
                    manifest={"required_capabilities": [service.CAPABILITY]},
                    manifest_digest="4"*64, signature="test", source_repository="fixture",
                    source_commit="b"*40, created_by="fixture")
            db.add(package)
            db.flush()
            db.add(service.PackageDeployment(agent_id=reviewer.id, package_id=package.id,
                                             deployed_by="fixture"))
            db.commit()
        else:
            monkeypatch.setattr(service, "reviewer_ready", lambda db, slug: slug == reviewer.slug)
        pin = publisher.submit_observation(client, packet)
        assert publisher.submit_observation(client, packet) == pin
        assert not service.select_lessons(db, context, now)
        assert client.get(base).status_code == 401
        app.dependency_overrides[get_current_agent] = lambda: reviewer
        assert client.get(base).status_code == 403
        reviewer.capabilities = [service.CAPABILITY]
        if registry.dialect.name != "postgresql":
            monkeypatch.setattr(agent_research, "_require_role", lambda *a, **kw: None)
        assert client.get(base).json() == {"pending": [pin]}
        url = f"{base}/{pin}"
        reviewer.slug = "author"
        assert client.get(url).status_code == 404
        reviewer.slug = "reviewer"
        assert client.get(url).json() == packet
        decision = dict(verdict=verdict, reason="Checked reverse-direction estimate against frozen floor.")
        assert client.post(url+"/review", json=decision).status_code == 200
        assert client.post(url+"/review", json=decision).status_code == 200
        assert not client.get(base).json()["pending"]
        lessons = service.select_lessons(db, context, now)
        if verdict == "reject":
            assert not lessons
            return
        lesson, = lessons
        assert lesson["observations"][0]["outcome"] == "supports_rival"
        assert not service.select_lessons(db, context, now + timedelta(hours=3))
        assert not service.select_lessons(db, dict(context, data_availability={"panels": []}), now)
        context["reviewed_observations"] = lessons
        for stage in ("intelligence", "hypothesis", "representation"):
            assert _prompt_context(SimpleNamespace(stage=stage, context=context))["reviewed_observations"] == lessons
        props = _schema("hypothesis", context=context)["properties"]["candidates"]["items"]["properties"]
        uses = props["discovery_reasoning"]["properties"]["observation_use"]
        assert uses["items"]["properties"]["pin"]["enum"] == [pin]
        candidate["discovery_reasoning"]["program"] = "statistical"
        use = dict(pin=pin, decision="adapt", rationale="The reverse relationship also crossed the floor.",
                   test_implication="Test whether matching common volatility removes both directions.")
        candidate["discovery_reasoning"]["observation_use"] = [use]
        with pytest.raises(ValueError, match="scope mismatch"):
            bind_reasoning(candidate, context)
        candidate["data"].update(venue="bybit", instruments=["ETHUSDT","SOLUSDT"], required_fields=["close"])
        result = bind_reasoning(candidate, context)
        assert result["observation_lineage"][0]["pin"] == pin
        assert not result["scientific_approval"]
        use["pin"] = "0"*64
        with pytest.raises(ValueError, match="delivered"):
            bind_reasoning(candidate, context)
        assert service.current(db, context, now)
        assert client.post(f"{admin}/{pin}/revoke", json={"reason": "Source distribution permission withdrawn."}).status_code == 200
        assert not service.current(db, context, now)
        assert not service.select_lessons(db, context, now)
