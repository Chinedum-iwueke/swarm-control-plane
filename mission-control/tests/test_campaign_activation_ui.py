import json
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app
from hermes_mission_control.control_plane import ControlPlaneClient


def test_activation_checks_current_parent_digest_and_explicit_intent(settings):
    writes = []
    cid, mid = str(uuid4()), str(uuid4())
    parent = dict(id=mid, mandate_digest="b"*64, status="active",
                  valid_from="2000-01-01T00:00:00Z", valid_until="2100-01-01T00:00:00Z")
    campaign = dict(id=cid, campaign_digest="c"*64, campaign_key="test", status="awaiting_activation",
                    objective="Offline test", budget={"limit":1}, specification={
                        "authority_boundary":dict(capital=False,orders=False,production_promotion=False,self_approval=False),
                        "research_mandate_id":mid, "research_mandate_digest":parent["mandate_digest"]})
    def handle(request):
        if request.url.path.endswith("/overview"):
            return httpx.Response(200, json={"mandates":[parent]})
        if request.url.path.endswith("/alpha-campaigns"):
            assert request.url.params["campaign_status"] == "awaiting_activation"
            return httpx.Response(200, json=[{**campaign, "specification":{"summary_only":True}}])
        if request.method == "GET":
            assert request.url.path.endswith("/"+cid)
            return httpx.Response(200, json=campaign)
        assert request.url.path.endswith("/"+cid+"/activate")
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={"id":cid, "status":"running"})

    cp = ControlPlaneClient(settings, transport=httpx.MockTransport(handle))
    with TestClient(create_app(settings, control_plane=cp)) as client:
        url = "/api/approvals/campaigns/" + cid
        assert client.get("/api/approvals/research").json()["campaigns"][0]["blocker"] == ""
        assert client.get(url).json()["specification"] == campaign["specification"]
        data = {"expected_campaign_digest":"c"*64, "acknowledge_no_capital":True, "reason":"Reviewed synthetic scope"}
        url += "/activate"
        assert client.post(url,json=data).status_code == 403
        client.headers.update({"X-Hermes-Intent":"founder-action"})
        for changes in ({"actor":"other"}, {"acknowledge_no_capital":False}, {"reason":"short"}):
            assert client.post(url,json={**data,**changes}).status_code == 422
        for change in ({"status":"superseded"}, {"status":"expired"}, {"valid_until":"2001-01-01T00:00:00Z"}, {"mandate_digest":"a"*64}):
            original = parent.copy()
            parent.update(change)
            assert client.get("/api/approvals/research").json()["campaigns"][0]["blocker"]
            assert client.post(url,json=data).is_error
            parent.update(original)
        assert client.post(url,json={**data,"expected_campaign_digest":"e"*64}).is_error
        campaign["status"] = "running"
        assert client.post(url,json=data).is_error
        assert not writes
        campaign["status"] = "awaiting_activation"
        assert client.post(url,json=data).is_success
        assert writes == [{"expected_campaign_digest":"c"*64,"reason":data["reason"],"actor":"founder-operator"}]


def test_approval_history_keeps_old_pending_and_only_caches_terminal_metadata(settings):
    head = [dict(id=str(i), status="expired", mandate_digest="a"*64) for i in range(30)]
    older = dict(id="older", status="awaiting_approval", mandate_digest="b"*64, specification={"review":"required"})
    calls = []

    def handle(request):
        if request.url.path.endswith("/overview"):
            return httpx.Response(200, json={"mandates":head})
        if request.url.path.endswith("/mandates"):
            calls.append("history")
            return httpx.Response(200, json=head+[older])
        return httpx.Response(200, json=[])

    cp = ControlPlaneClient(settings, transport=httpx.MockTransport(handle))
    with TestClient(create_app(settings, control_plane=cp)) as client:
        assert client.get("/api/approvals/research").json()["mandates"] == [older]
        older["status"] = "superseded"
        for _ in range(2):
            assert client.get("/api/approvals/research").json()["mandates"] == []
        assert len(calls) == 2
        assert "specification" not in cp._past_mandates["older"]
