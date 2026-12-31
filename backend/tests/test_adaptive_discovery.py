from types import SimpleNamespace as NS
from datetime import timedelta
from uuid import uuid4

import pytest

from app.schemas.alpha_discovery import AlphaResearchMandateCreate
from app.services import alpha_discovery as service
from app.services.alpha_method_evidence import method_evidence_context
from app.contracts.discovery_reasoning import PROGRAMS


def test_recover_exact_controller_checkpoint_once(monkeypatch):
    mandate = NS(id=uuid4(), mandate_digest="a"*64)
    cycle = NS(id=uuid4(), phase="intelligence_synthesis", campaign_id=None,
               intelligence_task_id=uuid4(), hypothesis_task_id=None, status="needs_attention")
    context = {"investigation_round": {"windows": {"W1": ["e"]}},
               "research_intelligence": {"citations": [{"object_id": "e", "text": "chang-\ning market conditions"}]}}
    brief = {"evidence_access": "read", "reading_samples": {"W1": "changing market conditions"}}
    task = NS(id=cycle.intelligence_task_id, status="succeeded", input_contract={
        "cycle_id": str(cycle.id), "mandate_id": str(mandate.id), "stage": "intelligence",
        "mandate_digest": mandate.mandate_digest, "context": context},
        result={"summary": {"alpha_discovery_output": {"research_brief": brief}}})
    event = NS(event_type="discovery_evidence_access_blocked", event_digest="d"*64,
               payload={"task_id": str(task.id), "reason": "unverified_reading_sample",
                        "search_dispatched": False})
    db = NS(get=lambda *_: task, scalar=lambda _: event)
    recorded = []
    monkeypatch.setattr(service, "_event", lambda *args: recorded.append(args[3]))
    monkeypatch.setattr(service, "_discovery_creation_paused", lambda _: True)
    recover = service._recover_reading_checkpoint
    assert not recover(db, mandate, cycle)
    monkeypatch.setattr(service, "_discovery_creation_paused", lambda _: False)
    event.payload["search_dispatched"] = True
    assert not recover(db, mandate, cycle)
    event.payload["search_dispatched"] = False
    assert recover(db, mandate, cycle)
    assert cycle.status == "running" and recorded[0]["model_calls"] == 0
    assert recorded[0]["repairs"]["W1"]["rule"] == "ascii-line-wrap-v1"
    event.event_type = "discovery_reading_checkpoint_recovered"
    assert not recover(db, mandate, cycle) and len(recorded) == 1


def test_reference_density_allows_clipped_borders_but_not_cited_argument():
    from app.services.discovery_investigation import _reference_list

    records = "".join(
        f"Farrell, A.B., & Pérez, C. ({year}). A long title concerning\n"
        "the measurement of financial time series. Journal of Finance\n"
        "12(3): 201-219.\n"
        for year in range(2001, 2006)
    )
    assert _reference_list("Publisher copyright 2008\n" + records + "Chen, Y. (2009). A")
    assert not _reference_list(records.replace("12(3): 201-219.", "We dispute this conclusion."))
    assert not _reference_list("Results differ for the following reasons. " * 12 + records)
    assert not _reference_list(records + "We report these additional findings. " * 14)


@pytest.mark.parametrize("program", PROGRAMS)
def test_grounded_receipt_across_programs(program):
    from copy import deepcopy

    inv = service.investigation
    citation = {"object_id": str(uuid4()), "text": "We observed lower spreads after announcements."}
    context = {"research_intelligence": {"citations": [citation], "digest": "a"*64},
               "method_design_policy": {"discovery_programs": [program]}}
    context["investigation_round"] = inv.start_investigation(context)
    current = deepcopy(context)
    current["investigation_round"].update(step="assessment", program=program,
        queries=[{"purpose": "rival"}, {"purpose": "falsification"}])
    brief = {"evidence_access": "read", "investigation_program": program,
             "reading_samples": {"W1": "We observed lower"},
             "assessment": {"windows": {"W1": {"grade": "direct", "basis": "Reported spread behaviour"}},
                            "mechanism": ["W1"], "rival": [], "discriminator": [],
                            "limitation": "No independent test."},
             "passage_analysis": {"W1": {"kind": "finding", "transfer_limit": "Different universe.",
                 "supports": [{"role": "mechanism", "quote": "lower spreads after announcements",
                               "inference": "Spread compression could reduce execution costs."}]}}}

    def assess(data):
        return inv.advance(context, current, data, None, None, uuid4())[1]

    receipt = assess(brief)
    assert receipt["summary"]["status"] == "partial"
    assert receipt["summary"]["missing"] == ["rival", "discriminator"]
    assert not receipt["summary"]["scientific_approval"]
    for kind in ("proxy", "navigation", "unrelated", "mention"):
        invalid = deepcopy(brief)
        invalid["passage_analysis"]["W1"]["kind"] = kind
        with pytest.raises(ValueError, match="support"):
            assess(invalid)
    for key, value in (("quote", "an invented empirical statement"), ("role", "rival")):
        invalid = deepcopy(brief)
        invalid["passage_analysis"]["W1"]["supports"][0][key] = value
        with pytest.raises(ValueError, match="passage"):
            assess(invalid)
    current["investigation_round"].pop("reading_policy")
    with pytest.raises(ValueError, match="reading policy"):
        assess(brief)
    context["investigation_round"].pop("reading_policy")
    brief.pop("passage_analysis")
    assert "passage_analysis" not in assess(brief)["summary"]


