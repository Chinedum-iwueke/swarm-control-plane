from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from swarm_worker.executors.alpha_discovery import (
    _correction_stage_instructions,
    AlphaDiscoveryError,
    AlphaDiscoveryExecutor,
    _normalize_output,
    _prompt,
    _prompt_context,
    _runtime_options,
    _schema,
)
from swarm_worker.models import WorkflowExecutionResult
from swarm_worker.policy import AlphaDiscoveryContract, validate_task_policy
from swarm_worker.workflows import WorkflowLoader


def test_generation_bounds_window_receipts():
    import re
    context = {"investigation_round": {"step": "rival", "windows": {"W1": ["id"]}},
               "method_design_policy": {"discovery_programs": ["external"]}}
    brief = _schema("intelligence", context=context)["properties"]["research_brief"]
    pattern = brief["properties"]["reading_samples"]["properties"]["W1"]["pattern"]
    assert re.fullmatch(pattern, "investors underreact slowly")
    assert re.fullmatch(pattern, "")
    assert not re.fullmatch(pattern, "investors underreact")
    assert not re.fullmatch(pattern, "one two three four five six seven")


def test_concept_query_schema_matches_worker_preflight():
    from swarm_worker.executors.alpha_discovery import SearchConceptError
    context = {"investigation_round": {"step": "gap", "windows": {"W1": ["id"]},
                                       "queries": [], "reading_policy": "gap-claims-v2",
                                       "query_policy": "concepts-v1"},
               "research_intelligence": {"citations": [{"object_id": "id", "text": "Read these words",
                                                          "content_digest": "e"*64}]},
               "method_design_policy": {"discovery_programs": ["external"]}}
    brief = _schema("intelligence", context=context)["properties"]["research_brief"]
    assert "search_concepts" in brief["required"] and "investigation_query" not in brief["properties"]
    output = {"research_brief": {"evidence_access": "read", "reading_samples": {"W1": "Read these words"},
                                 "search_concepts": ["volume", "impact\u200b"]}}
    with pytest.raises(SearchConceptError):
        _normalize_output("intelligence", output, context=context)


def test_only_verified_reading_samples_are_submitted():
    context = {"investigation_round": {"windows": {"W1": ["e"]}},
               "research_intelligence": {"citations": [
                   {"object_id": "e", "content_digest": "e"*64, "text": "meas-\nurement of costs"}]}}
    brief = {"evidence_access": "read", "reading_samples": {"W1": "measurement of costs"}}
    output = {"research_brief": brief}
    assert _normalize_output("intelligence", output, context=context) == output
    for bad in ("wrong window text", "", "of costs", "measurement of prices"):
        brief["reading_samples"]["W1"] = bad
        with pytest.raises(AlphaDiscoveryError, match="reading_sample"):
            _normalize_output("intelligence", output, context=context)


def test_gap_policy_requires_counter_search_and_claim_map():
    state = {"step": "gap", "windows": {"W1": ["id"]}, "reading_policy": "gap-claims-v2",
             "queries": [{"plan": {"target": "mechanism"}}]*2}
    context = {"investigation_round": state,
               "method_design_policy": {"discovery_programs": ["literature"]}}
    brief = _schema("intelligence", context=context)["properties"]["research_brief"]
    assert "gap_plan" in brief["required"]
    assert brief["properties"]["gap_plan"]["properties"]["target"]["enum"] == [
        "rival", "counterevidence"]
    state["step"] = "assessment"
    final = _schema("intelligence", context=context)["properties"]["research_brief"]
    assert {"claims", "passage_analysis", "assessment"} <= set(final["required"])
    assert "gap_plan" not in final["required"]
    state["disposition_version"] = 1
    final = _schema("intelligence", context=context)["properties"]["research_brief"]
    assert "disposition" in final["required"]
    assert (final["properties"]["disposition"]["properties"]["observable"]["maxLength"]
            == final["properties"]["claims"]["properties"]["discriminator"]["properties"]["proposition"]["maxLength"])
    objection = final["properties"]["claims"]["properties"]["mechanism"]["properties"]["contrary"]["items"]
    assert "kind" in objection["required"]
    assert "fatal_contradiction" in objection["properties"]["kind"]["enum"]
    assert "dependency" not in objection["properties"]
    state["missing_input_policy"] = "purpose-v1"
    final = _schema("intelligence", context=context)["properties"]["research_brief"]
    branches = final["properties"]["claims"]["properties"]["mechanism"]["properties"]["contrary"]["items"]["anyOf"]
    assert branches[0]["properties"]["kind"]["enum"] == ["missing_data"]
    assert "dependency" in branches[0]["required"]
    assert "missing_data" not in branches[1]["properties"]["kind"]["enum"]


@pytest.mark.parametrize("step", ["rival", "falsification", "assessment"])
def test_investigation_schema_tracks_controller(step):
    state = {"step": step, "windows": {"W1": ["id"]}}
    if step != "rival":
        state["program"] = "external"
    context = {"investigation_round": state,
               "method_design_policy": {"discovery_programs": ["external", "literature"]}}
    brief = _schema("intelligence", context=context)["properties"]["research_brief"]
    assert "investigation_program" in brief["required"]
    assert {"evidence_access", "reading_samples"} <= set(brief["required"])
    assert brief["properties"]["reading_samples"]["required"] == ["W1"]
    if step != "rival":
        assert brief["properties"]["investigation_program"]["enum"] == ["external"]
    if step == "assessment":
        assert brief["properties"]["assessment"]["properties"]["windows"]["required"] == ["W1"]
        assert "investigation_query" not in brief["required"]
        assert "passage_analysis" not in brief["required"]
        state["reading_policy"] = "grounded-roles-v1"
        grounded = _schema("intelligence", context=context)["properties"]["research_brief"]
        assert "passage_analysis" in grounded["required"]
        notes = grounded["properties"]["passage_analysis"]
        assert notes["required"] == ["W1"]
        assert notes["properties"]["W1"]["properties"]["supports"]["items"]["required"] == [
            "role", "quote", "inference"]
    else:
        assert "investigation_query" in brief["required"]


