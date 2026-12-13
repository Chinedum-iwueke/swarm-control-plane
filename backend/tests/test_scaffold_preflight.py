from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.contracts.engineering_evidence import encode_engineering_evidence
from app.contracts.native_scaffold import SOURCE
from app.contracts.native_scaffold.data_requirements import coverage_receipt
from app.contracts.native_scaffold.strategy_authoring import IDENTITY_FIELDS, RESAMPLING_POLICY, digest
from app.services.alpha_method_engineering import recover_scaffold
from app.services.scaffold_preflight import verify_scaffold


def fixture():
    boundary = dict(capital=False, orders=False, production_promotion=False, self_approval=False)
    spec = dict(authority_boundary=boundary, authority="no_capital", may_place_orders=False,
                may_promote_live=False, may_self_approve=False, bulletproof_source_commit=SOURCE)
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    binding = dict.fromkeys(IDENTITY_FIELDS, "a"*64)
    binding.update(instruments=["SOLUSDT"], partition_digests=["b"*64])
    coverage = coverage_receipt(instrument="SOLUSDT", binding=binding, bar_minutes=120,
        eligible_decisions=[(start + timedelta(hours=i*2)).isoformat() for i in range(370*12)],
        eligibility_evidence_digest="e"*64)
    requirements = dict(research_bar_minutes=120, feature_warmup_bars=24, minimum_training_bars=500,
        minimum_validation_bars=100, minimum_test_bars=100, target_horizon_bars=2, purge_bars=2,
        embargo_bars=2, minimum_scientific_window_days=365, smoke_bars=48,
        minimum_event_support={"positive_direction": 10}, rationale="Synthetic minimum support for scaffold",
        basis_digest="b"*64)
    data = dict(research_timeframe="2h", instruments=["SOLUSDT"], resampling_policy=RESAMPLING_POLICY)
    question = "Do completed SOL bars predict the next four hours?"
    candidate = dict(candidate_key="sol-control", question=question, predictor="completed return",
        target="future return", horizon="4h", causal_timing="closed bars only",
        null_hypothesis="zero return", mechanism="persistence", predicted_direction="positive",
        parameter_budget=dict(parameter_names=["lag"], maximum_variants=2),
        data=dict(**data, instrument="SOLUSDT", timeframe="1m", venue="bybit"))
    return spec, dict(question=question, question_digest=digest({"question": question}),
        authority=boundary.copy(), discovery_candidate=candidate, dataset_bindings=[binding],
        window=dict(start=start.isoformat(), end=(start+timedelta(days=370)).isoformat()),
        representation_plan=dict(**data, source_timeframe="1m", outcome_data_consulted=False,
            selection_data_boundary="metadata_predictors_only_no_targets",
            transformations=[dict(output_field="return_2h")]),
        validation_requirements=dict(requirements=requirements, coverage=[coverage],
            maximum_history_days=400, maximum_bar_variant_work=1000000))


@pytest.mark.parametrize("fault", [None, "authority", "source", "direction", "coverage", "plans"])
def test_real_native_scaffold(fault):
    spec, evidence = fixture()
    if fault == "authority":
        evidence["authority"]["orders"] = True
    if fault == "direction":
        evidence["discovery_candidate"]["predicted_direction"] = "unknown"
    if fault == "coverage":
        evidence["validation_requirements"]["coverage"] = []
    if fault == "plans":
        evidence["accepted_method_handoff"] = dict(plan_evidence_digest="bad", packet={"evidence": {}})
    contract = dict(base_ref="b"*40 if fault == "source" else SOURCE,
                    evidence_context=encode_engineering_evidence(evidence))
    if fault:
        with pytest.raises(ValueError):
            verify_scaffold(contract, spec)
    else:
        assert len(verify_scaffold(contract, spec)["paths"]) == 6


@pytest.mark.parametrize("changed", [dict(model_calls=1), dict(repairs=1), dict(terminal_receipt_id=None)])
def test_recovery_requires_unused_episode(changed):
    episode = dict(stage="prepare", status="blocked", model_calls=0, repairs=0, terminal_receipt_id="a"*64)
    failed = SimpleNamespace(status="failed", task_type="engineering_mission", attempt_count=1,
        approval_policy=dict(kind="accepted_method_engineering", campaign_digest="same"),
        failure=dict(failed_step="strategy-feasibility-scaffold", error_category="engineering_episode_prepare_blocked",
            execution_evidence=dict(summary=dict(engineering_episode=episode | changed))))
    with pytest.raises(ValueError, match="unused"):
        recover_scaffold(None, SimpleNamespace(campaign_digest="same"), failed)
