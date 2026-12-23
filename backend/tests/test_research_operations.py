import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from app.models import FounderNotification, Task
from app.services import research_operations as ops
from fastapi import HTTPException
from sqlalchemy import create_engine, insert, select, text
from sqlalchemy.orm import Session


def test_modes_hold_plans_not_leases_and_direct_consumes_attempt():
    task = NS(id=uuid4(), plan_digest="a" * 64, attempt_count=0)
    assert not ops.held(None, task)
    event = NS(payload={"mode": "assisted"})
    assert not ops.held(event, task)
    event.payload["mode"] = "guided"
    assert ops.held(event, task)
    event.payload["released"] = {
        str(task.id): {"plan_digest": task.plan_digest, "attempt_count": 0}
    }
    task.attempt_count += 1
    assert not ops.held(event, task)
    event.payload["mode"] = "direct"
    assert ops.held(event, task)
    task.attempt_count = 0
    assert not ops.held(event, task)
    task.plan_digest = "b" * 64
    assert ops.held(event, task)


def test_attention_is_observed_not_simulated():
    now = datetime.now(UTC)
    event = NS(created_at=now - timedelta(hours=1), payload={"mode": "assisted"})
    t = NS(status="queued", updated_at=now - timedelta(minutes=16))
    assert "queued" in ops.issue(event, t, now)
    t.status = "pending_approval"
    assert not ops.issue(event, t, now)
    t.status = "running"
    t.lease_expires_at = now + timedelta(minutes=1)
    t.last_execution_heartbeat_at = now
    assert not ops.issue(event, t, now)
    t.last_execution_heartbeat_at = now - timedelta(minutes=4)
    assert ops.issue(event, t, now) == "execution_heartbeat_stale"
    assert ops.issue(event, t, t.lease_expires_at) == "lease_expired"


@pytest.mark.skipif(
    not os.getenv("RDI_TEST_PORT"), reason="requires disposable local Postgres"
)
def test_dispatch_outbox_and_revision_in_postgres():
    engine = create_engine(
        f"postgresql+psycopg://postgres@127.0.0.1:{int(os.environ['RDI_TEST_PORT'])}/postgres"
    )
    with Session(engine) as db:
        db.execute(text("SET LOCAL search_path=pg_temp"))
        # Temporary tables shadow all application tables for this connection.
        for model in (ops.Campaign, ops.Event, Task, FounderNotification):
            from sqlalchemy.schema import CreateTable

            ddl = str(
                CreateTable(
                    model.__table__, include_foreign_key_constraints=[]
                ).compile(engine)
            )
            db.execute(
                text(
                    ddl.replace("CREATE TABLE", "CREATE TEMP TABLE").replace(
                        " NOT NULL", ""
                    )
                )
            )
        cid, tid = uuid4(), uuid4()
        digest = "a" * 64
        candidate = uuid4()
        db.execute(
            insert(ops.Campaign).values(
                id=cid,
                project="bulletproof-bt",
                status="running",
                campaign_key="test",
                campaign_digest=digest,
                specification={
                    "research_queue": [
                        {
                            "source_candidate_id": str(candidate),
                            "source_candidate_digest": "f" * 64,
                        }
                    ]
                },
            )
        )
        db.execute(
            insert(Task).values(
                id=tid,
                task_type="alpha_research_execution",
                status="queued",
                plan_digest="b" * 64,
                approval_policy={"campaign_digest": digest},
                attempt_count=0,
            )
        )
        campaign = db.get(ops.Campaign, cid)
        task = db.get(Task, tid)
        assert ops.dispatch_allowed(db, task)
        command = ops.Command(
            expected_campaign_digest=digest, expected_revision=None, mode="direct"
        )
        event = ops.apply(db, campaign, command)
        with pytest.raises(HTTPException):
            ops.apply(db, campaign, command)
        assert ops.holds(db) == [tid] and not ops.dispatch_allowed(db, task)
        assert ops.snapshot(db, campaign)["tasks"][0]["held"]
        for _ in range(2):
            ops.reconcile_alerts(db, datetime.now(UTC))
        alert = db.scalars(select(FounderNotification)).one()
        assert alert.state == "pending"
        command = command.model_copy(
            update={
                "expected_revision": event.event_digest,
                "task_id": tid,
                "plan_digest": task.plan_digest,
                "attempt_count": 0,
            }
        )
        ops.apply(db, campaign, command)
        assert ops.dispatch_allowed(db, task)
        ops.reconcile_alerts(db, datetime.now(UTC))
        assert alert.state == "superseded"
        task.attempt_count += 1
        assert not ops.dispatch_allowed(db, task)
        from app.services.research_learning import (
            Intervention,
            correction_reminders,
            record_intervention,
        )

        report = Intervention(
            intervention_id=uuid4(),
            task_id=tid,
            expected_campaign_digest=digest,
            expected_plan_digest=task.plan_digest,
            expected_attempt=task.attempt_count,
            source_candidate_id=candidate,
            source_candidate_digest="f" * 64,
            stage="method",
            kind="scientific_correction",
            reason="private failure context",
            change="private fix details",
            operator_seconds=10,
            before_digest="a" * 64,
            after_digest="b" * 64,
            test_receipt_digest="c" * 64,
            regression_test="test_clock",
            discovery_check="check_point_in_time_alignment",
        )
        with pytest.raises(HTTPException):
            record_intervention(
                db, campaign, report.model_copy(update={"expected_attempt": 0})
            )
        saved = record_intervention(db, campaign, report)
        task.attempt_count += 1
        assert (
            record_intervention(db, campaign, report).event_digest == saved.event_digest
        )
        with pytest.raises(HTTPException):
            record_intervention(
                db, campaign, report.model_copy(update={"intervention_id": uuid4()})
            )
        assert correction_reminders(db) == [
            {
                "check": report.discovery_check,
                "operator_report_digest": saved.event_digest,
            }
        ]
        assert ops.snapshot(db, campaign)["reports"][0]["change"] == report.change
        db.rollback()