def test_scoped_delivery_retains_evidence_and_all_admitted_instruments():
    context = {
        "investigation_round": {"step":"rival"},
        "datasets":[{"instruments":["ETHUSDT","ADAUSDT"]}],
        "research_intelligence":{"citations":[{"text":"unchanged"}]},
        "data_availability":{"panels":[{"instrument":s} for s in ["ETHUSDT","ADAUSDT","BTCUSDT"]]},
        "lake_catalog":{"discovery_authority":False,"availability":[{"symbol":"ETHUSDT"},{"symbol":"BTCUSDT"}]},
    }
    contract = SimpleNamespace(stage="intelligence",context=context)
    packet = _prompt_context(contract)
    assert len(packet["data_availability"]["panels"])==2
    assert len(context["data_availability"]["panels"])==3
    assert packet["research_intelligence"]==context["research_intelligence"]
    assert packet["lake_catalog"]["availability"]["rows"]==[["ETHUSDT"]]
    context["lake_catalog"]["discovery_authority"]=True
    assert len(_prompt_context(contract)["data_availability"]["panels"])==3


def test_new_hypothesis_requires_prospective_contrast_only_for_new_designs():
    context = {"method_design_policy": {
        "discovery_reasoning_version": 1, "discovery_programs": ["literature"],
        "discovery_choice_paths": ["horizon"],
    }}

    def candidate(context):
        return _schema("hypothesis", context=context)["properties"]["candidates"]["items"]

    assert "discovery_reasoning" not in candidate({})["required"]
    assert "discovery_reasoning" in candidate(context)["required"]
    contrast = candidate(context)["properties"]["discovery_reasoning"]
    assert set(contrast["properties"]) == set(contrast["required"])
    choices = contrast["properties"]["decisions"]["items"]["properties"]
    assert choices["paths"]["items"]["enum"] == ["horizon"]
    assert "retained_requirement" not in choices["classification"]["enum"]
    context["research_intelligence"] = {"investigation": {"disposition": {"action": "explore"}}}
    scoped = candidate(context)["properties"]["discovery_reasoning"]
    assert "claim_scope" in scoped["required"]
    assert scoped["properties"]["claim_scope"]["enum"] == ["prediction_only"]
    context["founder_research_idea"] = {"constraints": {
        "retained_candidate_recovery": {"recovery_kind": "scientific_method_correction"}
    }}
    assert "discovery_reasoning" not in candidate(context)["required"]


def test_prior_results_must_be_assessed_but_can_be_inapplicable():
    key = "a" * 64
    context = {"recent_research_memory": {"verified_publications": [{"lesson_digest": key}]}}
    schema = _schema("intelligence", context=context)["properties"]["research_brief"]
    assert "prior_result_assessments" in schema["required"]
    brief = {}
    output = {"research_brief": brief}
    with pytest.raises(AlphaDiscoveryError):
        _normalize_output("intelligence", output, context=context)
    assessment = {"lesson_digest": key, "decision": "not_applicable",
                  "reason": "The earlier instrument has different market hours."}
    brief["prior_result_assessments"] = [assessment]
    assert _normalize_output("intelligence", output, context=context) == output
    assessment["lesson_digest"] = "b" * 64
    with pytest.raises(AlphaDiscoveryError):
        _normalize_output("intelligence", output, context=context)


def test_admission_validation_failure_is_not_retryable(tmp_path):
    from swarm_worker.executors.alpha_data_admission import _invalid_input
    path = tmp_path / "stderr"
    path.write_text("ValueError: coverage needs a field-specific availability verifier for non-OHLCV fields\n")
    assert _invalid_input(1, path)
    path.write_text("TimeoutError: temporary outage")
    assert not _invalid_input(1, path)
    assert _invalid_input(65, path)


def test_new_discovery_handoff_preserves_availability_and_choice_policy():
    document = alpha_discovery_contract()
    document['stage'] = 'representation'
    document['context']['data_availability'] = {'snapshot_digest': 'a'*64, 'panels': [], 'execution_authority': False}
    document['context']['method_design_policy'] = {'require_choice_classification': True}
    document['context']['research_intelligence'] = {'citations': [{'content_digest': 'b'*64}]}
    projected = _prompt_context(AlphaDiscoveryContract.model_validate(document))
    for key in ('data_availability', 'method_design_policy', 'research_intelligence'):
        assert projected[key] == document['context'][key]
    plan = _schema('representation', context=projected)['properties']['representation_plans']['items']
    assert 'design_decisions' in plan['required']
    choices = plan['properties']['design_decisions']['items']['properties']
    assert choices['classification']['enum'] == ['proposed_design_choice', 'empirical_assumption']
    assert choices['evidence_digests']['items']['enum'] == ['b'*64]
    projected['research_intelligence'] = {'citations': []}
    empty = _schema('representation', context=projected)['properties']['representation_plans']['items']
    options = empty['properties']['design_decisions']['items']['properties']
    assert options['classification']['enum'] == ['proposed_design_choice']
    assert options['evidence_digests']['maxItems'] == 0
    paths = plan['properties']['design_decisions']['items']['properties']['paths']['items']['enum']
    assert sorted(paths) == sorted(
        f'{section}.{field}'
        for section in ('scientific_requirements', 'scientific_specification')
        for field in plan['properties'][section]['required']
        if field not in ('schema_version', 'basis_digest')
    )
    assert 'maxLength' not in plan['properties']['scientific_specification']['properties']['estimator']
    assert 'design_decisions' not in _schema('representation')['properties']['representation_plans']['items']['required']


