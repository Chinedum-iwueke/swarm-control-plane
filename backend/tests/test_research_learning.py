from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.services import alpha_publication as publication
from app.services import research_learning as learning
from fastapi import HTTPException


def test_reminder_followup_excludes_siblings_and_unrelated_checks():
    db = MagicMock()
    source = dict(source_candidate_id=str(uuid4()), source_candidate_digest="1"*64,
                  discovery_candidate_id=str(uuid4()), discovery_candidate_digest="2"*64)
    check = "verify_field_availability"
    record = dict(record_digest="3"*64, reminder_lineage=[dict(check=check, operator_report_digest="4"*64)],
                  contrast={"reminder_use": {check: {"decision": "unresolved"}}})
    db.get.return_value = NS(candidate_digest="2"*64,
        document={"scientific_design_evidence": {"discovery_reasoning": record}})
    payload = dict(source, discovery_check=check)
    events = [NS(event_digest="5"*64, payload=payload),
              NS(event_digest="6"*64, payload=dict(payload, source_candidate_id=str(uuid4()))),
              NS(event_digest="7"*64, payload=dict(payload, discovery_check="verify_delivery_capacity"))]
    result = learning._reminder_followup(db, [source], events)
    assert result["assessments_with_repeat_reports"] == 1
    assert result["assessments"][0]["same_check_reports"] == ["5"*64]
    db.get.return_value.candidate_digest = "8"*64
    assert not learning._reminder_followup(db, [source], events)["assessments"]


def test_recall_does_not_credit_an_undelivered_or_duplicate_result():
    lesson = {"lesson_digest": "a" * 64}
    context = {"recent_research_memory": {"verified_publications": [lesson]}}
    row = {
        **lesson,
        "decision": "distinguish",
        "reason": "Different observation clock and universe.",
    }
    brief = {"prior_result_assessments": [row]}
    learning.validate_recall({}, {})
    learning.validate_recall(context, brief)
    for pool, output in [
        ({}, brief),
        (context, {}),
        (context, {"prior_result_assessments": [row, row]}),
    ]:
        with pytest.raises(ValueError):
            learning.validate_recall(pool, output)


def test_interventions_are_idempotent_scoped_and_non_authorizing():
    db = MagicMock()
    source = {"source_candidate_id": str(uuid4()), "source_candidate_digest": "1" * 64}
    campaign = NS(
        id=uuid4(), campaign_digest="a" * 64, specification={"research_queue": [source]}
    )
    report = learning.Intervention(
        **source,
        expected_campaign_digest=campaign.campaign_digest,
        intervention_id=uuid4(),
        kind="manual_reconciliation",
        stage="publication",
        reason="Connection interrupted",
        change="Replayed the committed receipt",
        before_digest="a" * 64,
        after_digest="b" * 64,
        operator_seconds=92,
    )
    db.scalar.return_value = None
    event = learning.record_intervention(db, campaign, report)
    db.scalar.return_value = event
    assert learning.record_intervention(db, campaign, report) is event
    db.add.assert_called_once()
    for change in ({"operator_seconds": 1}, {"source_candidate_id": uuid4()}):
        with pytest.raises(HTTPException):
            learning.record_intervention(db, campaign, report.model_copy(update=change))
    db.scalars.return_value.all.side_effect = [[event], [], [], [], [], []]
    ledger = learning.campaign_ledger(db, campaign)
    assert (
        ledger["assistance"] == "reported" and ledger["operator_seconds_reported"] == 92
    )
    assert not ledger["execution_authority"]
    assert learning.campaign_ledger(db, campaign)["assistance"] == "unverified"


@pytest.mark.parametrize(
    "interrupt", ["projection", "memory", "memory_confirmed", "complete"]
)
def test_resume_after_committed_step_and_lost_ack(monkeypatch, interrupt):
    db = MagicMock()
    db.get.return_value = NS(
        epoch=7, source_epoch=7, manifest_digest="a" * 64, corpus_digest="b" * 64
    )
    item = NS(
        id=uuid4(),
        state="awaiting_projections",
        projection_receipt={},
        memory_receipt={},
        bundle_digest="c" * 64,
    )
    bridge = NS(
        id=uuid4(),
        state="published",
        receipts={"published": {"publication_id": str(item.id)}},
    )
    envelope = {
        "memory_receipt": {
            "schema_version": "bulletproof-memory-publication-receipt-v1.0.0",
            "bundle_digest": item.bundle_digest,
            "memory_database_digest": "d" * 64,
            "publication_key": "run-1",
            "disposition": "created",
        }
    }
    steps = []

    def committed(stage):
        steps.append(stage)
        if stage == interrupt:
            raise TimeoutError("lost response after commit")

    def projection(db, key, receipt):
        assert key == item.id
        item.projection_receipt = receipt.model_dump(mode="json")
        item.state = "awaiting_memory"
        committed("projection")
        return item

    def memory(db, key, receipt):
        assert key == item.id and item.projection_receipt
        item.memory_receipt = receipt.model_dump(mode="json")
        item.state = "complete"
        committed("memory")
        return item

    def advance(db, key, request):
        assert key == bridge.id and bridge.state == request.expected_state
        bridge.state = request.next_state
        bridge.receipts[bridge.state] = request.receipt
        committed(bridge.state)
        return bridge

    monkeypatch.setattr(publication, "record_projection_receipt", projection)
    monkeypatch.setattr(publication, "record_memory_receipt", memory)
    monkeypatch.setattr(publication, "advance_bridge", advance)
    with pytest.raises(TimeoutError):
        publication._finish_publication(db, item, bridge, envelope)
    for _ in range(2):
        publication._finish_publication(db, item, bridge, envelope)
    assert item.state == bridge.state == "complete"
    assert steps == ["projection", "memory", "memory_confirmed", "complete"]
    changed = deepcopy(envelope)
    changed["memory_receipt"]["publication_key"] = "another"
    with pytest.raises(HTTPException):
        publication._finish_publication(db, item, bridge, changed)
    bridge.receipts["complete"]["publication_id"] = str(uuid4())
    with pytest.raises(HTTPException):
        publication._finish_publication(db, item, bridge, envelope)
