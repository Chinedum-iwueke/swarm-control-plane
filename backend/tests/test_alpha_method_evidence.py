from copy import deepcopy
from unittest.mock import Mock

import pytest

from app.services.alpha_method_evidence import retrieve_method_evidence, method_evidence_context
from app.services.graph import digest_document


def inputs():
    finding = "Define uncertainty under temporal dependence."
    context = {"research_intelligence": {"citations": []}, "founder_research_idea": {
        "constraints": {"retained_candidate_recovery": {
            "recovery_kind": "scientific_method_correction",
            "rejection_subject_digest": "a" * 64, "review_blockers": [finding]}}}}
    brief = {"method_evidence_requests": [{"finding_digest": digest_document(finding), "query": "block bootstrap"}]}
    return context, brief


def result(text="A complete methodological passage.", epoch="b" * 64):
    return {"corpus_digest": epoch, "abstained": False, "hits": [{
        "object_id": "object-1", "text": text, "confidence": 0.7,
        "citation": {"content_digest": "c" * 64, "coordinates": {"page": 2}}}]}


def test_receipt_preserves_inputs_and_can_be_replayed_without_search():
    context, brief = inputs()
    before = deepcopy((context, brief))
    search = Mock(return_value=result())
    receipt = retrieve_method_evidence(context, brief, search, lambda text: False)
    merged = method_evidence_context(context, {**brief, "method_evidence_handoff": receipt})
    assert (context, brief) == before
    assert merged["research_intelligence"]["citations"][0]["coordinates"] == {"page": 2}
    assert receipt["execution_authority"] is False
    assert receipt["scientific_approval"] is False
    assert search.call_count == 1
    assert method_evidence_context(context, {"method_evidence_handoff": receipt}) == merged
    assert search.call_count == 1
    with pytest.raises(ValueError, match="different context"):
        method_evidence_context({**context, "other_candidate": True}, {"method_evidence_handoff": receipt})
    receipt["citations"][0]["text"] = "tampered"
    with pytest.raises(ValueError, match="digest mismatch"):
        method_evidence_context(context, {"method_evidence_handoff": receipt})


@pytest.mark.parametrize("defect", ["unknown", "oversize", "count", "wrong_scope"])
def test_invalid_request_never_calls_retrieval(defect):
    context, brief = inputs()
    if defect == "unknown": brief["method_evidence_requests"][0]["finding_digest"] = "e" * 64
    if defect == "oversize": brief["method_evidence_requests"][0]["query"] = "x" * 201
    if defect == "count": brief["method_evidence_requests"] *= 5
    if defect == "wrong_scope": context["founder_research_idea"]["constraints"]["retained_candidate_recovery"]["recovery_kind"] = "source_recovery"
    search = Mock()
    with pytest.raises(ValueError): retrieve_method_evidence(context, brief, search, lambda text: False)
    search.assert_not_called()


def test_duplicate_queries_share_search_and_empty_evidence_stays_explicit():
    context, brief = inputs()
    brief["method_evidence_requests"] *= 2
    search = Mock(return_value=result("Contents"))
    receipt = retrieve_method_evidence(context, brief, search, lambda text: text == "Contents")
    assert search.call_count == 1
    assert receipt["abstained"] and receipt["citations"] == []
    assert len(receipt["query_receipts"]) == 2
    assert receipt["query_receipts"][0]["navigation_only_object_ids"] == ["object-1"]


def test_mixed_epochs_fail_without_a_partial_receipt():
    context, brief = inputs()
    brief["method_evidence_requests"].append({**brief["method_evidence_requests"][0], "query": "sample size"})
    search = Mock(side_effect=[result(), result(epoch="f" * 64)])
    with pytest.raises(ValueError, match="corpus changed"):
        retrieve_method_evidence(context, brief, search, lambda text: False)


def test_legacy_context_and_empty_requests_need_no_search():
    search = Mock()
    receipt = retrieve_method_evidence({}, {}, search, lambda text: False)
    assert receipt["citations"] == []
    assert method_evidence_context({"legacy": 1}, {}) == {"legacy": 1}
    search.assert_not_called()
