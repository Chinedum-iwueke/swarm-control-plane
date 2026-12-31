import pytest
from app.contracts.discovery_reasoning import PATHS, PROGRAMS, bind_reasoning
from app.contracts.scientific_definitions import digest


@pytest.fixture
def proposal():
    data = {
        "research_timeframe": "5m",
        "minimum_history_observations": 5000,
        "liquidity_floor_usd": 10,
    }
    choice = {
        "paths": list(PATHS),
        "classification": "proposed_design_choice",
        "justification": "Use a short horizon to isolate transient price responses.",
        "alternatives": ["A longer horizon with matched time of day"],
        "limitations": "Overlapping returns require dependence-aware inference.",
        "evidence_digests": [],
    }
    candidate = {
        "question": "Does a volume burst forecast short-term price reversal?",
        "predictor": "volume",
        "target": "return",
        "horizon": "30m",
        "parameter_budget": {"maximum_variants": 2},
        "data": data,
        "mechanism": "temporary absorption",
        "rival_explanations": ["stale prices"],
        "falsification_criteria": ["no difference after matching"],
        "evidence_object_ids": ["passage"],
        "evidence_digests": ["a" * 64],
        "discovery_reasoning": {
            "program": "literature",
            "rival_index": 0,
            "falsifier_index": 0,
            "observable": "Reversal frequency relative to matched active controls",
            "primary_prediction": "higher",
            "rival_prediction": "unchanged",
            "discriminator": "Exclude inactive bars and match by clock time.",
            "rejection_rule": "Reject if the matched difference is nonpositive.",
            "decisions": [choice],
        },
    }
    context = {
        "method_design_policy": {"discovery_reasoning_version": 1},
        "research_intelligence": {
            "citations": [{"object_id": "passage", "content_digest": "a" * 64}]
        },
    }
    return candidate, context


def test_rq004_prediction_boundary_survives_binding(proposal):
    candidate, context = proposal
    investigation = {
        "program": "literature", "roles": {"mechanism": ["W1"]},
        "window_objects": {"W1": ["passage"]}, "trace_digest": "b"*64,
        "research_track": "predictive_exploratory",
        "disposition": {"claim_scope": "prediction_only", "action": "explore",
                        "control": "Separate first-bar bounce."},
    }
    context["research_intelligence"]["investigation"] = investigation
    reasoning = candidate["discovery_reasoning"]
    for scope in (None, "causal"):
        reasoning["claim_scope"] = scope
        with pytest.raises(ValueError):
            bind_reasoning(candidate, context)
    reasoning["claim_scope"] = "prediction_only"
    result = bind_reasoning(candidate, context)
    assert result["investigation_digest"] == "b"*64
    assert result["disposition"] == investigation["disposition"]


@pytest.mark.parametrize("program", PROGRAMS)
def test_investigation_requires_matching_program_and_mechanism(program, proposal):
    candidate, context = proposal
    candidate["discovery_reasoning"]["program"] = program
    study = {
        "program": program,
        "roles": {"mechanism": ["W1"]},
        "window_objects": {"W1": ["passage"]},
    }
    context["research_intelligence"]["investigation"] = study
    assert not bind_reasoning(candidate, context)["scientific_approval"]
    study["window_objects"]["W1"] = ["other"]
    with pytest.raises(ValueError, match="bound mechanism"):
        bind_reasoning(candidate, context)
    study["program"] = next(p for p in PROGRAMS if p != program)
    with pytest.raises(ValueError, match="program mismatch"):
        bind_reasoning(candidate, context)


@pytest.mark.parametrize("program", PROGRAMS)
def test_every_program_binds_provisional_values_without_approval(program, proposal):
    candidate, context = proposal
    candidate["discovery_reasoning"]["program"] = program
    result = bind_reasoning(candidate, context)
    assert result.pop("record_digest") == digest(result)
    assert not result["scientific_approval"] and not result["execution_authority"]
    assert set(result["values"]) == set(PATHS)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("rival_prediction", "higher"),
        ("falsifier_index", 1),
        ("rival_index", -1),
        ("discriminator", " "),
        ("program", "unknown"),
    ],
)
def test_invalid_contrast(proposal, key, value):
    candidate, context = proposal
    candidate["discovery_reasoning"][key] = value
    with pytest.raises(ValueError):
        bind_reasoning(candidate, context)


def test_classification_and_citation_binding(proposal):
    candidate, context = proposal
    choice = candidate["discovery_reasoning"]["decisions"][0]
    choice["classification"] = "empirical_assumption"
    with pytest.raises(ValueError, match="replayable"):
        bind_reasoning(candidate, context)
    choice["evidence_digests"] = ["a" * 64]
    bind_reasoning(candidate, context)
    candidate["evidence_object_ids"] = ["other"]
    with pytest.raises(ValueError, match="outside"):
        bind_reasoning(candidate, context)
    candidate["evidence_object_ids"] = ["passage"]
    choice.update(classification="retained_requirement", evidence_digests=[])
    with pytest.raises(ValueError, match="frozen"):
        bind_reasoning(candidate, context)
    choice.update(classification="proposed_design_choice", paths=["horizon"])
    with pytest.raises(ValueError, match="unclassified"):
        bind_reasoning(candidate, context)
    choice["paths"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        bind_reasoning(candidate, context)


def test_legacy_and_retained_question_do_not_change(proposal):
    _, context = proposal
    assert bind_reasoning({}, {}) is None
    context["founder_research_idea"] = {
        "constraints": {"retained_candidate_recovery": {"id": "prior"}}
    }
    assert bind_reasoning({}, context) is None
