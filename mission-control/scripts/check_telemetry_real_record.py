"""Opt-in staged real-record commissioning, not a deployed transport test.

Issues one authorized lexical retrieval through the existing VM2 API. The candidate
reader runs read-only against that database. Its genuine response is forwarded to
the preview browser, with no altered timestamps or invented graph nodes.
"""

import argparse
import asyncio
import json
from pathlib import Path

from playwright.async_api import async_playwright


async def probe(retrieve=False):
    command = "sudo -n docker exec -e PYTHONPATH=/app swarm-api python /tmp/mc-telemetry-audit-20261211/mission-control/scripts/probe_telemetry.py /tmp/mc-telemetry-audit-20261211"
    command += " --verify-retrieval" if retrieve else " --window 1h"
    process = await asyncio.create_subprocess_exec(
        "timeout",
        "60s",
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        "vm2",
        command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    output, _error = await process.communicate()
    if process.returncode:
        raise RuntimeError(
            f"Authorized probe failed with exit code {process.returncode}"
        )
    return json.loads(output)


async def check(url, executable, output):
    output.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=executable, headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 1000})
        await page.route("**/api/**", lambda route: route.abort())
        await page.goto(url + "/?view=knowledge", wait_until="domcontentloaded")
        await page.wait_for_function("window.InstitutionTelemetry")
        await page.locator("#telemetry-pause").evaluate("(button) => button.click()")
        await page.evaluate("navigate('knowledge');setResearchMode('explore')")
        result = await probe(True)
        assert result["authorized_retrieval"]["status"] == 200
        root = result["authorized_retrieval"]["object_ids"][0]
        assert any(n["id"] == root for n in result["graph"]["nodes"]), result["graph"]
        events = [
            e
            for e in result["page"]["events"]
            if e["kind"] == "knowledge.retrieved" and e["object_id"] == root
        ]
        assert events, result["page"]["sources"]
        latest = max(events, key=lambda e: e["occurred_at"])
        await page.unroute("**/api/**")

        async def route(request):
            if "/api/telemetry/snapshot" in request.request.url:
                await request.fulfill(json=result["snapshot"])
            elif "/api/telemetry/events" in request.request.url:
                await request.fulfill(json=result["page"])
            else:
                await request.abort()

        await page.route("**/api/**", route)
        await page.evaluate(
            "graph => {state.graphScope='canonical';renderGraph({...graph,scope:'canonical'});}",
            result["graph"],
        )
        await page.locator("#graph").scroll_into_view_if_needed()
        await page.locator("#telemetry-pause").evaluate("(button) => button.click()")
        try:
            await page.wait_for_selector(
                f'[data-graph-node="{root}"].institution-graph-event',
                state="attached",
                timeout=5000,
            )
        except Exception:
            await page.screenshot(
                path=str(output / "real-event-failure.png"), full_page=True
            )
            print(
                await page.evaluate(
                    """({root,at}) => ({demo:state.demo,view:state.activeView,mode:state.researchMode,motion:document.body.dataset.motion,age:Date.now()-Date.parse(at),nodes:document.querySelectorAll('[data-graph-node]').length,root:!!document.querySelector(`[data-graph-node="${root}"]`),status:document.querySelector('#knowledge-activity-status').textContent})""",
                    {"root": root, "at": latest["occurred_at"]},
                )
            )
            raise
        await page.screenshot(path=str(output / "real-event-graph.png"))
        await page.evaluate("navigate('swarm')")
        result = await probe(False)
        await page.locator("#telemetry-window").select_option("1h")
        await page.wait_for_function(
            "document.querySelector('#knowledge-activity-status').textContent.includes('Historical')"
        )
        await page.locator(f'[data-telemetry-event="{latest["id"]}"]').click()
        assert (
            latest["source_event_id"]
            in await page.locator("#telemetry-inspector pre").inner_text()
        )
        await page.screenshot(
            path=str(output / "real-event-history.png"), full_page=True
        )
        print(
            json.dumps(
                {
                    "scope": "staged real-record browser integration; not deployed proxy/SSE",
                    "object_id": root,
                    "event_id": latest["id"],
                    "occurred_at": latest["occurred_at"],
                    "correlation_id": latest["correlation_id"],
                    "projection_seconds": result["elapsed_seconds"],
                    "graph_pulse_verified": True,
                    "historical_inspection_verified": True,
                }
            )
        )
        await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8799")
    parser.add_argument("--chromium", required=True)
    parser.add_argument(
        "--output", type=Path, default=Path("/tmp/telemetry-real-record")
    )
    args = parser.parse_args()
    asyncio.run(check(args.url, args.chromium, args.output))
