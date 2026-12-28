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


def test_fleet_routes(settings):
    app = create_app(settings)

    async def fake(payload=None, *, route=None):
        return {"route": route}

    app.state.control_plane.paper_pilot = fake
    client = TestClient(app)
    assert client.get("/api/arm-a/risk-policies").json()["route"]=="risk-policies"
    assert client.get("/api/arm-a/audits").json()["route"] == "audits"
    assert client.get("/api/arm-a/comparisons").json()["route"] == "comparisons"
    assert client.get("/api/arm-a/fleet").json()["route"] == "fleet"
    headers = {"X-Hermes-Intent": "founder-action"}
    for path, expected in (
        ("stop-all", "stop-all"),
        ("group", "group"),
        ("preview", "objective-preview"),
    ):
        url = "/api/arm-a/" + path
        assert client.post(url, json={}).status_code == 403
        assert client.post(url, json={}, headers=headers).json()["route"] == expected
    agent = "a" * 8 + "-1111-4111-8111-" + "b" * 12
    endpoint = f"episode/{agent}/{'d' * 64}/{agent}"
    assert client.get("/api/arm-a/" + endpoint).json()["route"] == endpoint
    assert (
        client.get("/api/arm-a/" + endpoint.replace("d" * 64, "wrong")).status_code
        == 422
    )
