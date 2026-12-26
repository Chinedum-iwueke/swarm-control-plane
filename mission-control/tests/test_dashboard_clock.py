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
        current.sources={tasks:{expires_at:new Date(now+1000).toISOString()}};
        assert.equal(dashboardFreshness(current,now,false),'partial');
        assert.equal(dashboardFreshness(current,now+1000,false),'stale');
        current.sources.tasks.freshness='current';
        assert.equal(dashboardFreshness(current,now,false),'current');
        assert.equal(dashboardFreshness(current,now+1000,false),'stale');
        """,
        ],
        check=True,
    )
