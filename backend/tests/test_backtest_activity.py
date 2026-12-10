from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.api.routes.alpha_campaign import router
from app.services.backtest_activity import overview, serialize_backtest


def task(status="succeeded", stage="execute"):
    return SimpleNamespace(
        id=uuid4(),
        task_number="A3-test-E",
        title="A test",
        status=status,
        input_contract={
            "stage": stage,
            "tier": "Tier2B",
            "question": "Does lagged funding predict returns?",
            "campaign_id": str(uuid4()),
        },
        result={
            "summary": {
                "disposition": "engineering_required",
                "metrics": {"oos_trades": 70, "secret": "excluded"},
                "alpha_campaign_attempt": {
                    "outcome": "failed",
                    "trial_count": 0,
                    "gate_report": {
                        "shadow_eligible": True,
                        "failed_gates": ["missing_strategy"],
                    },
                },
            }
        },
        failure={},
        last_execution_heartbeat_at=datetime.now(UTC),
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=120),
        created_at=datetime.now(UTC),
        completed_at=None,
    )


@pytest.mark.parametrize(
    "status,category",
    [
        ("pending_approval", "waiting"),
        ("queued", "waiting"),
        ("leased", "waiting"),
        ("running", "running"),
        ("failed", "finished"),
        ("succeeded", "finished"),
        ("cancelled", "finished"),
    ],
)
def test_preserves_task_state_and_native_outcome_without_inventing_promotion(
    status, category
):
    result = serialize_backtest(task(status))
    assert result["category"] == category
    assert result["status"] == status
    assert result["outcome"] == "failed"
    assert result["promotion"] == "not_established"
    assert result["trial_count"] == 0
    assert result["failed_gates"] == ["missing_strategy"]
    assert result["metrics"] == {"oos_trades": 70}
    assert result["execution_evidence"] == "no_native_terminal_receipt"
    assert result["terminal_receipt"]["present"] is False
    assert result["gate_states"]["shadow_eligible"] == "passed"
    assert result["gate_states"]["out_of_sample_evaluated"] == "not_run"


def test_drafting_success_is_not_execution_or_admission():
    result = serialize_backtest(
        task(stage="draft"), SimpleNamespace(phase="shadow", status="shadow_candidate")
    )
    assert result["execution_evidence"] == "no_native_terminal_receipt"
    assert result["promotion"] == "shadow_review_requested"


@pytest.mark.parametrize('missing', ['lease', 'heartbeat', 'expired', 'future'])
def test_backtest_lifecycle_does_not_establish_live_execution(missing):
    item = task('running')
    now = datetime.now(UTC)
    if missing == 'lease': item.lease_expires_at = None
    if missing == 'heartbeat': item.last_execution_heartbeat_at = None
    if missing == 'expired': item.lease_expires_at = now
    if missing == 'future': item.last_execution_heartbeat_at = now + timedelta(seconds=1)
    result = serialize_backtest(item, now=now)
    assert result['status'] == 'running'
    assert result['category'] == 'stalled'
    assert result['execution_observation']['state'] != 'running'


def test_nonterminal_task_cannot_claim_a_complete_native_receipt():
    item = task(status="running")
    item.result["summary"].update(
        {
            "receipt_digest": "a" * 64,
            "alpha_campaign_attempt": {
                **item.result["summary"]["alpha_campaign_attempt"],
                "attempt_key": "attempt-1",
                "produced_by": "bulletproof_bt",
                "source_commit": "b" * 40,
                "evidence_digests": ["c" * 64],
            },
        }
    )

    result = serialize_backtest(item)

    assert result["execution_evidence"] == "no_native_terminal_receipt"
    assert result["terminal_receipt"]["present"] is False


