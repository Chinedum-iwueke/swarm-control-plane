import json
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app
from hermes_mission_control.work_stream import public_page, work_pages

THREAD = str(uuid4())
TASK = str(uuid4())


def sample(kind="task_event", state="running"):
    return {
        "conversation_id": THREAD,
        "events": [
            {
                "conversation_id": THREAD,
                "task_id": TASK,
                "source_type": kind,
                "source_id": "7",
                "id": kind + ":7",
                "category": "tool",
                "state": state,
                "occurred_at": "2026-12-26T00:00:00Z",
                "event_type": "worker_progress",
                "payload": {"private": "secret"},
                "label": "secret",
                "detail": "secret",
            }
        ],
        "next_cursor": "new",
        "has_more": False,
    }


def test_projection_rejects_unbound_rows_and_omits_private_text():
    page = sample()
    result = public_page(page, THREAD)
    assert "secret" not in json.dumps(result)
    assert result["events"][0]["label"] == "Worker progress"
    page["events"][0]["conversation_id"] = str(uuid4())
    with pytest.raises(ValueError):
        public_page(page, THREAD)


class Client:
    def __init__(self):
        self.calls = []

    async def conversations(self):
        return [{"id": THREAD}]

    async def close(self):
        pass

    async def conversation_work_events(self, thread, *, after, limit):
        assert thread == THREAD and limit == 250
        self.calls.append(after)
        if after == "resume":
            return dict(sample(), has_more=True)
        if after == "new":
            return dict(
                sample("artifact", "registered"), next_cursor="proof", has_more=True
            )
        return dict(sample(), conversation_id="foreign")


def test_sse_requires_session_membership_and_drains_before_pausing(settings):
    upstream = Client()
    route = f"/api/conversations/{THREAD}/work-events/stream"
    with TestClient(create_app(settings, control_plane=upstream)) as browser:
        assert browser.get(route).status_code == 401
        browser.get("/")
        assert browser.get(route.replace(THREAD, str(uuid4()))).status_code == 404
        assert browser.get(route + "?after=invalid%20cursor").status_code == 422
        response = browser.get(
            route + "?after=old", headers={"Last-Event-ID": "resume"}
        )
        assert upstream.calls == ["resume", "new", "proof"]
        assert response.text.count("event: work.page") == 2
        assert "id: proof" in response.text and "Evidence registered" in response.text
        assert "event: work.paused" in response.text
        assert "foreign" not in response.text and "secret" not in response.text
        assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.asyncio
async def test_reconcile_late_commit_and_changed_state(monkeypatch):
    import hermes_mission_control.work_stream as module

    pages = [sample(), sample(), sample(state="completed")]
    late = sample("artifact")["events"][0]
    pages[-1]["events"].append(late)
    calls = []

    async def read(thread, after, limit):
        calls.append(after)
        return pages.pop(0)

    async def disconnected():
        return not pages

    class Clock:
        def time(self):
            return len(calls) * 16

        async def sleep(self, delay):
            pass

        def get_running_loop(self):
            return self

    monkeypatch.setattr(module, "asyncio", Clock())
    client = Client()
    client.conversation_work_events = read
    stream = work_pages(client, THREAD, None, lambda: 0, disconnected)
    output = [p async for p in stream]
    assert calls == [None, "new", None]
    assert output[1]["events"] == []
    assert output[2]["events"][0]["state"] == "completed"
    assert output[2]["events"][1]["source_type"] == "artifact"


def test_browser_deduplicates_and_rejects_cross_thread_records():
    js = (
        Path(__file__).parents[1] / "src/hermes_mission_control/static/app.js"
    ).read_text()
    subprocess.run(
        [
            "node",
            "-e",
            js[
                js.index("function applyWorkPage") : js.index(
                    "function loadConversationWorkEvents"
                )
            ]
            + js[
                js.index("function venueStatus") : js.index(
                    "function renderConversationWork"
                )
            ]
            + """
const assert = require("node:assert/strict");
const state = {activeConversationId:"a", conversationEventIds:new Set(),
 conversationWorkEvents:[],conversationPendingUpdates:0};
const workPanel = {hidden:true};
function renderConversationWork(){}
function loadConversations(){}
const page={conversation_id:"a",events:[{id:"x",conversation_id:"a",state:"running"}]};
applyWorkPage(page,false);
applyWorkPage(page,false);
applyWorkPage({...page,events:[{...page.events[0],state:"completed"}]},false);
assert.equal(state.conversationPendingUpdates,1);
assert.equal(state.conversationWorkEvents.length,1);
assert.equal(state.conversationWorkEvents[0].state,"completed");
state.activeConversationId="b";
assert.throws(()=>applyWorkPage(page,false));
assert.equal(venueStatus({status:"current",observed_at:new Date(0).toISOString()},300000),"stale");
""",
        ],
        check=True,
    )
