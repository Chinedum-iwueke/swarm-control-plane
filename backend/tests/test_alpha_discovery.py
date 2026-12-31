from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.schemas.alpha_campaign import AlphaCampaignCreate
from app.schemas.alpha_discovery import (
    AlphaDataAdmissionRecovery,
    AlphaDiscoveryCatalogBinding,
    AlphaDiscoveryStageRetry,
    AlphaFounderResearchIdeaCreate,
    AlphaMandateCanonicalization,
    AlphaPredictiveCandidate,
    AlphaRepresentationTransformation,
    AlphaResearchMandateApproval,
    AlphaResearchMandateCreate,
    AlphaResearchMandateRenewal,
    AlphaStrategyCapabilityCatalog,
)
from app.services.alpha_discovery import (
    _active_parallel_instrument_sets,
    _apply_representation_plans,
    _automatically_correct_invalid_representation,
    _automatically_retry_failed_discovery_stage,
    _bounded_context,
    _candidate_enters_novelty_memory,
    _candidate_reasons,
    _discovery_catalog,
    _discovery_corpus,
    _discovery_queries,
    _duplicate_only_cycle,
    _ensure_data_admission_task,
    _exploration_frontier,
    _focus_founder_context,
    _mechanism_primitive_catalog,
    _missing_admission_fields,
    _materialize_candidates,
    _new_signal_candidate,
    _normalize_candidate_input,
    _recent_external_surveillance,
    _recent_research_memory,
    _recent_signal_surveillance,
    _reconcile_campaign_cycle,
    _recover_resumed_stage,
    _retire_superseded_discovery_stalls,
    _task,
    approve_mandate,
    canonicalize_mandates,
    reconcile_mandate,
    recover_data_admission,
    recover_discovery_grounding,
    renew_mandate,
    retry_invalid_discovery_stage,
)
from fastapi import HTTPException
from pydantic import ValidationError

DIGEST = "a" * 64
COMMIT = "b" * 40


@pytest.mark.parametrize("gate", ["validation_events", "validation_events_q90", "unknown"])
def test_support_references_use_declared_gate_not_variant_suffix(gate):
    from copy import deepcopy
    from app.services.alpha_discovery import _validate_support_gate_dependencies

    document = {"scientific_requirements": {"minimum_event_support": {"validation_events": 40}},
                "scientific_specification": {"quantile_support_plan": [
                    {"gate": gate, "quantile": q, "partition": "validation",
                     "threshold_policy": "fixed_training_linear_strict_upper_tail"}
                    for q in [0.9, 0.95]]}}
    original = deepcopy(document)
    if gate == "validation_events":
        _validate_support_gate_dependencies(document)
    else:
        with pytest.raises(ValueError, match="undefined gates"):
            _validate_support_gate_dependencies(document)
    assert document == original


@pytest.mark.parametrize("blocker", [None, "digest", "expired", "inactive", "cycle", "stage", "existing"])
def test_campaign_preparation_never_activates_and_checks_authority(monkeypatch, blocker):
    from app.schemas.alpha_discovery import AlphaDiscoveryCampaignPreparation
    from app.services import alpha_discovery as service

    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4(), mandate_digest=DIGEST, status="active",
                              valid_from=moment-timedelta(hours=1),
                              valid_until=moment+timedelta(hours=1))
    cycle = SimpleNamespace(id=uuid4(), campaign_id=None, status="awaiting_data_admission")
    payload = AlphaDiscoveryCampaignPreparation(expected_mandate_digest=DIGEST,
        expected_cycle_id=cycle.id, actor="test-operator", reason="Prepare without granting activation.")
    db = MagicMock()
    db.scalar.return_value = cycle
    if blocker == "digest":
        mandate.mandate_digest = "f" * 64
    elif blocker == "expired":
        mandate.valid_until = moment-timedelta(seconds=1)
    elif blocker == "inactive":
        mandate.status = "superseded"
    elif blocker == "cycle":
        db.scalar.return_value = None
    elif blocker == "stage":
        cycle.status = "running"
    elif blocker == "existing":
        cycle.campaign_id = uuid4()
    reconcile = MagicMock()
    activate = MagicMock()
    monkeypatch.setattr(service, "_reconcile_data_admissions", reconcile)
    monkeypatch.setattr(service, "activate_campaign", activate)
    monkeypatch.setattr(service, "_event", MagicMock())
    if blocker not in {None, "existing"}:
        with pytest.raises(HTTPException):
            service.prepare_discovery_campaign(db, mandate, payload)
        reconcile.assert_not_called()
    else:
        assert service.prepare_discovery_campaign(db, mandate, payload) is cycle
        if blocker == "existing":
            reconcile.assert_not_called()
        else:
            reconcile.assert_called_once_with(db, mandate, cycle,
                activate_campaign_after_admission=False)
    activate.assert_not_called()


def test_prepared_campaign_survives_reconciliation_without_activation():
    db = MagicMock()
    db.get.return_value = SimpleNamespace(status="awaiting_activation")
    cycle = SimpleNamespace(campaign_id=uuid4(), status="running", phase="campaign",
                            next_action="founder_campaign_activation")
    _reconcile_campaign_cycle(db, SimpleNamespace(), cycle, datetime.now(UTC))
    assert cycle.next_action == "founder_campaign_activation"
    assert cycle.status == "running"
    db.add.assert_not_called()


@pytest.mark.parametrize("activate", [False, True])
@pytest.mark.parametrize('activation_policy', [None, 'mandate_delegated', 'explicit_founder'])
def test_portfolio_registration_separates_activation(monkeypatch, activate, activation_policy):
    from app.services import alpha_discovery as service

    db = MagicMock()
    db.scalars.return_value.all.return_value = [SimpleNamespace(id=uuid4())]
    db.scalar.return_value = None
    mandate = SimpleNamespace(id=uuid4(), objective="Archive-compatible research " + "x" * 3972,
        mandate_digest=DIGEST, trial_count=0, valid_until=datetime.now(UTC)+timedelta(hours=2),
        budget={"maximum_candidates_per_cycle": 1, "maximum_total_trials": 4,
                "maximum_variants_per_hypothesis": 2, "maximum_consecutive_failures": 2},
        specification={"dataset_bindings": [], "bulletproof_source_commit": COMMIT,
                       "allowed_venues": ["bybit"], "allowed_instruments": ["BTCUSDT"],
                       "execution_window_start": "2025-05-18T00:00:00Z",
                       "execution_window_end": "2026-05-18T00:00:00Z"})
    cycle = SimpleNamespace(ordinal=1)
    if activation_policy is not None:
        mandate.specification['campaign_activation_policy'] = activation_policy
    candidate = SimpleNamespace(id=uuid4(), candidate_key="archive-test", candidate_digest=DIGEST,
        question="Does archived price geometry predict subsequent returns?",
        document={"domain_key": "price", "cluster_key": "geometry",
                  "expected_information_gain": 0.5, "feasibility": 0.8,
                  "data": {"venue": "bybit", "instruments": ["BTCUSDT"]}})
    # Validate activation side effects independently of registration's schema tests.
    for schema in ("DiscoveryAttentionCandidate", "DiscoveryPortfolioCreate", "AlphaCampaignCreate"):
        monkeypatch.setattr(service, schema, lambda **kwargs: SimpleNamespace(**kwargs))
    campaign = SimpleNamespace(id=uuid4(), campaign_digest=DIGEST)
    registration = MagicMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(service, "register_portfolio", registration)
    monkeypatch.setattr(service, "register_campaign", MagicMock(return_value=campaign))
    activation = MagicMock()
    monkeypatch.setattr(service, "activate_campaign", activation)
    monkeypatch.setattr(service, "_event", MagicMock())
    service._portfolio_and_campaign(db, mandate, cycle, [candidate], activate=activate)
    assert cycle.campaign_id == campaign.id
    objective = registration.call_args.args[1].objective
    assert objective == mandate.objective
    from app.schemas.discovery_portfolio import DiscoveryPortfolioCreate
    from pydantic import TypeAdapter
    from typing import Annotated
    TypeAdapter(Annotated[str, DiscoveryPortfolioCreate.model_fields["objective"]]).validate_python(objective)
    expected = activate and activation_policy != 'explicit_founder'
    assert activation.call_count == int(expected)
    assert cycle.next_action == ("await_bounded_bulletproof_results" if expected else "founder_campaign_activation")


def test_explicit_campaign_policy_blocks_director_activation():
    from app.services.alpha_campaign import activate_campaign
    from app.schemas.alpha_campaign import AlphaCampaignActivation
    from fastapi import HTTPException
    db = MagicMock()
    db.get.return_value = SimpleNamespace(status='active', mandate_digest=DIGEST,
        valid_from=datetime.now(UTC)-timedelta(hours=1), valid_until=datetime.now(UTC)+timedelta(hours=1),
        specification={'campaign_activation_policy': 'explicit_founder'})
    campaign = SimpleNamespace(status='awaiting_activation', campaign_digest=DIGEST,
        specification={'execution_protocol': 'alpha004-delegated-v1',
                       'research_mandate_id': uuid4(), 'research_mandate_digest': DIGEST})
    with pytest.raises(HTTPException) as error:
        activate_campaign(db, campaign, AlphaCampaignActivation(expected_campaign_digest=DIGEST,
            actor='alpha-continuous-director', reason='Attempt automatic activation under explicit policy'))
    assert error.value.status_code == 403
    assert campaign.status == 'awaiting_activation'


def test_commissioning_mandate_does_not_allocate_discovery(monkeypatch):
    from app.services import alpha_discovery as service
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(status='active', valid_until=moment+timedelta(hours=1),
                              specification={'discovery_enabled': False})
    db = MagicMock()
    monkeypatch.setattr(service, '_recover_premature_cycle_completion', lambda *_: None)
    reconcile = MagicMock(return_value=set())
    monkeypatch.setattr(service, '_reconcile_campaign_cycles', reconcile)
    service.reconcile_mandate(db, mandate)
    reconcile.assert_called_once()
    db.scalar.assert_not_called()
    assert service._new_cycle(db, mandate, prepared_context={'untrusted': True}) is None
    db.add.assert_not_called()
    with pytest.raises(HTTPException, match='does not authorize discovery'):
        service.queue_founder_idea(db, mandate, None)


def test_discovery_scope_is_strict_and_defaults_to_legacy_behavior():
    from pydantic import TypeAdapter
    field = AlphaResearchMandateCreate.model_fields['discovery_enabled']
    assert field.default is True
    adapter = TypeAdapter(field.rebuild_annotation())
    assert adapter.validate_python(False) is False
    for invalid in ['false', 0, None]:
        with pytest.raises(ValidationError):
            adapter.validate_python(invalid)


def test_active_parallel_instrument_sets_are_normalized() -> None:
    db = MagicMock()
    db.scalars.return_value.all.return_value = [
        SimpleNamespace(document={"data": {"instruments": ["SOLUSDT", "BTCUSDT"]}}),
        SimpleNamespace(document={"data": {"instrument": "TIAUSDT"}}),
        SimpleNamespace(document={"data": {"instruments": []}}),
    ]

    result = _active_parallel_instrument_sets(
        db,
        mandate_id=uuid4(),
        exclude_cycle_id=uuid4(),
    )

    assert result == {("BTCUSDT", "SOLUSDT"), ("TIAUSDT",)}


