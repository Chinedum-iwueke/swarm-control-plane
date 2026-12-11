"""Read-only browser checks using explicitly synthetic data; requires Playwright."""
import argparse
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright


async def check(url: str, executable: str | None, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, executable_path=executable)
        page = await browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        # Never exercise a live control-plane action from this test.
        await page.route("**/api/**", lambda route: route.abort())
        await page.goto(f"{url}/?demo=1&view=swarm", wait_until="domcontentloaded")
        await page.wait_for_function("window.InstitutionMotion && state.dashboard")
        await page.evaluate("""() => {
          const now = new Date().toISOString();
          window.motionFixture = structuredClone(state.dashboard);
          motionFixture.provenance = {generated_at:now, freshness:'current'};
          motionFixture.agents = [
            ['research','Senior Researcher','research-proposal'],
            ['engineering','Strategy Engineer','alpha-strategy-engineering'],
            ['knowledge','Memory Steward','research-memory-sync'],
            ['governance','Specification Reviewer','alpha-strategy-review-strategy_spec']
          ].map(([id,display_name,capability]) => ({id, display_name, role:display_name,
            capabilities:[capability],last_heartbeat_at:now,is_enabled:true}));
          motionFixture.tasks = [{id:'synthetic-task',title:'Synthetic method review',
            assigned_agent_id:'governance',status:'queued'}];
          InstitutionMotion.observe(motionFixture);
        }""")
        assert await page.locator("[data-active-total]").inner_text() == "0"
        await page.evaluate("""() => {
          motionFixture = structuredClone(motionFixture);
          motionFixture.tasks[0].status='running';
          motionFixture.tasks[0].execution_observation={state:'running',
            execution_heartbeat_at:new Date().toISOString(),observed_at:new Date().toISOString(),
            lease_expires_at:new Date(Date.now()+60000).toISOString()};
          InstitutionMotion.observe(motionFixture);
        }""")
        assert await page.locator("[data-active-total]").inner_text() == "1"
        assert await page.locator("#institution-events .institution-event").count() == 1
        await page.evaluate("InstitutionMotion.observe(motionFixture)")
        assert await page.locator("#institution-events .institution-event").count() == 1
        await page.screenshot(path=str(output / "institution-desktop.png"), full_page=True)
        await page.locator("[data-motion-pause]").first.click()
        assert await page.locator("body").get_attribute("data-motion") == "quiet"
        await page.locator("[data-motion-pause]").first.click()
        await page.evaluate("navigate('knowledge');setResearchMode('explore')")
        await page.locator("[data-graph-fullscreen]").click()
        assert await page.evaluate("document.fullscreenElement.id") == "graph"
        await page.locator("[data-graph-motion]").click()
        assert await page.locator(".graph-motion-label").is_visible()
        await page.evaluate("renderGraph(state.graphData)")
        assert await page.locator("[data-graph-motion]").get_attribute("aria-pressed") == "true"
        await page.screenshot(path=str(output / "graph-fullscreen.png"))
        await page.evaluate("document.exitFullscreen()")
        await page.emulate_media(reduced_motion="reduce")
        await page.wait_for_function("document.body.dataset.motion === 'quiet'")
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.evaluate("navigate('swarm')")
        assert not await page.evaluate("document.documentElement.scrollWidth > innerWidth")
        await page.screenshot(path=str(output / "institution-mobile.png"), full_page=True)
        await page.evaluate("InstitutionMotion.disconnect()")
        assert await page.locator("[data-active-total]").inner_text() == "0"
        # Verify the canonical-event UI separately from synthetic task transitions.
        await page.unroute("**/api/**")
        event = await page.evaluate("""() => ({id:'activity-fixture',kind:'evidence.retrieved',
          object_id:String(state.graphData.nodes[0].id), object_type:'scientific_object',
          occurred_at:new Date(Date.now()-120000).toISOString(),observed_at:new Date().toISOString(),
          channels:['lexical'],agent_id:null,edge_id:null})""")
        async def activity_route(route):
            if "/api/knowledge/activity" in route.request.url:
                await route.fulfill(json={"schema_version":"knowledge-activity-v1", "items":[event],
                    "next_cursor":"fixture", "replay_cursor":"fixture", "has_more":False,
                    "observed_at":event["observed_at"]})
            else:
                await route.abort()
        await page.route("**/api/**", activity_route)
        await page.evaluate("async () => {state.demo=false; await InstitutionMotion.refreshKnowledge();}")
        assert await page.locator("#knowledge-activity-events .institution-event").count() == 1, await page.locator("#knowledge-activity-status").inner_text()
        assert "Retrieved evidence" in await page.locator("#knowledge-activity-events").inner_text()
        assert "Recorded" in await page.locator("#knowledge-activity-events").inner_text()
        await page.evaluate("InstitutionMotion.refreshKnowledge()")
        assert await page.locator("#knowledge-activity-events .institution-event").count() == 1
        assert await page.locator(".institution-graph-event").count() == 0
        await page.emulate_media(reduced_motion="no-preference")
        await page.evaluate("navigate('knowledge');setResearchMode('explore')")
        event["id"] = "fresh-activity-fixture"
        await page.locator('#graph').scroll_into_view_if_needed()
        event["occurred_at"] = await page.evaluate("new Date().toISOString()")
        await page.evaluate("InstitutionMotion.refreshKnowledge()")
        assert await page.locator(".institution-graph-event").count() == 1
        await page.wait_for_timeout(900)
        await page.evaluate("InstitutionMotion.refreshKnowledge()")
        assert await page.locator(".institution-graph-event").count() == 0
        await page.unroute("**/api/**")
        await page.route("**/api/**", lambda route: route.abort())
        await page.evaluate("InstitutionMotion.refreshKnowledge()")
        assert await page.locator("#knowledge-activity-events .institution-event").count() == 0
        assert not errors, errors
        await browser.close()
        print("Institution motion browser checks passed (synthetic, no production access).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8799")
    parser.add_argument("--chromium")
    parser.add_argument("--output", type=Path, default=Path("/tmp/institution-motion-check"))
    args = parser.parse_args()
    asyncio.run(check(args.url, args.chromium, args.output))
