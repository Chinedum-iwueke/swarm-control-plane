import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.services import mission_control_telemetry as telemetry
from app.services.evidence import EvidenceAccessContext
from app.services.knowledge_activity import record_context
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

NOW = datetime(2026, 12, 11, tzinfo=UTC)
ACCESS = EvidenceAccessContext(
    actor="reader", projects=frozenset({"allowed"}), max_access_class="internal"
)


def test_cursor_scope_window_shape_retention_and_roundtrip():
    state = telemetry.initial(ACCESS, "live", NOW)
    assert telemetry.decode(telemetry.encode(state), ACCESS, "live", NOW) == state
    for bad in [
        [],
        None,
        {**state, "scope": "other"},
        {**state, "positions": {"tasks": "xy"}},
        {**state, "since": (NOW - timedelta(days=9)).isoformat()},
        {**state, "positions": {"tasks": [NOW.isoformat(), True]}},
    ]:
        with pytest.raises(HTTPException) as error:
            telemetry.decode(telemetry.encode(bad), ACCESS, "live", NOW)
        assert error.value.status_code == 409
    with pytest.raises(HTTPException):
        telemetry.decode(telemetry.encode(state), ACCESS, "1d", NOW)


def test_task_query_permissions_pagination_and_secret_exclusion():
    db = MagicMock()
    row = SimpleNamespace(
        id=2,
        created_at=NOW,
        task_id=uuid4(),
        agent_id=uuid4(),
        attempt_number=1,
        event_type="task_started",
        project="allowed",
        task_type="research_proposal",
        attempt_count=1,
        parent_task_id=None,
        payload={"secret": "never"},
    )
    db.execute.return_value.all.return_value = [row, row]
    events, position, more = telemetry.read_log(
        db, ACCESS, "tasks", None, NOW - timedelta(minutes=5), NOW, NOW, 1
    )
    sql = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "tasks.project IN ('allowed')" in sql
    assert "LIMIT 2" in sql
    assert "task_events.payload" not in sql
    assert position == [NOW.isoformat(), 2] and more
    assert events[0]["kind"] == "agent.task.started"
    assert events[0]["causation_id"] is None
    assert "secret" not in json.dumps(events)


def test_native_completion_cannot_borrow_later_attempt_receipt(monkeypatch):
    db = MagicMock()
    row = SimpleNamespace(
        id=2,
        created_at=NOW,
        task_id=uuid4(),
        agent_id=None,
        attempt_number=1,
        event_type="task_succeeded",
        project="allowed",
        task_type="alpha_research_execution",
        attempt_count=2,
        parent_task_id=None,
    )
    assert telemetry.task_event(db, row, NOW)["kind"] == "agent.task.completed"
    db.execute.assert_not_called()
    row.attempt_count = 1
    db.execute.return_value.one_or_none.return_value = SimpleNamespace(
        summary={"receipt_digest": "a" * 64},
        publication={},
        status="succeeded",
        stage="draft",
    )
    monkeypatch.setattr(telemetry, "_has_native_receipt", lambda *args: True)
    assert telemetry.task_event(db, row, NOW)["kind"] == "agent.task.completed"
    db.execute.return_value.one_or_none.return_value.stage = "execute"
    assert telemetry.task_event(db, row, NOW)["kind"] == "experiment.completed"


def test_degraded_source_retains_cursor_and_other_sources_continue(monkeypatch):
    db = MagicMock()

    def read(db, access, source, position, *args):
        if source == "tasks":
            original = Exception()
            original.sqlstate = "57014"
            raise DBAPIError("", {}, original)
        return [], position, False

    monkeypatch.setattr(telemetry, "read_log", read)
    monkeypatch.setattr(
        telemetry,
        "read_activity",
        lambda *a, **kw: {"items": [], "next_cursor": kw["cursor"], "has_more": False},
    )
    state = telemetry.initial(ACCESS, "live", NOW)
    state["positions"]["tasks"] = [NOW.isoformat(), 10]
    result = telemetry.read_events(db, ACCESS, cursor=telemetry.encode(state), now=NOW)
    assert result["sources"]["tasks"]["state"] == "degraded"
    assert result["sources"]["health"]["state"] == "not_authorized"
    assert result["sources"]["approvals"]["state"] == "current"
    assert (
        telemetry.decode(result["next_cursor"], ACCESS, "live", NOW)["positions"][
            "tasks"
        ]
        == state["positions"]["tasks"]
    )
    db.commit.assert_not_called()


def test_public_reader_does_not_read_task_approval_or_agent_registry(monkeypatch):
    public = EvidenceAccessContext(
        actor="public", projects=frozenset({"allowed"}), max_access_class="public"
    )
    db = MagicMock()
    monkeypatch.setattr(
        telemetry,
        "read_activity",
        lambda *a, **kw: {"items": [], "next_cursor": kw["cursor"], "has_more": False},
    )
    monkeypatch.setattr(
        telemetry, "read_log", lambda *args: pytest.fail("internal log queried")
    )
    result = telemetry.read_events(db, public, now=NOW)
    assert result["sources"]["tasks"]["state"] == "not_authorized"
    assert telemetry.snapshot(db, public, now=NOW)["agents"] == []