def test_candidate_gate_rejects_an_instrument_set_already_running_in_parallel():
    value, object_id = candidate()
    value.data.instrument = "tiausdt"
    value.data.instruments = ["tiausdt"]
    cycle = SimpleNamespace(
        id=uuid4(),
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [
                {
                    "binding_index": 0,
                    "venue": "bybit",
                    "instruments": ["tiausdt"],
                    "timeframe": "1m",
                    "rows": 10_000,
                    "output_columns": [
                        "timestamp",
                        "close",
                        "funding_rate",
                        "volume",
                    ],
                }
            ],
        },
    )
    mandate = SimpleNamespace(
        id=uuid4(),
        specification={"minimum_liquidity_usd": 0},
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [
        SimpleNamespace(document={"data": {"instrument": "TIAUSDT"}})
    ]

    reasons, binding_index = _candidate_reasons(value, cycle, mandate, [], db)

    assert reasons == ["parallel_instrument_set_saturated"]
    assert binding_index == 0


def test_cross_sectional_rank_binds_one_asset_specific_output():
    value = AlphaRepresentationTransformation(
        output_field="eth_rank",
        operation="cross_sectional_rank",
        input_fields=["btc_return", "eth_return", "sol_return"],
        parameters={"target_index": 1},
        fit_policy="stateless",
        rationale="Retain ETH's point-in-time percentile without losing asset identity.",
    )
    assert value.parameters == {"target_index": 1}

    with pytest.raises(ValidationError, match="target_index"):
        AlphaRepresentationTransformation(
            output_field="constant_mean_rank",
            operation="cross_sectional_rank",
            input_fields=["btc_return", "eth_return", "sol_return"],
            parameters={},
            fit_policy="stateless",
            rationale="This ambiguous aggregate rank must be rejected deterministically.",
        )


@pytest.mark.parametrize("operation", ["rolling_zscore", "realized_volatility"])
@pytest.mark.parametrize("lag", [0, 1, 72, 100000])
def test_rolling_lag_matches_native_contract(operation, lag):
    value = AlphaRepresentationTransformation(
        output_field="prior_feature", operation=operation, input_fields=["log_return"],
        parameters={"window": 72, "lag": lag}, fit_policy="stateless",
        rationale="Explicit completed-bar history and governed lag for causal research.",
    )
    assert value.parameters["lag"] == lag


@pytest.mark.parametrize("change", [{}, {"parameters": {"periods": 1}}, {"input_fields": ["ratio", "close"]}, {"fit_policy": "train_only"}])
@pytest.mark.parametrize("operation", ["natural_log", "log1p"])
def test_natural_log_has_an_explicit_stateless_level_contract(change, operation):
    payload = dict(output_field="log_range", operation=operation, input_fields=["ratio"], parameters={}, fit_policy="stateless", rationale="Natural logarithm of the completed same-bar range ratio.")
    payload.update(change)
    if change:
        with pytest.raises(ValidationError):
            AlphaRepresentationTransformation(**payload)
    else:
        assert AlphaRepresentationTransformation(**payload).operation == operation


@pytest.mark.parametrize("lag", [-1, 100001, 1.5, True, "1"])
def test_rolling_lag_cannot_be_negative_fractional_or_coerced(lag):
    with pytest.raises(ValidationError, match="rolling lag"):
        AlphaRepresentationTransformation(
            output_field="prior_feature", operation="rolling_zscore", input_fields=["volume"],
            parameters={"window": 72, "lag": lag}, fit_policy="stateless",
            rationale="Reject unsafe or ambiguous shift parameters before materialization.",
        )


def mandate_for_approval():
    moment = datetime.now(UTC)
    return SimpleNamespace(
        id=uuid4(),
        mandate_key="ALPHA009-WEEK-20260925-R5",
        status="awaiting_approval",
        mandate_digest=DIGEST,
        specification={
            "authority": "no_capital_research",
            "bulletproof_source_commit": COMMIT,
        },
        created_by="alpha-continuous-director",
        valid_from=moment - timedelta(minutes=1),
        valid_until=moment + timedelta(days=7),
        heartbeat_at=moment,
        approved_by=None,
        approved_at=None,
    )


def test_founder_can_approve_exact_research_mandate(monkeypatch):
    mandate = mandate_for_approval()
    db = MagicMock()
    db.scalar.side_effect = [mandate.id, None]
    monkeypatch.setattr(
        "app.services.alpha_discovery.resolve_authority",
        lambda *args, **kwargs: SimpleNamespace(delegation_id=None),
    )

    approve_mandate(
        db,
        mandate,
        AlphaResearchMandateApproval(
            expected_mandate_digest=DIGEST,
            actor="founder-operator",
            reason="Approve the exact bounded no-capital research charter.",
        ),
    )

    assert mandate.status == "active"
    assert mandate.approved_by == "founder-operator"


def test_canonical_approval_atomically_supersedes_prior_week_but_not_theme(
    monkeypatch,
):
    mandate = mandate_for_approval()
    prior = SimpleNamespace(
        id=uuid4(),
        status="active",
        specification={"mandate_kind": "canonical_weekly"},
        heartbeat_at=None,
    )
    stale_request = SimpleNamespace(
        id=uuid4(),
        status="awaiting_approval",
        specification={"mandate_kind": "canonical_weekly"},
        heartbeat_at=None,
    )
    thematic = SimpleNamespace(
        id=uuid4(),
        status="active",
        specification={"mandate_kind": "thematic"},
        heartbeat_at=None,
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [prior, stale_request, thematic]
    monkeypatch.setattr(
        "app.services.alpha_discovery.resolve_authority",
        lambda *args, **kwargs: SimpleNamespace(delegation_id=None),
    )
    monkeypatch.setattr("app.services.alpha_discovery._event", MagicMock())

    approve_mandate(
        db,
        mandate,
        AlphaResearchMandateApproval(
            expected_mandate_digest=DIGEST,
            actor="founder-operator",
            reason="Approve the replacement canonical week.",
        ),
    )

    assert mandate.status == "active"
    assert prior.status == "superseded"
    assert stale_request.status == "superseded"
    assert thematic.status == "active"


def test_exact_no_capital_delegation_can_approve_research_mandate(monkeypatch):
    mandate = mandate_for_approval()
    delegation_id = uuid4()
    db = MagicMock()
    db.scalar.side_effect = [mandate.id, None]
    db.get.return_value = SimpleNamespace(
        scope={
            "mandate_approval": True,
            "authority": "no_capital_research",
            "mandate_digests": [DIGEST],
            "capital": False,
            "orders": False,
            "shadow": False,
            "code_changes": False,
            "promotion": False,
        }
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery.resolve_authority",
        lambda *args, **kwargs: SimpleNamespace(delegation_id=delegation_id),
    )

    approve_mandate(
        db,
        mandate,
        AlphaResearchMandateApproval(
            expected_mandate_digest=DIGEST,
            actor="codex-loop-recovery",
            reason="Approve only the delegated immutable historical mandate.",
        ),
    )

    assert mandate.status == "active"
    assert mandate.approved_by == "codex-loop-recovery"


def test_delegation_cannot_approve_a_different_mandate_digest(monkeypatch):
    mandate = mandate_for_approval()
    db = MagicMock()
    db.get.return_value = SimpleNamespace(
        scope={
            "mandate_approval": True,
            "authority": "no_capital_research",
            "mandate_digests": ["c" * 64],
            "capital": False,
            "orders": False,
            "shadow": False,
            "code_changes": False,
            "promotion": False,
        }
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery.resolve_authority",
        lambda *args, **kwargs: SimpleNamespace(delegation_id=uuid4()),
    )

    with pytest.raises(HTTPException, match="exact no-capital mandate"):
        approve_mandate(
            db,
            mandate,
            AlphaResearchMandateApproval(
                expected_mandate_digest=DIGEST,
                actor="codex-loop-recovery",
                reason="Attempt approval outside the delegated immutable digest.",
            ),
        )

    assert mandate.status == "awaiting_approval"


def test_canonical_reconciliation_supersedes_only_other_weekly_mandates(monkeypatch):
    canonical = SimpleNamespace(
        id=uuid4(),
        mandate_digest=DIGEST,
        mandate_key="ALPHA004-CANONICAL-TEST",
        status="active",
        specification={
            "mandate_kind": "canonical_weekly",
            "authority": "no_capital_research",
            "bulletproof_source_commit": "a" * 40,
        },
        created_by="founder-operator",
    )
    prior = SimpleNamespace(
        id=uuid4(),
        mandate_digest="b" * 64,
        status="active",
        specification={"mandate_kind": "canonical_weekly"},
        heartbeat_at=None,
    )
    thematic = SimpleNamespace(
        id=uuid4(),
        mandate_digest="c" * 64,
        status="active",
        specification={
            "mandate_kind": "thematic",
            "parent_mandate_digest": DIGEST,
        },
        heartbeat_at=None,
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [prior, thematic]
    event = MagicMock()
    authority = MagicMock(return_value=SimpleNamespace(delegation_id=None))
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr(
        "app.services.alpha_discovery.resolve_authority",
        authority,
    )

    superseded = canonicalize_mandates(
        db,
        canonical,
        AlphaMandateCanonicalization(
            expected_mandate_digest=DIGEST,
            actor="founder-operator",
            reason="Retain one canonical weekly charter and preserve explicit themes.",
        ),
    )

    assert superseded == [prior]
    assert prior.status == "superseded"
    assert thematic.status == "active"
    assert authority.call_args.args[1].decision_type == "research-program-charter"
    assert authority.call_args.args[1].action == "approve"
    assert authority.call_args.args[1].scope == {
        "authority": "no_capital_research",
        "mandate_key": "ALPHA004-CANONICAL-TEST",
        "bulletproof_source_commit": "a" * 40,
        "capital": False,
        "orders": False,
        "shadow": False,
    }
    assert event.call_count == 2
    assert event.call_args_list[-1].args[2] == "canonical_week_reconciled"


def test_founder_context_focus_keeps_named_asset_and_strategy_only():
    context = {
        "lake_catalog": {
            "assets": [
                ["perp", "bybit", "BTCUSDT"],
                ["perp", "bybit", "ETHUSDT"],
                ["perp", "binance", "SOLUSDT"],
            ],
            "one_year_coverage_candidates": [
                {"venue": "bybit", "instrument": "BTCUSDT"},
                {"venue": "bybit", "instrument": "ETHUSDT"},
                {"venue": "binance", "instrument": "SOLUSDT"},
            ],
            "receipt_digest": DIGEST,
        },
        "strategy_catalog": {
            "catalog_digest": DIGEST,
            "capabilities": [
                {
                    "hypothesis_id": "L2-H3",
                    "contract_digest": "c" * 64,
                    "research_contract_digest": "d" * 64,
                },
                {
                    "hypothesis_id": "L2-H5",
                    "contract_digest": "e" * 64,
                    "research_contract_digest": "f" * 64,
                },
            ],
        },
        "research_intelligence": {"citations": [{"object_id": "kept"}]},
    }

    focused = _focus_founder_context(
        context,
        "Challenge exact L2-H3 on Bybit ETHUSDT using digest " + "d" * 64,
    )

    assert focused["lake_catalog"]["assets"] == [["perp", "bybit", "ETHUSDT"]]
    assert focused["lake_catalog"]["one_year_coverage_candidates"] == [
        {"venue": "bybit", "instrument": "ETHUSDT"}
    ]
    assert [
        item["hypothesis_id"] for item in focused["strategy_catalog"]["capabilities"]
    ] == ["L2-H3"]
    assert focused["research_intelligence"] == context["research_intelligence"]
    assert focused["founder_context_focus"]["server_side_validation_unchanged"]
    assert len(context["lake_catalog"]["assets"]) == 3
    assert len(context["strategy_catalog"]["capabilities"]) == 2


def test_founder_context_focus_does_not_narrow_open_ended_idea():
    context = {
        "lake_catalog": {"assets": [["perp", "bybit", "BTCUSDT"]]},
        "strategy_catalog": {"capabilities": [{"hypothesis_id": "L2-H3"}]},
    }

    focused = _focus_founder_context(
        context, "Find a novel cross-market predictive relationship."
    )

    assert focused["lake_catalog"]["assets"] == context["lake_catalog"]["assets"]
    assert (
        focused["strategy_catalog"]["capabilities"]
        == context["strategy_catalog"]["capabilities"]
    )


def test_candidate_normalization_is_outcome_blind_and_constraint_only():
    evidence_id = uuid4()
    founder_id = uuid4()
    raw = {
        "question": "Does this point-in-time predictor forecast a future return?",
        "evidence_object_ids": [str(founder_id), str(evidence_id)],
        "evidence_digests": ["b" * 64, DIGEST],
        "data": {"minimum_history_observations": 500_000},
    }
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(evidence_id), "content_digest": DIGEST}]
            },
            "founder_research_idea": {"constraints": {"minimum_history_days": 365}},
        }
    )

    normalized, changes = _normalize_candidate_input(raw, cycle)

    assert normalized["evidence_object_ids"] == [str(evidence_id)]
    assert normalized["evidence_digests"] == [DIGEST]
    assert normalized["data"]["minimum_history_observations"] == 525_600
    assert changes == [
        "discarded_non_replayable_evidence_pairs",
        "raised_history_to_founder_minimum",
    ]
    assert raw["evidence_object_ids"] == [str(founder_id), str(evidence_id)]
    assert raw["data"]["minimum_history_observations"] == 500_000


def test_discovery_catalog_binding_requires_exact_no_authority_receipt():
    receipt_id = uuid4()
    binding = AlphaDiscoveryCatalogBinding(
        producer_receipt_id=receipt_id,
        receipt_digest=DIGEST,
        source_commit=COMMIT,
        allowed_venues=["binance", "bybit"],
        maximum_assets_per_hypothesis=8,
    )
    record = SimpleNamespace(
        milestone="DATA-002",
        producer="bt.institutional.lake_manifest.manifest_catalog_receipt",
        receipt_digest=DIGEST,
        source_commit=COMMIT,
        receipt={
            "authority": {
                "allocation": False,
                "capital": False,
                "orders": False,
                "promotion": False,
            },
            "result": {
                "schema_version": "data002-manifest-catalog-v1.0.0",
                "venue_scope": ["binance", "bybit"],
                "one_year_coverage_candidates": [{}, {}],
                "execution_eligible": False,
            },
        },
    )
    db = MagicMock()
    db.get.return_value = record
    result = _discovery_catalog(db, SimpleNamespace(discovery_catalog=binding))
    assert result["one_year_candidate_count"] == 2
    assert result["execution_authority"] is False
    record.receipt["authority"]["orders"] = True
    with pytest.raises(HTTPException, match="no-authority manifest receipt"):
        _discovery_catalog(db, SimpleNamespace(discovery_catalog=binding))