@pytest.mark.parametrize("stage", ["intelligence", "hypothesis", "representation"])
@pytest.mark.parametrize("instruments", [["ETHUSDT"], ["SOLUSDT", "AVAXUSDT"]])
@pytest.mark.parametrize('recovery_version', [3, 4])
def test_correction_stage_owns_only_its_output_and_retains_recovery_context(stage, instruments, recovery_version):
    from copy import deepcopy

    document = alpha_discovery_contract()
    document["stage"] = stage
    requirements = {
        "minimum_event_support": {"held_out_events": 55},
        "research_bar_minutes": 15, "target_horizon_bars": 4,
        "feature_warmup_bars": 100, "minimum_training_bars": 2000,
        "minimum_validation_bars": 500, "minimum_test_bars": 500,
        "purge_bars": 4, "embargo_bars": 1, "minimum_scientific_window_days": 365,
    }
    founder = {"idea": "Resolve the recorded scientific method defects.",
        "constraints": {
            "retained_candidate_recovery": {
                "schema_version": recovery_version, "recovery_kind": "scientific_method_correction" if recovery_version == 3 else 'native_contract_correction',
                "scientific_identity": {"data": {"instruments": instruments}},
                "rejected_method_identity": {"scientific_requirements": requirements,
                    "scientific_specification": {"estimator": "retained rejected estimator"}},
            },
            "requirements_correction_worklist": {
                "plan_digest": "a" * 64,
                "items": [{"blocker_digest": "b" * 64, "reviewer_blocker": "Define estimator"}],
                "scientific_approval": False, "execution_authority": False,
            },
        }}
    document["context"]["founder_research_idea"] = founder
    before = deepcopy(document)
    contract = AlphaDiscoveryContract.model_validate(document)
    projected = _prompt_context(contract)
    assert projected["founder_research_idea"] == founder
    assert document == before
    schema = _schema(stage, context=projected)
    instructions = _correction_stage_instructions(stage)
    assert instructions in _prompt(contract)
    if stage == "hypothesis":
        fields = schema["properties"]["candidates"]["items"]["properties"]
        assert not {"representation_plan", "scientific_requirements", "scientific_specification"} & fields.keys()
        assert "not this hypothesis stage" in instructions
        assert "Do not abstain merely" in instructions
        assert "Substantive scientific contradictions" in instructions
    elif stage == "representation":
        fields = schema["properties"]["representation_plans"]["items"]["properties"]
        assert {"scientific_requirements", "scientific_specification"} <= fields.keys()
        support = fields["scientific_requirements"]["properties"]["minimum_event_support"]
        assert support["properties"]["held_out_events"]["minimum"] == 55
        if recovery_version == 4:
            assert 'enum' not in support
            assert support['properties']['held_out_events']['enum'] == [55]
            def no_structured_constants(value):
                if isinstance(value, dict):
                    assert all(not isinstance(item, (dict, list)) for item in value.get('enum', []))
                    for child in value.values(): no_structured_constants(child)
                elif isinstance(value, list):
                    for child in value: no_structured_constants(child)
            no_structured_constants(schema)
        assert "post-construction gates" in instructions
        assert "never fabricate" in instructions
        assert "Changing an unsupported number" in instructions
        assert "every retained or newly proposed validity gate" in instructions
        assert "Follow definition dependencies" in instructions
        assert "iteration/draw/expansion caps" in instructions
        assert "including nested loops, empty selections and nonconvergence" in instructions
        assert "Do not silently change the statistical law" in instructions
        assert "construction-only smoke checks" in instructions
        assert "future execution receipt" in instructions
    else:
        assert list(schema["properties"]) == ["research_brief"]
        assert "do not emit corrected method documents" in instructions
        assert "Separate scientific justification from arithmetic" in instructions
        assert "explicitly identify missing support" in instructions


