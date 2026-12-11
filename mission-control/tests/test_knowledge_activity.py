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
