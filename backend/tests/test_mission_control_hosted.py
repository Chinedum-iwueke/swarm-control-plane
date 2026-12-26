from app.api.routes import mission_control_hosted as hosted
from app.core.security import require_orchestrator
from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_hosted_bridge_requires_auth_and_only_proxies_fixed_reads(monkeypatch):
    app = FastAPI()
    app.include_router(hosted.router)
    calls = []

    async def read(path, params):
        calls.append((path, params))
        return {}

    monkeypatch.setattr(hosted, "_read", read)
    base = "/v1/mission-control/hosted"
    with TestClient(app) as client:
        assert client.get(base + "/dashboard").status_code == 401
        assert not calls
        app.dependency_overrides[require_orchestrator] = lambda: None
        assert client.post(base + "/dashboard").status_code == 405
        assert client.get(base + "/summary?path=private").is_success
        assert client.get(base + "/dashboard?since=epoch:1&path=other").is_success
        assert calls == [
            ("/api/hosted/summary", {}),
            ("/api/dashboard", {"since": "epoch:1"}),
        ]