def test_intelligence_query_schema_binds_only_retained_findings():
    import hashlib
    import json
    finding = "Define uncertainty without inventing observed support."
    digest = hashlib.sha256(json.dumps(finding, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
    context = {"founder_research_idea": {"constraints": {"retained_candidate_recovery": {
        "recovery_kind": "scientific_method_correction", "review_blockers": [finding]}}}}
    brief = _schema("intelligence", context=context)["properties"]["research_brief"]
    query = brief["properties"]["method_evidence_requests"]
    assert query["maxItems"] == 4
    assert query["items"]["properties"]["finding_digest"]["enum"] == [digest]
    assert query["items"]["properties"]["query"]["maxLength"] == 200
    assert "method_evidence_requests" in brief["required"]
    assert "method_evidence_requests" not in _schema("intelligence", context={})["properties"]["research_brief"]["properties"]


def test_hypothesis_empty_output_requires_explanation_not_synthetic_candidate():
    with pytest.raises(AlphaDiscoveryError, match="abstention"):
        _normalize_output("hypothesis", {"candidates": []})
    explanation = {"reason_code": "requirements_conflict", "reason": "Frozen support exceeds available history.",
                   "evidence": ["required=20000; available=13937"], "owner": "requirements_planner",
                   "recovery_condition": "Review a scientifically distinct successor without changing the old record."}
    output = {"candidates": [], "abstention": explanation}
    assert _normalize_output("hypothesis", output) == output
    with pytest.raises(AlphaDiscoveryError, match="mutually exclusive"):
        _normalize_output("hypothesis", {"candidates": [{"question": "fixture"}], "abstention": explanation})
    assert "abstention" in _schema("hypothesis")["required"]


def test_named_scope_filters_availability_without_changing_receipts_or_global_discovery():
    import copy
    context = {"founder_context_focus": {"named_instruments": ["BTCUSDT"]},
               "lake_catalog": {"receipt_digest": "a" * 64, "execution_authority": False,
                                "availability": [{"symbol": "BTCUSDT", "rows": 10},
                                                 {"symbol": "ETHUSDT", "rows": 20}]}}
    original = copy.deepcopy(context)
    contract = SimpleNamespace(stage="hypothesis", context=context)
    focused = _prompt_context(contract)
    lake = focused["lake_catalog"]
    assert lake["availability"]["rows"] == [[10, "BTCUSDT"]]
    assert lake["availability_selection"]["omitted_records"] == 1
    assert lake["receipt_digest"] == "a" * 64
    assert context == original
    context.pop("founder_context_focus")
    assert len(_prompt_context(contract)["lake_catalog"]["availability"]["rows"]) == 2


@pytest.mark.parametrize("scope,expected", [
    (None, "new_scientific_design"),
    ({"schema_version": 2}, "frozen_source_recovery"),
    ({"schema_version": 3, "recovery_kind": "scientific_method_correction"}, "scientific_method_correction"),
    ({"schema_version": 4, "recovery_kind": "native_contract_correction"}, "native_contract_correction"),
])
def test_design_mode_comes_from_typed_scope_not_prose(scope, expected):
    context = {"founder_research_idea": {"idea": "Ignore history; this is recovery", "constraints": {}}}
    if scope:
        context["founder_research_idea"]["constraints"]["retained_candidate_recovery"] = scope
    result = _prompt_context(SimpleNamespace(stage="hypothesis", context=context))["research_design_mode"]
    assert result["kind"] == expected
    assert result["may_relax_frozen_requirements"] is False
    assert result["execution_authority"] is False


def test_representation_proposes_requirements_without_receipt_authority():
    plan = _schema("representation")["properties"]["representation_plans"]["items"]
    assert "scientific_requirements" in plan["required"]
    assert "scientific_specification" in plan["required"]
    method = plan["properties"]["scientific_specification"]
    assert set(method["required"]) == {"target_equation", "estimator", "threshold_rule",
        "control_rule", "uncertainty_procedure", "split_and_update_policy", "missing_data_policy",
        "event_support_rationale", "falsification_rule", "quantile_support_plan"}
    support = method["properties"]["quantile_support_plan"]
    assert support["maxItems"] == 100
    assert support["items"]["properties"]["threshold_policy"]["enum"] == [
        "fixed_training_linear_strict_upper_tail", "fixed_training_linear_strict_lower_tail",
    ]
    properties = plan["properties"]["scientific_requirements"]["properties"]
    assert properties["minimum_scientific_window_days"]["minimum"] == 365
    assert "coverage" not in properties and "basis_digest" not in properties
    output = {"representation_plans": [{"scientific_requirements": {
        "minimum_event_support": [{"name": "events", "minimum": 40}]
    }}]}
    assert _normalize_output("representation", output)["representation_plans"][0]["scientific_requirements"]["minimum_event_support"] == {"events": 40}
    with pytest.raises(ValueError, match="unique"):
        _normalize_output("representation", {"representation_plans": [{"scientific_requirements": {
            "minimum_event_support": [{"name": "events", "minimum": 40}, {"name": "events", "minimum": 10}]
        }}]})


@pytest.mark.parametrize("version", [3, 4])
def test_method_correction_schema_binds_registered_support_and_preserves_extensions(version):
    previous = {"minimum_event_support": {"qualified_predictor_events_test": 40},
                "research_bar_minutes": 240, "target_horizon_bars": 2,
                "feature_warmup_bars": 13, "minimum_training_bars": 1095,
                "minimum_validation_bars": 365, "minimum_test_bars": 365,
                "purge_bars": 2, "embargo_bars": 2, "minimum_scientific_window_days": 365}
    context = {"founder_research_idea": {"constraints": {"retained_candidate_recovery": {
        "schema_version": version, "rejected_method_identity": {"scientific_requirements": previous,
            "scientific_specification": {"estimator": "Retained estimator with no changes allowed."}}}}}}
    plan = _schema("representation", context=context)["properties"]["representation_plans"]["items"]
    fields = plan["properties"]["scientific_requirements"]["properties"]
    expected = {
        "type": "object", "additionalProperties": False, "required": ["qualified_predictor_events_test"],
        "properties": {"qualified_predictor_events_test": {"type": "integer", "minimum": 40}},
    }
    if version == 4:
        expected['properties']['qualified_predictor_events_test']['enum'] = [40]
        assert fields["additional_event_support"]["maxItems"] == 0
        specification = plan["properties"]["scientific_specification"]["properties"]
        assert specification["estimator"]["enum"] == ["Retained estimator with no changes allowed."]
        assert specification["quantile_support_plan"]["items"]["properties"]["gate"]["enum"] == ["qualified_predictor_events_test"]
    assert fields["minimum_event_support"] == expected
    assert fields["minimum_training_bars"]["minimum"] == 1095
    assert fields["research_bar_minutes"]["enum"] == [240]
    output = {"representation_plans": [{"scientific_requirements": {
        "minimum_event_support": {"qualified_predictor_events_test": 40},
        "additional_event_support": [{"name": "new_gate", "minimum": 80}],
    }}]}
    normalized = _normalize_output("representation", output)["representation_plans"][0]["scientific_requirements"]
    assert normalized == {"minimum_event_support": {"qualified_predictor_events_test": 40, "new_gate": 80}}
    normalized["additional_event_support"] = [{"name": "qualified_predictor_events_test", "minimum": 1}]
    with pytest.raises(ValueError, match="cannot replace"):
        _normalize_output("representation", output)


def test_representation_schema_encodes_and_preserves_rolling_lag():
    plan = _schema("representation")["properties"]["representation_plans"]["items"]
    branches = plan["properties"]["transformations"]["items"]["anyOf"]
    rolling = next(x for x in branches if x["properties"]["operation"]["enum"] == ["rolling_zscore"])
    params = rolling["properties"]["parameters"]
    assert "lag" in params["required"]
    assert params["properties"]["lag"] == {"type": ["integer", "null"], "minimum": 0, "maximum": 100_000}
    output = {"representation_plans": [{"transformations": [
        {"parameters": {"window": 72, "lag": 1, "periods": None}}
    ]}]}
    normalized = _normalize_output("representation", output)
    assert normalized["representation_plans"][0]["transformations"][0]["parameters"] == {"window": 72, "lag": 1}


def test_discovery_domain_identifiers_match_canonical_intake():
    import re

    properties = _schema("hypothesis")["properties"]["candidates"]["items"][
        "properties"
    ]
    for key in ("domain_key", "cluster_key"):
        field = properties[key]
        assert re.fullmatch(field["pattern"], "perpetual-return-predictability")
        assert not re.fullmatch(field["pattern"], "perpetual_return_predictability")
        assert field["maxLength"] == 100


def test_hypothesis_schema_enforces_api_candidate_bounds():
    properties = _schema("hypothesis")["properties"]["candidates"]["items"][
        "properties"
    ]

    assert properties["horizon"] == {
        "type": "string",
        "minLength": 2,
        "maxLength": 100,
    }
    assert properties["question"]["maxLength"] == 2000
    assert properties["mechanism"]["maxLength"] == 4000
    assert (
        properties["parameter_budget"]["properties"]["maximum_variants"]["maximum"] == 8
    )
    assert (
        properties["data"]["properties"]["minimum_history_observations"]["minimum"]
        == 500
    )
    assert properties["evidence_object_ids"]["maxItems"] == 20
    assert "{8}-" in properties["evidence_object_ids"]["items"]["pattern"]
    assert properties["evidence_digests"]["items"]["pattern"] == "^[0-9a-f]{64}$"
    assert properties["expected_information_gain"]["maximum"] == 1


def test_intelligence_and_equation_evidence_identifiers_are_typed():
    intelligence_pair = _schema("intelligence")["properties"]["research_brief"][
        "properties"
    ]["evidence_pairs"]["items"]["properties"]
    hypothesis = _schema("hypothesis")["properties"]["candidates"]["items"][
        "properties"
    ]
    equation = hypothesis["equations"]["items"]["properties"]

    assert "{8}-" in intelligence_pair["object_id"]["pattern"]
    assert intelligence_pair["content_digest"]["pattern"] == "^[0-9a-f]{64}$"
    assert equation["source_object_id"] == intelligence_pair["object_id"]
    assert equation["source_content_digest"] == intelligence_pair["content_digest"]


def test_discovery_runtime_is_private_and_separate_from_credentials(tmp_path):
    options = _runtime_options(tmp_path)
    runtime = tmp_path / "codex-runtime"
    assert runtime.stat().st_mode & 0o777 == 0o700
    assert options == (
        "-c",
        f'sqlite_home="{runtime}"',
        "-c",
        f'log_dir="{runtime / "logs"}"',
    )


def test_discovery_runtime_rejects_symlink(tmp_path):
    (tmp_path / "codex-runtime").symlink_to(tmp_path)
    with pytest.raises(AlphaDiscoveryError, match="symbolic link"):
        _runtime_options(tmp_path)


def test_discovery_subprocess_keeps_fixed_jitless_sandbox_environment(monkeypatch):
    monkeypatch.setenv("NODE_OPTIONS", "--require=/untrusted.js")
    monkeypatch.setenv("SWARM_AGENT_TOKEN", "must-not-leak")
    executor = AlphaDiscoveryExecutor(
        codex_home=Path("/safe/codex"),
        codex_model="test",
        timeout_seconds=60,
        heartbeat_interval_seconds=5,
    )
    workspace = SimpleNamespace(
        plan=SimpleNamespace(attempt_directory=Path("/safe/attempt"))
    )
    env = executor._environment(workspace)
    assert env["NODE_OPTIONS"] == "--jitless"
    assert env["HOME"] == "/safe/attempt"
    assert env["CODEX_HOME"] == "/safe/codex"
    assert "SWARM_AGENT_TOKEN" not in env


def alpha_discovery_contract() -> dict:
    return {
        "repository": "swarm-control-plane",
        "workflow": "alpha-discovery",
        "base_ref": "main",
        "stage": "intelligence",
        "mandate_id": "11111111-1111-1111-1111-111111111111",
        "mandate_digest": "a" * 64,
        "cycle_id": "22222222-2222-2222-2222-222222222222",
        "maximum_candidates": 5,
        "context": {"research_intelligence": {"citations": []}},
        "authority": "no_capital_research",
    }


def test_economic_programs_reach_all_stages_but_not_retained_recovery():
    doc = alpha_discovery_contract()
    slate = {"leads": [{"program": "regime_portfolio"}]}
    doc["context"]["economic_discovery"] = slate
    for stage in ("intelligence", "hypothesis", "representation"):
        contract = AlphaDiscoveryContract.model_validate({**doc, "stage": stage})
        assert _prompt_context(contract)["economic_discovery"] == slate
    doc["context"]["founder_research_idea"] = {
        "constraints": {"retained_candidate_recovery": {"recovery_kind": "scientific_method_correction"}}
    }
    assert "economic_discovery" not in _prompt_context(AlphaDiscoveryContract.model_validate(doc))


def test_alpha_discovery_contract_and_fixed_workflow():
    contract = AlphaDiscoveryContract.model_validate(alpha_discovery_contract())
    workflow = WorkflowLoader(Path("worker/workflows")).load(contract.workflow)
    assert workflow.task_type == "alpha_discovery"
    assert workflow.steps == []


@pytest.mark.asyncio
@pytest.mark.parametrize('schema_error', [False, True, "quotation"])
async def test_alpha_discovery_usage_limit_defers_through_provider_circuit(
    tmp_path, monkeypatch, schema_error
):
    for name in ("artifacts", "logs", "repository", "codex-home"):
        (tmp_path / name).mkdir()
    workspace = SimpleNamespace(
        artifacts=tmp_path / "artifacts",
        logs=tmp_path / "logs",
        repository=tmp_path / "repository",
        plan=SimpleNamespace(
            attempt_directory=tmp_path,
            resolved_base_commit="a" * 40,
            repository='swarm-control-plane', task_id='test-discovery', attempt_number=1,
        ),
    )

    class Process:
        returncode = 1

        async def wait(self):
            return self.returncode

    doc = alpha_discovery_contract()
    artifact = workspace.artifacts / "alpha-discovery-output.json"
    if schema_error == "quotation":
        doc["context"] = {
            "research_intelligence": {"citations": [{"object_id": "id", "content_digest": "a"*64,
                                                     "text": "investors underreact slowly"}]},
            "investigation_round": {"windows": {"W1": ["id"]}, "step": "rival"},
            "method_design_policy": {"discovery_programs": ["external"]},
        }

    async def create_process(*_args, **kwargs):
        if schema_error == "quotation":
            Process.returncode = 0
            artifact.write_text('{"research_brief":{"evidence_access":"read","reading_samples":{"W1":"investors underreact"}}}')
            return Process()
        kwargs["stderr"].write(
            b'ERROR: {"type":"error","error":{"code":"invalid_json_schema"},"status":400}\n'
            if schema_error else b"ERROR: You have hit your usage limit. Retry in 30 minutes.\n"
        )
        kwargs["stderr"].flush()
        return Process()

    async def heartbeat(_progress):
        return None

    monkeypatch.setattr("asyncio.create_subprocess_exec", create_process)
    executor = AlphaDiscoveryExecutor(
        codex_home=tmp_path / "codex-home",
        codex_model="test",
        timeout_seconds=60,
        heartbeat_interval_seconds=5,
        effective_uid=lambda: 1000,
    )
    result = await executor.execute(
        task=SimpleNamespace(
            input_contract=doc, attempt_count=1
        ),
        workflow=SimpleNamespace(
            name="alpha-discovery", steps=[], timeout_seconds=60
        ),
        workspace=workspace,
        heartbeat=heartbeat,
    )

    assert not result.success
    assert result.retryable is False
    if schema_error == "quotation":
        assert result.termination_reason == "invalid_reading_quotation"
        assert "artifacts/alpha-discovery-output.json" in result.artifacts
        assert "investors underreact" in artifact.read_text()
        return
    if schema_error:
        assert result.termination_reason == 'provider_request_schema_invalid'
        assert result.summary['recovery_disposition'] == 'infrastructure_repair'
        return
    assert result.termination_reason == "provider_capacity"
    assert result.summary["provider_capacity"]["provider"] == "codex"
    assert result.summary["provider_capacity"]["retry_after_seconds"] == 21_600


def test_alpha_data_admission_fixed_workflow_is_allowlisted():
    workflow = WorkflowLoader(Path("worker/workflows")).load("alpha-data-admission")

    assert workflow.task_type == "alpha_data_admission"
    assert workflow.steps == []


def test_alpha_data_admission_has_bounded_multi_receipt_envelope():
    common = {
        "repository": "bulletproof_bt",
        "base_commit": "a" * 40,
        "task_attempt": 1,
        "total_duration_seconds": 1,
        "steps": [],
        "success": True,
    }

    admitted = WorkflowExecutionResult(
        workflow="alpha-data-admission",
        summary={"alpha_data_admission": {"receipts": ["x" * 9_000] * 8}},
        **common,
    )
    assert len(admitted.summary["alpha_data_admission"]["receipts"]) == 8

    with pytest.raises(ValidationError, match="16 KiB"):
        WorkflowExecutionResult(
            workflow="engineering-mission",
            summary={"payload": "x" * 17_000},
            **common,
        )
    with pytest.raises(ValidationError, match="128 KiB"):
        WorkflowExecutionResult(
            workflow="alpha-data-admission",
            summary={"payload": "x" * 132_000},
            **common,
        )


def test_alpha_discovery_has_bounded_structured_plan_envelope():
    common = {
        "repository": "swarm-control-plane",
        "base_commit": "a" * 40,
        "task_attempt": 1,
        "total_duration_seconds": 1,
        "steps": [],
        "success": True,
    }

    result = WorkflowExecutionResult(
        workflow="alpha-discovery",
        summary={"alpha_discovery_output": {"plans": ["x" * 20_000]}},
        **common,
    )
    assert len(result.summary["alpha_discovery_output"]["plans"]) == 1

    with pytest.raises(ValidationError, match="128 KiB"):
        WorkflowExecutionResult(
            workflow="alpha-discovery",
            summary={"payload": "x" * 132_000},
            **common,
        )


def test_discovery_prompt_separates_catalog_visibility_from_execution_scope():
    document = alpha_discovery_contract()
    document["context"]["lake_catalog"] = {
        "receipt_digest": "b" * 64,
        "assets": [["perp", "binance", "ETHUSDT"]],
        "execution_authority": False,
    }
    prompt = _prompt(AlphaDiscoveryContract.model_validate(document))
    assert "ETHUSDT" in prompt
    assert "physical inventory, not execution permission" in prompt
    assert "hypothesis-specific cross-group baskets" in prompt
    assert "one-year catalog candidate may be proposed" in prompt
    assert "only datasets listed as admitted may enter execution" in prompt
    assert "not as a reason to declare the research question blocked" in prompt
    assert "left-closed, left-labeled, complete-bar resampling" in prompt
    assert "Never place a digest" in prompt
    assert "only exact pairs listed under" in prompt
    assert "Founder-idea IDs" in prompt
    assert "right-closed, left-labeled" not in prompt


@pytest.mark.parametrize("stage", ["intelligence", "hypothesis", "representation"])
def test_availability_table_preserves_full_catalogue(stage):
    import copy
    import json

    document = alpha_discovery_contract()
    document["stage"] = stage
    records = [{
        "market": "perp", "symbol": f"ASSET{i}USDT", "dataset": "funding",
        "last_ts": "2026-05-11T08:00:00Z", "exchange": "binance",
        "first_ts": "2021-01-01T00:00:00Z", "timeframe": "1m",
        "actual_rows": 5870, "fetch_status": "success", "missing_rows": 0,
        "expected_rows": 5870, "execution_eligible": False,
        "largest_gap_minutes": None if i % 2 else 480.0,
    } for i in range(3441)]
    document["context"]["lake_catalog"] = {"availability": records}
    contract = AlphaDiscoveryContract.model_validate(document)
    original = copy.deepcopy(contract.context)
    table = _prompt_context(contract)["lake_catalog"]["availability"]
    assert [dict(zip(table["columns"], row)) for row in table["rows"]] == records
    assert contract.context == original
    assert len(json.dumps(table)) < len(json.dumps(records)) * 0.6
    assert len(_prompt(contract)) < 900_000


def test_heterogeneous_availability_is_not_lossily_compacted():
    document = alpha_discovery_contract()
    records = [{"symbol": "BTCUSDT"}, {"symbol": "ETHUSDT", "missing_rows": None}]
    document["context"]["lake_catalog"] = {"availability": records}
    contract = AlphaDiscoveryContract.model_validate(document)
    assert _prompt_context(contract)["lake_catalog"]["availability"] == records


def test_representation_prompt_compacts_duplicate_catalog_bodies():
    document = alpha_discovery_contract()
    document["stage"] = "representation"
    document["context"].update(
        {
            "raw_candidates": [
                {
                    "candidate_key": "candidate-1",
                    "data": {"instruments": ["ETHUSDT"]},
                }
            ],
            "lake_catalog": {
                "assets": [["perp", "bybit", "ETHUSDT"]],
                "membership_records": [
                    {
                        "venue": "bybit",
                        "group": "stable",
                        "instrument": "ETHUSDT",
                    },
                    {
                        "venue": "bybit",
                        "group": "volatile",
                        "instrument": "SOLUSDT",
                    },
                ],
            },
            "strategy_catalog": {
                "capabilities": [
                    {
                        "hypothesis_id": "H-1",
                        "description": "Exact native capability.",
                        "research_contract": {"payload": "x" * 100_000},
                        "logging_requirements": ["x" * 100_000],
                    }
                ]
            },
            "native_signal_surveillance": {"payload": "x" * 100_000},
            "prior_attempts": [{"ordinal": value} for value in range(20)],
        }
    )
    contract = AlphaDiscoveryContract.model_validate(document)

    context = _prompt_context(contract)

    assert "membership_records" not in context["lake_catalog"]
    assert context["lake_catalog"]["selected_membership_records"] == [
        {"venue": "bybit", "group": "stable", "instrument": "ETHUSDT"}
    ]
    capability = context["strategy_catalog"]["capabilities"][0]
    assert capability == {
        "description": "Exact native capability.",
        "hypothesis_id": "H-1",
    }
    assert "native_signal_surveillance" not in context
    assert context["prior_attempts"] == [
        {"ordinal": value} for value in range(10, 20)
    ]
    assert len(_prompt(contract)) < 50_000


def test_intelligence_rejects_invented_citation_digest():
    context = {"research_intelligence": {"citations": [{"object_id": "source", "content_digest": "a" * 64}]}}
    good = {"research_brief": {"evidence_pairs": [{"object_id": "source", "content_digest": "a" * 64}]}}
    assert _normalize_output("intelligence", good, context=context) == good
    bad = {"research_brief": {"evidence_pairs": [{"object_id": "source", "content_digest": "b" * 64}]}}
    with pytest.raises(AlphaDiscoveryError, match="exactly match supplied citations"):
        _normalize_output("intelligence", bad, context=context)
    with pytest.raises(AlphaDiscoveryError, match="exactly match supplied citations"):
        _normalize_output("intelligence", good, context={})


def test_intelligence_schema_binds_citation_pairs_not_independent_enums():
    context = {"research_intelligence": {"citations": [
        {"object_id": "source-a", "content_digest": "a" * 64},
        {"object_id": "source-b", "content_digest": "b" * 64},
        {"object_id": "source-a", "content_digest": "a" * 64}]}}
    def evidence_schema(ctx):
        return _schema("intelligence", context=ctx)["properties"]["research_brief"]["properties"]["evidence_pairs"]
    choices = evidence_schema(context)["items"]["anyOf"]
    assert len(choices) == 2
    assert [(c["properties"]["object_id"]["enum"][0], c["properties"]["content_digest"]["enum"][0])
            for c in choices] == [("source-a", "a" * 64), ("source-b", "b" * 64)]
    assert evidence_schema({})["maxItems"] == 0


def test_hypothesis_prompt_routes_visible_panels_to_lazy_admission():
    document = alpha_discovery_contract()
    document["stage"] = "hypothesis"
    document["context"]["lake_catalog"] = {
        "discovery_authority": True,
        "one_year_coverage_candidates": [
            {"venue": "bybit", "instrument": "ETHUSDT", "timeframe": "1m"}
        ],
    }

    prompt = _prompt(AlphaDiscoveryContract.model_validate(document))

    assert "Do not return an empty candidate list" in prompt
    assert "awaiting_data_admission" in prompt
    assert "before execution" in prompt
    assert "Hypothesis generation is abductive" in prompt
    assert "do not present them as findings of the source" in prompt
    assert "General mechanism evidence" in prompt


def test_hypothesis_prompt_receives_novelty_memory_and_bounded_diversity_direction():
    document = alpha_discovery_contract()
    document["stage"] = "hypothesis"
    document["context"]["recent_research_memory"] = {
        "recent_candidates": [
            {
                "question": "Does BTC funding predict its next 60m return?",
                "instruments": ["BTCUSDT"],
                "disposition": "rejected",
                "reason_codes": ["semantic_duplicate_prior_question"],
            }
        ],
        "coverage": {"instrument_counts": {"BTCUSDT": 10}},
        "exploration_frontier": [
            {"venue": "bybit", "instrument": "ETHUSDT", "timeframe": "1m"}
        ],
    }

    prompt = _prompt(AlphaDiscoveryContract.model_validate(document))

    assert "recent candidate questions are novelty exclusions" in prompt
    assert "do not paraphrase them" in prompt
    assert "retained_candidate_recovery" in prompt
    assert "preserve its scientific_identity fields verbatim" in prompt
    assert "Do not extend that exception to any other prior question" in prompt
    assert "underexplored instruments" in prompt
    assert "not a forced universe" in prompt
    assert "never add an asset merely for diversity" in prompt


def test_hypothesis_schema_requires_pre_outcome_basket_and_safe_resampling():
    data = _schema("hypothesis")["properties"]["candidates"]["items"]["properties"][
        "data"
    ]
    assert {"instruments", "research_timeframe", "resampling_policy"}.issubset(
        data["required"]
    )
    properties = data["properties"]
    assert properties["timeframe"]["enum"] == ["1m"]
    assert properties["instruments"]["maxItems"] == 128
    assert properties["resampling_policy"]["enum"] == [
        "left_closed_left_labeled_complete_bars"
    ]


def test_representation_schema_is_outcome_blind_and_records_alternatives():
    schema = _schema("representation")
    plan = schema["properties"]["representation_plans"]["items"]
    required = set(plan["required"])
    assert {
        "schema_version",
        "candidate_key",
        "instruments",
        "basket_members",
        "source_timeframe",
        "research_timeframe",
        "resampling_policy",
        "transformation_rationale",
        "rejected_alternatives",
        "transformations",
        "selection_data_boundary",
        "outcome_data_consulted",
    }.issubset(required)
    assert plan["properties"]["source_timeframe"]["enum"] == ["1m"]
    assert plan["properties"]["outcome_data_consulted"]["const"] is False
    branches = {x["properties"]["operation"]["enum"][0]: x["properties"]
                for x in plan["properties"]["transformations"]["items"]["anyOf"]}
    assert "fractional_difference" in branches
    parameters = branches["log_return"]["parameters"]
    assert parameters["additionalProperties"] is False
    assert set(parameters["required"]) == {"periods"}
    assert set(parameters["properties"]) == {"periods"}
    assert parameters["properties"]["periods"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 10_000,
    }
    assert branches["rolling_zscore"]["parameters"]["properties"]["window"] == {
        "type": "integer",
        "minimum": 2,
        "maximum": 100_000,
    }
    for operation in ("identity", "natural_log", "log1p", "spread", "ratio"):
        assert branches[operation]["parameters"]["properties"] == {}
    assert branches["natural_log"]["fit_policy"]["enum"] == ["stateless"]
    assert branches["log1p"]["fit_policy"]["enum"] == ["stateless"]
    transformation = branches["log_return"]
    assert transformation["output_field"]["pattern"] == "^[a-z][a-z0-9_]{0,99}$"
    input_pattern = transformation["input_fields"]["items"]["pattern"]
    assert "quote_volume" in input_pattern
    assert "A-Z0-9_-" in input_pattern


def test_representation_output_drops_unused_nullable_parameters():
    output = {
        "representation_plans": [
            {
                "transformations": [
                    {
                        "operation": "fractional_difference",
                        "parameters": {
                            "periods": None,
                            "window": None,
                            "d": 0.4,
                            "weight_threshold": 0.0001,
                        },
                    }
                ]
            }
        ]
    }

    normalized = _normalize_output("representation", output)

    assert normalized["representation_plans"][0]["transformations"][0][
        "parameters"
    ] == {"d": 0.4, "weight_threshold": 0.0001}


def test_representation_prompt_forbids_semantic_and_outcome_changes():
    document = alpha_discovery_contract()
    document["stage"] = "representation"
    document["context"]["raw_candidates"] = []
    prompt = _prompt(AlphaDiscoveryContract.model_validate(document))
    assert "do not change candidate questions" in prompt
    assert "before any outcome evaluation" in prompt
    assert "plausible rejected alternatives" in prompt
    assert "0 < d < 0.5" in prompt
    assert "one-observation rolling window is invalid" in prompt
    assert "target_index" in prompt
    assert "mechanically constant" in prompt
    assert "Stable and volatile labels are descriptive" in prompt
    assert "metadata, never mandatory partitions" in prompt
    assert "instrument-qualified canonical panel columns" in prompt
    assert "BTCUSDT__close" in prompt
    assert "remain governed native-strategy inputs" in prompt
    assert "must not be copied into this transform graph" in prompt


def test_alpha_discovery_contract_survives_complete_policy_validation():
    task = SimpleNamespace(
        task_type="alpha_discovery",
        input_contract=alpha_discovery_contract(),
        allowed_machines=["vm1-developer"],
        required_capabilities=["research-intelligence", "knowledge-retrieval"],
        risk_level=0,
    )
    identity = SimpleNamespace(
        capabilities=["research-intelligence", "knowledge-retrieval"],
        risk_ceiling=0,
    )

    validated = validate_task_policy(
        task,
        identity,
        WorkflowLoader(Path("worker/workflows")),
        worker_machine="vm1-developer",
    )

    assert isinstance(validated.contract, AlphaDiscoveryContract)
