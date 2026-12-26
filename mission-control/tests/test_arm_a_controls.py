from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app


def test_control_requires_operator_intent(settings):
    app = create_app(settings)
    calls = []

    async def fake(payload=None):
        calls.append(payload)
        return {"mode": "paper_only"}

    app.state.control_plane.paper_pilot = fake
    client = TestClient(app)
    assert client.get("/api/arm-a/status").status_code == 200
    body = {"action": "pause", "revision": 0, "mandate": "b" * 64}
    url = "/api/arm-a/command"
    assert client.post(url, json=body).status_code == 403
    headers = {"X-Hermes-Intent": "founder-action"}
    for extra in [{"action": "live"}, {"orders": True}]:
        assert client.post(url, json=body | extra, headers=headers).status_code == 422
    assert client.post(url, json=body, headers=headers).status_code == 200
    assert calls == [None, body]
    assert "Emergency Stop" in client.get("/").text
