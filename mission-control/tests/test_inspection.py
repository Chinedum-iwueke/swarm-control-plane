from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app
from hermes_mission_control.control_plane import ControlPlaneClient


def test_exact_inspection_proxy_is_read_only_and_uncached(settings):
    calls = []

    def upstream(request):
        calls.append(request)
        return httpx.Response(200, json={"task": None})

    api = ControlPlaneClient(settings, transport=httpx.MockTransport(upstream))
    path = "/api/research/inspection"
    ids = {
        "campaign_id": str(uuid4()),
        "task_id": str(uuid4()),
        "attempt": "2",
        "offset": "25",
    }
    with TestClient(create_app(settings, control_plane=api)) as client:
        assert client.get(path).status_code == 422
        assert (
            client.get(
                path, params={"campaign_id": ids["campaign_id"], "attempt": 1}
            ).status_code
            == 422
        )
        assert client.get(path, params={"task_id": "bad"}).status_code == 422
        assert client.post(path).status_code == 405
        response = client.get(path, params=ids)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
    requests = [r for r in calls if r.url.path.endswith("/inspection")]
    assert len(requests) == 1
    assert requests[0].url.path == "/v1/mission-control/telemetry/inspection"
    assert requests[0].method == "GET"
    assert dict(requests[0].url.params) == ids


def test_follow_proxy_binds_entity_and_no_cache(settings):
    target = "agent:" + str(uuid4())

    def upstream(request):
        if request.url.path.endswith("/telemetry/events"):
            assert dict(request.url.params) == {
                "window": "1d",
                "follow": target,
                "cursor": "bound",
            }
        return httpx.Response(200, json={"follow": target})

    api = ControlPlaneClient(settings, transport=httpx.MockTransport(upstream))
    with TestClient(create_app(settings, control_plane=api)) as client:
        url = "/api/telemetry/events"
        assert client.get(url, params={"follow": "invalid"}).status_code == 422
        response = client.get(
            url, params={"window": "1d", "follow": target, "cursor": "bound"}
        )
        assert response.json() == {"follow": target}
        assert response.headers["cache-control"] == "no-store"


def test_follow_proxy_propagates_expired_cursor(settings):
    def upstream(request):
        if request.url.path.endswith("/telemetry/events"):
            return httpx.Response(409, json={"detail": "Expired"})
        return httpx.Response(200, json={})

    api = ControlPlaneClient(settings, transport=httpx.MockTransport(upstream))
    with TestClient(create_app(settings, control_plane=api)) as client:
        response = client.get("/api/telemetry/events?cursor=expired")
        assert response.status_code == 409
        assert response.json()["detail"] == "Telemetry replay reset required"


def test_follow_and_dispatcher_share_two_upstream_slots(settings):
    import asyncio

    current = peak = calls = 0

    async def upstream(request):
        nonlocal current, peak, calls
        calls += 1
        current += 1
        peak = max(peak, current)
        await asyncio.sleep(0.01)
        current -= 1
        if calls == 2 and request.url.path.endswith("/snapshot"):
            return httpx.Response(503, json={"detail": "Telemetry reader capacity reached; retry later"})
        return httpx.Response(200, json={"ok": True})

    async def verify():
        api = ControlPlaneClient(settings, transport=httpx.MockTransport(upstream))
        try:
            rows = await asyncio.gather(
                api.telemetry_snapshot(),
                api.telemetry_events(window="7d"),
                api.telemetry_events(window="7d", follow="task:" + str(uuid4())),
                api._telemetry_read("changes"),
            )
            assert all(row["ok"] for row in rows)
            assert peak == 2 and calls == 5
        finally:
            await api.close()

    asyncio.run(verify())
