from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Row
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.services.live_inspection import (
    check_binding,
    inspect_execution,
    inspect_task,
    native_result,
    progress_sample,
)
from fastapi import HTTPException

NOW = datetime.now(UTC)


def task():
    return Row(
        id=uuid4(),
        task_type="alpha_research_execution",
        task_number="E",
        title="test",
        attempt_count=2,
        max_attempts=3,
        assigned_agent_id=None,
        plan_digest="d" * 64,
        status="succeeded",
        input_contract={"stage": "execute"},
        approval_policy={},
        result={
            "summary": {
                "receipt_digest": "a" * 64,
                "alpha_campaign_attempt": {
                    "produced_by": "bulletproof_bt",
                    "attempt_key": "run-1",
                    "source_commit": "b" * 40,
                    "gate_report": {"truth_certified": False},
                    "outcome": "failed",
                    "evidence_digests": ["e" * 64],
                },
            }
        },
        failure={},
        last_execution_heartbeat_at=NOW,
        lease_expires_at=NOW + timedelta(seconds=30),
        created_at=NOW,
        completed_at=NOW,
    )


def test_native_completion_requires_same_task_attempt_and_receipt():
    t = task()
    e = Row(
        task_id=t.id,
        attempt_number=2,
        id=7,
        created_at=NOW,
        event_type="task_completed",
        payload={"result": t.result},
    )
    result = native_result(t, 2, e, NOW)
    assert result["state"] == "native_terminal_receipt"
    assert result["gates"]["truth_certified"] == "failed"
    assert result["gates"]["independent_review_complete"] == "not_run"
    assert result["outcome"] == "failed"
    assert native_result(t, 1, e, NOW)["state"] == "no_matched_receipt"
    e.attempt_number = 1
    assert "receipt" not in native_result(t, 2, e, NOW)
    e.attempt_number = 2
    e.payload = {"result": {"summary": {"receipt_digest": "f" * 64}}}
    assert "receipt" not in native_result(t, 2, e, NOW)


def test_campaign_identity_must_be_bound_and_consistent():
    c = Row(id=uuid4(), campaign_digest="a" * 64)
    t = task()
    with pytest.raises(HTTPException):
        check_binding(t, c)
    t.input_contract["campaign_id"] = str(c.id)
    check_binding(t, c)
    t.approval_policy["campaign_digest"] = "b" * 64
    with pytest.raises(HTTPException):
        check_binding(t, c)
    with pytest.raises(HTTPException):
        inspect_execution(None, c.id, None, 2, 0)


def test_no_inference_from_time_capacity_or_booleans():
    values = {
        "phase": "active",
        "elapsed_seconds": 300,
        "worker_allocation": 4,
        "completed_steps": True,
    }
    assert not progress_sample({"progress": values})
    values.update(
        completed_trials=0,
        model_calls=2,
        secret="hidden",
        execution_progress={"tool_events": 4},
    )
    assert progress_sample({"progress": values}) == {
        "completed_trials": 0,
        "model_calls": 2,
        "tool_events": 4,
    }


def test_worker_conflict_stale_lease_and_historical_attempt():
    t = task()
    t.status = "running"
    t.lease_expires_at = NOW
    t.assigned_agent_id = uuid4()
    other = uuid4()
    event = Row(
        id=4,
        agent_id=other,
        event_type="task_heartbeat",
        created_at=NOW,
        payload={"progress": {"completed_steps": 3}},
    )

    def inspect(number):
        db = MagicMock()
        db.scalars.side_effect = [
            Row(all=lambda: [event]),
            [other],
            Row(all=lambda: [event]),
        ]
        db.scalar.return_value = None
        db.get.return_value = Row(id=other, slug="old", machine="vm")
        return inspect_task(db, t, number, None, NOW)

    current = inspect(2)
    assert current["observation"]["state"] == "stalled"
    assert (
        current["worker_conflict"]
        and not current["worker"]
        and not current["measurements"]
    )
    old = inspect(1)
    assert old["observation"] is None and old["worker"]["id"] == other
    assert old["measurements"][0]["values"] == {"completed_steps": 3}
    with pytest.raises(HTTPException):
        inspect(3)


def test_recovery_requires_matching_bundle_receipt_and_file_hash():
    t = task()
    t.result["downstream_handoff"] = {
        "publication_envelope": {"trial": {"bundle_digest": "b" * 64}}
    }
    payload = {
        "receipt_digest": "a" * 64,
        "bundle_digest": "b" * 64,
        "receipt_file_sha256": "f" * 64,
    }
    e = Row(
        task_id=t.id,
        attempt_number=2,
        id=8,
        created_at=NOW,
        event_type="task_completed_result_recovered",
        payload=payload,
    )
    assert native_result(t, 2, e, NOW)["recovered"]
    for key, old in payload.items():
        payload[key] = "invalid"
        assert "receipt" not in native_result(t, 2, e, NOW)
        payload[key] = old


def test_real_worker_steps_and_native_outputs_do_not_infer_trials():
    values = {"completed_step_count": 2, "total_step_count": 5, "variant_outputs": 3}
    assert progress_sample({"progress": values}) == {
        "completed_steps": 2,
        "total_steps": 5,
    }
    values.update(phase="native_bulletproof_execution", completed_step_count=6)
    assert progress_sample({"progress": values}) == {"variant_outputs": 3}
    values.update(variant_outputs=True, total_step_count=False)
    assert progress_sample({"progress": values}) == {}


def test_experiment_report_requires_exact_completion():
    from app.services.live_inspection import experiment_result

    t = task()
    t.task_type = "research_experiment"
    t.input_contract = {}
    report = {
        "evidence_sha256": "b" * 64,
        "verdict": "rejected",
        "audit_passed": False,
        "out_of_sample": {
            "annualized_sharpe": -1.2,
            "trades": 0,
            "observations": True,
            "secret": "omit",
        },
    }
    t.result = {"summary": report}
    event = Row(
        id=77,
        task_id=t.id,
        attempt_number=2,
        event_type="task_completed",
        created_at=NOW,
        payload={"result": {"summary": report.copy()}},
    )
    result = experiment_result(t, 2, event, NOW)
    assert result["verdict"] == "rejected" and result["audit"] is False
    assert result["out_of_sample"] == {"annualized_sharpe": -1.2, "trades": 0}
    assert not experiment_result(t, 1, event, NOW)
    report["verdict"] = "accepted"
    assert not experiment_result(t, 2, event, NOW)
