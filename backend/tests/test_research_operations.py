import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from app.models import FounderNotification, Task
from app.models.alpha_campaign import AlphaCampaignAttempt
from app.models.alpha_discovery import (
    AlphaDiscoveryCycle,
    AlphaDiscoveryEvent,
    AlphaResearchMandate,
)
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


@pytest.fixture
def temporary_db():
    if not os.getenv("RDI_TEST_PORT"):
        pytest.skip("requires disposable local Postgres")
    host = os.environ.get("RDI_TEST_SOCKET", "127.0.0.1")
    engine = create_engine(
        "postgresql+psycopg://postgres@/postgres",
        connect_args={"host": host, "port": int(os.environ["RDI_TEST_PORT"])},
    )
    with Session(engine) as db:
        db.execute(text("SET LOCAL search_path=pg_temp"))
        # Temporary tables shadow all application tables for this connection.
        for model in (
            ops.Campaign,
            ops.Event,
            Task,
            FounderNotification,
            AlphaCampaignAttempt,
            AlphaDiscoveryCycle,
            AlphaDiscoveryEvent,
            AlphaResearchMandate,
        ):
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
        yield db


@pytest.mark.parametrize(
    "stage,phase",
    [
        ("intelligence", "intelligence_synthesis"),
        ("hypothesis", "hypothesis_generation"),
        ("representation", "representation_selection"),
    ],
)
def test_pre_campaign_intervention(temporary_db, stage, phase):
    from app.services import research_learning as learning

    db = temporary_db
    mid, cycle_id, tid, cid = uuid4(), uuid4(), uuid4(), uuid4()
    db.execute(insert(AlphaResearchMandate).values(id=mid, mandate_digest="a" * 64))
    db.execute(
        insert(AlphaDiscoveryCycle).values(
            id=cycle_id,
            cycle_digest="b" * 64,
            mandate_id=mid,
            status="needs_attention",
            phase=phase,
            context={
                "founder_research_idea": {
                    "idea": "Frozen question?",
                    "idea_digest": "7" * 64,
                }
            },
            **{stage + "_task_id": tid},
        )
    )
    db.execute(
        insert(Task).values(
            id=tid,
            project="systematic-research",
            task_type="alpha_discovery",
            status="failed",
            created_by="alpha-continuous-director",
            attempt_count=1,
            plan_digest="c" * 64,
            input_contract={
                "stage": stage,
                "mandate_id": str(mid),
                "mandate_digest": "a" * 64,
                "cycle_id": str(cycle_id),
                "context": {"private": "excluded"},
            },
            approval_policy={
                "kind": "canonical_research_mandate",
                "mandate_digest": "a" * 64,
            },
        )
    )
    if stage == "intelligence":
        from sqlalchemy import update
        db.execute(update(Task).where(Task.id == tid).values(status="succeeded"))
        cycle = db.get(AlphaDiscoveryCycle, cycle_id)
        cycle.next_action = "repair_discovery_evidence_access"
        rejected = AlphaDiscoveryEvent(
            mandate_id=mid, cycle_id=cycle_id, sequence=1,
            event_type="discovery_evidence_access_blocked",
            payload={"task_id": str(uuid4())}, event_digest="9"*64,
        )
        db.add(rejected)
        with pytest.raises(HTTPException):
            learning.task_binding(db, tid)
        rejected.payload = {"task_id": str(tid)}
        assert learning.task_binding(db, tid)["handoff_rejection"] == "9"*64
        cycle.next_action = "other"
        with pytest.raises(HTTPException):
            learning.task_binding(db, tid)
        cycle.status, cycle.phase = "rejected", "complete"
        cycle.research_brief = {"investigation_handoff": {
            "assessment_task": str(tid), "receipt_digest": "f"*64,
            "summary": {"status": "insufficient"}}}
        with pytest.raises(HTTPException):
            learning.task_binding(db, tid)
        rejected.event_type = "discovery_investigation_assessed"
        rejected.payload = {"task_id": str(tid), "status": "insufficient", "receipt_digest": "f"*64}
        assert learning.task_binding(db, tid)["handoff_rejection"] == "9"*64
        cycle.hypothesis_task_id = uuid4()
        with pytest.raises(HTTPException):
            learning.task_binding(db, tid)
        cycle.hypothesis_task_id = None
        cycle.status, cycle.phase = "needs_attention", phase
        db.delete(rejected)
        db.execute(update(Task).where(Task.id == tid).values(status="failed"))
    binding = learning.task_binding(db, tid)
    assert binding["cycle_id"] == cycle_id and binding["discovery_stage"] == stage
    assert binding["question"] == "Frozen question?"
    assert "private" not in str(binding) and "source_candidate_id" not in binding
    report = learning.DiscoveryIntervention(
        intervention_id=uuid4(),
        task_id=tid,
        mandate_id=mid,
        expected_mandate_digest="a" * 64,
        expected_cycle_digest="b" * 64,
        expected_plan_digest="c" * 64,
        expected_attempt=1,
        discovery_stage=stage,
        stage="representation" if stage == "representation" else "discovery",
        kind="implementation_repair",
        reason="Observed failure",
        change="Corrected alignment",
        operator_seconds=42,
        before_digest="d" * 64,
        after_digest="e" * 64,
        test_receipt_digest="f" * 64,
        regression_test="test_alignment",
        discovery_check="verify_delivery_capacity",
    )
    save = learning.record_discovery_intervention
    for change in (
        {"expected_attempt": 2},
        {"expected_plan_digest": "0" * 64},
        {"expected_cycle_digest": "0" * 64},
        {"expected_mandate_digest": "0" * 64},
    ):
        with pytest.raises(HTTPException) as err:
            save(db, cycle_id, report.model_copy(update=change))
        assert err.value.status_code == 409
    cycle = db.get(AlphaDiscoveryCycle, cycle_id)
    setattr(cycle, stage + "_task_id", uuid4())
    with pytest.raises(HTTPException):
        save(db, cycle_id, report)
    setattr(cycle, stage + "_task_id", tid)
    saved = save(db, cycle_id, report)
    assert saved.actor == "orchestrator-reported" and saved.sequence == 1
    assert learning.correction_reminders(db) == [
        {"check": report.discovery_check, "operator_report_digest": saved.event_digest}
    ]
    campaign = NS(
        id=cid,
        campaign_digest="1" * 64,
        specification={"research_queue": []},
        status="running",
        next_action="test",
    )
    assert not learning.campaign_ledger(db, campaign)["interventions"]
    db.execute(
        insert(AlphaCampaignAttempt).values(
            campaign_id=cid, source_candidate_id=uuid4()
        )
    )
    cycle.campaign_id = cid
    cycle.status = "running"
    db.flush()
    assert save(db, cycle_id, report).event_digest == saved.event_digest
    for change in ({"operator_seconds": 99}, {"intervention_id": uuid4()}):
        with pytest.raises(HTTPException):
            save(db, cycle_id, report.model_copy(update=change))
    assert db.scalars(select(AlphaDiscoveryEvent)).one() == saved
    ledger = learning.campaign_ledger(db, campaign)
    assert ledger["operator_seconds_reported"] == 42
    assert ledger["counts"]["reported_interventions"] == 1
    assert not ledger["attempts"][0]["intervention_events"]
    assert not ledger["execution_authority"]
    assert (
        ops.snapshot(db, campaign)["reports"][0]["event_digest"] == saved.event_digest
    )


def test_dispatch_outbox_and_revision_in_postgres(temporary_db):
    with temporary_db as db:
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
