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
