"""Rollback-only inspection with real task event and attempt bindings."""

import os

import pytest


@pytest.mark.skipif(
    os.getenv("MC_RENEW_TEST") != "disposable", reason="Disposable PostgreSQL only"
)
def test_experiment_heartbeats_and_report():
    from app.db.session import SessionLocal, engine
    from app.models import Agent, Task
    from app.services.live_inspection import inspect_execution
    from app.services.tasks import append_task_event

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    with SessionLocal() as db:
        worker = Agent(
            slug="monitor",
            display_name="Tester",
            role="analyst",
            machine="test",
            hermes_profile="test",
        )
        task = Task(
            task_number="MONITOR-1",
            project="test",
            task_type="research_experiment",
            title="Test",
            objective="Test",
            priority=1,
            risk_level=0,
            created_by="test",
            plan_digest="a" * 64,
            status="failed",
            attempt_count=1,
            input_contract={},
        )
        db.add_all([worker, task])
        db.flush()

        def record(kind, **payload):
            return append_task_event(
                db, task, kind, "test", agent_id=worker.id, payload=payload
            )

        record("task_failed")
        task.attempt_count = 2
        for done in range(35):
            record(
                "task_heartbeat",
                progress={
                    "completed_step_count": done,
                    "total_step_count": 36,
                    "current_step": "report-finding",
                    "secret": "never expose",
                },
            )
        task.status = "succeeded"
        task.result = {
            "summary": {
                "evidence_sha256": "d" * 64,
                "verdict": "rejected",
                "out_of_sample": {"annualized_sharpe": -0.1},
                "audit_passed": False,
            }
        }
        completion = record("task_completed", result=task.result)
        current = inspect_execution(db, None, task.id, None, 0)["task"]
        assert current["experiment"]["event_id"] == str(completion.id)
        assert current["experiment"]["verdict"] == "rejected"
        assert len(current["measurements"]) == 32
        assert current["measurements"][0]["values"] == {
            "completed_steps": 34,
            "total_steps": 36,
        }
        assert "never expose" not in str(current)
        prior = inspect_execution(db, None, task.id, 1, 0)["task"]
        assert not prior["measurements"] and not prior["experiment"]
        assert prior["events"][0]["type"] == "task_failed"
