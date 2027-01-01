import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.services.evidence import EvidenceAccessContext
from app.services.knowledge_activity import (
    _cursor,
    _decode,
    project_event,
    read_activity,
    record_context,
    record_retrieval,
)

NOW = datetime(2026, 12, 11, tzinfo=UTC)
ACCESS = EvidenceAccessContext(
    actor="reader", projects=frozenset({"allowed"}), max_access_class="protected"
)


def pair(kind="created", **detail):
    obj = SimpleNamespace(id=uuid4(), object_type="claim", project="allowed")
    event = SimpleNamespace(
        id=uuid4(),
        object_id=obj.id,
        event_type=kind,
        created_at=NOW,
        detail=json.dumps(detail),
        actor="never expose this secret",
    )
    return event, obj


def test_cursor_round_trip_and_bounds():
    identity = uuid4()
    assert _decode(_cursor(NOW, identity), NOW) == (NOW, identity)
    for cursor in (
        "bad",
        _cursor(NOW - timedelta(days=8), identity),
        _cursor(NOW + timedelta(seconds=1), identity),
    ):
        with pytest.raises(HTTPException) as exc:
            _decode(cursor, NOW)
        assert exc.value.status_code == 422


def test_projection_allowlists_metadata_and_never_emits_text_or_query():
    event, obj = pair(
        "retrieval_returned",
        query="secret query",
        prompt="protected",
        channels=["vector", "secret"],
        agent_id="invalid",
    )
    result = project_event(event, obj, NOW)
    assert result["channels"] == ["vector"]
    assert result["agent_id"] is None
    assert result["kind"] == "evidence.retrieved"
    assert "secret" not in json.dumps(result)
    assert "protected" not in json.dumps(result)
    assert result["object_id"] == str(obj.id)


def test_retrieval_records_exact_returned_ids_without_committing_parent_transaction():
    db = MagicMock()
    ids = [uuid4(), uuid4()]
    record_retrieval(
        db,
        [{"object_id": i, "text": "not telemetry"} for i in ids],
        ["lexical"],
        "orchestrator",
    )
    records = [call.args[0] for call in db.add.call_args_list]
    assert [r.object_id for r in records] == ids
    assert len({json.loads(r.detail)["correlation_id"] for r in records}) == 1
    assert all("not telemetry" not in r.detail for r in records)
    db.commit.assert_not_called()


def test_context_means_preparation_not_model_consumption():
    db = MagicMock()
    manifest = SimpleNamespace(
        id=uuid4(),
        task_id=uuid4(),
        agent_id=uuid4(),
        created_by="operator",
        context_pack={"items": [{"object_id": str(uuid4()), "excerpt": "secret"}]},
    )
    record_context(db, manifest)
    event = db.add.call_args.args[0]
    assert event.event_type == "context_locked"
    assert json.loads(event.detail)["manifest_id"] == str(manifest.id)
    assert "secret" not in event.detail
    db.commit.assert_not_called()


def test_query_filters_before_pagination_and_uses_deterministic_order():
    db = MagicMock()
    db.execute.return_value.all.return_value = []
    response = read_activity(db, ACCESS, now=NOW)
    query = db.execute.call_args.args[0].compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )
    sql = str(query)
    assert "canonical_evidence_objects.id NOT IN" in sql
    assert "evidence_lifecycle_states.state IN" in sql
    assert "'deleted'" in sql and "'superseded'" in sql
    assert "JOIN evidence_lifecycle_states" not in sql
    assert "canonical_evidence_audit_events.created_at >=" in sql
    assert "canonical_evidence_objects.payload" not in sql
    assert "canonical_evidence_objects.project IN ('allowed')" in sql
    assert "canonical_evidence_objects.access_class IN ('public', 'internal')" in sql
    assert (
        "ORDER BY canonical_evidence_audit_events.created_at, canonical_evidence_audit_events.id"
        in sql
    )
    assert "LIMIT 51" in sql
    assert response["items"] == []
    assert _decode(response["next_cursor"], NOW)[0] == NOW - timedelta(minutes=5)


def test_page_cursor_advances_only_through_returned_page():
    db = MagicMock()
    rows = [pair(), pair()]
    db.execute.return_value.all.return_value = rows
    response = read_activity(db, ACCESS, now=NOW, limit=1)
    assert response["has_more"] is True
    assert len(response["items"]) == 1
    assert _decode(response["next_cursor"], NOW)[1] == rows[0][0].id


def test_context_of_unauthorized_task_is_hidden_but_cursor_makes_progress():
    db = MagicMock()
    row = pair("context_locked", manifest_id=str(uuid4()), task_id=str(uuid4()))
    db.execute.return_value.all.return_value = [row]
    db.get.return_value = SimpleNamespace(project="private-project")
    response = read_activity(db, ACCESS, now=NOW)
    assert response["items"] == []
    assert _decode(response["next_cursor"], NOW)[1] == row[0].id


def test_relationship_does_not_reveal_restricted_target():
    db = MagicMock()
    event, obj = pair("relationship_registered", edge_id=str(uuid4()))
    db.execute.return_value.all.return_value = [(event, obj)]
    db.get.return_value = SimpleNamespace(access_class="restricted")
    assert read_activity(db, ACCESS, now=NOW)["items"] == []


def test_path_direction_binding_and_ambiguity():
    from app.models.evidence import CanonicalEvidenceEdge, CanonicalEvidenceObject
    from app.services.knowledge_activity import record_path
    from app.services.mission_control_telemetry import knowledge_event

    db = MagicMock()
    _, a = pair()
    _, b = pair()
    a.content_digest = "a" * 64
    b.content_digest = "b" * 64
    b.access_class = "internal"
    edge = SimpleNamespace(
        id=uuid4(),
        subject_id=a.id,
        object_id=b.id,
        predicate="contradicts",
        record_digest="c" * 64,
        access_class="internal",
        provenance_object_id=b.id,
        valid_from=None,
        valid_until=None,
    )
    result = {
        "paths": [[b.id, a.id]],
        "nodes": [vars(a), vars(b)],
        "edges": [
            {
                "id": edge.id,
                "source": a.id,
                "target": b.id,
                "record_digest": edge.record_digest,
            }
        ],
    }
    record_path(db, result, "outgoing", "operator")
    db.add_all.assert_not_called()
    record_path(db, result, "both", "operator")
    (event,) = db.add_all.call_args.args[0]
    event.id = uuid4()
    db.execute.return_value.all.return_value = [(event, a)]
    db.get.side_effect = lambda model, key: {
        CanonicalEvidenceEdge: edge,
        CanonicalEvidenceObject: b,
    }.get(model)
    (item,) = read_activity(db, ACCESS, now=NOW)["items"]
    projected = knowledge_event(item, NOW)
    assert projected["kind"] == "knowledge.relationship.traversed"
    assert projected["details"]["direction"] == "incoming"
    assert projected["details"]["step"] == 1
    assert projected["details"]["target_digest"] == b.content_digest
    assert projected["agent_id"] is None
    assert (
        knowledge_event(dict(item, kind="relationship.published"), NOW)["kind"]
        == "knowledge.contradiction.recorded"
    )
    b.content_digest = "f" * 64
    assert not read_activity(db, ACCESS, now=NOW)["items"]
    b.content_digest = "b" * 64
    b.access_class = "restricted"
    assert not read_activity(db, ACCESS, now=NOW)["items"]
    result["edges"].append(dict(result["edges"][0], id=uuid4()))
    record_path(db, result, "both", "operator")
    db.add_all.assert_called_once()
