import hashlib
import json
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.api.routes.quantitative_receipts import router
from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
from app.services.quantitative_receipt import (
    QuantitativeReceiptConflict,
    lake_inventory_summary,
    register_receipt,
    signal_surveillance_summary,
)


def digest(value) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def receipt(
    milestone="ML-002", producer="bt.institutional.ml.causal_materialization_receipt"
):
    result = {"schema_version": "ml002-causal-materialization-v1.0.0", "rows": 10}
    core = {
        "schema_version": "bulletproof-producer-receipt-v1.0.0",
        "milestone": milestone,
        "producer": producer,
        "producer_version": "1.0.0",
        "source_commit": "a" * 64,
        "input_digest": "b" * 64,
        "dataset_digest": "c" * 64,
        "configuration_digest": "d" * 64,
        "artifact_digest": "e" * 64,
        "result_digest": digest(result),
        "result": result,
        "authority": {
            "allocation": False,
            "capital": False,
            "orders": False,
            "promotion": False,
        },
    }
    return {**core, "receipt_digest": digest(core)}


def payload(value=None):
    return QuantitativeReceiptCreate.model_validate(
        {"receipt": value or receipt(), "registered_by": "quantitative-bridge"}
    )


def test_registers_exact_authoritative_receipt():
    db = MagicMock()
    db.scalar.return_value = None
    record = register_receipt(db, payload())
    assert record.milestone == "ML-002"
    assert record.receipt_digest == receipt()["receipt_digest"]
    assert record.receipt["authority"]["orders"] is False
    db.add.assert_called_once_with(record)