def test_discovery_context_carries_frozen_execution_constraints(monkeypatch):
    mandate = SimpleNamespace(
        objective="Discover mechanisms.",
        mandate_digest=DIGEST,
        specification={
            "execution_window_start": "2025-05-01T00:00:00Z",
            "execution_window_end": "2026-05-01T00:00:00Z",
            "bulletproof_source_commit": COMMIT,
            "minimum_liquidity_usd": 100_000,
            "strategy_catalog": strategy_catalog(),
        },
        budget={"maximum_variants_per_hypothesis": 8},
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    monkeypatch.setattr(
        "app.services.alpha_discovery._discovery_corpus",
        lambda db, mandate: {"citations": []},
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._dataset_inventory", lambda mandate: []
    )
    catalog = {
        "status": "cataloged_pending_quality",
        "assets": [["perp", "binance", "ETHUSDT"], ["perp", "bybit", "SOLUSDT"]],
        "receipt_digest": DIGEST,
        "execution_authority": False,
    }
    monkeypatch.setattr(
        "app.services.alpha_discovery.lake_inventory_summary", lambda db: catalog
    )
    context = _bounded_context(db, mandate)
    assert context["lake_catalog"] == catalog
    assert context["strategy_catalog"] == mandate.specification["strategy_catalog"]
    assert context["datasets"] == []
    value, _ = candidate()
    value.data.instrument = "ETHUSDT"
    reasons, binding = _candidate_reasons(
        value, SimpleNamespace(context=context), mandate, []
    )
    assert "data002_003_availability_not_demonstrated" in reasons
    assert binding is None
    constraints = context["research_constraints"]
    assert constraints["maximum_variants_per_hypothesis"] == 8
    assert constraints["minimum_liquidity_usd"] == 100_000
    assert "quote_volume" in constraints["liquidity_measurement_fields"]
    assert constraints["historical_group_labels_are_not_mandatory_universes"]
    assert (
        constraints["execution_window_start"]
        == mandate.specification["execution_window_start"]
    )
    assert constraints["bulletproof_source_commit"] == COMMIT
    assert constraints["new_code_requires_explicit_approval"]
    assert constraints["catalog_visibility_is_not_execution_admission"]
    assert not constraints["capital_or_order_authority"]
    assert "verification_receipt" in context["equation_policy"]["campaign_use_requires"]


def test_founder_universe_hints_default_to_all_eligible_without_expanding_mandate():
    payload = AlphaFounderResearchIdeaCreate(
        mandate_id=uuid4(),
        expected_mandate_digest=DIGEST,
        idea="Does cross-asset liquidity predict future residual returns?",
        submitted_by="founder-operator",
    )
    assert payload.universe_slices == ["all_eligible"]
    assert payload.universe_selection_policy == "preregistered_point_in_time"
    assert payload.minimum_instruments == 1
    assert payload.maximum_instruments == 100
    legacy = payload.model_copy(update={"universe_slices": ["stable", "volatile"]})
    assert legacy.universe_slices == ["stable", "volatile"]

    with pytest.raises(ValueError, match="minimum instruments"):
        AlphaFounderResearchIdeaCreate(
            mandate_id=uuid4(),
            expected_mandate_digest=DIGEST,
            idea="Does a cross-asset basket predict a future residual return?",
            submitted_by="founder-operator",
            minimum_instruments=3,
            maximum_instruments=2,
        )


@pytest.mark.parametrize(
    "condition",
    ["valid", "expired", "changed", "running", "grounded", "exhausted", "empty"],
)
def test_grounding_recovery_preserves_old_cycle_and_approval(monkeypatch, condition):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_from=moment - timedelta(days=1),
        valid_until=moment + timedelta(days=1),
        mandate_digest=DIGEST,
        cycle_count=1,
        hypothesis_count=0,
        trial_count=0,
        budget={
            "maximum_cycles": 42,
            "maximum_hypotheses": 100,
            "maximum_total_trials": 500,
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        status="completed",
        campaign_id=None,
        context={"research_intelligence": {"citations": []}},
        intelligence_task_id=None,
        hypothesis_task_id=None,
        representation_task_id=None,
        cycle_digest="d" * 64,
    )
    payload = SimpleNamespace(
        expected_mandate_digest=DIGEST,
        expected_cycle_id=cycle.id,
        actor="founder-operator",
        reason="Recover empty frozen grounding after verified retrieval repair.",
    )
    if condition == "expired":
        mandate.valid_until = moment - timedelta(seconds=1)
    if condition == "changed":
        payload.expected_cycle_id = uuid4()
    if condition == "running":
        cycle.status = "running"
    if condition == "grounded":
        cycle.context["research_intelligence"]["citations"] = [
            {"object_id": str(uuid4())}
        ]
    if condition == "exhausted":
        mandate.cycle_count = 42
    db = MagicMock()
    db.scalar.side_effect = [cycle, None]
    context = {
        "research_intelligence": {
            "citations": [] if condition == "empty" else [{"object_id": str(uuid4())}]
        }
    }
    monkeypatch.setattr(
        "app.services.alpha_discovery._bounded_context", lambda db, mandate: context
    )
    new_cycle = MagicMock(
        return_value=SimpleNamespace(
            id=uuid4(), status="running", cycle_digest="e" * 64
        )
    )
    monkeypatch.setattr("app.services.alpha_discovery._new_cycle", new_cycle)
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    if condition == "valid":
        result = recover_discovery_grounding(db, mandate, payload)
        assert result.id != cycle.id
        assert cycle.status == "completed"
        assert cycle.context["research_intelligence"]["citations"] == []
        assert mandate.mandate_digest == DIGEST
        assert event.call_args.args[2] == "ungrounded_discovery_recovered_by_operator"
        assert new_cycle.call_args.kwargs["prepared_context"] is context
    else:
        with pytest.raises(HTTPException) as error:
            recover_discovery_grounding(db, mandate, payload)
        assert error.value.status_code == 409
        new_cycle.assert_not_called()
        event.assert_not_called()


def test_failed_data_admission_recovery_reuses_exact_successful_task(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_from=moment - timedelta(days=1),
        valid_until=moment + timedelta(days=1),
        mandate_digest=DIGEST,
        specification={
            "bulletproof_source_commit": COMMIT,
            "discovery_catalog": {"receipt_digest": "c" * 64},
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        mandate_id=mandate.id,
        status="rejected",
        phase="complete",
        next_action="schedule_next_discovery_cycle",
        completed_at=moment,
    )
    candidate = SimpleNamespace(
        id=uuid4(),
        cycle_id=cycle.id,
        candidate_digest="d" * 64,
        disposition="admission_failed",
        reason_codes=["selected_panel_admission_failed"],
        document={"data": {}},
    )
    task = SimpleNamespace(
        id=uuid4(),
        status="succeeded",
        plan_digest="e" * 64,
        input_contract={
            "candidate_id": str(candidate.id),
            "candidate_digest": candidate.candidate_digest,
            "catalog_receipt_digest": "c" * 64,
            "source_commit": COMMIT,
        },
    )
    admission = SimpleNamespace(
        candidate_id=candidate.id,
        task_id=task.id,
        status="failed",
        failure={"error_category": "executor_ValidationError"},
        completed_at=moment,
    )
    founder_idea = SimpleNamespace(status="rejected")
    payload = AlphaDataAdmissionRecovery(
        expected_mandate_digest=DIGEST,
        expected_cycle_id=cycle.id,
        expected_task_id=task.id,
        actor="founder-operator",
        reason="Recover the unchanged successful native receipt batch.",
    )
    db = MagicMock()
    db.get.side_effect = lambda model, identity: {
        cycle.id: cycle,
        candidate.id: candidate,
        task.id: task,
    }.get(identity)
    db.scalar.side_effect = [admission, founder_idea]
    event = MagicMock()
    reconcile = MagicMock(return_value=True)
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr(
        "app.services.alpha_discovery._reconcile_data_admissions", reconcile
    )

    result = recover_data_admission(db, mandate, payload)

    assert result is cycle
    assert candidate.reason_codes == []
    assert candidate.disposition == "awaiting_data_admission"
    assert cycle.status == "awaiting_data_admission"
    assert cycle.phase == "data_admission"
    assert admission.status == "queued"
    assert admission.failure == {}
    assert founder_idea.status == "processing"
    reconcile.assert_called_once_with(db, mandate, cycle)
    assert event.call_args.args[2] == "selected_panel_admission_recovered"


def test_invalid_representation_retry_supersedes_output_without_rewriting_history(
    monkeypatch,
):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_from=moment - timedelta(days=1),
        valid_until=moment + timedelta(days=1),
        mandate_digest=DIGEST,
        budget={"maximum_candidates_per_cycle": 5},
    )
    previous = SimpleNamespace(
        id=uuid4(),
        task_number="A4-example-001-R",
        status="succeeded",
        result={"summary": {"invalid": True}},
        input_contract={
            "mandate_id": str(mandate.id),
            "mandate_digest": DIGEST,
            "cycle_id": "placeholder",
            "stage": "representation",
            "context": {"raw_candidates": [{"candidate_key": "frozen"}]},
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        ordinal=1,
        status="needs_attention",
        phase="representation_selection",
        next_action="review_invalid_representation_output",
        representation_task_id=previous.id,
        completed_at=moment,
        heartbeat_at=moment,
    )
    previous.input_contract["cycle_id"] = str(cycle.id)
    replacement = SimpleNamespace(id=uuid4())
    rejection = SimpleNamespace(
        payload={
            "task_id": str(previous.id),
            "detail": "rolling window is outside the bounded range",
        }
    )
    db = MagicMock()
    db.scalar.return_value = cycle
    first = {"task_id": str(uuid4()), "detail": "invalid initial classification"}
    db.scalars.return_value.all.return_value = [first, rejection.payload]
    db.get.return_value = previous
    create_task = MagicMock(return_value=replacement)
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._task", create_task)
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    payload = AlphaDiscoveryStageRetry(
        expected_mandate_digest=DIGEST,
        expected_cycle_id=cycle.id,
        actor="codex-loop-recovery",
        reason="Retry the frozen stage after a deployed contract correction.",
    )

    result = retry_invalid_discovery_stage(db, mandate, payload)

    assert result is cycle
    assert cycle.status == "running"
    assert cycle.representation_task_id == replacement.id
    assert previous.status == "succeeded"
    replacement_context = create_task.call_args.args[4]
    assert replacement_context["raw_candidates"] == [{"candidate_key": "frozen"}]
    assert replacement_context["recovery_feedback"] == {
        "previous_task_id": str(previous.id),
        "validation_error": "rolling window is outside the bounded range",
        "validation_history": [
            {"task_id": first["task_id"], "error": first["detail"]},
            {"task_id": str(previous.id), "error": rejection.payload["detail"]},
        ],
        "correction_requirements": [
            "preserve the frozen hypothesis and metadata-only selection boundary",
            "return a complete plan that validates against the supplied schema",
            "use only declared operations and their bounded parameter contracts",
            "do not inspect outcomes or silently weaken the research question",
        ],
    }
    assert create_task.call_args.kwargs["task_number"].startswith("A4-example-001-R-R")
    assert event.call_args.args[2] == "invalid_discovery_stage_superseded"
    cycle.status = "needs_attention"
    cycle.next_action = "review_invalid_representation_output"
    cycle.representation_task_id = previous.id
    db.scalars.return_value.all.return_value = [first]
    with pytest.raises(Exception) as exc:
        retry_invalid_discovery_stage(db, mandate, payload)
    assert exc.value.status_code == 409
    create_task.assert_called_once()


def test_invalid_representation_is_automatically_corrected_with_bounded_feedback(
    monkeypatch,
):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4(), budget={"maximum_candidates_per_cycle": 5})
    cycle = SimpleNamespace(
        id=uuid4(),
        ordinal=3,
        representation_task_id=None,
        status="needs_attention",
        phase="representation_selection",
        next_action="review_invalid_representation_output",
        completed_at=moment,
        heartbeat_at=moment,
    )
    previous = SimpleNamespace(
        id=uuid4(),
        task_number="A4-example-003-R",
        result={"summary": {"invalid": True}},
        input_contract={"context": {"raw_candidates": [{"candidate_key": "frozen"}]}},
    )
    replacement = SimpleNamespace(id=uuid4())
    db = MagicMock()
    db.scalar.return_value = 0
    create_task = MagicMock(return_value=replacement)
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._task", create_task)
    monkeypatch.setattr("app.services.alpha_discovery._event", event)

    assert _automatically_correct_invalid_representation(
        db,
        mandate,
        cycle,
        previous,
        "basket member order must match instruments",
    )

    assert cycle.status == "running"
    assert cycle.representation_task_id == replacement.id
    assert cycle.next_action == "await_recovered_representation"
    context = create_task.call_args.args[4]
    assert context["raw_candidates"] == [{"candidate_key": "frozen"}]
    assert (
        context["recovery_feedback"]["validation_error"]
        == "basket member order must match instruments"
    )
    assert create_task.call_args.kwargs["task_number"] == "A4-example-003-R-A1"
    assert event.call_args.args[2] == "invalid_representation_automatically_superseded"
    replacement.input_contract = {"context": context}
    replacement.result = {"summary": {"invalid": True}}
    replacement.task_number = create_task.call_args.kwargs["task_number"]
    db.scalar.return_value = 1
    assert _automatically_correct_invalid_representation(
        db, mandate, cycle, replacement, "citation outside context"
    )
    feedback = create_task.call_args.args[4]["recovery_feedback"]
    assert feedback["validation_history"] == [
        {"task_id": str(previous.id), "error": "basket member order must match instruments"},
        {"task_id": str(replacement.id), "error": "citation outside context"},
    ]
    assert len(context["recovery_feedback"]["validation_history"]) == 1
    db.scalar.return_value = 2
    assert not _automatically_correct_invalid_representation(db, mandate, cycle, replacement, "again")


def test_non_retryable_discovery_failure_does_not_clone_unchanged_work():
    db = MagicMock()
    previous = SimpleNamespace(failure={
        "retryable": False,
        "error_category": "executor_AlphaDiscoveryError",
        "detail": "Compacted discovery prompt exceeds the bounded inference envelope.",
    })
    assert not _automatically_retry_failed_discovery_stage(
        db, SimpleNamespace(), SimpleNamespace(), previous, "intelligence"
    )
    db.scalar.assert_not_called()
    db.add.assert_not_called()


@pytest.mark.parametrize("category", ["invalid_reading_quotation", "invalid_search_concepts"])
@pytest.mark.parametrize("count,condition,eligible", [
    (0, "valid", True), (1, "valid", True), (2, "valid", False),
    (0, "expired", False), (0, "wrong_cycle", False), (0, "wrong_source", False),
])
def test_reading_correction_is_directed_not_blind_retry(monkeypatch, count, condition, eligible, category):
    db = MagicMock()
    db.scalar.return_value = count
    mandate = SimpleNamespace(mandate_digest="a"*64, valid_from=datetime.now(UTC) - timedelta(hours=1),
                              valid_until=datetime.now(UTC) + timedelta(hours=1), status="active")
    cycle = SimpleNamespace(id=uuid4(), intelligence_task_id=uuid4())
    context = {"investigation_round": {"windows": {"W1": ["id"]}, "step": "gap",
                                       "query_policy": "concepts-v1"}}
    previous = SimpleNamespace(id=cycle.intelligence_task_id, status="failed", task_number="A4-I2",
        failure={"retryable": False, "error_category": category},
        input_contract={"context": context, "cycle_id": str(cycle.id), "stage": "intelligence",
                        "mandate_digest": mandate.mandate_digest})
    if condition == "expired":
        mandate.valid_until = datetime.now(UTC) - timedelta(seconds=1)
    if condition == "wrong_cycle":
        previous.input_contract["cycle_id"] = str(uuid4())
    if condition == "wrong_source":
        previous.failure["error_category"] = "window_binding_mismatch"
    create = MagicMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr("app.services.alpha_discovery._task", create)
    monkeypatch.setattr("app.services.alpha_discovery._event", MagicMock())
    assert _automatically_retry_failed_discovery_stage(db, mandate, cycle, previous, "intelligence") is eligible
    assert create.called == eligible
    if eligible:
        recovered = create.call_args.args[4]
        assert recovered["investigation_round"] == context["investigation_round"]
        expected = "3-6" if category == "invalid_reading_quotation" else "Reformulate"
        assert expected in str(recovered["recovery_feedback"])
        assert "recovery_feedback" not in context


def test_failed_representation_stage_gets_bounded_automatic_successor(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4(), budget={"maximum_candidates_per_cycle": 5})
    cycle = SimpleNamespace(
        id=uuid4(),
        ordinal=4,
        representation_task_id=None,
        status="needs_attention",
        phase="representation_selection",
        next_action="repair_data_representation_agent",
        completed_at=moment,
        heartbeat_at=moment,
    )
    previous = SimpleNamespace(
        id=uuid4(),
        task_number="A4-example-004-R",
        result={},
        failure={
            "error_category": "executor_ValidationError",
            "detail": "execution summary exceeds 16 KiB",
        },
        input_contract={"context": {"raw_candidates": [{"candidate_key": "frozen"}]}},
    )
    replacement = SimpleNamespace(id=uuid4())
    db = MagicMock()
    db.scalar.return_value = 0
    create_task = MagicMock(return_value=replacement)
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._task", create_task)
    monkeypatch.setattr("app.services.alpha_discovery._event", event)

    assert _automatically_retry_failed_discovery_stage(
        db, mandate, cycle, previous, "representation"
    )

    assert cycle.status == "running"
    assert cycle.representation_task_id == replacement.id
    assert cycle.next_action == "await_recovered_representation"
    context = create_task.call_args.args[4]
    assert context["recovery_feedback"]["failure_category"] == (
        "executor_ValidationError"
    )
    assert create_task.call_args.kwargs["task_number"] == "A4-example-004-R-F1"
    assert event.call_args.args[2] == (
        "failed_discovery_stage_automatically_superseded"
    )


def test_superseded_invalid_cycle_is_terminalized_without_erasing_evidence(
    monkeypatch,
):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4())
    newest = SimpleNamespace(id=uuid4(), ordinal=5)
    stale = SimpleNamespace(
        id=uuid4(),
        ordinal=3,
        status="needs_attention",
        phase="representation_selection",
        next_action="review_invalid_representation_output",
        completed_at=None,
        heartbeat_at=None,
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [stale]
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)

    _retire_superseded_discovery_stalls(db, mandate, newest, moment)

    assert stale.status == "rejected"
    assert stale.phase == "complete"
    assert stale.next_action == "schedule_next_discovery_cycle"
    assert event.call_args.args[2] == (
        "invalid_discovery_cycle_superseded_by_replenishment"
    )
    assert event.call_args.args[3]["retained_next_action"] == (
        "review_invalid_representation_output"
    )


def test_superseded_failed_worker_cycle_is_removed_from_operator_stalls(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4())
    newest = SimpleNamespace(id=uuid4(), ordinal=7)
    stale = SimpleNamespace(
        id=uuid4(),
        ordinal=6,
        status="needs_attention",
        phase="representation_selection",
        next_action="repair_data_representation_agent",
        completed_at=None,
        heartbeat_at=None,
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [stale]
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)

    _retire_superseded_discovery_stalls(db, mandate, newest, moment)

    assert stale.status == "rejected"
    assert stale.next_action == "schedule_next_discovery_cycle"
    assert event.call_args.args[3]["retained_next_action"] == (
        "repair_data_representation_agent"
    )


