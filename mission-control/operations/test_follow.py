"""Entity replay on a fresh disposable PostgreSQL database."""

import os
from datetime import UTC, datetime, timedelta

import pytest


@pytest.mark.skipif(
    os.getenv("MC_RENEW_TEST") != "disposable", reason="Disposable database only"
)
def test_follow_pagination_and_access():
    from app.db.session import SessionLocal, engine
    from app.models import Agent, Task
    from app.services.evidence import EvidenceAccessContext
    from app.services.mission_control_telemetry import read_events
    from app.services.tasks import append_task_event

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    access = EvidenceAccessContext(
        actor="test", projects=frozenset({"scope"}), max_access_class="internal"
    )
    with SessionLocal() as db:
        agents = [
            Agent(
                slug="follow" + str(i),
                display_name="Same",
                role="worker",
                machine="test",
                hermes_profile="test",
            )
            for i in range(2)
        ]
        db.add_all(agents)
        db.flush()
        tasks = []
        for i, project in enumerate(["scope", "scope", "private"]):
            t = Task(
                task_number="FOLLOW-" + str(i),
                project=project,
                task_type="alpha_discovery",
                title="Same",
                objective="test",
                priority=1,
                risk_level=0,
                created_by="test",
                plan_digest="a" * 64,
                status="running",
                attempt_count=1,
                input_contract={},
            )
            db.add(t)
            db.flush()
            tasks.append(t)
            for kind in ("task_started", "task_heartbeat", "task_completed"):
                append_task_event(db, t, kind, "test", agent_id=agents[i % 2].id)
        now = datetime.now(UTC)
        for focus in ("agent:" + str(agents[0].id), "task:" + str(tasks[0].id)):
            first = read_events(
                db, access, follow=focus, window="1h", per_source=1, now=now
            )
            assert first["has_more"]
            second = read_events(
                db,
                access,
                follow=focus,
                window="1h",
                cursor=first["next_cursor"],
                now=now + timedelta(seconds=1),
            )
            assert second["until"] == first["until"]
            records = first["events"] + second["events"]
            assert [e["details"]["source_event_type"] for e in records] == [
                "task_started",
                "task_heartbeat",
                "task_completed",
            ]
            assert all(e["task_id"] == str(tasks[0].id) for e in records)
            assert records[-1]["details"]["journal_source"] == "alpha_discovery"

        from uuid import uuid4

        from app.models.evidence import CanonicalEvidenceObject
        from app.services.knowledge_activity import record_retrieval

        objects = []
        for level in ("internal", "restricted"):
            obj = CanonicalEvidenceObject(
                id=uuid4(),
                schema_version="canonical-identity-v1.0.0",
                object_schema_version="canonical-evidence-v1.0.0",
                object_type="claim",
                content_version="test",
                content_digest="e" * 64,
                producer={},
                project="scope",
                access_class=level,
                authority_class="institutional",
                payload={},
                created_by="test",
            )
            db.add(obj)
            objects.append(obj)
        db.flush()
        record_retrieval(
            db,
            [{"object_id": o.id} for o in objects],
            ["exact"],
            "test",
            task_id=tasks[0].id,
        )
        for target in ("task:" + str(tasks[0].id), "object:" + str(objects[0].id)):
            page = read_events(db, access, follow=target)
            hits = [e for e in page["events"] if e["kind"] == "knowledge.retrieved"]
            assert len(hits) == 1 and hits[0]["object_id"] == str(objects[0].id)
        assert not read_events(db, access, follow="object:" + str(objects[1].id))[
            "events"
        ]
