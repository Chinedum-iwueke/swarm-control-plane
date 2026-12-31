"""Replay approved investigation references under the current RI permission boundary."""

import re
from uuid import UUID

from fastapi import HTTPException

from app.contracts.discovery_investigation import (
    GapPlan, Investigation, apply_disposition, ground_assessment, map_claims, qualify,
)
from app.contracts.discovery_reasoning import required
from app.services.evidence import EvidenceAccessContext, get_evidence_object
from app.services.retrieval import projection_status
from app.schemas.retrieval import HybridRetrievalRequest
from app.services.graph import digest_document

DISCOVERY_ACCESS = EvidenceAccessContext(
    "alpha-discovery", frozenset({"systematic-research"}), "internal"
)
STEPS = ("rival", "falsification", "assessment")
GAP_STEPS = ("gap", "gap", "gap", "assessment")


def _reference_list(text):
    # OCR also emits unheaded running references with comma-delimited years.
    records = re.findall(
        r"\b[A-Z][\w'-]+,\s+(?:[A-Z]\.\s*){1,4},?(?:\s+[^.;\n]{1,50},)?"
        r"\s*(?:19|20)\d{2}[a-z]?[.,]", text)
    if len(records) >= 3 and len(re.findall(
        r"\b(?:journal of|working paper|press\b|vol\.|pp\.|doi:)", text, re.I
    )) >= 3 and len(text) <= 240 * len(records):
        return True
    if len(re.findall(r"\b[\w-]+,\s*\d{1,4}(?:[-–]\d+)?(?=[,;\s]|$)", text)) >= 6:
        return True
    # Extracted pages often lose the heading. Require repeated entries AND
    # publication locators, not merely many author/year citations in prose.
    # A clipped page can start in a publisher footer or end mid-reference.
    years = list(re.finditer(r"\b[A-Z]\.\s*\((?:19|20)\d{2}[a-z]?\)", text))
    if (len(years) >= 4 and len(text) <= 240 * len(years)
            and years[0].start() <= 240 and len(text) - years[-1].end() <= 240):
        pages = sum(
            bool(re.search(r"\d+\s*[-–—]\s*\d+[.,;]?(?:\s|$)",
                           text[year.end():following]))
            for year, following in zip(years, [y.start() for y in years[1:]] + [len(text)])
        )
        if pages >= 3 and pages * 2 >= len(years):
            return True
    entries = re.split(
        r"(?:^|(?<=[.;])\s+|\n\s*)(?=[A-Z][\w'-]+,\s+(?:[A-Z]\.\s*){1,4}"
        r"\(?(?:19|20)\d{2}[a-z]?\)?[.,])",
        text.strip(),
    )
    if len(entries) < 4 or entries[0].strip():
        return False
    return all(re.search(
        r"(?:\b\d{1,5}\s*[-–—]\s*\d{1,5}|10\.\d{4,9}/\S+)[.,;]?$", entry.strip()
    ) for entry in entries[1:])


def select_passages(hits, citations, navigation):
    """Spend adaptive reading slots on distinct text, retaining exclusion evidence."""
    def normalized(text):
        return " ".join(text.split()).casefold()

    seen = {normalized(c["text"]): c["object_id"] for c in citations}
    support, excluded, duplicates = [], [], []
    for hit in hits:
        key = str(hit["object_id"])
        text = hit["text"]
        if not text.strip() or navigation(text) or _reference_list(text):
            excluded.append(key)
        elif seen.setdefault(normalized(text), key) != key:
            duplicates.append(key)
        else:
            support.append(hit)
    return support, {
        "passage_selection_policy": "adaptive-distinct-passages-v3",
        "eligible_passages": len(support),
        "navigation_only_object_ids": excluded,
        "duplicate_passage_object_ids": duplicates,
    }


def start_investigation(context, *, gap_driven=False):
    citations = context["research_intelligence"]["citations"]
    nominations = {}
    if gap_driven and "statistical" in context["method_design_policy"]["discovery_programs"]:
        for screen in context.get("native_signal_surveillance", {}).get("screens", []):
            if screen.get("final_oos_opened") is not False:
                continue
            for trial in screen["trials"]:
                if trial.get("question_candidate") is True and trial.get("trial_digest"):
                    binding = {"receipt_digest": screen["receipt_digest"],
                               "trial_digest": trial["trial_digest"]}
                    nominations[digest_document(binding)] = binding
    return {
        **({"nominations": nominations} if gap_driven else {}),
        **({"disposition_version": 1, "query_policy": "concepts-v1", "missing_input_policy": "purpose-v1"}
           if gap_driven and required(context) else {}),
        "step": GAP_STEPS[0] if gap_driven else STEPS[0],
        "reading_policy": "gap-claims-v2" if gap_driven else "grounded-roles-v1",
        "queries": [],
        "windows": {f"W{i}": [c["object_id"]] for i, c in enumerate(citations, 1)},
    }


class EvidenceUnavailable(ValueError):
    """Operational failure, not a scientific abstention."""


