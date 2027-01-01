from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services.campaign_loop import ledger_page
from app.services.graph import digest_document


def entry(campaign, sequence, previous=None, kind="campaign_registered", **payload):
    record = {
        "campaign_id": str(campaign),
        "sequence": sequence,
        "previous_digest": previous,
        "actor": "private actor",
        "event_type": kind,
        "payload": payload,
    }
    return SimpleNamespace(
        **{**record, "campaign_id": campaign},
        id=9007199254740993 + sequence,
        created_at=datetime.now(UTC),
        event_digest=digest_document(record),
    )


def test_unknown_record_cannot_claim_movement_or_expose_payload():
    campaign = uuid4()
    first = entry(campaign, 1, kind="private event", text="private text")
    page = ledger_page([first], campaign)
    assert page[0]["category"] == "other"
    assert page[0]["id"] == "9007199254740994"
    assert "private" not in str(page)


def test_ledger_fails_closed_on_missing_previous_or_wrong_identity():
    campaign = uuid4()
    first = entry(campaign, 1)
    second = entry(campaign, 2, first.event_digest, "strategy_correction_created")
    for rows in (
        [second],
        [second, entry(uuid4(), 1)],
        [entry(campaign, 3, first.event_digest), first],
    ):
        with pytest.raises(HTTPException) as failure:
            ledger_page(rows, campaign)
        assert failure.value.status_code == 409


@pytest.mark.parametrize(
    "outcome", ["candidate", "negative", "positive", "invalid", "failed", "deferred"]
)
def test_research_outcome_requires_recorded_attempt(outcome):
    c = uuid4()
    record = entry(
        c,
        1,
        kind="attempt_retained",
        outcome=outcome,
        attempt_id=str(uuid4()),
        attempt_digest="b" * 64,
    )
    assert ledger_page([record], c)[0]["outcome"] == outcome
    with pytest.raises(HTTPException):
        ledger_page([entry(c, 1, kind="attempt_retained", outcome=outcome)], c)
