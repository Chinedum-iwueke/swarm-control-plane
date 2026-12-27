from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.alpha_discovery import ExternalSeed
from app.services.external_research import classify, external_context
from app.services.discovery_investigation import advance
from app.services import alpha_discovery

NOW = datetime.now(UTC)


def test_funnel_rechecks_version_and_latest_decision():
    item = NS(
        publication_status="published",
        published_at=NOW,
        assessment={"quality": 1},
        routing={"proposed_question": "Why?"},
        content_digest="a",
    )
    source = NS(is_enabled=True)

    def reason(event=None, current=True):
        return classify(item, source, current, event, True, NOW)

    assert reason() == "awaiting_founder_review"
    event = NS(
        decision="propose_question",
        proposal=dict(
            publication_digest="b", execution_authority=False, proposed_question="Why?"
        ),
    )
    assert reason(event) == "invalid_nomination"
    event.proposal["publication_digest"] = "a"
    assert reason(event) == "nominated"
    assert reason(event, False) == "superseded"
    event.decision = "monitor"
    assert reason(event) == "monitor"
    item.publication_status = "retracted"
    assert reason(event) == "retracted"


def test_no_public_topic_impersonates_nomination():
    with pytest.raises(ValidationError):
        ExternalSeed(kind="public_topic", publication_id=uuid4())
    with pytest.raises(ValidationError):
        ExternalSeed(kind="nomination")
    mandate = NS(
        objective="objective",
        specification={
            "external_seed": {
                "kind": "nomination",
                "publication_id": str(uuid4()),
                "approval_digest": "a" * 64,
            }
        },
    )
    with pytest.raises(HTTPException):
        external_context(NS(execute=lambda _: NS(first=lambda: None)), mandate, {}, NOW)


def test_external_session_resume_preserves_reads_and_budget(monkeypatch):
    mandate = NS(
        id=uuid4(),
        objective="public research topic",
        specification={
            "external_seed": {"kind": "public_topic"},
            "investigation_mode": "adaptive_v1",
        },
        cycle_count=0,
        valid_from=NOW,
        valid_until=NOW + timedelta(hours=1),
        status="active",
        mandate_digest="a" * 64,
    )
    context = {
        "data_availability": {},
        "research_intelligence": {
            "citations": [
                {
                    "object_id": "one",
                    "content_digest": "x",
                    "text": "a competing explanation",
                }
            ],
            "digest": "b" * 64,
        },
        "method_design_policy": {"discovery_programs": ["literature", "external"]},
    }
    calls = []
    db = NS(scalar=lambda _: mandate, add=lambda _: None, flush=lambda: None)
    monkeypatch.setattr(alpha_discovery, "_bounded_context", lambda *_: context)
    monkeypatch.setattr(alpha_discovery, "_event", lambda *_: None)
    monkeypatch.setattr(
        alpha_discovery, "_task", lambda *args: calls.append(args) or NS(id=uuid4())
    )
    cycle = alpha_discovery._new_cycle(db, mandate)
    assert cycle.context["method_design_policy"]["discovery_programs"] == ["external"]
    assert len(calls) == 1
    stale = NS(**{**vars(mandate), "cycle_count": 0})
    assert alpha_discovery._new_cycle(db, stale) is None
    assert len(calls) == 1

    def search(request):
        calls.append(request.query)
        return {"hits": [], "abstained": True, "corpus_digest": "b" * 64}

    current = cycle.context
    for query in ("competing explanation", "falsification evidence"):
        current, _ = advance(
            cycle.context,
            current,
            {
                "investigation_program": "external",
                "investigation_query": query,
                "evidence_access": "read",
                "reading_samples": {"W1": "a competing explanation"},
            },
            search,
            None,
            uuid4(),
        )
    assert calls[1:] == ["competing explanation", "falsification evidence"]
    assert current["investigation_round"]["step"] == "assessment"
    current["investigation_round"]["windows"].clear()
    with pytest.raises(ValueError, match="checkpoint"):
        advance(cycle.context, current, {}, search, None, uuid4())
    assert len(calls) == 3
