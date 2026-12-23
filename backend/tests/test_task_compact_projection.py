from app.api.routes.tasks import _compact_task_payload


def test_task_polling_projects_before_fetching():
    from unittest.mock import Mock
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import dialect
    from app.models import Task
    from app.services.tasks import compact_task_rows

    db = Mock()
    db.execute.return_value.mappings.return_value = []
    for notifications in (True, False):
        page = select(Task).where(Task.status == "queued").limit(50)
        assert not list(compact_task_rows(db, page, notifications=notifications))
        statement = db.execute.call_args.args[0]
        sql = str(statement.compile(dialect=dialect()))
        assert "WHERE tasks.status" in sql and "LIMIT" in sql
        assert "lease_token" not in sql and "tasks.expected_outputs" not in sql
        for field in ("input_contract", "result", "failure"):
            assert sql.count(f"tasks.{field}") == (0 if notifications else 1)
            if not notifications:
                assert f"jsonb_to_record(tasks.{field})" in sql


def test_compact_task_projection_omits_unbounded_scientific_payloads() -> None:
    payload = {
        "input_contract": {
            "workflow": "engineering-mission",
            "milestone_id": "ALPHA-003",
            "scientific_context": "x" * 1_000_000,
        },
        "expected_outputs": ["large output contract"],
        "acceptance_criteria": ["large acceptance contract"],
        "approval_policy": {"large": "policy"},
        "result": {
            "success": True,
            "workflow": "engineering-mission",
            "base_commit": "a" * 40,
            "logs": "x" * 1_000_000,
        },
        "failure": {
            "category": "none",
            "message": "bounded message",
            "traceback": "x" * 1_000_000,
        },
    }

    compact = _compact_task_payload(payload)

    assert compact["input_contract"] == {
        "workflow": "engineering-mission",
        "milestone_id": "ALPHA-003",
    }
    assert compact["expected_outputs"] == []
    assert compact["acceptance_criteria"] == []
    assert compact["approval_policy"] == {}
    assert compact["result"] == {
        "success": True,
        "workflow": "engineering-mission",
        "base_commit": "a" * 40,
    }
    assert compact["failure"] == {
        "category": "none",
        "message": "bounded message",
    }