def verify_reading(state, ri, brief):
    from app.contracts.discovery_delivery import reading_repairs

    try:
        repairs = reading_repairs(state, ri, brief)
    except ValueError as exc:
        raise EvidenceUnavailable(str(exc)) from exc
    proof = {"windows": state["windows"], "samples": brief["reading_samples"]}
    if repairs:
        proof["repairs"] = repairs
    return digest_document(proof)


def advance(context, current, brief, search, navigation, task_id):
    """One checkpoint per intelligence task. Only the controller appends evidence."""
    from copy import deepcopy

    state = current["investigation_round"]
    policy = context.get("investigation_round", {}).get("reading_policy")
    gap = policy == "gap-claims-v2"
    version = context.get("investigation_round", {}).get("disposition_version")
    if state.get("query_policy") != context["investigation_round"].get("query_policy"):
        raise ValueError("changed investigation query policy")
    inputs = context["investigation_round"].get("missing_input_policy")
    if state.get("missing_input_policy") != inputs or (inputs is not None and (
            inputs != "purpose-v1" or version != 1)):
        raise ValueError("invalid disposition policy for missing inputs")
    if state.get("disposition_version") != version or (
        version is not None and (version != 1 or not gap or not required(context))
    ):
        raise ValueError("invalid disposition policy")
    steps = GAP_STEPS if gap else STEPS
    if state.get("reading_policy") != policy or not (gap or policy in (None, "grounded-roles-v1")):
        raise ValueError("invalid reading policy")
    if context.get("external_session") != current.get("external_session"):
        raise ValueError("changed external session")
    queries = state["queries"]
    if len(queries) >= len(steps) or state["step"] != steps[len(queries)]:
        raise ValueError("invalid investigation sequence")
    ri = current["research_intelligence"]
    original = context["research_intelligence"]
    seeds = original["citations"]
    if gap or context.get("external_session"):
        expected = [c["object_id"] for c in seeds] + [
            oid for query in queries for oid in query["new_objects"]
        ]
        if (
            [c["object_id"] for c in ri["citations"]] != expected
            or state["windows"] != {f"W{i}": [oid] for i, oid in enumerate(expected, 1)}
            or [q["purpose"] for q in queries] != list(steps[: len(queries)])
        ):
            raise ValueError("external checkpoint evidence mismatch")
        if gap and queries and queries[-1]["evidence_digest"] != digest_document(ri["citations"]):
            raise ValueError("changed checkpoint passages")
    if ri["digest"] != original["digest"] or ri["citations"][: len(seeds)] != seeds:
        raise ValueError("changed seed evidence")
    reading_digest = verify_reading(state, ri, brief)
    program = brief.get("investigation_program")
    if (
        program not in context["method_design_policy"]["discovery_programs"]
        or state.get("program", program) != program
    ):
        raise ValueError("invalid investigation program")
    if state["step"] == "assessment":
        assessment = brief.get("assessment")
        summary = qualify(program, state["windows"], assessment)
        if policy:
            texts = {c["object_id"]: c["text"] for c in ri["citations"]}
            summary["reading_policy"] = policy
            summary["passage_analysis"] = ground_assessment(
                assessment, brief.get("passage_analysis"),
                {label: texts[oid] for label, (oid,) in state["windows"].items()},
            )
            if gap:
                map_claims(summary, brief.get("claims"), {
                    label: texts[oid] for label, (oid,) in state["windows"].items()
                }, classified=version == 1)
                nominations = context["investigation_round"]["nominations"]
                nomination = brief.get("nomination", "none")
                if nomination != "none":
                    if program != "statistical" or nomination not in nominations:
                        raise ValueError("unbound empirical nomination")
                    summary["empirical_origin"] = nominations[nomination]
                    if summary["research_track"] in {"exploratory_lead", "partial_support"}:
                        summary["research_track"] = "empirical_exploratory"
                if version == 1:
                    apply_disposition(summary, brief.get("disposition"), missing_input_policy=inputs)
        receipt = {
            "source_context_digest": digest_document(context),
            "queries": queries,
            "assessment_task": str(task_id),
            "reading_digest": reading_digest,
            "assessment": assessment,
            "summary": summary,
            "window_objects": state["windows"],
            "citations": ri["citations"][len(seeds) :],
        }
        return None, {**receipt, "receipt_digest": digest_document(receipt)}

    from app.contracts.discovery_delivery import investigation_query
    query = investigation_query(state, brief)
    if not isinstance(query, str) or not query.strip():
        raise EvidenceUnavailable("no_research_query")
    if not 3 <= len(query.strip()) <= 200:
        raise ValueError("invalid investigation query")
    query = query.strip()
    if re.search(
        r"^defer(?:red|ral)?\b|\b(evidence (?:unread|unavailable)|unable to (?:read|access)|"
        r"pending access|cannot (?:read|access)|supplied (?:evidence|mechanisms)|"
        r"read.only tool|manifest (?:access|unreachable))\b",
        query,
        re.I,
    ):
        raise EvidenceUnavailable("non_scientific_query")
    if any(item["query"].casefold() == query.casefold() for item in queries):
        raise ValueError("repeated investigation query")
    plan = {}
    if gap:
        plan = GapPlan.model_validate(brief.get("gap_plan")).model_dump()
        if queries and not queries[-1]["new_objects"] and all(
            plan[k] == queries[-1]["plan"][k] for k in ("target", "strategy")
        ):
            raise ValueError("failed search requires a different strategy or target")
        if len(queries) == 2 and not any(
            p["target"] in {"counterevidence", "rival"} for p in
            [q["plan"] for q in queries] + [plan]
        ):
            raise ValueError("missing counter-search")
    limit = 18 if gap else 6
    result = search(HybridRetrievalRequest(query=query, limit=limit))
    if result["corpus_digest"] != ri["digest"] or result.get("stale"):
        raise ValueError("investigation corpus changed")
    following = deepcopy(current)
    state = following["investigation_round"]
    citations = following["research_intelligence"]["citations"]
    selected = []
    known = {c["object_id"]: c["content_digest"] for c in citations}
    hits = [] if result["abstained"] else result["hits"]
    if gap and len(hits) > limit:
        raise ValueError("search response exceeded budget")
    for hit in hits:
        key = str(hit["object_id"])
        if key in known and known[key] != hit["citation"]["content_digest"]:
            raise ValueError("conflicting evidence digest")
    support, selection = select_passages(hits, citations, navigation)
    for hit in support:
        key = str(hit["object_id"])
        ref = hit["citation"]
        if key in known:
            continue
        citations.append(
            {
                "object_id": key,
                "content_digest": ref["content_digest"],
                "coordinates": ref["coordinates"],
                "text": hit["text"],
                "confidence": hit["confidence"],
                "retrieved_for": [query],
            }
        )
        state["windows"][f"W{len(citations)}"] = [key]
        selected.append(key)
        known[key] = ref["content_digest"]
        if not gap or len(selected) == 2:
            break
    state["queries"].append(
        {
            "query": query,
            "purpose": state["step"],
            "task_id": str(task_id),
            "new_objects": selected,
            **({"search_concepts": brief["search_concepts"],
                "query_policy": state["query_policy"],
                "search_outcome": "new_passages" if selected else
                    "retriever_abstained" if result["abstained"] else
                    "no_eligible_passages" if hits else "no_hits"}
               if state.get("query_policy") == "concepts-v1" else {}),
            **({"plan": plan, "returned": len(hits),
                "evidence_digest": digest_document(citations)} if gap else {}),
            **selection,
            "brief_digest": digest_document(brief),
            "reading_digest": reading_digest,
        }
    )
    state.update(step=steps[len(queries) + 1], program=program)
    if gap or "external_session" in context:
        state["previous_findings"] = {
            key: brief.get(key, [])
            for key in ("mechanisms", "contradictions", "evidence_pairs")
        }
    return following, None