def test_commissioning_terminal_receipt_projects_native_evidence_without_promotion():
    item = task(stage="execute")
    item.input_contract["execution_class"] = "commissioning"
    item.result = {
        "summary": {
            "disposition": "commissioning_complete",
            "receipt_digest": "a" * 64,
            "execution_class": "commissioning",
            "qualification_authority": False,
            "metrics": {
                "declared_variant_count": 8,
                "selected_variant_index": 6,
                "oos_mean_net_r": -0.8,
            },
        },
        "downstream_handoff": {
            "publication_envelope": {
                "schema_version": "alpha003-publication-envelope-v1.0.0",
                "execution_class": "commissioning",
                "qualification_authority": False,
                "trial": {
                    "trial_id": "trial-1",
                    "code_digest": "1" * 64,
                    "result_disposition": "rejected",
                    "bundle_digest": "b" * 64,
                    "bundle_manifest_digest": "c" * 64,
                    "representation_contract_digest": "d" * 64,
                    "market_model_bundle_digest": "e" * 64,
                    "search_plan_digest": "f" * 64,
                },
                "producer_gate_report": {
                    "failed_gates": ["positive_oos_net_edge"],
                    "reproducible": True,
                    "truth_certified": True,
                    "qualification_authority": False,
                    "shadow_eligible": False,
                },
            },
        },
    }

    result = serialize_backtest(item)

    assert result["execution_evidence"] == "native_terminal_receipt"
    assert result["execution_class"] == "commissioning"
    assert result["qualification_authority"] is False
    assert result["outcome"] == "rejected"
    assert result["trial_count"] == 1
    assert result["failed_gates"] == ["positive_oos_net_edge"]
    assert result["gate_report"] == {
        "reproducible": True,
        "truth_certified": True,
        "shadow_eligible": False,
    }
    assert result["evidence_digests"] == [
        "b" * 64,
        "c" * 64,
        "d" * 64,
        "e" * 64,
        "f" * 64,
    ]
    assert result["promotion"] == "not_established"
    assert result["terminal_receipt"] == {
        "present": True,
        "digest": "a" * 64,
        "schema_version": "alpha003-publication-envelope-v1.0.0",
        "bundle_digest": "b" * 64,
    }
    assert result["scientific_contract"]["strategy"]["code_digest"] == "1" * 64
    assert result["gate_states"]["reproducible"] == "passed"
    assert result["gate_states"]["point_in_time_valid"] == "not_run"
    assert result["scientific_contract"]["evaluation"]["leakage_review"] == ("not_run")


def test_activity_has_protected_static_route_before_campaign_id():
    assert router.dependencies
    paths = [route.path for route in router.routes]
    assert paths.index("/v1/research/alpha-campaigns/backtests/activity") < paths.index(
        "/v1/research/alpha-campaigns/{campaign_id}"
    )


def test_pagination_and_heartbeat_receipt_are_read_only():
    item = task("running")
    event = SimpleNamespace(
        task_id=item.id,
        payload={
            "progress": {
                "phase": "native_bulletproof_execution",
                "capacity_governed": True,
                "secret": "excluded",
            }
        },
    )
    artifact = SimpleNamespace(
        id=uuid4(),
        task_id=item.id,
        name="terminal-report.json",
        artifact_type="report",
        size_bytes=1200,
        sha256="a" * 64,
        location="workspace://terminal-report.json",
        workflow="alpha-research-execution",
        workflow_version="1",
        source_commit="b" * 40,
        verification_status="verified",
        created_at=datetime.now(UTC),
    )
    db = MagicMock()
    db.execute.return_value.all.return_value = [("running", 3)]
    db.scalar.return_value = 3
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: [item]),
        SimpleNamespace(all=list),
        SimpleNamespace(all=lambda: [event]),
        SimpleNamespace(all=lambda: [artifact]),
    ]
    result = overview(db, limit=1, offset=1, category="running", tier="Tier2B")
    assert result["has_more"] and result["total"] == 3
    assert result["offset"] == 1
    assert result["items"][0]["progress"] == {
        "phase": "native_bulletproof_execution",
        "capacity_governed": True,
    }
    assert result["items"][0]["artifacts"][0]["name"] == "terminal-report.json"
    assert result["counts"]["completed_backtests"] == 3
    db.commit.assert_not_called()
    db.add.assert_not_called()
    count_query = str(
        db.execute.call_args_list[0]
        .args[0]
        .compile(compile_kwargs={"literal_binds": True})
    )
    assert "input_contract" in count_query
    assert "execute" in count_query
    selection_query = str(db.scalars.call_args_list[0].args[0].compile(
        compile_kwargs={"literal_binds": True}))
    assert 'lease_expires_at >' in selection_query
    assert 'last_execution_heartbeat_at >=' in selection_query
    assert 'last_execution_heartbeat_at <=' in selection_query
    completed_count_query = str(
        db.scalar.call_args_list[0]
        .args[0]
        .compile(compile_kwargs={"literal_binds": True})
    )
    assert "receipt_digest" in completed_count_query
    assert "bulletproof_bt" in completed_count_query
