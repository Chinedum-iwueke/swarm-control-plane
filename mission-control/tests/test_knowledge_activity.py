import httpx
import pytest
from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app
from hermes_mission_control.control_plane import ControlPlaneClient


@pytest.mark.asyncio
async def test_activity_proxy_preserves_cursor_and_uses_bounded_get(settings):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "schema_version": "knowledge-activity-v1",
                "items": [],
                "next_cursor": "next",
            },
        )

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        response = await client.knowledge_activity("exact-cursor")
    finally:
        await client.close()
    assert response["next_cursor"] == "next"
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/v1/research/retrieval/activity"
    assert dict(seen[0].url.params) == {"limit": "50", "cursor": "exact-cursor"}


def test_activity_endpoint_passes_only_validated_cursor(settings):
    class Client:
        async def close(self):
            pass

        async def knowledge_activity(self, cursor):
            return {"items": [], "next_cursor": cursor}

    with TestClient(create_app(settings, control_plane=Client())) as client:
        assert (
            client.get("/api/knowledge/activity?cursor=retained").json()["next_cursor"]
            == "retained"
        )
        assert (
            client.get(
                "/api/knowledge/activity", params={"cursor": "x" * 513}
            ).status_code
            == 422
        )


def test_cognition_proxy_validates_window_and_preserves_observation(settings):
    class Client:
        async def close(self):
            pass

        async def cognitive_activity(self, params):
            return params

    with TestClient(create_app(settings, control_plane=Client())) as client:
        response = client.get(
            "/api/knowledge/cognition",
            params={
                "window": "7d",
                "metric": "claims",
                "as_of": "2026-12-11T00:00:00Z",
                "offset": 25,
            },
        )
        assert response.status_code == 200
        assert response.json() == {
            "window": "7d",
            "metric": "claims",
            "as_of": "2026-12-11T00:00:00Z",
            "offset": 25,
        }
        assert client.get("/api/knowledge/cognition?window=all").status_code == 422
        assert client.get("/api/knowledge/cognition?offset=-1").status_code == 422