@pytest.mark.parametrize("separator", [" ", "\n"])
def test_adaptive_passage_selection(monkeypatch, separator):
    from unittest.mock import MagicMock

    references = separator.join([
        "Farrell, A. (2004). Market motion. Journal of Finance 10, 11-21.",
        "Chen, B. (2007). Trading time. Finance Review 12, 22-31.",
        "Miller, C. (2009). Volume. Journal of Markets 14, 25-39.",
    ])
    discussion = (
        "We compare changes after removing the seasonal component. "
        "Farrell, A. (2004) and Chen, B. (2007) disagree with Miller, C. (2009)."
    )

    def hit(text):
        return {"object_id": uuid4(), "text": text, "confidence": 0.8,
                "citation": {"content_digest": "b" * 64, "coordinates": {}}}

    bibliography, first, duplicate, rival = map(hit, [
        references, discussion, discussion.replace(" ", "  "),
        "Persistence can instead arise from clustered shocks.",
    ])
    result = {"corpus_digest": "c" * 64, "abstained": False, "confidence": 0.8,
              "hits": [bibliography, first, duplicate, rival]}
    monkeypatch.setattr(service, "hybrid_search", lambda *args: result)
    monkeypatch.setattr(service, "_discovery_retrieval_recovery", lambda *_: {})
    monkeypatch.setattr(service, "_discovery_queries", lambda *a, **k: ["market activity"])
    corpus = service._discovery_corpus(MagicMock(), NS(specification={"investigation_mode": "adaptive_v1"}))
    assert [c["text"] for c in corpus["citations"]] == [discussion, rival["text"]]
    receipt = corpus["query_receipts"][0]
    assert receipt["navigation_only_object_ids"] == [str(bibliography["object_id"])]
    assert receipt["duplicate_passage_object_ids"] == [str(duplicate["object_id"])]

    corpus["citations"] = corpus["citations"][:1]
    context = {"research_intelligence": corpus,
               "method_design_policy": {"discovery_programs": ["external"]}}
    context["investigation_round"] = service.investigation.start_investigation(context)
    current = context
    brief = {"evidence_access": "read", "reading_samples": {"W1": "We compare changes"},
             "investigation_program": "external", "investigation_query": "alternative mechanisms"}
    following, _ = service.investigation.advance(
        context, current, brief, lambda _: result, service._navigation_excerpt, uuid4()
    )
    assert following["research_intelligence"]["citations"][-1]["text"] == rival["text"]
    query = following["investigation_round"]["queries"][0]
    assert query["duplicate_passage_object_ids"] == receipt["duplicate_passage_object_ids"]
    assert query["navigation_only_object_ids"] == receipt["navigation_only_object_ids"]
    assert len(corpus["citations"]) == 1