def test_failed_intelligence_retry_creates_successor_without_rewriting_history(
    monkeypatch,
):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_from=moment - timedelta(days=1),
        valid_until=moment + timedelta(days=1),
        mandate_digest=DIGEST,
    )
    previous = SimpleNamespace(
        id=uuid4(),
        task_number="A4-example-001-I",
        status="failed",
        result={"failure": {"error_category": "oauth_refresh_failed"}},
        input_contract={
            "mandate_id": str(mandate.id),
            "mandate_digest": DIGEST,
            "cycle_id": "placeholder",
            "stage": "intelligence",
            "context": {"research_intelligence": {"citations": []}},
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        status="needs_attention",
        phase="intelligence_synthesis",
        next_action="repair_research_intelligence_worker",
        intelligence_task_id=previous.id,
        completed_at=moment,
        heartbeat_at=moment,
    )
    previous.input_contract["cycle_id"] = str(cycle.id)
    replacement = SimpleNamespace(id=uuid4())
    db = MagicMock()
    db.scalar.return_value = cycle
    db.get.return_value = previous
    create_task = MagicMock(return_value=replacement)
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._task", create_task)
    monkeypatch.setattr("app.services.alpha_discovery._event", event)

    result = retry_invalid_discovery_stage(
        db,
        mandate,
        AlphaDiscoveryStageRetry(
            expected_mandate_digest=DIGEST,
            expected_cycle_id=cycle.id,
            actor="codex-loop-recovery",
            reason="Retry after repairing the serialized writable OAuth runtime.",
        ),
    )

    assert result is cycle
    assert cycle.status == "running"
    assert cycle.phase == "intelligence_synthesis"
    assert cycle.next_action == "await_recovered_intelligence"
    assert cycle.intelligence_task_id == replacement.id
    assert previous.status == "failed"
    assert create_task.call_args.args[4] == {"research_intelligence": {"citations": []}}
    assert create_task.call_args.kwargs["task_number"].startswith("A4-example-001-I-R")
    assert event.call_args.args[2] == "failed_discovery_stage_superseded"


def test_discovery_query_plan_is_bounded_data_aware_and_rotates():
    mandate = SimpleNamespace(
        objective="Discover predictive mechanisms on admitted data.",
        cycle_count=0,
        specification={
            "dataset_bindings": [{"output_columns": ["close", "high", "low", "volume"]}]
        },
    )
    first = _discovery_queries(mandate)
    assert len(first) == 4
    assert "momentum transaction costs" in first
    assert all("funding" not in q for q in first)
    mandate.cycle_count = 3
    assert _discovery_queries(mandate) != first


def test_broad_discovery_query_plan_always_contains_cross_asset_grounding():
    mandate = SimpleNamespace(
        objective="Discover predictive mechanisms across the admitted lake.",
        cycle_count=0,
        specification={
            "dataset_bindings": [{"output_columns": ["close", "volume"]}],
            "discovery_catalog": {"receipt_digest": DIGEST},
        },
    )

    queries = _discovery_queries(mandate)

    assert len(queries) == 4
    assert any("cross asset" in item or "cross sectional" in item for item in queries)


def test_requirements_commissioning_retrieves_statistical_method_evidence():
    mandate = SimpleNamespace(objective="Resolve scientific support and feasibility before engineering.",
        cycle_count=0, specification={"dataset_bindings": [{"output_columns": ["close", "volume"]}]})
    queries = _discovery_queries(mandate)
    assert "statistical power sample size" in queries
    assert "Newey West standard errors" in queries
    assert len(queries) <= 6
    assert queries[0] == mandate.objective


def test_navigation_excerpts_are_not_method_support():
    from app.services.alpha_discovery import _navigation_excerpt
    assert _navigation_excerpt("\n".join(f"Index entry {n}, 123, 145" for n in range(10)))
    assert _navigation_excerpt("Power\nFurther Reading\nSample Size\nSummary\nRegression\nFurther Reading")
    assert not _navigation_excerpt("Power depends on sample size, effect size and variation. " * 10)
    assert not _navigation_excerpt("\n".join(f"The experiment has {n} observations." for n in range(10)))


def test_navigation_filter_handles_wrapped_indexes_and_flattened_references():
    from app.services.alpha_discovery import _navigation_excerpt
    index = "\n".join([
        "equilibrium models 64, 216–18", "see also Capital Asset Pricing", "Model",
        "concepts 216–18", "definition 216", "examples 216", "equity options 8–9, 367–8",
        "see also option...", "expected returns 4, 22, 55–7", "market price of risk 208–11",
        "European options 11, 27–8", "134–5, 137, 138–9", "exotic options", "see also Asian...",
    ])
    bibliography = ("References Rosenblatt, M. (1956). A central limit theorem. "
                    "Ross, S. (1996). Stochastic Processes. "
                    "Rubin, D. (1974). Estimating causal effects.")
    assert _navigation_excerpt(index)
    assert _navigation_excerpt(bibliography)
    assert not _navigation_excerpt("References to Rubin, D. (1974) explain the estimand. "
                                   "The method uses conditional randomization and reports uncertainty.")
    assert not _navigation_excerpt("\n".join([
        "At lag one the variance is 12", "At lag two the variance is 14",
        "At lag three the variance is 16", "At lag four the variance is 18",
        "At lag five the variance is 20", "At lag six the variance is 22",
    ]))


def test_recovery_queries_rotate_without_expanding_field_authority():
    mandate = SimpleNamespace(objective="Feasibility", cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close", "high", "low", "volume"]}]})
    first = _discovery_queries(mandate, recovery=True)
    second = _discovery_queries(mandate, recovery=True, previous_queries=first)
    assert len(first) == len(second) == 4
    assert first != second
    assert not any("funding" in query or "open interest" in query for query in first + second)
    assert not any("sample size" in query for query in first)
    mandate.specification["dataset_bindings"] = [{"output_columns": []}]
    assert _discovery_queries(mandate, recovery=True) == []


@pytest.mark.parametrize("reason,expected", [("duplicate_only", True), ("insufficient_evidence", True),
    ("await_authority_or_capacity", False), ("scientifically_infeasible", False)])
def test_retrieval_recovery_uses_recorded_typed_abstention(reason, expected):
    from app.services.alpha_discovery import _discovery_retrieval_recovery
    mandate = SimpleNamespace(specification={"dataset_bindings": []})
    cycle = SimpleNamespace(id=uuid4(), context={"research_intelligence": {"citations": []}})
    db = MagicMock()
    previous = {"object_id": str(uuid4()), "content_digest": DIGEST}
    db.scalars.return_value.all.return_value = [[previous], [previous], None]
    db.scalar.side_effect = [cycle, SimpleNamespace(event_digest=DIGEST, payload={"abstention": {"reason_code": reason}})]
    result = _discovery_retrieval_recovery(db, mandate)
    assert bool(result) is expected
    if expected:
        assert result["event_digest"] == DIGEST
        assert result["source_cycle_id"] == str(cycle.id)
        assert result["execution_authority"] is False
        assert result["reason_verified"] is False
        assert result["prior_evidence"] == [previous]
        assert db.scalars.call_args.args[0]._limit_clause.value == 32
    statement = str(db.scalar.call_args_list[0].args[0])
    assert "alpha_research_mandates" in statement and "LIMIT" in statement


@pytest.mark.parametrize("fresh", [False, True])
def test_recovery_requires_changed_evidence_before_paid_discovery(monkeypatch, fresh):
    mandate = SimpleNamespace(objective="Feasibility", cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close"]}]})
    old_id, new_id = str(uuid4()), str(uuid4())
    monkeypatch.setattr("app.services.alpha_discovery._discovery_retrieval_recovery", lambda db, m: {
        "reason_code": "duplicate_only", "prior_evidence": [{"object_id": old_id, "content_digest": DIGEST}]})
    hit = {"object_id": new_id if fresh else old_id, "text": "Intraday seasonality autocorrelation asymmetry trend persistence " + "A substantive mechanism passage with causal timing and uncertainty. " * 8, "confidence": 0.8,
           "citation": {"content_digest": DIGEST, "coordinates": {}}}
    search = MagicMock(return_value={"corpus_digest": DIGEST, "abstained": False, "hits": [hit], "confidence": 0.8})
    monkeypatch.setattr("app.services.alpha_discovery.hybrid_search", search)
    result = _discovery_corpus(MagicMock(), mandate)
    assert result["abstained"] is (not fresh)
    assert result["retrieval_recovery"]["new_evidence_object_ids"] == ([new_id] if fresh else [])
    assert search.call_count <= 4
    assert result["citations"]  # Preserve old evidence even when it cannot reopen paid work.
    if not fresh:
        assert "defer paid discovery" in result["error"]


def test_recovery_passage_preflight_rejects_labels_and_unrelated_text():
    from app.services.alpha_discovery import _recovery_passage_matches, _passage_fingerprint, _navigation_excerpt
    assert not _recovery_passage_matches("Table: intraday seasonality", "intraday seasonality")
    assert not _recovery_passage_matches("unrelated material " * 50, "intraday seasonality")
    assert _passage_fingerprint("A passage\nwith spaces") == _passage_fingerprint("a passage with   spaces")
    assert _navigation_excerpt("Bibliography 665\nReferences to forecasting")


def test_unchanged_recovery_grounding_does_not_allocate_cycle_or_model_task(monkeypatch):
    from app.services.alpha_discovery import _new_cycle
    mandate = SimpleNamespace(id=uuid4(), cycle_count=0)
    db = MagicMock()
    db.scalar.return_value = None
    event, task = MagicMock(), MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr("app.services.alpha_discovery._task", task)
    grounding = {"abstained": True, "citations": [{"object_id": str(uuid4())}],
                 "error": "Recovery found no changed mechanism evidence."}
    assert _new_cycle(db, mandate, prepared_context={"research_intelligence": grounding}) is None
    assert mandate.cycle_count == 0
    task.assert_not_called()
    db.add.assert_not_called()
    assert event.call_args.args[3]["cycle_budget_consumed"] is False
    assert event.call_args.args[3]["model_task_created"] is False


def test_replacement_mandate_does_not_reset_evidence_facets():
    mandate = SimpleNamespace(
        objective="Discover mechanisms.", cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close", "high", "low", "volume"]}],
                       "discovery_catalog": {"receipt_digest": DIGEST}},
    )
    first = _discovery_queries(mandate)
    replacement = _discovery_queries(mandate, previous_queries=first)
    assert replacement != first
    assert len(replacement) == len(first) == 4
    assert replacement[0] == first[0] == mandate.objective
    assert not set(replacement[1:]) & set(first[1:])
    assert _discovery_queries(mandate, previous_queries=first) == replacement


@pytest.mark.parametrize("explanation", [None, {
    "reason_code": "insufficient_evidence", "reason": "No method-specific evidence supplied.",
    "evidence": ["query-receipt"], "owner": "research_intelligence",
    "recovery_condition": "Retrieve method evidence before reconsideration.",
}])
@pytest.mark.parametrize('missing_data', [False, True])
def test_empty_hypothesis_skips_paid_representation_and_retains_abstention(monkeypatch, explanation, missing_data):
    import app.services.alpha_discovery as service

    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4(), status="active", valid_until=moment + timedelta(days=1))
    cycle = SimpleNamespace(id=uuid4(), status="running", campaign_id=None,
                            intelligence_task_id=uuid4(), hypothesis_task_id=uuid4(),
                            representation_task_id=None, context={})
    intelligence = SimpleNamespace(status="succeeded", result={"summary": {
        "alpha_discovery_output": {"research_brief": {"prior_failures": ["No supported new question."]}}}})
    hypothesis = SimpleNamespace(id=cycle.hypothesis_task_id, status="succeeded", result={
        "summary": {"alpha_discovery_output": {"candidates": [], "abstention": explanation}}})
    if missing_data:
        from app.contracts.research_availability import availability_snapshot
        cycle.context['data_availability'] = availability_snapshot([], {}, {})
        hypothesis.result['summary']['alpha_discovery_output']['candidates'] = [{
            'candidate_key': 'unavailable', 'data': {'venue': 'bybit', 'instrument': 'TRBUSDT',
                'timeframe': '1m', 'required_fields': ['funding_rate']}}]
    db = MagicMock()
    db.scalar.return_value = cycle
    db.get.side_effect = [intelligence, hypothesis]
    for name in ("_recover_premature_cycle_completion", "_retire_superseded_discovery_stalls", "_recover_resumed_stage"):
        monkeypatch.setattr(service, name, lambda *args: None)
    monkeypatch.setattr(service, "_reconcile_campaign_cycles", lambda *args: set())
    monkeypatch.setattr(service, "_question_pipeline_state", lambda *args: (0, 0))
    monkeypatch.setattr(service, "_reconcile_data_admissions", lambda *args: False)
    create = MagicMock()
    events = MagicMock()
    monkeypatch.setattr(service, "_task", create)
    monkeypatch.setattr(service, "_event", events)

    reconcile_mandate(db, mandate)

    create.assert_not_called()
    assert cycle.status == "rejected" and cycle.phase == "complete"
    assert cycle.next_action == "schedule_next_discovery_cycle"
    assert cycle.metrics["generated"] == int(missing_data)
    assert cycle.representation_task_id is None
    index = int(missing_data)
    if missing_data:
        assert events.call_args_list[0].args[2] == 'discovery_candidate_awaiting_data'
        assert events.call_args_list[0].args[3]['assessment']['status'] == 'await_data'
    assert events.call_args_list[index].args[2] == "hypothesis_generation_abstained"
    assert events.call_args_list[index].args[3]["representation_skipped"] is True
    recorded = events.call_args_list[index].args[3]
    assert recorded["abstention_verified"] is False
    if missing_data:
        assert recorded['abstention']['reason_code'] == 'data_requirements_not_demonstrated'
    elif explanation:
        assert recorded["abstention"] == explanation
    else:
        assert recorded["abstention"]["reason_code"] == "legacy_reason_not_recorded"
    assert events.call_args_list[index+1].args[2] == "cycle_insufficient_candidates"


def test_recent_research_memory_exposes_duplicate_and_coverage_context():
    item = SimpleNamespace(
        question="Does ETH lead SOL over the next 30m?",
        disposition="rejected",
        reason_codes=["semantic_duplicate_prior_question"],
        document={
            "data": {
                "instrument": "ETHUSDT",
                "instruments": ["ETHUSDT", "SOLUSDT"],
                "research_timeframe": "15m",
            },
            "representation_plan": {
                "transformations": [
                    {"operation": "log_return"},
                    {"operation": "spread"},
                ]
            },
        },
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [item]

    memory = _recent_research_memory(db)

    assert memory["recent_candidates"][0]["question"] == item.question
    assert memory["coverage"]["instrument_counts"] == {
        "ETHUSDT": 1,
        "SOLUSDT": 1,
    }
    assert memory["coverage"]["basket_size_counts"] == {"2": 1}
    assert memory["coverage"]["transformation_counts"] == {
        "log_return": 1,
        "spread": 1,
    }


def test_recent_signal_surveillance_preserves_survivors_and_nulls():
    record = SimpleNamespace(
        id=uuid4(),
        receipt_digest="c" * 64,
        receipt={
            "result": {
                "family_id": "cross-asset-15m",
                "basket": ["SOLUSDT", "ETHUSDT"],
                "research_timeframe": "15m",
                "trials": [
                    {
                        "trial_digest": "d" * 64,
                        "trial_contract": {
                            "trial_id": "sol-leads-eth",
                            "predictor_instrument": "SOLUSDT",
                            "target_instrument": "ETHUSDT",
                        },
                        "status": "evaluated",
                        "reason": None,
                        "exploration_effect": 0.001,
                        "validation_effect": 0.0008,
                        "validation_empirical_p_value": 0.01,
                        "family_adjusted_discovery": True,
                        "direction_stable": True,
                        "question_candidate": True,
                    },
                    {
                        "trial_digest": "e" * 64,
                        "trial_contract": {"trial_id": "retained-null"},
                        "status": "evaluated",
                        "reason": None,
                        "question_candidate": False,
                    },
                ],
            }
        },
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [record]

    context = _recent_signal_surveillance(db)

    assert len(context["screens"][0]["trials"]) == 2
    assert context["screens"][0]["trials"][0]["question_candidate"] is True
    assert context["screens"][0]["trials"][1]["question_candidate"] is False
    assert context["screens"][0]["final_oos_opened"] is False


def test_recent_signal_surveillance_prioritizes_candidate_bearing_screens():
    def record(index: int, *, candidate: bool):
        return SimpleNamespace(
            id=uuid4(),
            receipt_digest=f"{index:064x}",
            receipt={
                "result": {
                    "family_id": f"family-{index}",
                    "basket": ["ASSETUSDT"],
                    "research_timeframe": "5m",
                    "trials": [
                        {
                            "trial_digest": f"{index + 100:064x}",
                            "trial_contract": {"trial_id": f"trial-{index}"},
                            "status": "evaluated",
                            "question_candidate": candidate,
                        }
                    ],
                }
            },
        )

    records = [record(index, candidate=False) for index in range(20)]
    survivor = record(99, candidate=True)
    records.append(survivor)
    db = MagicMock()
    db.scalars.return_value.all.return_value = records

    context = _recent_signal_surveillance(db, limit=12)

    assert len(context["screens"]) == 12
    assert context["screens"][0]["receipt_id"] == str(survivor.id)
    assert context["screens"][0]["trials"][0]["question_candidate"] is True


def test_recent_external_surveillance_is_a_question_seed_not_evidence():
    publication = SimpleNamespace(
        id=uuid4(),
        content_digest="f" * 64,
        title="A causal test of cross-market information diffusion",
        canonical_url="https://papers.example/item",
        published_at=datetime.now(UTC),
        assessment={"novelty_score": 0.8, "evidence_quality": 0.7},
        routing={"proposed_question": "Does this mechanism survive crypto costs?"},
        provenance={"fetch_receipt_digest": "a" * 64},
    )
    source = SimpleNamespace(
        source_key="public-paper-feed",
        domains=["market-microstructure"],
    )
    db = MagicMock()
    db.execute.return_value.all.return_value = [(publication, source)]

    context = _recent_external_surveillance(db)

    assert context["question_seeds"][0]["title"] == publication.title
    assert context["question_seeds"][0]["trust_class"] == (
        "public_metadata_question_seed"
    )
    assert "not scientific support" in context["claim_boundary"]
    assert "abstract" not in context["question_seeds"][0]


def test_exploration_frontier_prefers_instruments_absent_from_recent_memory():
    catalog = {
        "one_year_coverage_candidates": [
            {
                "venue": "bybit",
                "market": "perp",
                "instrument": instrument,
                "timeframe": "1m",
                "fetch_status": "success",
                "missing_rows": 0,
            }
            for instrument in ("BTCUSDT", "ETHUSDT", "SOLUSDT")
        ]
    }
    memory = {"recent_candidates": [{"instruments": ["BTCUSDT"]}]}

    frontier = _exploration_frontier(catalog, memory, ordinal=1)

    assert [item["instrument"] for item in frontier] == ["ETHUSDT", "SOLUSDT"]


@pytest.mark.parametrize("recover", [False, True])
def test_representation_plan_changes_only_data_shape_and_retains_audit(recover):
    value, _ = candidate()
    raw = value.model_dump(mode="json")
    original_question = raw["question"]
    context = {"founder_research_idea": {"constraints": {"retained_candidate_recovery": {
        "schema_version": 2, "candidate_id": "parent", "candidate_digest": "a" * 64,
        "scientific_identity": {"question": original_question},
        "method_identity": {"scientific_requirements": {"minimum_test_bars": 548}},
    }}}} if recover else None
    represented, audit = _apply_representation_plans(
        [raw],
        [
            {
                "schema_version": "adaptive-representation-plan-v1.0.0",
                "candidate_key": raw["candidate_key"],
                "venue": "bybit",
                "instrument": "BTCUSDT",
                "instruments": ["BTCUSDT", "ETHUSDT"],
                "basket_members": [
                    {
                        "instrument": "BTCUSDT",
                        "role": "primary",
                        "legacy_groups": ["stable"],
                        "selection_rationale": "Primary target named by the frozen question.",
                    },
                    {
                        "instrument": "ETHUSDT",
                        "role": "control",
                        "legacy_groups": ["volatile"],
                        "selection_rationale": "Cross-group control isolates broad market movement.",
                    },
                ],
                "source_timeframe": "1m",
                "research_timeframe": "7m",
                "resampling_policy": "right_closed_left_labeled_complete_bars",
                "required_fields": ["ts", "close", "quote_volume"],
                "minimum_history_observations": 525600,
                "liquidity_floor_usd": 1000000,
                "transformations": [
                    {
                        "output_field": "btc_return",
                        "operation": "log_return",
                        "input_fields": ["BTCUSDT__close"],
                        "parameters": {"periods": 1},
                        "fit_policy": "stateless",
                        "rationale": "Scale-safe target return for the causal seven-minute horizon.",
                    },
                    {
                        "output_field": "eth_return",
                        "operation": "log_return",
                        "input_fields": ["ETHUSDT__close"],
                        "parameters": {"periods": 1},
                        "fit_policy": "stateless",
                        "rationale": "Scale-safe control return aligned at the same decision clock.",
                    },
                ],
                "transformation_rationale": (
                    "Seven-minute complete bars align the predictor with its causal horizon."
                ),
                "rejected_alternatives": [
                    "One-minute bars amplify microstructure noise without adding timing evidence."
                ],
                "selection_data_boundary": "metadata_predictors_only_no_targets",
                "outcome_data_consulted": False,
            }
        ], context,
    )
    assert represented[0]["question"] == original_question
    assert represented[0]["data"]["research_timeframe"] == "7m"
    assert represented[0]["data"]["instruments"] == ["BTCUSDT", "ETHUSDT"]
    assert represented[0]["representation_plan"]["basket_members"][1]["role"] == (
        "control"
    )
    assert audit[raw["candidate_key"]]["outcome_data_consulted"] is False
    if recover:
        assert represented[0]["scientific_requirements"] == {"minimum_test_bars": 548}
        assert audit[raw["candidate_key"]]["method_reuse"]["execution_authority"] is False


def test_representation_plan_requires_exact_candidate_coverage():
    value, _ = candidate()
    with pytest.raises(ValueError, match="cover exactly"):
        _apply_representation_plans([value.model_dump(mode="json")], [])


def test_new_candidate_retains_full_definitions_outside_native_representation_shape():
    from .test_alpha_requirements_handoff import inputs
    from app.contracts.scientific_definitions import resolve_artifact, digest
    evidence, _, _ = inputs()
    science = evidence['discovery_candidate']
    value, _ = candidate()
    raw = value.model_dump(mode='json')
    plan = dict(schema_version='adaptive-representation-plan-v1.0.0', candidate_key=raw['candidate_key'],
        venue='bybit', instrument='BTCUSDT', instruments=['BTCUSDT'],
        basket_members=[dict(instrument='BTCUSDT', role='primary', legacy_groups=['stable'],
            selection_rationale='Primary asset in the frozen research question.')],
        source_timeframe='1m', research_timeframe='20m',
        resampling_policy='left_closed_left_labeled_complete_bars',
        required_fields=['ts', 'close', 'volume'], minimum_history_observations=525600,
        liquidity_floor_usd=0, transformations=[dict(output_field='return', operation='log_return',
            input_fields=['BTCUSDT__close'], parameters={'periods': 1}, fit_policy='stateless',
            rationale='A causal scale-free return transformation.')],
        transformation_rationale='Complete bars at the registered twenty-minute clock.',
        rejected_alternatives=['One-minute observations do not match the target clock.'],
        selection_data_boundary='metadata_predictors_only_no_targets', outcome_data_consulted=False,
        scientific_requirements=science['scientific_requirements'],
        scientific_specification=science['scientific_specification'])
    plan['scientific_specification']['estimator'] = 'Complete estimator and its dependencies. ' * 200
    plan['scientific_specification'].setdefault('quantile_support_plan', [])
    paths = [f'{section}.{key}' for section in ('scientific_requirements', 'scientific_specification')
             for key in plan[section]]
    plan['design_decisions'] = [dict(paths=paths, classification='proposed_design_choice',
        justification='Synthetic test rationale only; independent scientific review is still necessary.',
        alternatives=['Larger held-out window with different uncertainty tradeoffs.'], evidence_digests=[],
        limitations='This test demonstrates preservation, not scientific acceptance.')]
    context = {'method_design_policy': {'require_choice_classification': True}}
    represented, audit = _apply_representation_plans([raw], [plan], context)
    result = represented[0]
    artifact = result['scientific_design_evidence']['definition_artifact']
    resolved = resolve_artifact(artifact, digest(artifact))
    assert resolved['scientific_specification']['estimator'] == plan['scientific_specification']['estimator']
    assert 'definition_artifact' not in result['representation_plan']
    assert 'design_decisions' not in result['representation_plan']
    assert audit[raw['candidate_key']]['scientific_design_evidence'] == result['scientific_design_evidence']
    plan['design_decisions'][0]['paths'].pop()
    with pytest.raises(ValueError, match='omit scientific definitions'):
        _apply_representation_plans([raw], [plan], context)


def test_representation_group_claim_must_be_catalog_evidenced():
    value, _ = candidate()
    raw = value.model_dump(mode="json")
    plan = {
        "schema_version": "adaptive-representation-plan-v1.0.0",
        "candidate_key": raw["candidate_key"],
        "venue": "bybit",
        "instrument": "BTCUSDT",
        "instruments": ["BTCUSDT"],
        "basket_members": [
            {
                "instrument": "BTCUSDT",
                "role": "primary",
                "legacy_groups": ["volatile"],
                "selection_rationale": "The point-in-time label is part of the proposed state.",
            }
        ],
        "source_timeframe": "1m",
        "research_timeframe": "5m",
        "resampling_policy": "left_closed_left_labeled_complete_bars",
        "required_fields": ["ts", "close", "volume"],
        "minimum_history_observations": 525600,
        "liquidity_floor_usd": 1000000,
        "transformations": [
            {
                "output_field": "btc_return",
                "operation": "log_return",
                "input_fields": ["BTCUSDT__close"],
                "parameters": {"periods": 1},
                "fit_policy": "stateless",
                "rationale": "Returns remove price-level scale from the predictor.",
            }
        ],
        "transformation_rationale": "Five-minute bars match the proposed causal horizon.",
        "rejected_alternatives": ["Raw price levels preserve an avoidable trend."],
        "selection_data_boundary": "metadata_predictors_only_no_targets",
        "outcome_data_consulted": False,
    }
    context = {
        "lake_catalog": {
            "membership_records": [
                {
                    "venue": "bybit",
                    "instrument": "BTCUSDT",
                    "group": "stable",
                    "available": True,
                }
            ]
        }
    }
    with pytest.raises(ValueError, match="not catalog-evidenced"):
        _apply_representation_plans([raw], [plan], context)


def test_representation_plan_rejects_outcome_selection_and_unsafe_fractional_difference():
    value, _ = candidate()
    raw = value.model_dump(mode="json")
    plan = {
        "schema_version": "adaptive-representation-plan-v1.0.0",
        "candidate_key": raw["candidate_key"],
        "venue": "bybit",
        "instrument": "BTCUSDT",
        "instruments": ["BTCUSDT"],
        "basket_members": [
            {
                "instrument": "BTCUSDT",
                "role": "primary",
                "legacy_groups": ["stable"],
                "selection_rationale": "Primary point-in-time target in the frozen question.",
            }
        ],
        "source_timeframe": "1m",
        "research_timeframe": "30m",
        "resampling_policy": "left_closed_left_labeled_complete_bars",
        "required_fields": ["ts", "close", "volume"],
        "minimum_history_observations": 525600,
        "liquidity_floor_usd": 1000000,
        "transformations": [
            {
                "output_field": "stationary_close",
                "operation": "fractional_difference",
                "input_fields": ["BTCUSDT__close"],
                "parameters": {"d": 0.4, "weight_threshold": 0.001},
                "fit_policy": "train_only",
                "rationale": "Reduce persistent price-level behavior while retaining memory.",
            }
        ],
        "transformation_rationale": "Thirty-minute decisions match the stated slower horizon.",
        "rejected_alternatives": ["Log returns remove more low-frequency memory."],
        "selection_data_boundary": "metadata_predictors_only_no_targets",
        "outcome_data_consulted": False,
    }
    represented, _ = _apply_representation_plans([raw], [plan])
    assert (
        represented[0]["representation_plan"]["transformations"][0]["parameters"]["d"]
        == 0.4
    )

    plan["outcome_data_consulted"] = True
    with pytest.raises(ValidationError, match="outcome_data_consulted"):
        _apply_representation_plans([raw], [plan])
    plan["outcome_data_consulted"] = False
    plan["transformations"][0]["parameters"]["d"] = 0.7
    with pytest.raises(ValidationError, match="between 0 and 0.5"):
        _apply_representation_plans([raw], [plan])


def test_representation_task_routes_only_to_dedicated_capability(monkeypatch):
    captured = {}
    built = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(
        "app.services.alpha_discovery.build_task",
        lambda payload: captured.setdefault("payload", payload) and built,
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery.persist_new_task", lambda *_: None
    )
    mandate = SimpleNamespace(
        id=uuid4(),
        mandate_digest=DIGEST,
        budget={"maximum_candidates_per_cycle": 5},
    )
    cycle = SimpleNamespace(id=uuid4(), ordinal=3)
    assert _task(MagicMock(), mandate, cycle, "representation", {}).id == built.id
    task = captured["payload"]
    assert task.task_number.endswith("-R")
    assert task.required_capabilities == ["data-representation", "market-data-read"]
    assert task.risk_level == 0
    assert task.approval_required is False
    assert task.input_contract["stage"] == "representation"


def test_discovery_grounding_keeps_provenance_and_deduplicates(monkeypatch):
    mandate = SimpleNamespace(
        objective="Discover mechanisms.",
        cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close"]}]},
    )
    object_id = uuid4()
    calls = []

    def search(db, request, access):
        calls.append(request)
        hits = (
            []
            if len(calls) == 1
            else [
                {
                    "object_id": object_id,
                    "text": "Cited predictive mechanism.",
                    "confidence": 0.7,
                    "citation": {"content_digest": DIGEST, "coordinates": {}},
                }
            ]
        )
        return {
            "corpus_digest": DIGEST,
            "abstained": not hits,
            "hits": hits,
            "confidence": 0.7 if hits else 0,
        }

    monkeypatch.setattr("app.services.alpha_discovery.hybrid_search", search)
    corpus = _discovery_corpus(MagicMock(), mandate)
    assert not corpus["abstained"]
    assert len(corpus["citations"]) == 1
    assert len(corpus["citations"][0]["retrieved_for"]) == 2
    assert len(corpus["query_receipts"]) == 3
    assert all(request.limit == 6 for request in calls)


@pytest.mark.parametrize("include_support", [False, True])
def test_discovery_navigation_filter_retains_audit_receipts(monkeypatch, include_support):
    mandate = SimpleNamespace(objective="Discover mechanisms.", cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close"]}]})
    navigation_id, support_id = uuid4(), uuid4()
    hits = [{"object_id": navigation_id,
             "text": "\n".join(f"Index entry {n}, 123, 145" for n in range(10)),
             "confidence": 0.9, "citation": {"content_digest": DIGEST, "coordinates": {}}}]
    if include_support:
        hits.append({"object_id": support_id, "text": "Power depends on sample size and effect size.",
                     "confidence": 0.7, "citation": {"content_digest": DIGEST, "coordinates": {}}})
    monkeypatch.setattr("app.services.alpha_discovery.hybrid_search", MagicMock(return_value={
        "corpus_digest": DIGEST, "abstained": False, "hits": hits, "confidence": 0.9}))
    corpus = _discovery_corpus(MagicMock(), mandate)
    assert corpus["abstained"] is (not include_support)
    assert [hit["object_id"] for hit in corpus["citations"]] == ([str(support_id)] if include_support else [])
    assert all(receipt["navigation_only_object_ids"] == [str(navigation_id)]
               and receipt["passage_selection_policy"] == "discovery-navigation-filter-v1"
               for receipt in corpus["query_receipts"])


def test_method_evidence_handoff_is_recorded_once_before_hypothesis(monkeypatch):
    import app.services.alpha_discovery as service
    from app.services.graph import digest_document
    from copy import deepcopy
    finding = "Define uncertainty under dependence."
    context = {"research_intelligence": {"citations": []}, "founder_research_idea": {
        "constraints": {"retained_candidate_recovery": {
            "recovery_kind": "scientific_method_correction", "review_blockers": [finding],
            "rejection_subject_digest": DIGEST}}}}
    original = deepcopy(context)
    brief = {"method_evidence_requests": [{"finding_digest": digest_document(finding), "query": "block bootstrap"}],
             "method_evidence_handoff": {"forged": True}}
    cycle = SimpleNamespace(id=uuid4(), status="running", campaign_id=None,
        intelligence_task_id=uuid4(), hypothesis_task_id=None, representation_task_id=None,
        context=context, research_brief={})
    mandate = SimpleNamespace(id=uuid4(), status="active", valid_until=datetime.now(UTC) + timedelta(days=1))
    intelligence = SimpleNamespace(status="succeeded", result={"summary": {
        "alpha_discovery_output": {"research_brief": brief}}})
    db = MagicMock()
    db.scalar.return_value = cycle
    db.get.return_value = intelligence
    for name in ("_recover_premature_cycle_completion", "_retire_superseded_discovery_stalls", "_recover_resumed_stage"):
        monkeypatch.setattr(service, name, lambda *args: None)
    monkeypatch.setattr(service, "_reconcile_campaign_cycles", lambda *args: set())
    monkeypatch.setattr(service, "_question_pipeline_state", lambda *args: (0, 0))
    monkeypatch.setattr(service, "_reconcile_data_admissions", lambda *args: False)
    search = MagicMock(return_value={"corpus_digest": DIGEST, "abstained": False, "hits": [{
        "object_id": uuid4(), "text": "A methodological passage about dependent observations and resampling.",
        "confidence": 0.8, "citation": {"content_digest": DIGEST, "coordinates": {"page": 1}}}]})
    monkeypatch.setattr(service, "hybrid_search", search)
    create = MagicMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(service, "_task", create)
    monkeypatch.setattr(service, "_event", MagicMock())
    reconcile_mandate(db, mandate)
    assert search.call_count == 1
    assert cycle.context == original
    assert brief["method_evidence_handoff"] == {"forged": True}
    receipt = cycle.research_brief["method_evidence_handoff"]
    assert "forged" not in receipt
    assert create.call_args.args[4]["research_intelligence"]["citations"] == receipt["citations"]
    db.get.side_effect = [intelligence, SimpleNamespace(status="running")]
    reconcile_mandate(db, mandate)
    assert search.call_count == 1
    assert create.call_count == 1
    assert cycle.research_brief["method_evidence_handoff"] == receipt


def test_discovery_grounding_rejects_mixed_corpus_epochs(monkeypatch):
    mandate = SimpleNamespace(
        objective="Discover mechanisms.",
        cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close"]}]},
    )
    search = MagicMock(
        side_effect=[
            {"corpus_digest": DIGEST, "abstained": True, "hits": [], "confidence": 0},
            {"corpus_digest": "c" * 64, "abstained": True, "hits": [], "confidence": 0},
        ]
    )
    monkeypatch.setattr("app.services.alpha_discovery.hybrid_search", search)
    corpus = _discovery_corpus(MagicMock(), mandate)
    assert corpus["abstained"]
    assert corpus["citations"] == []
    assert "Corpus changed" in corpus["error"]


def test_discovery_grounding_uses_bounded_cross_mandate_query_history(monkeypatch):
    mandate = SimpleNamespace(objective="Discover mechanisms.", cycle_count=0,
        specification={"dataset_bindings": [{"output_columns": ["close", "high", "low", "volume"]}]})
    prior = _discovery_queries(mandate)
    db = MagicMock()
    db.execute.return_value.scalars.return_value.all.return_value = [
        [{"query": query} for query in prior], None, [{"bad": "record"}],
    ]
    search = MagicMock(return_value={"corpus_digest": DIGEST, "abstained": True,
                                   "hits": [], "confidence": 0})
    monkeypatch.setattr("app.services.alpha_discovery.hybrid_search", search)
    result = _discovery_corpus(db, mandate)
    queries = [call.args[1].query for call in search.call_args_list]
    assert queries == _discovery_queries(mandate, previous_queries=prior)
    assert queries != prior and len(queries) <= 4
    assert result["abstained"] and not result["citations"]
    assert db.execute.call_args.args[0]._limit_clause.value == 32


@pytest.mark.parametrize("condition", ["valid", "missing", "stale", "wrong_digest"])
def test_stage_recovery_requires_later_bound_operator_resume(monkeypatch, condition):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4(), mandate_digest=DIGEST)
    cycle = SimpleNamespace(
        id=uuid4(),
        status="needs_attention",
        phase="intelligence_synthesis",
        campaign_id=None,
        intelligence_task_id=uuid4(),
        completed_at=moment,
    )
    task = SimpleNamespace(
        id=cycle.intelligence_task_id,
        status="queued",
        input_contract={
            "cycle_id": str(cycle.id),
            "mandate_id": str(mandate.id),
            "mandate_digest": DIGEST,
            "stage": "intelligence",
        },
    )
    if condition == "wrong_digest":
        task.input_contract["mandate_digest"] = "c" * 64
    failed = SimpleNamespace(created_at=moment)
    resumed = (
        None
        if condition == "missing"
        else SimpleNamespace(
            id=42,
            created_at=moment + timedelta(seconds=-1 if condition == "stale" else 1),
            payload={"requested_by": "founder-operator"},
        )
    )
    db = MagicMock()
    db.get.return_value = task
    db.scalar.side_effect = [failed, resumed]
    event = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    assert _recover_resumed_stage(db, mandate, cycle) is (condition == "valid")
    if condition == "valid":
        assert cycle.status == "running"
        assert cycle.completed_at is None
        assert event.call_args.args[2] == "discovery_stage_resumed_by_operator"
    else:
        assert cycle.status == "needs_attention"
        event.assert_not_called()


def test_cancelled_campaign_releases_mandate_for_next_cycle(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_until=moment + timedelta(days=1),
        heartbeat_at=None,
        cycle_count=1,
        hypothesis_count=0,
        trial_count=0,
        budget={
            "maximum_cycles": 10,
            "maximum_hypotheses": 10,
            "maximum_total_trials": 80,
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        campaign_id=uuid4(),
        status="needs_attention",
        phase="campaign",
        next_action="operator_review",
        completed_at=None,
        heartbeat_at=None,
    )
    campaign = SimpleNamespace(
        id=cycle.campaign_id,
        status="cancelled",
        terminal_reason={"category": "operator_cancelled"},
        hypothesis_count=0,
        trial_count=0,
    )
    db = MagicMock()
    db.scalar.return_value = cycle
    db.get.return_value = campaign
    event = MagicMock()
    queued = SimpleNamespace(id=uuid4())
    new_cycle = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr(
        "app.services.alpha_discovery._reconcile_data_admissions",
        lambda *_: False,
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._recover_resumed_stage", lambda *_: False
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._next_founder_idea", lambda *_: queued
    )
    monkeypatch.setattr("app.services.alpha_discovery._new_cycle", new_cycle)

    reconcile_mandate(db, mandate)

    assert cycle.status == "rejected"
    assert cycle.phase == "complete"
    assert cycle.next_action == "schedule_next_discovery_cycle"
    assert cycle.completed_at is not None
    assert event.call_args.args[2] == "campaign_cancelled_without_candidate"
    new_cycle.assert_called_once_with(db, mandate, queued)


def test_running_campaign_reconciliation_refreshes_cycle_heartbeat():
    previous = datetime.now(UTC) - timedelta(minutes=10)
    moment = datetime.now(UTC)
    cycle = SimpleNamespace(
        campaign_id=uuid4(),
        status="running",
        phase="campaign",
        next_action="await_bounded_bulletproof_results",
        heartbeat_at=previous,
    )
    campaign = SimpleNamespace(status="running")
    db = MagicMock()
    db.get.return_value = campaign

    _reconcile_campaign_cycle(db, SimpleNamespace(), cycle, moment)

    assert cycle.heartbeat_at == moment
    assert cycle.status == "running"


def test_completed_campaign_accounting_is_idempotent(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_until=moment + timedelta(days=1),
        heartbeat_at=None,
        cycle_count=1,
        hypothesis_count=1,
        trial_count=8,
        budget={
            "maximum_cycles": 10,
            "maximum_hypotheses": 10,
            "maximum_total_trials": 80,
            "cadence_seconds": 3600,
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        campaign_id=uuid4(),
        status="completed",
        phase="complete",
        next_action="schedule_next_discovery_cycle",
        created_at=moment,
        completed_at=moment,
        heartbeat_at=None,
    )
    campaign = SimpleNamespace(
        id=cycle.campaign_id,
        status="completed_no_candidate",
        hypothesis_count=1,
        trial_count=8,
    )
    db = MagicMock()
    db.scalar.side_effect = [cycle, None]
    db.get.return_value = campaign
    event = MagicMock()
    new_cycle = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr(
        "app.services.alpha_discovery._reconcile_data_admissions",
        lambda *_: False,
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._recover_resumed_stage", lambda *_: False
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._next_founder_idea", lambda *_: None
    )
    monkeypatch.setattr("app.services.alpha_discovery._new_cycle", new_cycle)

    reconcile_mandate(db, mandate)

    assert mandate.hypothesis_count == 1
    assert mandate.trial_count == 8
    event.assert_called_once()
    assert event.call_args.args[2] == "question_queue_low_watermark_replenished"
    new_cycle.assert_called_once_with(db, mandate)


def test_low_watermark_never_exceeds_approved_cycle_budget(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_until=moment + timedelta(days=1),
        heartbeat_at=None,
        cycle_count=3,
        hypothesis_count=0,
        trial_count=0,
        budget={
            "maximum_cycles": 3,
            "maximum_hypotheses": 100,
            "maximum_total_trials": 500,
            "cadence_seconds": 3600,
            "question_queue_low_watermark": 12,
            "maximum_parallel_campaigns": 3,
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        campaign_id=uuid4(),
        status="running",
        phase="campaign",
        next_action="await_bounded_bulletproof_results",
        heartbeat_at=None,
    )
    campaign = SimpleNamespace(id=cycle.campaign_id, status="running")
    db = MagicMock()
    db.scalar.return_value = cycle
    db.get.return_value = campaign
    new_cycle = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._new_cycle", new_cycle)

    reconcile_mandate(db, mandate)

    new_cycle.assert_not_called()


@pytest.mark.parametrize("has_idea", [False, True])
def test_running_campaign_replenishment_consumes_queued_founder_idea(monkeypatch, has_idea):
    from app.services import alpha_discovery as service

    moment = datetime.now(UTC)
    mandate = SimpleNamespace(id=uuid4(), status="active", valid_until=moment + timedelta(days=1),
        cycle_count=1, hypothesis_count=0, trial_count=0,
        budget={"maximum_cycles":3,"maximum_hypotheses":3,"maximum_total_trials":24,
                "question_queue_low_watermark":2,"maximum_parallel_campaigns":2})
    cycle = SimpleNamespace(id=uuid4(),campaign_id=uuid4(),status="running")
    db=MagicMock()
    db.scalar.return_value=cycle
    idea=SimpleNamespace(id=uuid4()) if has_idea else None
    monkeypatch.setattr(service,"_recover_premature_cycle_completion",lambda *_:None)
    monkeypatch.setattr(service,"_reconcile_campaign_cycles",lambda *_:{cycle.id})
    monkeypatch.setattr(service,"_retire_superseded_discovery_stalls",lambda *_:None)
    monkeypatch.setattr(service,"_question_pipeline_state",lambda *_:(1,1))
    monkeypatch.setattr(service,"_next_founder_idea",lambda *_:idea)
    monkeypatch.setattr(service,"_event",MagicMock())
    create=MagicMock()
    monkeypatch.setattr(service,"_new_cycle",create)
    service.reconcile_mandate(db,mandate)
    create.assert_called_once_with(db,mandate,idea)


@pytest.mark.parametrize("work_kind", ["campaign", "discovery"])
@pytest.mark.parametrize("blocker", [None, "expired", "unapproved", "trials", "hypotheses", "different_event", "newer_mandate", "no_work", "revoked", "superseded"])
def test_premature_cycle_completion_recovery_preserves_authority(monkeypatch, blocker, work_kind):
    from app.services import alpha_discovery as service

    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(), status="completed", approved_at=moment - timedelta(hours=1),
        valid_from=moment - timedelta(hours=1), valid_until=moment + timedelta(days=1),
        cycle_count=3, hypothesis_count=0, trial_count=0,
        budget={"maximum_cycles": 3, "maximum_hypotheses": 3, "maximum_total_trials": 24},
    )
    if blocker == "expired":
        mandate.valid_until = moment
    if blocker == "unapproved":
        mandate.approved_at = None
    if blocker == "trials":
        mandate.trial_count = 24
    if blocker == "hypotheses":
        mandate.hypothesis_count = 3
    if blocker in {"revoked", "superseded"}:
        mandate.status = blocker
    previous_status = mandate.status
    db = MagicMock()
    db.scalar.return_value = SimpleNamespace(
        event_type="other" if blocker == "different_event" else "mandate_budget_exhausted",
        event_digest="a" * 64,
    )
    db.scalars.return_value.all.return_value = [object()] if blocker == "newer_mandate" else []
    monkeypatch.setattr(service, "_is_canonical_mandate", lambda _: True)
    monkeypatch.setattr(service, "_unfinished_mandate_campaigns",
                        lambda *_: [uuid4()] if work_kind == "campaign" and blocker != "no_work" else [])
    monkeypatch.setattr(service, "_unfinished_discovery_stages",
                        lambda *_: [uuid4()] if work_kind == "discovery" and blocker != "no_work" else [])
    event = MagicMock()
    monkeypatch.setattr(service, "_event", event)
    budget = dict(mandate.budget)
    service._recover_premature_cycle_completion(db, mandate, moment)
    assert mandate.status == ("active" if blocker is None else previous_status)
    assert mandate.budget == budget
    assert mandate.cycle_count == 3
    assert event.called is (blocker is None)
    if blocker is None:
        assert event.call_args.args[3]["new_discovery_cycles_allowed"] is False


def test_needs_attention_campaigns_do_not_consume_parallel_slots(monkeypatch):
    from app.services.alpha_discovery import _question_pipeline_state

    mandate = SimpleNamespace(id=uuid4())
    running = SimpleNamespace(id=uuid4(), campaign_id=uuid4())
    needs_attention = SimpleNamespace(id=uuid4(), campaign_id=uuid4())
    db = MagicMock()
    db.scalars.return_value.all.return_value = [running, needs_attention]
    db.get.side_effect = [
        SimpleNamespace(status="running"),
        SimpleNamespace(status="needs_attention"),
    ]
    db.scalar.return_value = 3

    pipeline_depth, active_campaigns = _question_pipeline_state(db, mandate)

    assert pipeline_depth == 3
    assert active_campaigns == 1


@pytest.mark.parametrize("work_kind", ["campaign", "discovery"])
@pytest.mark.parametrize("unfinished", [True, False])
def test_cycle_exhaustion_waits_for_commissioned_campaigns(monkeypatch, unfinished, work_kind):
    from app.services import alpha_discovery as service

    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(), status="active", valid_until=moment + timedelta(days=1),
        cycle_count=3, hypothesis_count=0, trial_count=0,
        budget={"maximum_cycles": 3, "maximum_hypotheses": 3, "maximum_total_trials": 24},
    )
    cycle = SimpleNamespace(id=uuid4(), campaign_id=None, status="rejected",
                            created_at=moment, completed_at=moment)
    db = MagicMock()
    db.scalar.side_effect = [cycle, None, None]
    for name in ("_retire_superseded_discovery_stalls", "_recover_resumed_stage"):
        monkeypatch.setattr(service, name, MagicMock())
    monkeypatch.setattr(service, "_reconcile_campaign_cycles", lambda *_: set())
    monkeypatch.setattr(service, "_question_pipeline_state", lambda *_: (0, 0))
    monkeypatch.setattr(service, "_reconcile_data_admissions", lambda *_: False)
    monkeypatch.setattr(service, "_unfinished_mandate_campaigns",
                        lambda *_: [uuid4()] if unfinished and work_kind == "campaign" else [])
    monkeypatch.setattr(service, "_unfinished_discovery_stages",
                        lambda *_: [uuid4()] if unfinished and work_kind == "discovery" else [])
    new_cycle = MagicMock()
    monkeypatch.setattr(service, "_new_cycle", new_cycle)
    monkeypatch.setattr(service, "_event", MagicMock())
    service.reconcile_mandate(db, mandate)
    assert mandate.status == ("active" if unfinished else "completed")
    new_cycle.assert_not_called()


def test_duplicate_only_cycle_replenishes_without_waiting_for_cadence(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_until=moment + timedelta(days=1),
        heartbeat_at=None,
        cycle_count=1,
        hypothesis_count=0,
        trial_count=0,
        budget={
            "maximum_cycles": 10,
            "maximum_hypotheses": 10,
            "maximum_total_trials": 80,
            "cadence_seconds": 3600,
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        campaign_id=None,
        status="rejected",
        phase="complete",
        next_action="schedule_next_discovery_cycle",
        created_at=moment,
        completed_at=moment,
        heartbeat_at=None,
        metrics={
            "generated": 2,
            "duplicated": 2,
            "accepted": 0,
            "awaiting_data_admission": 0,
        },
    )
    db = MagicMock()
    db.scalar.side_effect = [cycle, None]
    event = MagicMock()
    new_cycle = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr(
        "app.services.alpha_discovery._reconcile_data_admissions", lambda *_: False
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._recover_resumed_stage", lambda *_: False
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._next_founder_idea", lambda *_: None
    )
    monkeypatch.setattr("app.services.alpha_discovery._new_cycle", new_cycle)

    reconcile_mandate(db, mandate)

    new_cycle.assert_called_once_with(db, mandate)
    assert event.call_args.args[2] == "duplicate_only_cycle_replenished"
    assert event.call_args.args[3]["cadence_bypassed"] is True


def test_new_signal_candidate_replenishes_without_opening_final_oos(monkeypatch):
    moment = datetime.now(UTC)
    mandate = SimpleNamespace(
        id=uuid4(),
        status="active",
        valid_until=moment + timedelta(days=1),
        heartbeat_at=None,
        cycle_count=1,
        hypothesis_count=1,
        trial_count=0,
        budget={
            "maximum_cycles": 10,
            "maximum_hypotheses": 10,
            "maximum_total_trials": 80,
            "cadence_seconds": 3600,
        },
    )
    cycle = SimpleNamespace(
        id=uuid4(),
        campaign_id=None,
        status="completed",
        phase="complete",
        next_action="schedule_next_discovery_cycle",
        created_at=moment,
        completed_at=moment,
        heartbeat_at=None,
        metrics={"generated": 1, "duplicated": 0, "accepted": 1},
    )
    db = MagicMock()
    db.scalar.side_effect = [cycle, None]
    event = MagicMock()
    new_cycle = MagicMock()
    seed = {
        "receipt_id": str(uuid4()),
        "receipt_digest": "8" * 64,
        "family_id": "disc010-family",
        "trial_digests": ["9" * 64],
        "final_oos_opened": False,
    }
    monkeypatch.setattr("app.services.alpha_discovery._event", event)
    monkeypatch.setattr(
        "app.services.alpha_discovery._reconcile_data_admissions", lambda *_: False
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._recover_resumed_stage", lambda *_: False
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._next_founder_idea", lambda *_: None
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery._new_signal_candidate", lambda *_: seed
    )
    monkeypatch.setattr("app.services.alpha_discovery._new_cycle", new_cycle)

    reconcile_mandate(db, mandate)

    new_cycle.assert_called_once_with(db, mandate)
    assert event.call_args.args[2] == "signal_candidate_replenished"
    assert event.call_args.args[3]["signal_candidate"]["final_oos_opened"] is False
    assert event.call_args.args[3]["authority"] == "question_seed_only"


def test_new_signal_candidate_requires_closed_final_oos():
    cycle = SimpleNamespace(created_at=datetime.now(UTC) - timedelta(hours=1))
    record = SimpleNamespace(
        id=uuid4(),
        receipt_digest="8" * 64,
        receipt={
            "result": {
                "family_id": "disc010-family",
                "final_oos_opened": True,
                "trials": [
                    {
                        "trial_digest": "9" * 64,
                        "question_candidate": True,
                    }
                ],
            }
        },
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [record]

    assert _new_signal_candidate(db, cycle) is None


def test_mixed_rejection_does_not_bypass_research_cadence():
    cycle = SimpleNamespace(
        status="rejected",
        campaign_id=None,
        metrics={
            "generated": 2,
            "duplicated": 1,
            "accepted": 0,
            "awaiting_data_admission": 0,
        },
    )

    assert _duplicate_only_cycle(cycle) is False


def test_mandate_counter_projection_deduplicates_terminal_cycle_evidence():
    from app.services.alpha_discovery import mandate_counter_projection

    first_cycle = uuid4()
    second_cycle = uuid4()
    events = [
        SimpleNamespace(event_type="cycle_started", cycle_id=first_cycle, payload={}),
        SimpleNamespace(
            event_type="campaign_completed_without_candidate",
            cycle_id=first_cycle,
            payload={"hypotheses": 1, "trials": 8},
        ),
        SimpleNamespace(
            event_type="campaign_completed_without_candidate",
            cycle_id=first_cycle,
            payload={"hypotheses": 1, "trials": 8},
        ),
        SimpleNamespace(event_type="cycle_started", cycle_id=second_cycle, payload={}),
        SimpleNamespace(
            event_type="campaign_completed_without_candidate",
            cycle_id=second_cycle,
            payload={"hypotheses": 2, "trials": 4},
        ),
    ]

    assert mandate_counter_projection(events) == {
        "cycle_count": 2,
        "hypothesis_count": 3,
        "trial_count": 12,
        "completed_cycle_ids": sorted([str(first_cycle), str(second_cycle)]),
        "duplicate_completion_events": 1,
    }


def test_mandate_counter_projection_accounts_for_cancelled_and_shadow_campaigns():
    from app.services.alpha_discovery import mandate_counter_projection

    cancelled = uuid4()
    shadow = uuid4()
    events = [
        SimpleNamespace(event_type="cycle_started", cycle_id=cancelled, payload={}),
        SimpleNamespace(
            event_type="campaign_cancelled_without_candidate",
            cycle_id=cancelled,
            payload={"hypotheses": 2, "trials": 7},
        ),
        SimpleNamespace(event_type="cycle_started", cycle_id=shadow, payload={}),
        SimpleNamespace(
            event_type="shadow_candidate_reached",
            cycle_id=shadow,
            payload={"hypotheses": 1, "trials": 8},
        ),
    ]

    assert mandate_counter_projection(events) == {
        "cycle_count": 2,
        "hypothesis_count": 3,
        "trial_count": 15,
        "completed_cycle_ids": sorted([str(cancelled), str(shadow)]),
        "duplicate_completion_events": 0,
    }


def test_reconcile_all_repairs_counter_projection_before_scheduling(monkeypatch):
    from app.services import alpha_discovery as service

    mandate = SimpleNamespace(id=uuid4())
    db = MagicMock()
    db.scalars.return_value.all.return_value = [mandate]
    repair = MagicMock()
    reconcile = MagicMock()
    monkeypatch.setattr(service, "reconstruct_mandate_counters", repair)
    monkeypatch.setattr(service, "reconcile_mandate", reconcile)

    assert service.reconcile_all(db) == [mandate]
    repair.assert_called_once_with(
        db,
        mandate,
        actor="alpha-discovery-director",
        reason="Continuous immutable terminal-event projection reconciliation.",
        apply=True,
    )
    reconcile.assert_called_once_with(db, mandate)


def binding():
    return {
        "dataset_build_id": uuid4(),
        "catalog_id": uuid4(),
        "lake_governance_snapshot_id": uuid4(),
        "producer_receipt_id": uuid4(),
        "dataset_key": "bybit-btcusdt-perp-1m",
        "partition_digests": [DIGEST],
        "evidence_class": "live_exchange_history",
        "research_principal": "alpha-research-runner",
    }


def strategy_catalog():
    core = {
        "schema_version": "alpha-strategy-capability-catalog-v1.0.0",
        "source_commit": COMMIT,
        "capabilities": [
            {
                "hypothesis_id": "ALPHA-WEEKEND-MOMENTUM",
                "title": "Weekend lagged-return momentum",
                "description": "Tests whether lagged weekend returns predict future returns.",
                "hypothesis_family": "lagged-return-momentum",
                "strategy": "lagged_return_momentum",
                "input_mode": "single_instrument",
                "maximum_instruments": 1,
                "signal_timeframes": ["1m"],
                "variant_count": 2,
                "logging_requirements": ["decision_trace", "stop_price"],
                "reuse_blockers": [],
                "bounded_weekly_reuse_eligible": True,
                "contract_path": "research/hypotheses/alpha_weekend_momentum.yaml",
                "contract_digest": "c" * 64,
            }
        ],
        "capital_or_order_authority": False,
        "claim_boundary": (
            "Catalog membership proves native implementation only, not predictive value."
        ),
    }
    from app.services.graph import digest_document

    return {**core, "catalog_digest": digest_document(core)}


def test_strategy_catalog_v11_requires_semantic_contracts():
    document = strategy_catalog()
    document["schema_version"] = "alpha-strategy-capability-catalog-v1.1.0"
    from app.services.graph import digest_document

    core = {key: value for key, value in document.items() if key != "catalog_digest"}
    document["catalog_digest"] = digest_document(core)
    with pytest.raises(ValidationError, match="immutable research semantics"):
        AlphaStrategyCapabilityCatalog.model_validate(document)

    capability = document["capabilities"][0]
    capability["research_contract"] = {
        "parameter_grid": {"lookback": [30, 60]},
        "entry": {"order_timing": "next_bar"},
        "truth_contract": {"no_lookahead": True},
    }
    capability["research_contract_digest"] = "d" * 64
    core = {key: value for key, value in document.items() if key != "catalog_digest"}
    document["catalog_digest"] = digest_document(core)

    result = AlphaStrategyCapabilityCatalog.model_validate(document)
    assert result.capabilities[0].research_contract["parameter_grid"] == {
        "lookback": [30, 60]
    }


def test_mechanism_catalog_preserves_csi_without_granting_truth_authority():
    capability = strategy_catalog()["capabilities"][0]
    capability["research_contract"] = {
        "market_mechanism": "crowding conditioned displacement",
        "csi": {
            "components": [
                {"name": "funding_pct", "weight": 0.35},
                {"name": "oi_z", "weight": 0.25},
            ]
        },
        "data_requirements": {"sources_available": ["funding", "oi"]},
        "falsification_criteria": ["CSI must add value beyond volatility."],
    }
    result = _mechanism_primitive_catalog(
        SimpleNamespace(
            specification={"strategy_catalog": {"capabilities": [capability]}}
        )
    )

    primitive = result["primitives"][0]
    assert primitive["market_mechanism"] == "crowding conditioned displacement"
    assert [item["name"] for item in primitive["csi"]["components"]] == [
        "funding_pct",
        "oi_z",
    ]
    assert "not a true market state" in result["claim_boundary"]


def candidate(**changes):
    object_id = uuid4()
    value = {
        "candidate_key": "btc-funding-reversal",
        "title": "BTC funding dislocation reversal after crowded positioning",
        "domain_key": "market-microstructure",
        "cluster_key": "funding-reversal",
        "question": "Does elevated BTC funding predict negative future BTC returns over the next four hours?",
        "predictor": "Lagged BTC perpetual funding and trailing return measured on closed bars.",
        "target": "BTCUSDT forward return",
        "horizon": "four hours",
        "causal_timing": "All predictors close before the next-bar decision and the four-hour target window begins.",
        "null_hypothesis": "Conditional forward returns do not differ from zero after realistic execution costs.",
        "predicted_direction": "negative",
        "mechanism": "Crowded leveraged long positioning creates forced selling and costly inventory pressure.",
        "rival_explanations": [
            "Funding reflects trend persistence instead of crowding."
        ],
        "falsification_criteria": [
            "Out-of-sample effect is zero after realistic costs."
        ],
        "features": ["lagged funding rate", "lagged return"],
        "parameter_budget": {
            "maximum_parameters": 3,
            "maximum_variants": 12,
            "parameter_names": ["funding_threshold", "lookback", "holding_period"],
        },
        "data": {
            "venue": "bybit",
            "instrument": "BTCUSDT",
            "timeframe": "1m",
            "required_fields": ["timestamp", "close", "funding_rate", "volume"],
            "minimum_history_observations": 500,
            "liquidity_floor_usd": 0,
        },
        "evidence_object_ids": [object_id],
        "evidence_digests": [DIGEST],
        "equations": [],
        "expected_information_gain": 0.8,
        "feasibility": 0.9,
    }
    value.update(changes)
    return AlphaPredictiveCandidate.model_validate(value), object_id


@pytest.mark.parametrize("existing_reasons", [[], ["duplicate_question"]])
@pytest.mark.parametrize("catalog", [{}, None])
def test_requirements_need_candidate_coverage_even_for_admitted_bytes(monkeypatch, existing_reasons, catalog):
    parsed, object_id = candidate()
    raw = parsed.model_dump(mode="json")
    requirements = {
        "research_bar_minutes": 20, "feature_warmup_bars": 144,
        "minimum_training_bars": 5000, "minimum_validation_bars": 1000,
        "minimum_test_bars": 1000, "target_horizon_bars": 4,
        "purge_bars": 4, "embargo_bars": 2,
        "minimum_scientific_window_days": 365, "smoke_bars": 288,
        "minimum_event_support": {"signal_events": 40},
        "rationale": "Keep scientific support independent of the short runner smoke test.",
    }
    raw["scientific_requirements"] = requirements
    from app.schemas.alpha_discovery import AlphaScientificSpecification
    method = {name: "Explicit fixture definition, not a scientific verification claim."
              for name in AlphaScientificSpecification.model_fields if name != "quantile_support_plan"}
    method["quantile_support_plan"] = []
    raw["scientific_specification"] = method
    cycle = SimpleNamespace(id=uuid4(), cycle_digest=DIGEST, context={
        "research_intelligence": {"citations": [{"object_id": str(object_id), "content_digest": DIGEST}]}
    })
    mandate = SimpleNamespace(budget={"maximum_candidates_per_cycle": 2}, specification={
        "strategy_catalog": {"capabilities": []}, "discovery_catalog": catalog,
    })
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    monkeypatch.setattr("app.services.alpha_discovery._candidate_reasons", lambda *args: (existing_reasons, 0))
    admission = MagicMock()
    monkeypatch.setattr("app.services.alpha_discovery._ensure_data_admission_task", admission)
    result = _materialize_candidates(db, mandate, cycle, [raw])[0]
    if existing_reasons:
        assert result.disposition == "rejected"
        assert result.reason_codes == existing_reasons
        admission.assert_not_called()
    else:
        assert result.disposition == "awaiting_data_admission"
        assert result.reason_codes == ["data_admission_required"]
        admission.assert_called_once_with(db, mandate, result)
        assert result.document["dataset_binding_index"] == 0
        assert result.document["scientific_requirements"] == requirements
        assert result.document["scientific_specification"] == method


def test_weekly_mandate_cannot_exceed_seven_days():
    moment = datetime.now(UTC)
    with pytest.raises(ValidationError, match="no longer than seven days"):
        AlphaResearchMandateCreate.model_validate(
            {
                "mandate_key": "week-1",
                "version": "1.0.0",
                "objective": "Run bounded no-capital predictive research on admitted exchange data.",
                "valid_from": moment,
                "valid_until": moment + timedelta(days=8),
                "bulletproof_source_commit": COMMIT,
                "execution_window_start": moment - timedelta(days=30),
                "execution_window_end": moment - timedelta(days=1),
                "dataset_bindings": [binding()],
                "strategy_catalog": strategy_catalog(),
                "allowed_venues": ["bybit"],
                "allowed_instruments": ["BTCUSDT"],
                "minimum_liquidity_usd": 0,
                "budget": {
                    "maximum_cycles": 2,
                    "maximum_hypotheses": 4,
                    "maximum_total_trials": 8,
                    "maximum_variants_per_hypothesis": 2,
                    "maximum_candidates_per_cycle": 2,
                    "cadence_seconds": 60,
                    "maximum_consecutive_failures": 2,
                },
                "created_by": "founder-operator",
            }
        )


def test_monthly_mandate_accepts_thirty_days_but_rejects_thirty_two():
    moment = datetime.now(UTC)
    payload = {
        "mandate_key": "month-1",
        "version": "1.0.0",
        "objective": "Run bounded monthly no-capital research on admitted exchange data.",
        "valid_from": moment,
        "valid_until": moment + timedelta(days=30),
        "bulletproof_source_commit": COMMIT,
        "execution_window_start": moment - timedelta(days=30),
        "execution_window_end": moment - timedelta(days=1),
        "dataset_bindings": [binding()],
        "strategy_catalog": strategy_catalog(),
        "allowed_venues": ["bybit"],
        "allowed_instruments": ["BTCUSDT"],
        "minimum_liquidity_usd": 0,
        "mandate_kind": "canonical_monthly",
        "budget": {
            "maximum_cycles": 2,
            "maximum_hypotheses": 4,
            "maximum_total_trials": 8,
            "maximum_variants_per_hypothesis": 2,
            "maximum_candidates_per_cycle": 2,
            "cadence_seconds": 60,
            "maximum_consecutive_failures": 2,
        },
        "created_by": "founder-operator",
    }
    assert (
        AlphaResearchMandateCreate.model_validate(payload).mandate_kind
        == "canonical_monthly"
    )

    payload["valid_until"] = moment + timedelta(days=32)
    with pytest.raises(ValidationError, match="no longer than 31 days"):
        AlphaResearchMandateCreate.model_validate(payload)


def test_monthly_renewal_clones_reviewed_no_capital_template(monkeypatch):
    moment = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
    source = SimpleNamespace(
        id=uuid4(),
        mandate_digest=DIGEST,
        specification={
            "mandate_kind": "canonical_weekly",
            "authority": "no_capital_research",
            "authority_boundary": {
                "capital": False,
                "orders": False,
                "shadow": False,
                "code_changes": False,
                "self_evaluation": False,
            },
            "dataset_bindings": [{"dataset_digest": DIGEST}],
        },
        budget={"maximum_cycles": 24},
    )
    db = MagicMock()
    db.scalar.return_value = source
    monkeypatch.setattr("app.services.alpha_discovery.now", lambda: moment)
    monkeypatch.setattr("app.services.alpha_discovery._event", MagicMock())

    renewed = renew_mandate(
        db,
        AlphaResearchMandateRenewal(
            source_mandate_id=source.id,
            expected_source_mandate_digest=DIGEST,
            cadence="monthly",
            objective="Search admitted perpetual data for bounded predictive hypotheses.",
            created_by="founder-mission-control",
        ),
    )

    assert renewed.status == "awaiting_approval"
    assert renewed.valid_until - renewed.valid_from == timedelta(days=30)
    assert renewed.specification["mandate_kind"] == "canonical_monthly"
    assert renewed.specification["authority_boundary"]["capital"] is False
    assert (
        renewed.specification["dataset_bindings"]
        == source.specification["dataset_bindings"]
    )


def test_delegated_campaign_requires_mandate_digest():
    with pytest.raises(ValidationError, match="immutable research mandate"):
        AlphaCampaignCreate.model_validate(
            {
                "campaign_key": "alpha004-test",
                "version": "1.0.0",
                "project": "bulletproof-bt",
                "objective": "Run a bounded predictive campaign using admitted real exchange data.",
                "discovery_portfolio_id": uuid4(),
                "dataset_bindings": [binding()],
                "bulletproof_source_commit": COMMIT,
                "allowed_venues": ["bybit"],
                "allowed_instruments": ["BTCUSDT"],
                "budget": {
                    "max_hypotheses": 2,
                    "max_total_trials": 4,
                    "max_variants_per_hypothesis": 2,
                    "max_duration_seconds": 3600,
                    "max_consecutive_failures": 2,
                },
                "created_by": "alpha-continuous-director",
                "execution_protocol": "alpha004-delegated-v1",
                "execution_window_start": datetime.now(UTC) - timedelta(days=30),
                "execution_window_end": datetime.now(UTC) - timedelta(days=1),
            }
        )


@pytest.mark.parametrize("catalog", [{}, {"discovery_catalog": None}, {"discovery_catalog": {}}])
def test_candidate_gate_accepts_predictive_available_question_and_rejects_instruction(catalog):
    value, object_id = candidate()
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [
                {
                    "binding_index": 0,
                    "venue": "bybit",
                    "instruments": ["BTCUSDT"],
                    "timeframe": "1m",
                    "rows": 10_000,
                    "output_columns": [
                        "timestamp",
                        "close",
                        "funding_rate",
                        "volume",
                    ],
                }
            ],
        }
    )
    mandate = SimpleNamespace(specification={"minimum_liquidity_usd": 0, **catalog})
    reasons, index = _candidate_reasons(value, cycle, mandate, [])
    assert reasons == []
    assert index == 0

    instruction, _ = candidate(
        question="Run this test and predict future BTC returns over the next four hours?",
        evidence_object_ids=[object_id],
    )
    reasons, _ = _candidate_reasons(instruction, cycle, mandate, [])
    assert "imperative_or_operational_instruction" in reasons


def test_coverage_capabilities_are_source_bound(monkeypatch):
    from app.contracts.research_availability import availability_snapshot, assess_request
    panels = [dict(venue="bybit", instruments=["ABC"], timeframe="1m", rows=1000,
                   dataset_digest="c"*64, output_columns=["close", "index_close", "funding_rate"])]
    data = dict(instruments=["ABC"], venue="bybit", timeframe="1m", required_fields=["ABC__index_close"])
    monkeypatch.setenv("ALPHA_INDEX_COVERAGE_COMMITS", "a"*40)
    def assess(commit, fields=data):
        snap = availability_snapshot(panels, {}, {}, source_commit=commit)
        return assess_request(snap, fields)
    assert assess("b"*40)["status"] == "await_data"
    assert assess("a"*40)["status"] == "eligible_for_admission"
    assert assess("a"*40, dict(data, required_fields=["funding_rate"]))["status"] == "await_data"


def test_failed_admission_closes_pending_projection():
    from app.services.alpha_discovery import _mark_admission_failed
    candidate = SimpleNamespace(disposition="awaiting_data_admission", reason_codes=["data_admission_required"])
    _mark_admission_failed(candidate)
    _mark_admission_failed(candidate)
    assert candidate.disposition == "admission_failed"
    assert candidate.reason_codes == ["selected_panel_admission_failed"]


def test_manifest_visible_basket_waits_for_content_admission():
    value, object_id = candidate()
    value.data.instruments = ["BTCUSDT", "ETHUSDT"]
    value.data.research_timeframe = "7m"
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [],
            "lake_catalog": {
                "discovery_authority": True,
                "one_year_coverage_candidates": [
                    {
                        "venue": "bybit",
                        "instrument": instrument,
                        "timeframe": "1m",
                        "fetch_status": "success",
                        "missing_rows": 0,
                    }
                    for instrument in ("BTCUSDT", "ETHUSDT")
                ],
            },
        }
    )
    mandate = SimpleNamespace(
        specification={
            "minimum_liquidity_usd": 0,
            "discovery_catalog": {"maximum_assets_per_hypothesis": 8, "allowed_venues": ["bybit"]},
        }
    )
    reasons, binding_index = _candidate_reasons(value, cycle, mandate, [])
    assert reasons == ["data_admission_required"]
    assert binding_index is None
    assert value.data.resampling_policy == "left_closed_left_labeled_complete_bars"


def test_primary_only_admission_cannot_satisfy_a_declared_basket():
    value, object_id = candidate()
    value.data.instruments = ["BTCUSDT", "ETHUSDT"]
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [
                {
                    "binding_index": 0,
                    "venue": "bybit",
                    "instruments": ["BTCUSDT"],
                    "timeframe": "1m",
                    "rows": 1_000_000,
                    "output_columns": ["timestamp", "close", "volume"],
                }
            ],
            "lake_catalog": {"discovery_authority": False},
        }
    )
    mandate = SimpleNamespace(specification={"minimum_liquidity_usd": 0})

    reasons, binding_index = _candidate_reasons(value, cycle, mandate, [])

    assert "data002_003_availability_not_demonstrated" in reasons
    assert binding_index is None


