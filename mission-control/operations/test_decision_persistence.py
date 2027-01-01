"""Run with test-disposable.sh against migrated PostgreSQL."""

import os
from uuid import uuid4

import pytest


@pytest.mark.skipif(
    os.environ.get("MC_RENEW_TEST") != "disposable", reason="isolated Postgres"
)
def test_journal_survives_retry_and_rolls_back_with_completion():
    from datetime import UTC, datetime, timedelta

    from app.api.routes.task_runtime import complete_task
    from app.api.routes.tasks import decision_detail, decision_history
    from app.core.security import create_task_lease_token
    from app.db.session import SessionLocal, engine
    from app.models import Agent, Task
    from app.schemas.task import TaskCompleteRequest
    from app.services.decision_journal import receipt
    from app.services.tasks import append_task_event

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    with SessionLocal() as db:
        agent = Agent(
            slug="journal-test",
            display_name="Reviewer",
            role="review",
            machine="test",
            hermes_profile="test",
        )
        task = Task(
            task_number="JT-1",
            project="test",
            task_type="alpha_discovery",
            title="Test",
            objective="Test",
            status="succeeded",
            priority=1,
            risk_level=1,
            created_by="test",
            plan_digest="a" * 64,
        )
        db.add_all([agent, task])
        db.flush()
        agent_id, task_id = agent.id, task.id

        def complete(n):
            task.attempt_count = n
            decision = {"reason_code": "await_data", "reason": f"reason {n}"}
            result = {
                "task_attempt": n,
                "success": True,
                "summary": {"alpha_discovery_output": {"abstention": decision}},
            }
            if n <= 2:
                lease = create_task_lease_token()
                task.assigned_agent_id = agent_id
                task.status = "running"
                task.lease_token_prefix = lease.prefix
                task.lease_token_digest = lease.digest
                task.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)
                db.flush()
                response = complete_task(
                    task_id,
                    TaskCompleteRequest(lease_token=lease.token, result=result),
                    agent,
                    db,
                )
                assert task.assigned_agent_id is None
                return response.event.id
            return append_task_event(
                db,
                task,
                "task_completed",
                "done",
                agent_id=agent_id,
                payload={"result": result, **receipt(task, agent_id, result)},
            ).id

        first, second = complete(1), complete(2)
        db.commit()
        complete(3)
        db.rollback()
        top = decision_history(db, agent_id=agent_id, limit=1)
        assert top["before"] == str(second)
        assert decision_history(db, task_id=task_id, before=second)["items"][0][
            "event_id"
        ] == str(first)
        assert decision_history(db, agent_id=uuid4())["items"] == []
        assert decision_detail(first, db)["entries"][0]["rationale"] == "reason 1"
