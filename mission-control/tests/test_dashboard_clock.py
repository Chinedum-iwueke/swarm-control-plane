import subprocess
from pathlib import Path


def test_browser_expires_snapshot_even_without_network_events():
    script = (
        Path(__file__).parents[1] / "src/hermes_mission_control/static/app.js"
    ).read_text()
    start = script.index("function dashboardFreshness(")
    end = script.index("function renderSnapshotAge()", start)
    subprocess.run(
        [
            "node",
            "-e",
            script[start:end]
            + """
        const assert = require('node:assert/strict');
        const now = Date.now();
        const current = {generated_at:new Date(now).toISOString(),freshness:'current'};
        assert.equal(dashboardFreshness(current,now,false),'current');
        assert.equal(dashboardFreshness(current,now,true),'unavailable');
        assert.equal(dashboardFreshness(current,now-1,false),'unknown');
        assert.equal(dashboardFreshness(current,now+45000,false),'stale');
        current.freshness='stale';
        current.sources={tasks:{expires_at:new Date(now+1000).toISOString()}};
        const data={provenance:current};
        assert.equal(dashboardFreshness(current,now,false),'current');
        assert.equal(sourceHealth(data,now)[0].status,'unknown');
        current.sources.tasks.freshness='current';
        assert.equal(sourceHealth(data,now)[0].status,'current');
        assert.equal(sourceHealth(data,now+1000)[0].status,'stale');
        assert.equal(dashboardFreshness(current,now+1000,false),'current');
        const old = new Date(now-400000).toISOString();
        current.sources={execution_telemetry:{freshness:'stale',freshness_threshold_seconds:300}};
        data.execution_telemetry={venues:[{environment:'demo',observed_at:old}]};
        assert.equal(sourceHealth(data,now)[0].status,'historical demo');
        data.execution_telemetry.venues.push({environment:'live',observed_at:old});
        assert.equal(sourceHealth(data,now)[0].status,'stale');
        data.agents=[{slug:'silent',status:'idle',last_heartbeat_at:old},
                     {slug:'retired',status:'idle',is_enabled:false}];
        assert.deepEqual(observationIssues('agents',data,120,now),['silent · heartbeat · overdue · '+old]);
        assert.equal(streamState({overviewPollingFallback:true}),'Polling');
        assert.equal(streamState({replayUnavailable:true}),'Replay unavailable');
        assert.equal(streamState({overviewEventSource:{readyState:1}}),'Stream connected');
        """,
        ],
        check=True,
    )