def test_registers_alpha001_only_from_bulletproof_admission_producer():
    value = receipt(
        milestone="ALPHA-001",
        producer="bt.institutional.alpha.real_data_admission_receipt",
    )
    value["result"] = {
        "schema_version": "alpha001-real-data-admission-v1.0.0",
        "admitted": True,
        "evidence_class": "live_exchange_history",
        "venue": "bybit",
        "instrument": "BTCUSDT",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.return_value = None
    record = register_receipt(db, payload(value))
    assert record.milestone == "ALPHA-001"
    assert record.receipt["authority"]["orders"] is False


def test_daily_screen_selected_once_without_a_founder_route(monkeypatch):
    from datetime import UTC, datetime
    from app.services import daily_research
    monkeypatch.setattr(daily_research, "lake_inventory_summary", lambda db: {})

    value = disc010_receipt()
    record = SimpleNamespace(
        id=uuid4(),
        receipt=value,
        source_commit="a" * 40,
        dataset_digest="c" * 64,
        receipt_digest=value["receipt_digest"],
    )
    monkeypatch.setattr(daily_research, "recent_screens", lambda db, now: [record])
    program = SimpleNamespace(
        id=uuid4(),
        project="bulletproof-bt",
        program_key="M14-DAILY-SUPERVISED-RESEARCH",
        schedule={"weekdays_utc": list(range(7)), "hour_utc": 0},
        budget={"max_cycles_per_week": 7},
        mandate=[
            {
                "question": "Standing question?",
                "question_key": "standing",
                "rationale": "Standing",
                "source": "mandate",
                "tags": [],
            }
        ],
    )
    prior = []
    for mode in ("pre_oos_screen", "static_fallback"):
        db = MagicMock()
        db.scalars.side_effect = [
            SimpleNamespace(all=lambda: [program]),
            SimpleNamespace(all=list),
        ]
        db.scalar.side_effect = [None, 0, len(prior)]
        db.execute.return_value.all.side_effect = [[], prior]
        cycle = daily_research.reconcile_programs(db, now=datetime.now(UTC))[0]
        assert cycle.digest["selection"]["mode"] == mode
        assert cycle.status == "awaiting_brief"
        prior.append((uuid4(), "Reworded question", cycle.digest))


def test_daily_screen_is_a_bound_proposal_not_execution():
    from app.services.daily_research import question_digest
    from app.services.daily_signals import screen_questions

    value = disc010_receipt()
    record = SimpleNamespace(
        id=uuid4(),
        receipt=value,
        source_commit="a" * 40,
        dataset_digest="c" * 64,
        receipt_digest=value["receipt_digest"],
    )
    [(question, selection)] = screen_questions([record], set(), question_digest)
    assert "SOLUSDT" in question["question"] and "ETHUSDT" in question["question"]
    assert selection["trial_digest"] == value["result"]["question_candidate_digests"][0]
    assert selection["execution_authority"] is False
    assert not list(
        screen_questions(
            [record], {question_digest(question["question"])}, question_digest
        )
    )
    for key, changed in (
        ("final_oos_opened", True),
        ("promotion_authority", True),
        ("question_candidate_digests", []),
    ):
        record.receipt = disc010_receipt()
        record.receipt["result"][key] = changed
        assert not list(screen_questions([record], set(), question_digest))
    record.receipt = disc010_receipt()
    record.receipt["result"]["trials"][0]["trial_contract"]["target_instrument"] = (
        "BTCUSDT"
    )
    assert not list(screen_questions([record], set(), question_digest))


def disc010_receipt():
    value = receipt(
        milestone="DISC-010",
        producer=(
            "bt.institutional.ohlcv_surveillance.ohlcv_signal_surveillance_receipt"
        ),
    )
    trial_contract = {
        "trial_id": "sol-leads-eth",
        "predictor_instrument": "SOLUSDT",
        "target_instrument": "ETHUSDT",
        "predictor": "log_return",
        "lookback_bars": 1,
        "target_horizon_bars": 1,
        "tail_quantile": 0.9,
        "relation": "same_direction",
        "minimum_support": 40,
        "minimum_effect": 0.00001,
        "parameters": {},
    }
    trial_digest = digest(trial_contract)
    value["result"] = {
        "schema_version": "disc010-signal-screen-receipt-v1.0.0",
        "family_id": "cross-asset-v1",
        "family_digest": "2" * 64,
        "basket": ["SOLUSDT", "ETHUSDT"],
        "research_timeframe": "15m",
        "trial_count": 1,
        "evaluated_count": 1,
        "invalid_count": 0,
        "trials": [
            {
                "trial_id": "sol-leads-eth",
                "trial_digest": trial_digest,
                "trial_contract": trial_contract,
                "status": "evaluated",
                "family_adjusted_discovery": True,
                "direction_stable": True,
                "minimum_effect_met": True,
                "question_candidate": True,
            }
        ],
        "question_candidate_digests": [trial_digest],
        "final_oos_opened": False,
        "final_oos_metrics": {},
        "execution_authority": False,
        "strategy_authority": False,
        "promotion_authority": False,
        "claim_boundary": "Research question only.",
    }
    value["result_digest"] = digest(value["result"])
    value["receipt_digest"] = digest(
        {key: item for key, item in value.items() if key != "receipt_digest"}
    )
    return value


@pytest.mark.parametrize(
    "mutation", [None, "oos", "promotion", "candidate", "contract"]
)
def test_disc010_registration_preserves_research_only_boundary(mutation):
    value = disc010_receipt()
    if mutation == "oos":
        value["result"]["final_oos_opened"] = True
    elif mutation == "promotion":
        value["result"]["promotion_authority"] = True
    elif mutation == "candidate":
        value["result"]["trials"][0]["direction_stable"] = False
    elif mutation == "contract":
        contract = value["result"]["trials"][0]["trial_contract"]
        contract.pop("minimum_support")
        value["result"]["trials"][0]["trial_digest"] = digest(contract)
        value["result"]["question_candidate_digests"] = [digest(contract)]
    value["result_digest"] = digest(value["result"])
    value["receipt_digest"] = digest(
        {key: item for key, item in value.items() if key != "receipt_digest"}
    )
    db = MagicMock()
    db.scalar.return_value = None
    if mutation:
        with pytest.raises(QuantitativeReceiptConflict):
            register_receipt(db, payload(value))
    else:
        record = register_receipt(db, payload(value))
        assert record.milestone == "DISC-010"
        assert record.receipt["result"]["final_oos_opened"] is False


def test_signal_surveillance_summary_projects_candidate_semantics():
    value = disc010_receipt()
    record = SimpleNamespace(
        id=uuid4(),
        receipt_digest=value["receipt_digest"],
        source_commit=value["source_commit"],
        registered_at="2026-09-29T00:00:00Z",
        receipt=value,
    )
    result = MagicMock()
    result.all.return_value = [record]
    db = MagicMock()
    db.scalars.return_value = result

    summary = signal_surveillance_summary(db)

    assert summary["counts"] == {
        "families": 1,
        "trials": 1,
        "evaluated": 1,
        "invalid": 0,
        "question_candidates": 1,
    }
    candidate = summary["items"][0]["question_candidates"][0]
    assert candidate["contract"]["predictor_instrument"] == "SOLUSDT"
    assert summary["items"][0]["final_oos_opened"] is False


def test_registration_is_idempotent():
    db = MagicMock()
    existing = object()
    db.scalar.return_value = existing
    assert register_receipt(db, payload()) is existing
    db.add.assert_not_called()


@pytest.mark.parametrize("mutation", [None, "authority", "identity", "binding"])
def test_full_lake_inventory_is_accounting_not_admission(mutation):
    value = receipt(
        "DATA-002", "bt.institutional.lake_inventory.full_lake_inventory_receipt"
    )
    objects = [
        {
            "partition_id": "canonical/bybit/ETHUSDT/timeframe=1m/research_panel.parquet",
            "execution_eligible": False,
            "disposition": "cataloged_pending_quality",
            "market": "perp",
            "venue": "bybit",
            "instrument": "ETHUSDT",
            "content_digest": "a" * 64,
            "output_columns": ["ts", "close"],
            "row_count": 2,
        }
    ]
    value["result"] = {
        "schema_version": "data002-full-lake-inventory-v1.0.0",
        "objects": objects,
        "object_count": 1,
        "assets": [["perp", "bybit", "ETHUSDT"]],
        "dispositions": {"cataloged_pending_quality": 1},
        "claim_boundary": "Accounting only, not execution admission.",
    }
    value["input_digest"] = value["dataset_digest"] = digest(objects)
    if mutation == "authority":
        objects[0]["execution_eligible"] = True
    elif mutation == "identity":
        objects.append(dict(objects[0]))
        value["result"]["object_count"] = 2
    elif mutation == "binding":
        value["dataset_digest"] = "f" * 64
    value["result_digest"] = digest(value["result"])
    value["receipt_digest"] = digest(
        {key: item for key, item in value.items() if key != "receipt_digest"}
    )
    db = MagicMock()
    db.scalar.return_value = None
    if mutation:
        with pytest.raises(QuantitativeReceiptConflict):
            register_receipt(db, payload(value))
    else:
        assert register_receipt(db, payload(value)).milestone == "DATA-002"


def manifest_catalog_receipt():
    value = receipt(
        "DATA-002", "bt.institutional.lake_manifest.manifest_catalog_receipt"
    )
    manifests = {
        name: {
            "path": f"manifests/{name}.parquet",
            "content_digest": character * 64,
            "row_count": 1,
            "columns": ["market", "exchange", "symbol"],
        }
        for name, character in (
            ("coverage", "1"),
            ("fetch_state", "2"),
            ("instruments", "3"),
        )
    }
    availability = [
        {
            "market": "perp",
            "exchange": "bybit",
            "symbol": "ETHUSDT",
            "dataset": "ohlcv",
            "timeframe": "1m",
            "actual_rows": 600_000,
            "execution_eligible": False,
        }
    ]
    candidates = [
        {
            "market": "perp",
            "venue": "bybit",
            "instrument": "ETHUSDT",
            "timeframe": "1m",
            "actual_rows": 600_000,
            "execution_eligible": False,
        }
    ]
    value["result"] = {
        "schema_version": "data002-manifest-catalog-v1.0.0",
        "manifests": manifests,
        "manifest_count": 3,
        "availability": availability,
        "availability_record_count": 1,
        "assets": [["perp", "bybit", "ETHUSDT"]],
        "one_year_coverage_candidates": candidates,
        "venue_scope": ["binance", "bybit"],
        "memberships": {},
        "group_labels_are_optional_metadata": True,
        "execution_eligible": False,
        "claim_boundary": "Visibility only; selected panels require admission.",
    }
    value["input_digest"] = value["dataset_digest"] = digest(manifests)
    value["result_digest"] = digest(value["result"])
    value["receipt_digest"] = digest(
        {key: item for key, item in value.items() if key != "receipt_digest"}
    )
    return value


@pytest.mark.parametrize(
    "mutation", [None, "authority", "venue", "binding", "malformed_rows"]
)
def test_manifest_catalog_exposes_visibility_without_execution_admission(mutation):
    value = manifest_catalog_receipt()
    if mutation == "authority":
        value["result"]["availability"][0]["execution_eligible"] = True
    elif mutation == "venue":
        value["result"]["venue_scope"] = ["okx"]
    elif mutation == "binding":
        value["dataset_digest"] = "f" * 64
    elif mutation == "malformed_rows":
        value["result"]["availability"][0]["actual_rows"] = "many"
    value["result_digest"] = digest(value["result"])
    value["receipt_digest"] = digest(
        {key: item for key, item in value.items() if key != "receipt_digest"}
    )
    db = MagicMock()
    db.scalar.return_value = None
    if mutation:
        with pytest.raises(QuantitativeReceiptConflict):
            register_receipt(db, payload(value))
    else:
        assert register_receipt(db, payload(value)).milestone == "DATA-002"


def test_lake_summary_prefers_manifest_catalog_as_visibility_only():
    from datetime import datetime, UTC
    value = manifest_catalog_receipt()
    record = SimpleNamespace(
        id=uuid4(),
        receipt=value,
        receipt_digest=value["receipt_digest"],
        source_commit=value["source_commit"],
        producer=value["producer"],
        registered_at=datetime(2026, 12, 8, tzinfo=UTC),
    )
    db = MagicMock()
    db.scalar.return_value = record
    result = lake_inventory_summary(db)
    assert result["status"] == "manifest_catalog_visible_unadmitted"
    assert result["assets"] == [["perp", "bybit", "ETHUSDT"]]
    assert result["membership_records"] == []
    assert result["execution_authority"] is False
    assert result['registered_at'] == '2026-12-08T00:00:00+00:00'


def test_manifest_catalog_accepts_bound_point_in_time_membership_metadata():
    value = manifest_catalog_receipt()
    value["result"]["schema_version"] = "data002-manifest-catalog-v1.1.0"
    value["result"]["manifests"]["stable_universe"] = {
        "path": "manifests/stable_universe.parquet",
        "content_digest": "4" * 64,
        "row_count": 1,
        "columns": ["market", "exchange", "symbol", "first_seen_ts"],
    }
    value["result"]["manifest_count"] = 4
    value["result"]["memberships"] = {
        "stable_universe": {
            "content_digest": "4" * 64,
            "row_count": 1,
            "columns": ["market", "exchange", "symbol", "first_seen_ts"],
            "classification": "optional_research_metadata",
        }
    }
    value["result"]["membership_records"] = [{
        "source_manifest": "stable_universe",
        "source_manifest_digest": "4" * 64,
        "membership_kind": "static",
        "group": "stable",
        "source_universe": "stable",
        "market": "perp",
        "venue": "bybit",
        "instrument": "ETHUSDT",
        "effective_from": "2025-01-01T00:00:00Z",
        "effective_to": "2025-01-01T00:00:00Z",
        "observation_count": 1,
        "available": True,
        "execution_eligible": False,
    }]
    value["result"]["membership_record_count"] = 1
    value["input_digest"] = value["dataset_digest"] = digest(
        value["result"]["manifests"]
    )
    value["result_digest"] = digest(value["result"])
    value["receipt_digest"] = digest(
        {key: item for key, item in value.items() if key != "receipt_digest"}
    )

    db = MagicMock()
    db.scalar.return_value = None
    assert register_receipt(db, payload(value)).milestone == "DATA-002"


def test_lake_summary_fails_closed_when_bound_receipt_digest_changes():
    value = manifest_catalog_receipt()
    record = SimpleNamespace(
        id=uuid4(),
        receipt=value,
        receipt_digest=value["receipt_digest"],
        source_commit=value["source_commit"],
        producer=value["producer"],
    )
    db = MagicMock()
    db.scalar.return_value = record
    result = lake_inventory_summary(db, receipt_id=record.id, receipt_digest="f" * 64)
    assert result == {
        "status": "bound_receipt_mismatch",
        "execution_authority": False,
    }


def test_rejects_wrong_milestone_producer():
    value = receipt(producer="bt.institutional.risk.stress_dossier_receipt")
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    with pytest.raises(QuantitativeReceiptConflict, match="not authoritative"):
        register_receipt(MagicMock(), payload(value))


def test_rejects_result_and_receipt_tampering():
    value = receipt()
    value["result"]["rows"] = 11
    with pytest.raises(QuantitativeReceiptConflict, match="Result digest"):
        register_receipt(MagicMock(), payload(value))
    value = receipt()
    value["receipt_digest"] = "f" * 64
    with pytest.raises(QuantitativeReceiptConflict, match="receipt digest"):
        register_receipt(MagicMock(), payload(value))


def test_routes_are_orchestrator_protected():
    assert router.dependencies
    assert {route.path for route in router.routes} == {
        "/v1/research/quantitative-receipts",
        "/v1/research/quantitative-receipts/{receipt_id}",
        "/v1/research/quantitative-receipts/lake-inventory",
        "/v1/research/quantitative-receipts/signal-surveillance",
    }


def test_exec011_requires_active_registered_telemetry_schema():
    value = receipt(
        milestone="EXEC-011",
        producer="bt.institutional.venue_telemetry.venue_telemetry_receipt",
    )
    value["result"] = {
        "schema_version": "exec011-venue-telemetry-v1.0.0",
        "telemetry_schema_digest": "7" * 64,
        "projection_digest": "8" * 64,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="execution-telemetry schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-011"


def test_risk005_requires_active_registered_realtime_risk_schema():
    value = receipt(
        milestone="RISK-005",
        producer="bt.institutional.realtime_risk.realtime_risk_decision_receipt",
    )
    value["result"] = {
        "schema_version": "risk005-realtime-risk-v1.0.0",
        "realtime_risk_schema_digest": "2" * 64,
        "allowed": False,
        "claim": "deterministic risk decision evidence only; no order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="real-time risk schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "RISK-005"
    assert record.receipt["authority"]["orders"] is False


def test_exec006_requires_active_registered_execution_schedule_schema():
    value = receipt(
        milestone="EXEC-006",
        producer="bt.institutional.execution_scheduler.execution_schedule_receipt",
    )
    value["result"] = {
        "schema_version": "exec006-baseline-schedule-v1.0.0",
        "execution_schedule_schema_digest": "3" * 64,
        "qualified": True,
        "risk005_required_per_child": True,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="execution-schedule schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-006"
    assert record.receipt["authority"]["orders"] is False


def test_exec007_requires_active_registered_execution_safety_schema():
    value = receipt(
        milestone="EXEC-007",
        producer="bt.institutional.runtime_safety.runtime_safety_receipt",
    )
    value["result"] = {
        "schema_version": "exec007-runtime-safety-v1.0.0",
        "runtime_safety_schema_digest": "4" * 64,
        "qualified": True,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="execution-safety schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-007"
    assert record.receipt["authority"]["orders"] is False


def test_exec008_requires_active_registered_adapter_certification_schema():
    value = receipt(
        milestone="EXEC-008",
        producer="bt.institutional.adapter_certification.adapter_certification_receipt",
    )
    value["result"] = {
        "schema_version": "exec008-adapter-certification-v1.0.0",
        "adapter_certification_schema_digest": "5" * 64,
        "status": "conformance_only",
        "qualified": False,
        "micro_live_eligible": False,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(
        QuantitativeReceiptConflict, match="adapter-certification schema"
    ):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-008"
    assert record.receipt["result"]["micro_live_eligible"] is False


def test_exec009_requires_active_registered_degradation_schema():
    value = receipt(
        milestone="EXEC-009",
        producer="bt.institutional.execution_degradation.execution_degradation_receipt",
    )
    value["result"] = {
        "schema_version": "exec009-execution-degradation-v1.0.0",
        "degradation_schema_digest": "7" * 64,
        "status": "restricted",
        "recommended_action": "route_restriction_review",
        "automatic_execution_change": False,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(
        QuantitativeReceiptConflict, match="execution-degradation schema"
    ):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-009"
    assert record.receipt["authority"]["orders"] is False


def test_demo001_requires_active_registered_demo_certification_schema():
    value = receipt(
        milestone="DEMO-001",
        producer="bt.institutional.demo_certification.demo_certification_receipt",
    )
    value["result"] = {
        "schema_version": "demo001-production-like-venue-v1.0.0",
        "demo_certification_schema_digest": "6" * 64,
        "status": "blocked",
        "qualified": False,
        "micro_live_eligible": False,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="demo-certification schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "DEMO-001"
    assert record.receipt["authority"]["orders"] is False


def test_registers_port002_only_from_bulletproof_dependency_producer():
    value = receipt(
        milestone="PORT-002",
        producer="bt.institutional.portfolio.dependency_dossier_receipt",
    )
    value["result"] = {
        "schema_version": "port002-dependency-dossier-v1.0.0",
        "qualified": True,
        "claim": "dependency evidence only; no target weights or allocation authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.return_value = None
    record = register_receipt(db, payload(value))
    assert record.milestone == "PORT-002"
    assert record.producer == "bt.institutional.portfolio.dependency_dossier_receipt"
    assert record.receipt["authority"]["allocation"] is False


def test_port003_requires_active_registered_solver():
    value = receipt(
        milestone="PORT-003",
        producer="bt.institutional.construction.construction_dossier_receipt",
    )
    value["result"] = {
        "schema_version": "port003-construction-dossier-v1.0.0",
        "solver_digest": "9" * 64,
        "valid": True,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="solver is not active"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "PORT-003"


def test_exec001_requires_active_registered_event_schema():
    value = receipt(
        milestone="EXEC-001",
        producer="bt.institutional.execution.execution_journal_receipt",
    )
    value["result"] = {
        "schema_version": "exec001-canonical-journal-dossier-v1.0.0",
        "event_schema_digest": "8" * 64,
        "reconstructable": True,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="event schema is not active"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-001"


def test_exec002_requires_active_registered_model():
    value = receipt(
        milestone="EXEC-002",
        producer="bt.institutional.microstructure.microstructure_state_receipt",
    )
    value["result"] = {
        "schema_version": "exec002-microstructure-dossier-v1.0.0",
        "model_schema_digest": "7" * 64,
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="model is not active"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    assert register_receipt(db, payload(value)).milestone == "EXEC-002"


def test_exec003_requires_active_registered_venue_identity():
    value = receipt(
        milestone="EXEC-003",
        producer="bt.institutional.venue.venue_identity_receipt",
    )
    value["result"] = {
        "schema_version": "exec003-venue-identity-v1.0.0",
        "mapping_schema_digest": "6" * 64,
        "qualified": True,
        "claim": "explicit comparison identity only; no order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="venue identity schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-003"
    assert record.receipt["authority"]["orders"] is False


def test_exec004_requires_active_registered_oms_schema():
    value = receipt(
        milestone="EXEC-004",
        producer="bt.institutional.oms.oms_reconciliation_receipt",
    )
    value["result"] = {
        "schema_version": "exec004-oms-reconciliation-v1.0.0",
        "oms_schema_digest": "5" * 64,
        "qualified": True,
        "claim": "deterministic OMS evidence only; no order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="OMS schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-004"
    assert record.receipt["authority"]["orders"] is False


def test_exec005_requires_active_registered_execution_calibration_schema():
    value = receipt(
        milestone="EXEC-005",
        producer="bt.institutional.execution_calibration.execution_calibration_receipt",
    )
    value["result"] = {
        "schema_version": "exec005-execution-calibration-v1.0.0",
        "calibration_schema_digest": "4" * 64,
        "qualified": True,
        "claim": "execution calibration evidence only; no order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="calibration schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "EXEC-005"
    assert record.receipt["authority"]["orders"] is False


def test_port004_requires_active_registered_portfolio_capacity_schema():
    value = receipt(
        milestone="PORT-004",
        producer="bt.institutional.capacity.capacity_dossier_receipt",
    )
    value["result"] = {
        "schema_version": "port004-capacity-liquidity-v1.0.0",
        "capacity_schema_digest": "3" * 64,
        "qualified": True,
        "claim": "capacity evidence only; no capital or order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="capacity schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "PORT-004"
    assert record.receipt["authority"]["capital"] is False


def test_risk003_requires_active_registered_risk_budget_schema():
    value = receipt(
        milestone="RISK-003",
        producer="bt.institutional.risk_budget.dynamic_risk_budget_receipt",
    )
    value["result"] = {
        "schema_version": "risk003-dynamic-risk-budget-v1.0.0",
        "risk_budget_schema_digest": "2" * 64,
        "qualified": True,
        "claim": "bounded risk evidence only; no capital or order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="risk-budget schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "RISK-003"
    assert record.receipt["authority"]["capital"] is False


def test_shadow002_requires_active_registered_monitoring_schema():
    value = receipt(
        milestone="SHADOW-002",
        producer="bt.institutional.shadow_monitoring.shadow_monitoring_receipt",
    )
    value["result"] = {
        "schema_version": "shadow002-prospective-monitoring-v1.0.0",
        "shadow_monitoring_schema_digest": "1" * 64,
        "qualified_for_continued_shadow": True,
        "claim": "prospective monitoring evidence only; no capital or order authority",
    }
    value["result_digest"] = digest(value["result"])
    core = {key: item for key, item in value.items() if key != "receipt_digest"}
    value["receipt_digest"] = digest(core)
    db = MagicMock()
    db.scalar.side_effect = [None]
    with pytest.raises(QuantitativeReceiptConflict, match="monitoring schema"):
        register_receipt(db, payload(value))
    db = MagicMock()
    db.scalar.side_effect = [object(), None]
    record = register_receipt(db, payload(value))
    assert record.milestone == "SHADOW-002"
    assert record.receipt["authority"]["promotion"] is False
