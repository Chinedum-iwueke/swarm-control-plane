import json
from uuid import uuid4

import pytest

from app.contracts.discovery_reasoning import PROGRAMS
from app.services.discovery_investigation import advance, start_investigation


def test_reading_replays_only_unique_line_wrap_without_editing_the_source():
    from app.services.discovery_investigation import verify_reading, EvidenceUnavailable
    state = {"windows": {"W1": ["x"]}}
    source = {"object_id": "x", "text": "trending, depend-\ning on the time horizon"}
    ri = {"citations": [source]}
    brief = {"evidence_access": "read", "reading_samples": {"W1": "depending on the time horizon"}}
    original = json.dumps([brief, ri])
    assert verify_reading(state, ri, brief)
    assert json.dumps([brief, ri]) == original
    for text in ("depend- ing on the time horizon", "depend-ing on the time horizon",
                 "depend-\ning on the wrong horizon", (source["text"]+" ")*2):
        source["text"] = text
        with pytest.raises(EvidenceUnavailable):
            verify_reading(state, ri, brief)


@pytest.mark.parametrize("program", PROGRAMS)
def test_gap_recovery_and_contrary_evidence(program):
    seed = {"object_id": "seed", "content_digest": "a"*64, "text": "Costs rise with volatility."}
    ctx = {"research_intelligence": {"citations": [seed], "digest": "b"*64},
           "method_design_policy": {"discovery_programs": [program]},
           "native_signal_surveillance": {"screens": [{
               "final_oos_opened": False, "receipt_digest": "d"*64, "trials": [
                   {"trial_digest": "e"*64, "question_candidate": True},
                   {"trial_digest": "f"*64, "question_candidate": False}]}]}}
    ctx["investigation_round"] = start_investigation(ctx, gap_driven=True)
    brief = {"evidence_access": "read", "reading_samples": {"W1": "Costs rise with"},
             "investigation_program": program, "investigation_query": "price impact estimation",
             "gap_plan": {"target": "mechanism", "strategy": "measurement",
                          "missing": "Unclear measurement method",
                          "expected_observation": "Price impact follows volume."}}
    calls = []

    def search(request):
        calls.append(request.limit)
        hit = {"object_id": "next", "text": "Costs fall with volatility.",
               "citation": {"content_digest": "c"*64, "coordinates": {}}, "confidence": 1}
        return {"abstained": len(calls) == 1, "hits": [hit], "corpus_digest": "b"*64}

    def step(state):
        return advance(ctx, state, brief, search, lambda _: False, uuid4())

    current, _ = step(ctx)
    restored = json.loads(json.dumps(current))
    brief["investigation_query"] = "price impact replication"
    with pytest.raises(ValueError, match="different strategy"):
        step(restored)
    brief["gap_plan"]["strategy"] = "replication"
    current, _ = step(restored)
    assert len(current["research_intelligence"]["citations"]) == 2
    brief["reading_samples"]["W2"] = "Costs fall with"
    brief["investigation_query"] = "liquidity shock alternatives"
    with pytest.raises(ValueError, match="counter-search"):
        step(current)
    brief["gap_plan"]["target"] = "rival"
    current, _ = step(current)
    assert calls == [18]*3
    brief.update(
        assessment={"windows": {"W1": {"grade": "direct", "basis": "Costs rise"},
                                "W2": {"grade": "none", "basis": "Costs fall"}},
                    "mechanism": ["W1"], "rival": [], "discriminator": [],
                    "limitation": "No transfer established."},
        passage_analysis={
            "W1": {"kind": "finding", "transfer_limit": "Market differs", "supports": [
                {"role": "mechanism", "quote": "Costs rise with volatility.",
                 "inference": "Consistent with higher costs."}]},
            "W2": {"kind": "finding", "transfer_limit": "Market differs", "supports": []}},
        claims={r: {"proposition": "Proposed test of " + r, "scope": "Market sample",
                    "transfer": "No transfer yet", "gap": "Unknown", "contrary": []}
                for r in ("mechanism", "rival", "discriminator")})
    assert step(current)[1]["summary"]["research_track"] == "partial_support"
    brief["nomination"] = "unknown"
    with pytest.raises(ValueError, match="unbound empirical"):
        step(current)
    nominations = ctx["investigation_round"]["nominations"]
    if program == "statistical":
        assert len(nominations) == 1
        brief["nomination"] = next(iter(nominations))
        empirical = step(current)[1]["summary"]
        assert empirical["research_track"] == "empirical_exploratory"
        assert empirical["empirical_origin"]["trial_digest"] == "e"*64
        assert not empirical["scientific_approval"] and not empirical["execution_authority"]
    else:
        assert not nominations
    brief.pop("nomination")
    objection = {"window": "W2", "quote": "Costs fall with volatility.", "conflict": "Reversed direction."}
    brief["claims"]["mechanism"]["contrary"].append(objection)
    summary = step(current)[1]["summary"]
    assert summary["research_track"] == "contested" and summary["status"] == "insufficient"
    # RQ-004 I4: an adverse prediction plus a measurement objection is
    # not a logical refutation. Reassess prospectively, never mutate history.
    ctx["method_design_policy"]["discovery_reasoning_version"] = 1
    ctx["investigation_round"] = start_investigation(ctx, gap_driven=True)
    assert ctx["investigation_round"]["disposition_version"] == 1
    current["investigation_round"]["query_policy"] = "concepts-v1"
    with pytest.raises(ValueError, match="invalid disposition policy"):
        step(current)
    current["investigation_round"]["disposition_version"] = 1
    current["investigation_round"]["missing_input_policy"] = "purpose-v1"
    current["method_design_policy"]["discovery_reasoning_version"] = 1
    brief["assessment"]["rival"] = ["W2"]
    brief["assessment"]["discriminator"] = ["W1"]
    brief["assessment"]["windows"]["W1"]["grade"] = "partial"
    brief["assessment"]["windows"]["W2"]["grade"] = "partial"
    brief["passage_analysis"]["W1"]["supports"].append({
        "role": "discriminator", "quote": "Costs rise with volatility.", "inference": "Match on volatility."})
    brief["passage_analysis"]["W2"]["supports"].append({
        "role": "rival", "quote": "Costs fall with volatility.", "inference": "Opposite prediction."})
    brief["disposition"] = {
        "recommendation": "explore", "rationale": "Opposing signs on one matched return are testable.",
        "observable": "Direction-adjusted next thirty minute return. " * 12,
        "control": "Match clock time and separate first-bar bounce.",
        "identification_limit": "Bar returns cannot establish information arrival.",
    }
    objection["kind"] = "competing_prediction"
    second = dict(objection, kind="measurement_confound", window="W1", quote="Costs rise with volatility.")
    brief["claims"]["rival"]["contrary"].append(second)
    from app.services.alpha_method_evidence import method_evidence_context
    receipt = step(current)[1]
    handoff = method_evidence_context(ctx, {"investigation_handoff": receipt})
    decision = handoff["research_intelligence"]["investigation"]
    assert decision["status"] == "partial"
    assert decision["research_track"] == "predictive_exploratory"
    assert decision["disposition"]["claim_scope"] == "prediction_only"
    assert decision["unresolved_conflicts"] == ["mechanism", "rival"]
    assert not decision["execution_authority"] and not decision["scientific_approval"]
    brief["disposition"]["recommendation"] = "specify"
    assert step(current)[1]["summary"]["disposition"]["action"] == "explore"
    brief["disposition"]["control"] = ""
    with pytest.raises(ValueError, match="control"):
        step(current)
    brief["disposition"]["control"] = "Match prior volatility and separate first-bar bounce."
    for kind, action in [("fatal_contradiction", "reject"), ("missing_data", "await_data")]:
        second["kind"] = kind
        if kind == "missing_data":
            second["dependency"] = dict(input_name="Synthetic measurement", purpose="prediction",
                                        impact="Changes whether the observable is computable.",
                                        response="Require independent availability verification.")
        blocked = step(current)[1]
        assert blocked["summary"]["disposition"]["action"] == action
        with pytest.raises(ValueError, match="invalid investigation"):
            method_evidence_context(ctx, {"investigation_handoff": blocked})
    for purpose in ("mandatory_control", "mandatory_requirement", "causal_identification", "optional_robustness"):
        second["dependency"]["purpose"] = purpose
        receipt = step(current)[1]
        disposition = receipt["summary"]["disposition"]
        if purpose.startswith("mandatory"):
            assert disposition["action"] == "await_data"
        else:
            assert disposition["action"] == "explore"
            assert disposition["claim_scope"] == "prediction_only"
            assert any(c.get("dependency") == second["dependency"] for c in disposition["challenges"])
            method_evidence_context(ctx, {"investigation_handoff": receipt})
    brief["disposition"]["recommendation"] = "await_data"
    assert step(current)[1]["summary"]["disposition"]["action"] == "await_data"
    del second["dependency"]
    with pytest.raises(ValueError, match="dependency"):
        step(current)
    second["kind"] = "measurement_confound"
    brief["disposition"]["recommendation"] = "defer"
    assert step(current)[1]["summary"]["status"] == "insufficient"
    brief["disposition"]["recommendation"] = "explore"
    del second["kind"]
    with pytest.raises(ValueError, match="unclassified"):
        step(current)
    second["kind"] = "measurement_confound"
    objection["quote"] = "Not in this document"
    with pytest.raises(ValueError, match="contrary"):
        step(current)
    current["research_intelligence"]["citations"][1]["text"] += " altered"
    with pytest.raises(ValueError, match="checkpoint"):
        step(current)
    assert calls == [18]*3