def replay_investigation(db, mandate, navigation_only):
    packet = Investigation.model_validate(mandate.specification["investigation"])
    summary = qualify(packet.program, packet.windows, packet.assessment)
    response = {
        "digest": packet.corpus,
        "abstained": True,
        "citations": [],
        "query_receipts": [],
        "investigation": {**summary, "trace_digest": packet.trace_digest},
    }
    state, corpus, stale = projection_status(db)
    if (
        stale
        or packet.question != mandate.objective
        or (corpus, state.source_epoch) != (packet.corpus, packet.epoch)
    ):
        return {
            **response,
            "error": "Investigation requires fresh objective and corpus bindings.",
        }
    if summary["status"] == "insufficient":
        return {**response, "error": "No mechanism evidence in approved investigation."}
    access = EvidenceAccessContext(
        "irb-offline", frozenset({"systematic-research"}), "internal"
    )
    citations = {}
    mapping = {}
    try:
        for key, refs in packet.windows.items():
            artifacts = set()
            mapping[key] = []
            for ref in refs:
                obj = get_evidence_object(db, UUID(ref.object), access, audit=False)
                body = obj.payload or {}
                if (
                    obj.content_digest != ref.digest
                    or obj.object_type != "scientific_object"
                    or body.get("scientific_type") not in ("paragraph", "section")
                    or not body.get("content_text")
                    or not body.get("artifact_object_id")
                    or not body.get("coordinates")
                ):
                    raise ValueError("invalid reference")
                artifacts.add(body["artifact_object_id"])
                if body["scientific_type"] == "section" or navigation_only(
                    body["content_text"]
                ):
                    continue
                mapping[key].append(ref.object)
                citations[ref.object] = {
                    "object_id": ref.object,
                    "content_digest": ref.digest,
                    "coordinates": body["coordinates"],
                    "text": body["content_text"],
                    "retrieved_for": [packet.question],
                }
            if len(artifacts) != 1:
                return {**response, "error": "Cross-document investigation window."}
            if not mapping[key] and any(
                key in ids for ids in summary["roles"].values()
            ):
                return {**response, "error": "Claimed support is navigation only."}
    except (HTTPException, ValueError):
        return {
            **response,
            "error": "Investigation evidence unavailable; revalidate source bindings.",
        }
    response["investigation"]["window_objects"] = mapping
    return {**response, "abstained": False, "citations": list(citations.values())}
