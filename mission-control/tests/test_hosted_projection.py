import asyncio

import httpx
import pytest

from hermes_mission_control.control_plane import ControlPlaneClient
from hermes_mission_control.overview_events import OverviewEventBroker


@pytest.mark.asyncio
async def test_vm2_observes_without_mac_or_browser():
    observed = asyncio.Event()

    async def load():
        observed.set()
        return {}

    broker = OverviewEventBroker(load, always_on=True, poll_seconds=0.01)
    await broker.start()
    try:
        await asyncio.wait_for(observed.wait(), timeout=1)
        assert not broker._subscribers
    finally:
        await broker.stop()


@pytest.mark.asyncio
async def test_companion_uses_authenticated_summary_and_version(settings):
    paths = []
    settings.vm2_projection = True

    def handle(req):
        assert req.headers["authorization"].startswith("Bearer ")
        paths.append((req.url.path, dict(req.url.params)))
        return httpx.Response(200, json={})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handle))
    try:
        await client.hosted_summary()
        await client.dashboard()
        await client.dashboard_patch("epoch:15")
    finally:
        await client.close()
    root = "/v1/mission-control/hosted"
    assert paths == [
        (root + "/summary", {}),
        (root + "/dashboard", {"refresh": "false"}),
        (root + "/dashboard", {"since": "epoch:15"}),
    ]
    settings.hosted = True
    with pytest.raises(ValueError):
        settings.prepare()
