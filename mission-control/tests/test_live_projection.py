import asyncio
import json
import time
from datetime import datetime, timezone

import httpx
import pytest

from hermes_mission_control.control_plane import ControlPlaneClient, ControlPlaneError


@pytest.mark.asyncio
async def test_incremental_parity_and_bytes(settings):
    calls = []
    event_count = 0
    failed = False
    timestamp = datetime.now(timezone.utc).isoformat()

    async def handler(req):
        path = req.url.path
        calls.append(path)
        await asyncio.sleep(0.002)
        if path.endswith("/changes"):
            cursor = req.url.params.get("cursor")
            events = (
                [{"source": "operation_events"}] * event_count
                if cursor == "start"
                else []
            )
            return httpx.Response(
                200,
                json={
                    "cursor": "after" if event_count else "start",
                    "events": events,
                    "more": False,
                    "status": "ok",
                },
            )
        if path == "/v1/operations":
            if failed:
                return httpx.Response(503)
            return httpx.Response(
                200, json=[{"id": 1, "state": "running" if event_count else "queued"}]
            )
        if path == "/v1/artifacts":
            return httpx.Response(200, json=[{"name": "a" * 2500}] * 100)
        if path in ("/v1/tasks", "/v1/agents"):
            return httpx.Response(
                200, json=[], headers={"X-Tasks-Observed-At": timestamp}
            )
        if path == "/health":
            return httpx.Response(200, json={"status": "ok", "timestamp": timestamp})
        # The production optional collection adapter requires an array.
        if path in {
            "/v1/research/domains",
            "/v1/research/intelligence/runs",
            "/v1/research/curricula/readiness",
            "/v1/research/memory-exports",
            "/v1/operational-notes",
            "/v1/research/data-contracts/manifests",
            "/v1/research/data-contracts/builds",
            "/v1/research/alpha-campaigns",
            "/v1/research/memory/dossiers",
            "/v1/codex-auth/recoveries",
            "/v1/agent-governance/charters",
            "/v1/agent-governance/grants",
            "/v1/research/surveillance/sources",
            "/v1/research/surveillance/candidates",
            "/v1/research/surveillance/digests",
            "/v1/research/scientific-fidelity/review-queue",
            "/v1/research/scientific-fidelity/benchmarks",
            "/v1/research/scientific-fidelity/mathematics/capabilities",
        }:
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"generated_at": timestamp})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        initial = await client.poll_changes()
        version = initial["projection_version"]
        event_count = 100
        failed = True
        with pytest.raises(ControlPlaneError):
            await client.poll_changes()
        assert client.projection.cursor == "start"
        assert client._dashboard_cache is initial
        failed = False
        calls.clear()
        before = time.perf_counter()
        await client.poll_changes()
        patch = await client.dashboard_patch(version)
        patch_bytes = len(json.dumps(patch))
        patch_ms = (time.perf_counter() - before) * 1000
        assert calls == ["/v1/mission-control/telemetry/changes", "/v1/operations"]
        assert patch.pop("patch_base") == version
        assert "artifacts" not in patch
        assert patch["provenance"]["sources"]["tasks"]["source_timestamp"] == timestamp
        assert {**initial, **patch} == client._dashboard_cache
        assert "patch_base" not in await client.dashboard_patch("other:1")
        calls.clear()
        before = time.perf_counter()
        full = await client.dashboard(refresh=True)
        full_bytes = len(json.dumps(full))
        full_ms = (time.perf_counter() - before) * 1000
        print(
            f"Full {len(calls)} requests {full_bytes} bytes {full_ms:.1f} ms. Patch 2 requests {patch_bytes} bytes {patch_ms:.1f} ms."
        )
        assert patch_bytes < full_bytes / 10
        for key, value in {**initial, **patch}.items():
            if key not in {"projection_version", "provenance", "operation_summary"}:
                assert full[key] == value
        assert (
            full["operation_summary"]["counts"]
            == patch["operation_summary"]["counts"]
            == {"running": 1}
        )
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_replay_reset_overflow_and_periodic_reconciliation(settings):
    client = ControlPlaneClient(settings)
    pages = []
    reads = []

    async def request(*args, **kwargs):
        return pages.pop(0)

    async def load(keys=None):
        reads.append(keys)
        return {
            "provenance": {
                "sources": {},
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "freshness_threshold_seconds": 45,
            }
        }

    client._request = request
    client._load_dashboard = load
    try:
        pages.append({"status": "ok", "cursor": "first"})
        await client.poll_changes()
        pages.append({"status": "reset", "cursor": "new"})
        await client.poll_changes()
        assert reads == [None, None]
        assert client.projection.cursor == "new"
        pages.extend(
            [
                {"status": "ok", "cursor": str(i), "events": [], "more": True}
                for i in range(4)
            ]
        )
        pages.append({"status": "ok", "cursor": "latest"})
        await client.poll_changes()
        assert not pages and client.projection.cursor == "latest"
        assert reads == [None, None, None]
        empty = {"status": "ok", "cursor": "latest", "events": [], "more": False}
        pages.extend([empty, empty])
        await client.poll_changes()
        assert len(reads) == 3
        client.projection.clocks_at -= 21
        await client.poll_changes()
        assert "agents" in reads[-1] and "health" in reads[-1]
        pages.append({"status": "offline"})
        await client.poll_changes()
        assert client.projection.cursor is None
    finally:
        await client.close()


def test_browser_applies_exact_edits_and_lagged_reader_gets_whole_slice():
    import subprocess
    from pathlib import Path

    from hermes_mission_control.live_projection import Projection

    projection = Projection()
    old = {"tasks": [{"id": i, "message": "old" * 80} for i in range(8)]}
    projection.record(None, old, None, 1)
    new = {"tasks": [{"id": 9, "message": "started"}, *old["tasks"][1:][::-1]]}
    projection.record(old, new, {"tasks"}, 2)
    patch = projection.read(new, old["projection_version"])
    assert patch["row_edits"]["tasks"]["updates"] == [new["tasks"][0]]
    assert "tasks" not in patch
    script = (
        Path(__file__).parents[1] / "src/hermes_mission_control/static/app.js"
    ).read_text()
    helper = script[
        script.index("function applyDashboardPatch") : script.index(
            "async function loadDashboard("
        )
    ]
    subprocess.run(
        [
            "node",
            "-e",
            helper
            + """
    const assert=require("node:assert/strict");
    const [old,patch,expected]=JSON.parse(process.argv[1]);
    assert.deepEqual(applyDashboardPatch(old,patch),expected);
    assert.throws(()=>applyDashboardPatch(expected,patch));
    assert.throws(()=>applyDashboardPatch({...old,tasks:[]},patch));
    """,
            json.dumps([old, patch, new]),
        ],
        check=True,
    )
    newer = {"tasks": new["tasks"][1:]}
    projection.record(new, newer, {"tasks"}, 3)
    assert projection.read(newer, old["projection_version"])["tasks"] == newer["tasks"]
