import subprocess
from pathlib import Path

import httpx
import pytest

from hermes_mission_control.control_plane import ControlPlaneClient


@pytest.mark.asyncio
async def test_hosted_read_only_projection(settings, monkeypatch):
    calls = []

    def read(request):
        calls.append(request.url.path)
        if request.url.path == "/v1/execution/overview":
            assert "X-Arm-Projection" not in request.headers
            return httpx.Response(200, json={"venues": []})
        assert request.headers["X-Arm-Projection"] == "test-only"
        if len(calls) > 3:
            return httpx.Response(403)
        return httpx.Response(200, json={"mode": "paper", "feed": "observed"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(read))
    try:
        local = await client._venue_overview("/v1/execution/overview", {})
        assert "arm_a" not in local and len(calls) == 1
        client._settings = settings.model_copy(update={"hosted": True})
        monkeypatch.setattr(Path, "read_text", lambda path: "test-only")
        assert (await client._venue_overview("/v1/execution/overview", {}))["arm_a"][
            "feed"
        ] == "observed"
        assert (await client._venue_overview("/v1/execution/overview", {}))["arm_a"][
            "feed"
        ] == "unknown"
    finally:
        await client.close()


def test_home_paper_risk_render():
    static = Path(__file__).parents[1] / "src/hermes_mission_control/static"
    assert 'id="arm-a-risk"' in (static / "index.html").read_text()
    js = (static / "app.js").read_text() + (static / "venue-summary.js").read_text()
    functions = [
        js[js.index("function " + name + "(") :].split("\n}", 1)[0] + "\n}"
        for name in ("renderPaperRisk", "escapeHtml", "statusBadge")
    ]
    subprocess.run(
        [
            "node",
            "-e",
            "\n".join(functions)
            + """
const assert = require('node:assert/strict');
const humanize = s => s;
const panel = {};
const document = {getElementById: () => panel};
renderPaperRisk(undefined);
assert.match(panel.innerHTML,/Coverage unknown/);
renderPaperRisk({feed:'observed',as_of:Date.now()-20000,latest:{
  status:'veto',rule_version:'<b>',listing_id:'bybit:linear:BTCUSDT',leverage:1,
  reasons:['gross_limit'],observed_ms:Date.now(),metrics:{headroom:'80'}}});
assert.match(panel.innerHTML,/degraded/);
assert.match(panel.innerHTML,/gross_limit/);
assert.match(panel.innerHTML,/Headroom 80/);
assert.match(panel.innerHTML,/Positions unknown/);
assert.ok(!panel.innerHTML.includes('<b>'));
""",
        ],
        check=True,
    )


def test_decision_panel():
    static = Path(__file__).parents[1] / "src/hermes_mission_control/static"
    assert 'id="arm-a-decision"' in (static / "index.html").read_text()
    js = (static / "app.js").read_text() + (static / "venue-summary.js").read_text()
    functions = [
        js[js.index("function " + name + "(") :].split("\n}", 1)[0] + "\n}"
        for name in ("renderPaperDecision", "escapeHtml")
    ]
    subprocess.run(
        [
            "node",
            "-e",
            "\n".join(functions)
            + """
const assert = require('node:assert/strict');
const panel = {};
const document = {getElementById: () => panel};
renderPaperDecision({action:"abstain",listing:"BTCUSDT",status:"journaled",
  why_now:"<img>", strongest_objection:"depth", invalidation:"spread"});
for (const value of ["abstain","Why now","&lt;img&gt;","Assumptions","depth","Invalidation","spread"])
  assert.ok(panel.innerHTML.includes(value));
assert.ok(!panel.innerHTML.includes("<img>"));
renderPaperDecision({status:"expired"});
assert.ok(!panel.innerHTML.includes("abstain"));
renderPaperDecision(undefined);
assert.match(panel.innerHTML,/No confirmed decision/);
""",
        ],
        check=True,
    )


def test_paper_execution():
    static = Path(__file__).parents[1] / "src/hermes_mission_control/static"
    assert 'id="arm-a-execution"' in (static / "index.html").read_text()
    js = (static / "app.js").read_text() + (static / "venue-summary.js").read_text()
    functions = [
        js[js.index("function " + name + "(") :].split("\n}", 1)[0] + "\n}"
        for name in ("renderPaperExecution", "renderPaperAssessments", "escapeHtml")
    ]
    subprocess.run(
        [
            "node",
            "-e",
            "\n".join(functions)
            + """
const assert = require('node:assert/strict');
const panel = {};
const document = {getElementById: () => panel};
renderPaperExecution({listing:"BTCUSDT", observed_ms:1234, kind:"partial", episode:"<bad>",
  quantity:"0.4",remaining:"0.6",fees:"0.01",net:"-0.01",funding:"0",halt:"quota",protecting:true,
  timeline:[{kind:"partial",observed_ms:1234,fill_quantity:"0.4",fill_price:"100",fee:"0.01",intent_id:"test"}]});
for (const value of ["0.4 at 100","Halted","Protective exit pending","&lt;bad&gt;","-0.01 USDT"]) assert.ok(panel.innerHTML.includes(value));
renderPaperAssessments({states:{late:2, missing:1}, unresolved:3, latest:{phase:"daily", assessment:"<bad>"}});
for (const value of ["Late 2","Missing 1","Unresolved claims 3","&lt;bad&gt;"]) assert.ok(panel.innerHTML.includes(value));
renderPaperExecution(null);
assert.match(panel.textContent,/No confirmed/);
""",
        ],
        check=True,
    )