def test_single_panel_native_strategy_cannot_silently_consume_a_basket():
    value, object_id = candidate(reusable_hypothesis_id="ALPHA-WEEKEND-MOMENTUM")
    value.data.instruments = ["BTCUSDT", "ETHUSDT"]
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [
                {
                    "binding_index": 0,
                    "venue": "bybit",
                    "instruments": ["BTCUSDT", "ETHUSDT"],
                    "timeframe": "1m",
                    "rows": 1_000_000,
                    "output_columns": ["timestamp", "close", "funding_rate", "volume"],
                }
            ],
        }
    )
    mandate = SimpleNamespace(
        specification={
            "minimum_liquidity_usd": 0,
            "strategy_catalog": strategy_catalog(),
        }
    )
    reasons, _ = _candidate_reasons(value, cycle, mandate, [])
    assert "reusable_hypothesis_input_cardinality_mismatch" in reasons


def test_manifest_visibility_without_mandate_binding_cannot_expand_scope():
    value, object_id = candidate()
    value.data.instrument = "ETHUSDT"
    value.data.instruments = ["ETHUSDT"]
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [],
            "lake_catalog": {
                "discovery_authority": False,
                "one_year_coverage_candidates": [
                    {
                        "venue": "bybit",
                        "instrument": "ETHUSDT",
                        "timeframe": "1m",
                        "fetch_status": "success",
                        "missing_rows": 0,
                    }
                ],
            },
        }
    )
    mandate = SimpleNamespace(specification={"minimum_liquidity_usd": 0})
    reasons, _ = _candidate_reasons(value, cycle, mandate, [])
    assert "data002_003_availability_not_demonstrated" in reasons
    assert "data_admission_required" not in reasons


