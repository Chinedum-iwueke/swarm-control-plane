"""Verify recorded transfers with migrated tables, without production access."""

import os
from datetime import UTC, datetime, timedelta

import pytest


@pytest.mark.skipif(
    os.getenv("MC_RENEW_TEST") != "disposable", reason="disposable PostgreSQL only"
)
def test_recorded_handoff():
    from app.db.session import SessionLocal, engine
    from app.models import Agent, Task
    from app.models.alpha_discovery import AlphaDiscoveryCycle, AlphaResearchMandate
    from app.services.alpha_discovery import _event
    from app.services.evidence import EvidenceAccessContext
    from app.services.mission_control_telemetry import read_log, snapshot
    from app.services.tasks import append_task_event

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    access = EvidenceAccessContext(
        actor="test", projects=frozenset({"workspace"}), max_access_class="internal"
    )
    now = datetime.now(UTC)
    with SessionLocal() as db:
        mandate = AlphaResearchMandate(
            mandate_key="test-transfer",
            version="1",
            objective="test",
            specification={},
            budget={},
            mandate_digest="1" * 64,
            created_by="test",
            valid_from=now,
            valid_until=now + timedelta(hours=1),
        )
        a, b = [
            Agent(
                slug=f"transfer-{n}",
                display_name=n,
                role="research",
                machine="test",
                hermes_profile="test",
            )
            for n in ("first", "second")
        ]
        db.add_all([mandate, a, b])
        db.flush()
        cycle = AlphaDiscoveryCycle(
            mandate_id=mandate.id,
            ordinal=1,
            next_action="wait",
            context={},
            cycle_digest="2" * 64,
        )
        db.add(cycle)
        db.flush()
        src, dst = [
            Task(
                task_number="transfer-" + stage,
                project="workspace",
                task_type="alpha_discovery",
                title="Test",
                objective="Test",
                priority=1,
                risk_level=0,
                created_by="test",
                plan_digest=str(i) * 64,
                status="succeeded",
                attempt_count=i,
                input_contract={
                    "mandate_id": str(mandate.id),
                    "cycle_id": str(cycle.id),
                    "stage": stage,
                },
            )
            for i, stage in enumerate(("intelligence", "hypothesis"), 1)
        ]
        db.add_all([src, dst])
        db.flush()
        completion = append_task_event(
            db, src, "task_completed", "private", agent_id=a.id
        )
        transfer = _event(
            db,
            mandate,
            "hypothesis_task_created",
            {
                "previous_task": str(src.id),
                "previous_attempt": 1,
                "task_id": str(dst.id),
            },
            cycle,
        )
        dst.assigned_agent_id = b.id
        dst.status = "leased"
        dst.lease_expires_at = now + timedelta(minutes=5)
        dst.last_execution_heartbeat_at = now
        append_task_event(db, dst, "task_leased", "private", agent_id=b.id)

        def assigned():
            at = datetime.now(UTC)
            events = read_log(
                db, access, "tasks", None, now - timedelta(minutes=1), at, at, 100
            )[0]
            return next(e for e in events if e["kind"] == "agent.task.assigned")

        event = assigned()
        assert event["agent_id"] == str(b.id) and "private" not in str(event)
        link = event["details"]["handoff"]
        assert link["from_agent_id"] == str(a.id) and link["completion_id"] == str(
            completion.id
        )
        assert link["record_digest"] == transfer.event_digest
        (task,) = snapshot(db, access)["tasks"]
        assert task["observation"]["state"] == "awaiting_start" and task["attempt"] == 2
        src.project = "outside"
        db.flush()
        assert "handoff" not in assigned()["details"]
        src.project = "workspace"
        append_task_event(db, src, "task_completed", "duplicate", agent_id=b.id)
        assert "handoff" not in assigned()["details"]
