from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.services import tasks


@pytest.mark.parametrize("exhausted", [False, True])
def test_unacknowledged_discovery_is_fenced_and_retry_budget_preserved(monkeypatch, exhausted):
    now = datetime.now(UTC)
    task = SimpleNamespace(assigned_agent_id="worker", status="leased",
        lease_expires_at=now+timedelta(minutes=20),attempt_count=2 if exhausted else 1,
        max_attempts=2,failure={})
    db = MagicMock()
    # The authority-expiry query runs before lease recovery.
    db.scalars.return_value.all.side_effect = [[], [task]]
    monkeypatch.setattr(tasks, "utc_now", lambda:now)
    event, clear, rearm = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(tasks, "append_task_event", event)
    monkeypatch.setattr(tasks, "clear_lease", clear)
    monkeypatch.setattr(tasks, "rearm_task_approval", rearm)
    assert tasks.reap_expired_leases(db) == (1, 0 if exhausted else 1, 1 if exhausted else 0)
    clear.assert_called_once_with(task)
    assert task.attempt_count == (2 if exhausted else 1)
    assert event.call_args_list[0].args[2] == "lease_start_timeout"
    if exhausted:
        assert task.status == "failed"
        assert task.failure["reason"] == "lease_start_timeout"
        rearm.assert_not_called()
    else:
        rearm.assert_called_once()
    statement = db.scalars.call_args.args[0].compile(dialect=postgresql.dialect())
    sql = str(statement)
    assert "tasks.last_execution_heartbeat_at = tasks.leased_at" in sql
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert "alpha_discovery" in statement.params.values()
    assert "leased" in statement.params.values()
    assert now - timedelta(minutes=5) in statement.params.values()


def test_start_grace_selects_only_unacknowledged_permitted_lanes(monkeypatch):
    from sqlalchemy import create_engine, text

    now = datetime(2026, 1, 1, 12, tzinfo=UTC)
    monkeypatch.setattr(tasks, "utc_now", lambda: now)
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    tasks.reap_expired_leases(db)
    predicate = db.scalars.call_args.args[0].whereclause
    from sqlalchemy.dialects import sqlite
    sql = str(predicate.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
    with create_engine("sqlite://").begin() as conn:
        conn.execute(text("CREATE TABLE tasks (id, task_type, status, leased_at, "
                          "last_execution_heartbeat_at, lease_expires_at)"))
        for kind, age, status, heartbeat, selected in [
            ("alpha_discovery", 5, "leased", False, True),
            ("alpha_method_design", 10, "leased", False, True),
            ("alpha_strategy_review", 11, "leased", False, True),
            ("alpha_method_design", 9, "leased", False, False),
            ("alpha_strategy_review", 15, "leased", True, False),
            ("alpha_method_design", 15, "running", False, False),
            ("engineering_mission", 15, "leased", False, False),
        ]:
            leased = now - timedelta(minutes=age)
            fmt = "%Y-%m-%d %H:%M:%S.%f"
            conn.exec_driver_sql("INSERT INTO tasks VALUES (1,?,?,?,?,?)",
                (kind, status, leased.strftime(fmt), (now if heartbeat else leased).strftime(fmt),
                 (now + timedelta(minutes=10)).strftime(fmt)))
            assert bool(conn.exec_driver_sql("SELECT id FROM tasks WHERE " + sql).first()) == selected
            conn.exec_driver_sql("DELETE FROM tasks")


def test_expired_running_lease_keeps_existing_expiry_semantics(monkeypatch):
    now = datetime.now(UTC)
    task = SimpleNamespace(assigned_agent_id="worker", status="running",
        lease_expires_at=now-timedelta(seconds=1),attempt_count=2,max_attempts=2,failure={})
    db = MagicMock()
    db.scalars.return_value.all.side_effect = [[], [task]]
    monkeypatch.setattr(tasks,"utc_now",lambda:now)
    monkeypatch.setattr(tasks,"append_task_event",MagicMock())
    monkeypatch.setattr(tasks,"clear_lease",MagicMock())
    assert tasks.reap_expired_leases(db) == (1,0,1)
    assert task.failure["reason"] == "lease_expired"