def test_manifest_visible_basket_creates_bounded_no_approval_admission_task(
    monkeypatch,
):
    task_id = uuid4()
    task = SimpleNamespace(id=task_id)
    captured = {}
    monkeypatch.setattr(
        "app.services.alpha_discovery.build_task",
        lambda payload: captured.setdefault("payload", payload) and task,
    )
    monkeypatch.setattr(
        "app.services.alpha_discovery.persist_new_task",
        lambda _db, value: captured.setdefault("task", value),
    )
    candidate_record = SimpleNamespace(
        id=uuid4(),
        candidate_digest="c" * 64,
        document={
            "data": {
                "venue": "bybit",
                "instrument": "BTCUSDT",
                "instruments": ["BTCUSDT", "ETHUSDT"],
                "timeframe": "1m",
                "research_timeframe": "7m",
                "required_fields": [
                    "ts",
                    "BTCUSDT__close",
                    "ETHUSDT__close",
                ],
            }
        },
    )
    catalog_id = uuid4()
    mandate = SimpleNamespace(
        mandate_digest=DIGEST,
        specification={
            "bulletproof_source_commit": COMMIT,
            "discovery_catalog": {
                "producer_receipt_id": str(catalog_id),
                "receipt_digest": "d" * 64,
            },
        },
    )
    db = MagicMock()
    db.scalar.return_value = None
    admission = _ensure_data_admission_task(db, mandate, candidate_record)
    contract = captured["payload"].input_contract
    assert contract["assets"] == [
        {
            "venue": "bybit",
            "instrument": "BTCUSDT",
            "timeframe": "1m",
            "required_fields": ["close", "ts"],
        },
        {
            "venue": "bybit",
            "instrument": "ETHUSDT",
            "timeframe": "1m",
            "required_fields": ["close", "ts"],
        },
    ]
    assert captured["payload"].approval_required is False
    assert captured["payload"].risk_level == 0
    assert contract["authority"] == "no_capital_data_admission"
    assert admission.task_id == task_id


