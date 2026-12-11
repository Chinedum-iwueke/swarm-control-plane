from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.services.cognitive_activity import bounds, measurements, read_cognition
from app.services.evidence import EvidenceAccessContext
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)
ACCESS = EvidenceAccessContext(
    actor="test", projects=frozenset({"allowed"}), max_access_class="protected"
)


def compiled(query):
    return str(
        query.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


@pytest.mark.parametrize(
    "window,seconds",
    [("current", 900), ("1h", 3600), ("1d", 86400), ("7d", 604800), ("30d", 2592000)],
)
def test_windows(window, seconds):
    a, b = bounds(window, now=NOW)
    assert b == NOW and (b - a).total_seconds() == seconds


def test_invalid_or_expired_as_of():
    for stamp in (
        NOW.replace(tzinfo=None),
        NOW + timedelta(minutes=1),
        NOW - timedelta(days=2),
    ):
        with pytest.raises(HTTPException):
            bounds("1d", stamp, NOW)


def test_current_requires_live_lease_and_fresh_execution_not_status_alone():
    start, end = bounds("current", now=NOW)
    specs = measurements(ACCESS, "current", start, end)
    query = compiled(specs["synthesis"]["query"])
    assert "lease_expires_at >" in query
    assert "last_execution_heartbeat_at >=" in query
    assert "last_execution_heartbeat_at <=" in query
    assert "intelligence" in query and "allowed" in query
    assert len([m for m in specs.values() if m["section"] == "activity"]) == 13
    assert "alpha_method_design" in compiled(specs["method_design"]["query"])
    assert "representation" in compiled(specs["representation"]["query"])
    assert specs["reuse"]["query"] is not None
    assert specs["experiments"]["query"] is None


def test_historical_is_task_creation_not_active_or_completed_claim():
    start, end = bounds("7d", now=NOW)
    spec = measurements(ACCESS, "7d", start, end)["synthesis"]
    assert spec["unit"] == "tasks created"
    assert "lease_expires_at" not in compiled(spec["query"])


def test_canonical_and_relationships_recheck_visibility_and_never_select_payload():
    start, end = bounds("1d", now=NOW)
    specs = measurements(ACCESS, "1d", start, end)
    for key in [
        "sources",
        "claims",
        "methods",
        "hypotheses",
        "negative",
        "beliefs",
        "contradictions",
    ]:
        query = compiled(specs[key]["query"])
        assert "'public', 'internal'" in query and "'protected'" not in query
        assert "'allowed'" in query and "'deleted'" in query
        assert "canonical_evidence_objects.id NOT IN" in query
    query = compiled(specs["contradictions"]["query"])
    assert (
        "= canonical_evidence_edges.subject_id" in query
        and "= canonical_evidence_edges.object_id" in query
        and "= canonical_evidence_edges.provenance_object_id" in query
    )
    assert "valid_until" in query
    assert "payload" not in compiled(specs["sources"]["query"])


def test_drilldown_and_count_use_same_query_and_bounded_page():
    db = MagicMock()
    db.scalar.return_value = 30
    identity = uuid4()
    db.execute.return_value.mappings.return_value.all.return_value = [
        {
            "id": identity,
            "object_id": identity,
            "kind": "evidence",
            "label": "New sources acquired",
            "occurred_at": NOW,
        }
    ]
    out = read_cognition(db, ACCESS, window="1d", metric="sources", now=NOW)
    m = out["measurements"][0]
    assert m["count"] == 30 and m["next_offset"] == 1
    assert m["records"][0]["id"] == str(identity)
    count_sql = compiled(db.scalar.call_args.args[0])
    page_sql = compiled(db.execute.call_args.args[0])
    for term in [
        "'source'",
        "'allowed'",
        "'deleted'",
        "canonical_evidence_objects.id NOT IN",
    ]:
        assert term in count_sql and term in page_sql
    assert "LIMIT 25" in page_sql


def test_unavailable_is_null_not_zero_and_invalid_metric_rejected():
    db = MagicMock()
    out = read_cognition(db, ACCESS, metric="experiments", now=NOW)
    assert out["measurements"][0]["count"] is None
    db.scalar.assert_not_called()
    db.execute.assert_not_called()
    with pytest.raises(HTTPException):
        read_cognition(db, ACCESS, metric="arbitrary", now=NOW)


def test_query_budget_failure_is_unavailable_not_zero_and_other_errors_propagate():
    from sqlalchemy.exc import DBAPIError

    class Cancelled(Exception):
        sqlstate = "57014"

    db = MagicMock()
    db.scalar.side_effect = DBAPIError("select", {}, Cancelled(), False)
    result = read_cognition(db, ACCESS, metric="sources", now=NOW)
    metric = result["measurements"][0]
    assert metric["count"] is None and not metric["available"]
    assert "read budget" in metric["note"]
    assert metric["records"] == []
    db.scalar.side_effect = DBAPIError("select", {}, RuntimeError(), False)
    with pytest.raises(DBAPIError):
        read_cognition(db, ACCESS, metric="sources", now=NOW)