def test_concept_query_is_verified_before_search_and_keeps_exclusion_receipt():
    ctx = {"research_intelligence": {"citations": [
        {"object_id": "a", "text": "Original retained evidence", "content_digest": "a"*64}],
        "digest": "b"*64},
        "method_design_policy": {"discovery_programs": ["external"], "discovery_reasoning_version": 1}}
    ctx["investigation_round"] = start_investigation(ctx, gap_driven=True)
    brief = {"investigation_program": "external", "evidence_access": "read",
             "reading_samples": {"W1": "Original retained evidence"},
             "gap_plan": {"target": "rival", "strategy": "measurement",
                          "missing": "Is the price persistent?",
                          "expected_observation": "Returns continue after a shock."}}
    calls = []
    def search(request):
        calls.append(request.query)
        bibliography = " ".join(f"{name}, A., 1990, Working Paper, Princeton."
                                for name in ["Brown", "Green", "Jones"])
        return {"abstained": False, "corpus_digest": "b"*64, "hits": [
            {"object_id": "x", "text": bibliography},
            {"object_id": "y", "text": "original retained evidence"},
        ]}
    def step(context, concepts):
        return advance(ctx, context, dict(brief, search_concepts=concepts),
                       search, lambda _: False, uuid4())[0]
    for terms in ([], ["only"], ["price", "flow\u200b"], ["volume", "im还"],
                  ["price", "price"], ["trading", "one two three four five six"]):
        with pytest.raises(ValueError):
            step(ctx, terms)
    assert not calls
    following = step(ctx, ["price  pressure", "turnover"])
    receipt = following["investigation_round"]["queries"][0]
    assert receipt["navigation_only_object_ids"] == ["x"]
    assert receipt["duplicate_passage_object_ids"] == ["y"]
    assert receipt["search_outcome"] == "no_eligible_passages"
    with pytest.raises(ValueError, match="repeated"):
        step(following, ["TURNOVER", "price pressure"])
    assert calls == ["price pressure turnover"]