def test_selected_panel_admission_fails_closed_on_missing_candidate_fields():
    assets = [
        {
            "venue": "bybit",
            "instrument": "ETHUSDT",
            "timeframe": "1m",
            "required_fields": ["ts", "close", "quote_volume"],
        }
    ]
    receipts = [
        {
            "result": {
                "venue": "bybit",
                "instrument": "ETHUSDT",
                "timeframe": "1m",
                "output_columns": ["ts", "open", "high", "low", "close", "volume"],
            }
        }
    ]

    assert _missing_admission_fields(receipts, assets) == (
        assets[0],
        ["quote_volume"],
    )


def test_founder_idea_enforces_one_year_and_eight_variant_boundary():
    value, object_id = candidate()
    cycle = SimpleNamespace(
        context={
            "founder_research_idea": {
                "constraints": {
                    "minimum_history_days": 365,
                    "maximum_variants": 8,
                    "minimum_instruments": 2,
                    "maximum_instruments": 4,
                }
            },
            "research_intelligence": {
                "citations": [{"object_id": str(object_id), "content_digest": DIGEST}]
            },
            "datasets": [],
        }
    )
    mandate = SimpleNamespace(
        specification={
            "minimum_liquidity_usd": 0,
            "execution_window_start": "2026-01-01T00:00:00+00:00",
            "execution_window_end": "2026-02-01T00:00:00+00:00",
        }
    )
    reasons, _ = _candidate_reasons(value, cycle, mandate, [])
    assert "founder_variant_budget_exceeded" in reasons
    assert "founder_minimum_history_not_requested" in reasons
    assert "founder_minimum_instruments_not_met" in reasons
    assert "mandate_window_below_founder_minimum" in reasons