def test_historical_upper_bound_is_fixed_and_retention_gap_explicit(monkeypatch):
    db = MagicMock()
    bounds = []

    def read(db, access, name, position, since, until, *args):
        bounds.append((since, until))
        return [], None, False

    monkeypatch.setattr(telemetry, "read_log", read)
    monkeypatch.setattr(
        telemetry,
        "read_activity",
        lambda *a, **kw: {"items": [], "next_cursor": kw["cursor"], "has_more": False},
    )
    state = telemetry.initial(ACCESS, "7d", NOW)
    result = telemetry.read_events(
        db,
        ACCESS,
        window="7d",
        cursor=telemetry.encode(state),
        now=NOW + timedelta(seconds=1),
    )
    assert result["retention_gap"] is True
    assert all(until == NOW for _, until in bounds)


def test_optional_activity_failure_does_not_rollback_authoritative_transaction():
    db = MagicMock()
    db.add.side_effect = SQLAlchemyError("secret failure")
    manifest = SimpleNamespace(
        context_pack={"items": [{"object_id": str(uuid4())}]},
        created_by="reader",
        id=uuid4(),
        task_id=uuid4(),
        agent_id=uuid4(),
    )
    record_context(db, manifest)
    db.begin_nested.assert_called_once()
    db.rollback.assert_not_called()
    db.commit.assert_not_called()
    db.flush.side_effect = SQLAlchemyError("authoritative failure")
    with pytest.raises(SQLAlchemyError):
        record_context(db, manifest)


def test_health_acknowledgement_is_not_invented_health_transition():
    db = MagicMock()
    access = EvidenceAccessContext(
        actor="reader", projects=frozenset({"*"}), max_access_class="internal"
    )
    db.execute.return_value.all.return_value = [
        SimpleNamespace(id=1, created_at=NOW, event_type="acknowledge")
    ]
    events, _, _ = telemetry.read_log(
        db, access, "health", None, NOW - timedelta(minutes=1), NOW, NOW, 25
    )
    assert events[0]["kind"] == "system.alert.routing"


def test_reader_budget_fails_closed_and_releases():
    from app.api.routes.mission_control_telemetry import read_budget

    with (
        read_budget(),
        read_budget(),
        pytest.raises(HTTPException) as error,
        read_budget(),
    ):
        pytest.fail("third reader acquired capacity")
    assert error.value.status_code == 503
    with read_budget():
        pass


def test_journal_pointer_and_publication_are_scoped_to_completion():
    row = SimpleNamespace(
        id=9007199254740993,
        parent_task_id=None,
        created_at=NOW,
        project="allowed",
        task_id=uuid4(),
        agent_id=uuid4(),
        attempt_number=2,
        task_type="alpha_discovery",
        event_type="task_completed",
    )
    event = telemetry.task_event(None, row, NOW)
    assert event["details"]["journal_source"] == "alpha_discovery"
    assert event["source_event_id"] == "9007199254740993"
    row.event_type = "task_started"
    assert "journal_source" not in telemetry.task_event(None, row, NOW)["details"]
    approval = telemetry.envelope(
        "approvals", row.id, "governance.approval.recorded", NOW, NOW
    )
    db = MagicMock()
    db.execute.return_value.all.return_value = [("task_events", str(row.id), NOW)]
    telemetry.attach_publication_times(db, [event, approval])
    assert event["enqueued_at"] == NOW.isoformat()
    assert "enqueued_at" not in approval
    statement = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "task_events" in statement and "approval_events" in statement
    assert "position" not in statement and "entity_id" not in statement


def test_scoped_cursor_never_resumes_another_entity_or_global_feed():
    target = "task:" + str(uuid4())
    public = EvidenceAccessContext(
        actor="public", projects=frozenset({"*"}), max_access_class="public"
    )
    page = telemetry.read_events(None, public, follow=target, now=NOW)
    assert page["follow"] == target and not page["events"]
    assert set(page["sources"]) == {"tasks", "knowledge", "approvals"}
    assert all(s["state"] == "not_authorized" for s in page["sources"].values())
    for cursor in (page["next_cursor"], page["replay_cursor"]):
        for other in (None, "agent:" + target[5:], "task:" + str(uuid4())):
            with pytest.raises(HTTPException) as exc:
                telemetry.read_events(
                    None, public, follow=other, cursor=cursor, now=NOW
                )
            assert exc.value.status_code == 409
    for bad in ("invalid", "agent:abc", "project:" + str(uuid4())):
        with pytest.raises(HTTPException) as exc:
            telemetry.read_events(None, public, follow=bad, now=NOW)
        assert exc.value.status_code == 422