@pytest.mark.parametrize(
    "result",
    [
        "direct",
        "duplicate",
        "none",
        "stale",
        "fixed",
        "legacy",
        "unread",
        "deferral",
        "invented",
        "last_unread",
    ],
)
def test_adaptive_discovery_reconciliation(monkeypatch, result):
    default = AlphaResearchMandateCreate.model_fields["investigation_mode"].default
    assert default == "adaptive_v1"
    spec = (
        {}
        if result == "legacy"
        else {"investigation_mode": "fixed" if result == "fixed" else default}
    )
    mandate = NS(
        id=uuid4(),
        mandate_digest="a" * 64,
        specification=spec,
        cycle_count=0,
        status="active",
        valid_until=service.now() + timedelta(hours=1),
    )
    seed = {
        "object_id": str(uuid4()),
        "content_digest": "b" * 64,
        "text": "market seasonality matters",
    }
    context = {
        "research_intelligence": {"citations": [seed], "digest": "c" * 64},
        "method_design_policy": {"discovery_programs": ["external", "literature"]},
    }
    tasks = {}

    def task(db, mandate, cycle, stage, context, **kwargs):
        item = NS(
            id=uuid4(),
            status="queued",
            input_contract={
                "context": context,
                "cycle_id": str(cycle.id),
                "stage": stage,
                "mandate_digest": mandate.mandate_digest,
            },
        )
        tasks[item.id] = item
        return item

    def search(db, request, access, **kwargs):
        assert result not in ("unread", "deferral", "invented")
        assert access.max_access_class == "internal"
        assert access.projects == {"systematic-research"}
        return {
            "corpus_digest": "d" * 64 if result == "stale" else "c" * 64,
            "abstained": False,
            "hits": [
                {
                    "object_id": uuid4(),
                    "text": ("independent evidence" if result == "duplicate"
                             else f"independent evidence for {request.query}"),
                    "confidence": 0.8,
                    "citation": {
                        "content_digest": "e" * 64,
                        "coordinates": {"page": 1},
                    },
                }
            ],
        }

    for name in (
        "_event",
        "_recover_premature_cycle_completion",
        "_retire_superseded_discovery_stalls",
        "_reconcile_data_admissions",
        "_recover_resumed_stage",
        "_reconcile_campaign_cycles",
    ):
        monkeypatch.setattr(service, name, lambda *args: None)
    monkeypatch.setattr(service, "_question_pipeline_state", lambda *args: (0, 0))
    monkeypatch.setattr(service, "_task", task)
    monkeypatch.setattr(service, "hybrid_search", search)
    monkeypatch.setattr(service, "_navigation_excerpt", lambda _: False)
    db = NS(
        add=lambda cycle: setattr(cycle, "id", uuid4()),
        flush=lambda: None,
        scalar=lambda _: cycle,
        get=lambda _, key: tasks[key],
    )
    cycle = service._new_cycle(db, mandate, prepared_context=context)
    for i, query in enumerate(("alternative explanation", "falsification test", None)):
        current = tasks[cycle.intelligence_task_id]
        brief = {"investigation_program": "external"}
        brief["evidence_access"] = "read"
        brief["reading_samples"] = {
            f"W{j}": item["text"]
            for j, item in enumerate(
                current.input_contract["context"]["research_intelligence"]["citations"],
                1,
            )
        }
        if result == "invented":
            brief["reading_samples"]["W1"] = "not a supplied excerpt"
        if result == "unread" or (result == "last_unread" and i == 2):
            brief["evidence_access"] = "unavailable"
        if result == "deferral":
            query = "Deferred pending access to the supplied evidence and competing mechanism definitions."
        if query:
            brief["investigation_query"] = query
        else:
            brief["passage_analysis"] = {
                w: {"kind": "finding" if result == "direct" else "mention",
                    "transfer_limit": "No proof for this trading universe.",
                    "supports": [{"role": role, "quote": brief["reading_samples"][w],
                                  "inference": "Reported effect supports this comparison."}]
                    if result == "direct" else []}
                for w, role in zip(brief["reading_samples"], ("mechanism", "rival", "discriminator"))
            }
            brief["assessment"] = {
                "windows": {
                    w: {"grade": "none" if result == "duplicate" else result,
                        "basis": "documented finding"}
                    for w in brief["reading_samples"]
                },
                "mechanism": ["W1"] if result == "direct" else [],
                "rival": ["W2"] if result == "direct" else [],
                "discriminator": ["W3"] if result == "direct" else [],
                "limitation": "Proxy limitations remain.",
            }
        current.result = {
            "summary": {"alpha_discovery_output": {"research_brief": brief}}
        }
        current.status = "succeeded"
        service.reconcile_mandate(db, mandate)
        assert cycle.context["research_intelligence"]["citations"] == [seed]
        if result in ("unread", "deferral", "invented") or (
            result == "last_unread" and i == 2
        ):
            assert cycle.status == "needs_attention" and len(tasks) == i + 1
            assert cycle.next_action == "repair_discovery_evidence_access"
            assert not cycle.hypothesis_task_id
            service.reconcile_mandate(db, mandate)
            assert cycle.status == "needs_attention" and len(tasks) == i + 1
            return
        if result in ("fixed", "legacy"):
            assert cycle.hypothesis_task_id and len(tasks) == 2
            return
        if result == "stale":
            assert cycle.status == "needs_attention" and len(tasks) == 1
            return
        if i < 2:
            service.reconcile_mandate(db, mandate)
            assert len(tasks) == i + 2
    if result == "duplicate":
        assert set(brief["reading_samples"]) == {"W1", "W2"}
        assert current.input_contract["context"]["investigation_round"]["queries"][-1]["new_objects"] == []
    if result in ("none", "duplicate"):
        assert cycle.status == "rejected" and not cycle.hypothesis_task_id
        return
    service.reconcile_mandate(db, mandate)
    assert len(tasks) == 4
    downstream = tasks[cycle.hypothesis_task_id].input_contract["context"]
    assert len(downstream["research_intelligence"]["citations"]) == 3
    assert downstream["research_intelligence"]["investigation"]["passage_analysis"] == brief["passage_analysis"]
    assert downstream["method_design_policy"]["discovery_programs"] == ["external"]
    cycle.research_brief["investigation_handoff"]["summary"]["program"] = "literature"
    with pytest.raises(ValueError):
        method_evidence_context(cycle.context, cycle.research_brief)