def test_schema_invalid_candidate_does_not_enter_novelty_memory():
    invalid = SimpleNamespace(
        disposition="rejected", reason_codes=["candidate_schema_invalid"]
    )
    scientific_rejection = SimpleNamespace(
        disposition="rejected", reason_codes=["scientific_requirement_invalid"]
    )
    accepted = SimpleNamespace(disposition="accepted", reason_codes=[])

    assert _candidate_enters_novelty_memory(invalid) is False
    assert _candidate_enters_novelty_memory(scientific_rejection) is True
    assert _candidate_enters_novelty_memory(accepted) is True


def test_llm_equation_is_not_accepted_as_verified_without_receipt():
    value, object_id = candidate()
    raw = value.model_dump(mode="json")
    raw["equations"] = [
        {
            "expression": "r_t = p_t / p_{t-1} - 1",
            "meaning": "The one-period return used as the predictive target.",
            "source_object_id": str(object_id),
            "source_content_digest": DIGEST,
            "source_excerpt": "r_t = p_t / p_{t-1} - 1",
            "verification": "deterministically_verified",
            "verification_receipt_digest": None,
        }
    ]
    with pytest.raises(ValidationError, match="immutable verification receipt"):
        AlphaPredictiveCandidate.model_validate(raw)


def test_source_replayed_equation_cannot_drive_campaign_while_fidelity_is_unqualified():
    base, object_id = candidate()
    raw = base.model_dump(mode="json")
    raw["equations"] = [
        {
            "expression": "r_t = p_t / p_{t-1} - 1",
            "meaning": "The one-period return used as the predictive target.",
            "source_object_id": str(object_id),
            "source_content_digest": DIGEST,
            "source_excerpt": "r_t = p_t / p_{t-1} - 1",
            "verification": "source_replayed",
            "verification_receipt_digest": None,
        }
    ]
    value = AlphaPredictiveCandidate.model_validate(raw)
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [
                    {
                        "object_id": str(object_id),
                        "content_digest": DIGEST,
                        "text": "The source states r_t = p_t / p_{t-1} - 1.",
                    }
                ]
            },
            "datasets": [
                {
                    "binding_index": 0,
                    "venue": "bybit",
                    "instruments": ["BTCUSDT"],
                    "timeframe": "1m",
                    "rows": 10_000,
                    "output_columns": [
                        "timestamp",
                        "close",
                        "funding_rate",
                        "volume",
                    ],
                }
            ],
        }
    )
    mandate = SimpleNamespace(specification={"minimum_liquidity_usd": 0})
    reasons, _ = _candidate_reasons(value, cycle, mandate, [])
    assert "equation_verification_required_for_campaign" in reasons


def test_verified_equation_requires_a_bound_assurance_receipt():
    base, object_id = candidate()
    raw = base.model_dump(mode="json")
    raw["equations"] = [
        {
            "expression": "r_t = p_t / p_{t-1} - 1",
            "meaning": "The one-period return used as the predictive target.",
            "source_object_id": str(object_id),
            "source_content_digest": DIGEST,
            "source_excerpt": "r_t = p_t / p_{t-1} - 1",
            "verification": "deterministically_verified",
            "verification_receipt_digest": "b" * 64,
        }
    ]
    value = AlphaPredictiveCandidate.model_validate(raw)
    cycle = SimpleNamespace(
        context={
            "research_intelligence": {
                "citations": [
                    {
                        "object_id": str(object_id),
                        "content_digest": DIGEST,
                        "text": "r_t = p_t / p_{t-1} - 1",
                    }
                ]
            },
            "datasets": [
                {
                    "binding_index": 0,
                    "venue": "bybit",
                    "instruments": ["BTCUSDT"],
                    "timeframe": "1m",
                    "rows": 10_000,
                    "output_columns": ["timestamp", "close", "volume"],
                }
            ],
        }
    )
    mandate = SimpleNamespace(specification={"minimum_liquidity_usd": 0})
    db = MagicMock()
    db.scalar.return_value = None
    reasons, _ = _candidate_reasons(value, cycle, mandate, [], db)
    assert "equation_assurance_receipt_invalid_or_unbound" in reasons


@pytest.mark.parametrize("tail", ["upper", "lower"])
def test_quantile_support_contract_preserves_tail_direction(tail):
    from app.schemas.alpha_discovery import AlphaQuantileSupportPlan

    policy = f"fixed_training_linear_strict_{tail}_tail"
    design = AlphaQuantileSupportPlan.model_validate({
        "gate": "events", "partition": "test", "quantile": 0.025,
        "threshold_policy": policy,
    })
    assert design.threshold_policy == policy
    assert design.quantile == 0.025
