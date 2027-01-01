"""Isolated transport/replay/UI checks. All API responses are synthetic."""

import argparse
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright


async def check(url, executable, output):
    output.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=executable, headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        calls = []
        reply = {"status": 200, "events": [], "more": False}
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.route("**/api/**", lambda route: route.abort())
        await page.goto(url + "/?demo=1&view=swarm", wait_until="domcontentloaded")
        await page.wait_for_function("window.InstitutionTelemetry && state.dashboard")
        assert (
            "SYNTHETIC" in await page.locator("#knowledge-activity-status").inner_text()
        )
        await page.unroute("**/api/**")

        async def route(request):
            path = request.request.url
            if "/api/telemetry/" not in path:
                await request.abort()
                return
            calls.append(path)
            now = await page.evaluate("new Date().toISOString()")
            if "snapshot" in path:
                body = {
                    "schema_version": "mission-control-telemetry-v1",
                    "observed_at": now,
                    "tasks": [],
                    "agents": [],
                    "synthetic": False,
                }
                await request.fulfill(json=body)
                return
            if reply["status"] != 200:
                await request.fulfill(
                    status=reply["status"], json={"detail": "test failure"}
                )
                return
            await request.fulfill(
                json={
                    "schema_version": "mission-control-telemetry-v1",
                    "observed_at": now,
                    "synthetic": False,
                    "events": reply["events"],
                    "window": "1d" if "window=1d" in path else "live",
                    "sources": {key: {"state": "current"} for key in ("tasks","knowledge","approvals","health")},
                    "has_more": reply["more"],
                    "next_cursor": "fixture",
                    "replay_cursor": "replay",
                    "retention_gap": False,
                }
            )

        await page.route("**/api/**", route)
        # Demonstration must never call the live API, even on explicit refresh.
        await page.evaluate("InstitutionTelemetry.refresh(true)")
        assert not calls
        await page.evaluate(
            "navigate('knowledge');setResearchMode('explore');state.demo=false"
        )
        event = await page.evaluate(
            """() => ({schema_version:'mission-control-telemetry-v1',id:'knowledge:fixture-1',kind:'knowledge.retrieved',object_id:String(state.graphData.nodes[0].id),task_id:null,source:'knowledge',fact_class:'recorded_event',source_event_id:'fixture-1',occurred_at:new Date().toISOString(),observed_at:new Date().toISOString(),correlation_id:'fixture-query',causation_id:null,provenance:[{source:'knowledge',record_id:'fixture-1'}],details:{channels:['lexical']},synthetic:false})"""
        )
        reply["events"] = [event]
        await page.locator("#graph").scroll_into_view_if_needed()
        await page.evaluate("InstitutionTelemetry.refresh(true)")
        assert await page.locator(".institution-graph-event").count() == 1
        await page.wait_for_timeout(900)
        await page.evaluate("InstitutionTelemetry.refresh(true)")
        assert await page.locator(".institution-graph-event").count() == 0
        assert await page.locator("[data-telemetry-event]").count() == 1
        await page.evaluate("navigate('swarm')")
        await page.locator("[data-telemetry-event]").click()
        assert (
            "fixture-query" in await page.locator("#telemetry-inspector").inner_text()
        )
        await page.locator("#telemetry-window").select_option("1d")
        await page.wait_for_function(
            "document.querySelector('#knowledge-activity-status').textContent.includes('Historical')"
        )
        assert await page.locator("[data-telemetry-event]").count() == 1
        assert "window=1d" in calls[-1]
        await page.screenshot(
            path=str(output / "telemetry-desktop.png"), full_page=True
        )
        await page.set_viewport_size({"width": 390, "height": 844})
        assert not await page.evaluate(
            "document.documentElement.scrollWidth>innerWidth"
        )
        await page.screenshot(path=str(output / "telemetry-mobile.png"), full_page=True)
        reply["status"] = 409
        await page.evaluate("InstitutionTelemetry.refresh(true)")
        assert "reset" in await page.locator("#knowledge-activity-status").inner_text()
        assert await page.locator("[data-telemetry-event]").count() == 0
        assert (
            await page.locator("#telemetry-inspector").get_attribute("hidden")
            is not None
        )
        reply["status"] = 503
        await page.evaluate("InstitutionTelemetry.refresh(true)")
        assert (
            "Disconnected"
            in await page.locator("#knowledge-activity-status").inner_text()
        )
        await page.locator("#telemetry-pause").click()
        count = len(calls)
        await page.evaluate("InstitutionTelemetry.refresh(true)")
        assert len(calls) == count
        assert not errors, errors
        await browser.close()
        print(
            "Telemetry browser checks passed: demo isolation, replay, dedup, exact-node motion, history, disconnect, pause, mobile."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8799")
    parser.add_argument("--chromium")
    parser.add_argument("--output", type=Path, default=Path("/tmp/telemetry-check"))
    args = parser.parse_args()
    asyncio.run(check(args.url, args.chromium, args.output))
