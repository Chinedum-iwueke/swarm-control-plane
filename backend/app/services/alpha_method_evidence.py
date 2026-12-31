"""Bounded literature retrieval for a retained correction, never scientific approval."""
from copy import deepcopy

from app.schemas.retrieval import HybridRetrievalRequest
from app.services.graph import digest_document


def retrieve_method_evidence(context, brief, search, navigation):
    requests = brief.get("method_evidence_requests", [])
    if not isinstance(requests, list) or len(requests) > 4:
        raise ValueError("method evidence requests must be a list of at most four items")
    scope = context.get("founder_research_idea", {}).get("constraints", {}).get("retained_candidate_recovery", {})
    allowed = {digest_document(item) for item in scope.get("review_blockers", [])}
    if requests and scope.get("recovery_kind") != "scientific_method_correction":
        raise ValueError("method evidence requests require a retained method correction")
    validated = []
    for item in requests:
        if not isinstance(item, dict) or set(item) != {"finding_digest", "query"}:
            raise ValueError("invalid method evidence request shape")
        if not isinstance(item["finding_digest"], str) or item["finding_digest"] not in allowed:
            raise ValueError("method evidence request references an unknown finding")
        query = item["query"]
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            raise ValueError("method evidence query must contain 2 to 200 characters")
        validated.append({**item, "query": query.strip()})
    receipt = {"schema_version": "method-evidence-handoff-v1",
               "source_context_digest": digest_document(context),
               "rejection_subject_digest": scope.get("rejection_subject_digest"),
               "requests": validated, "query_receipts": [], "citations": [],
               "scientific_approval": False, "execution_authority": False}
    epoch = None
    citations = {}
    results = {}
    # Validate every binding before performing even the first query.
    for item in validated:
        query = item["query"]
        if query not in results:
            results[query] = search(HybridRetrievalRequest(query=query, limit=6))
        result = results[query]
        if epoch is not None and epoch != result["corpus_digest"]:
            raise ValueError("corpus changed during method evidence retrieval")
        epoch = result["corpus_digest"]
        selected = [h for h in result["hits"] if not navigation(h["text"])][:3]
        receipt["query_receipts"].append({**item, "corpus_digest": epoch,
            "retrieval_abstained": result["abstained"], "usable_passages": len(selected),
            "navigation_only_object_ids": [str(h["object_id"]) for h in result["hits"] if navigation(h["text"])]})
        for hit in selected:
            key = (str(hit["object_id"]), hit["citation"]["content_digest"])
            if key not in citations:
                citations[key] = {"object_id": key[0], "content_digest": key[1],
                    "coordinates": hit["citation"]["coordinates"], "text": hit["text"][:1600],
                    "confidence": hit["confidence"], "retrieved_for": []}
            if query not in citations[key]["retrieved_for"]:
                citations[key]["retrieved_for"].append(query)
    receipt.update(corpus_digest=epoch, citations=list(citations.values()), abstained=not citations)
    return {**receipt, "receipt_digest": digest_document(receipt)}


def method_evidence_context(context, brief):
    """Construct downstream context without rewriting the original cycle snapshot."""
    result = deepcopy(context)
    investigation = (brief or {}).get("investigation_handoff")
    if investigation:
        signed = {k: v for k, v in investigation.items() if k != "receipt_digest"}
        if context.get("investigation_round", {}).get("disposition_version") == 1:
            decision = investigation["summary"].get("disposition", {})
            if (decision.get("version") != 1 or decision.get("claim_scope") != "prediction_only"
                    or decision.get("action") not in {"specify", "explore"}
                    or decision.get("independent_review_required") is not True):
                raise ValueError("invalid investigation disposition")
            policy = context["investigation_round"].get("missing_input_policy")
            if decision.get("missing_input_policy") != policy:
                raise ValueError("invalid investigation dependency policy")
            if policy:
                from app.contracts.discovery_investigation import apply_disposition, DispositionProposal

                replay = {**investigation["summary"], "status": decision["evidence_status"]}
                apply_disposition(replay, {k: decision[k] for k in DispositionProposal.model_fields},
                                  missing_input_policy=policy)
                if replay != investigation["summary"]:
                    raise ValueError("invalid investigation dependency disposition")
        if (not context.get("investigation_round")
                or investigation.get("receipt_digest") != digest_document(signed)
                or investigation["source_context_digest"] != digest_document(context)
                or investigation["summary"]["status"] == "insufficient"):
            raise ValueError("invalid investigation handoff")
        result.pop("investigation_round")
        ri = result["research_intelligence"]
        ri["citations"].extend(deepcopy(investigation["citations"]))
        ri["investigation"] = {**investigation["summary"],
            "trace_digest": investigation["receipt_digest"],
            "window_objects": investigation["window_objects"]}
        result["method_design_policy"]["discovery_programs"] = [investigation["summary"]["program"]]
    receipt = (brief or {}).get("method_evidence_handoff")
    if not receipt:
        return result
    unsigned = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    if receipt.get("receipt_digest") != digest_document(unsigned):
        raise ValueError("method evidence receipt digest mismatch")
    if receipt.get("source_context_digest") != digest_document(context):
        raise ValueError("method evidence receipt belongs to a different context")
    corpus = result.setdefault("research_intelligence", {})
    citations = corpus.setdefault("citations", [])
    identities = {(c["object_id"], c["content_digest"]) for c in citations}
    for citation in receipt["citations"]:
        if (citation["object_id"], citation["content_digest"]) not in identities:
            citations.append(deepcopy(citation))
            identities.add((citation["object_id"], citation["content_digest"]))
    result["method_evidence_handoff"] = deepcopy(receipt)
    return result
