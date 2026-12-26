from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import tasks


def test_empty_task_page_has_a_read_clock_without_changing_the_wire_body(monkeypatch):
    app = FastAPI()
    app.include_router(tasks.router)
    app.dependency_overrides[tasks.require_orchestrator] = lambda: None
    app.dependency_overrides[tasks.get_db] = lambda: None
    monkeypatch.setattr(tasks, "compact_task_rows", lambda db, statement: [])
    with TestClient(app) as client:
        before = datetime.now(UTC)
        response = client.get("/v1/tasks?compact=true")
        stamp = datetime.fromisoformat(response.headers["x-tasks-observed-at"])
        assert before <= stamp <= datetime.now(UTC)
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == []
