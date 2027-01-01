from uuid import uuid4

from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app


def test_journal_read_only_and_bounded(settings):
    class Client:
        async def close(self):
            pass

        async def decision_journal(self, params):
            return params

        async def decision_detail(self, event_id):
            return {"event_id": str(event_id)}

    with TestClient(create_app(settings, control_plane=Client())) as client:
        agent = str(uuid4())
        url = "/api/decision-journal"
        assert client.get(f"{url}?agent_id={agent}&before=98").json() == {
            "agent_id": agent,
            "before": "98",
            "limit": 12,
        }
        assert client.get(url + "/98").json() == {"event_id": "98"}
        assert client.get(url + "?limit=26").status_code == 422
        assert client.get(url + "?agent_id=abc").status_code == 422
        assert client.post(url + "/98").status_code == 405
