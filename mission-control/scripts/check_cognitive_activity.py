"""Synthetic browser fixtures only: no authenticated backend or mutations."""

import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.async_api import async_playwright

LABELS = [
    "Scientific literature ingestion",
    "Knowledge recovery",
    "Claim extraction",
    "Retrieval",
    "Synthesis",
    "Hypothesis generation",
    "Experiment analysis",
    "Contradiction investigation",
    "Evidence review",
    "Institutional memory updates",
    "Journal surveillance",
]


async def main():
    out = Path("/tmp/cognitive-activity-check")
    out.mkdir(exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path="/home/omenka/.cache/ms-playwright/chromium-1243/chrome-linux64/chrome",
            headless=True,
        )
        page = await browser.new_page(viewport={"width": 1440, "height": 1100})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        fixture = {
            "schema_version": "cognitive-activity-v1",
            "as_of": "2026-12-11T12:00:00+00:00",
            "since": "2026-12-11T11:45:00+00:00",
            "window": "current",
            "measurements": [
                {
                    "key": f"a{i}",
                    "label": label,
                    "unit": "verified active tasks",
                    "count": 1 if i in [3, 4] else 0,
                    "available": True,
                    "section": "activity",
                    "note": "",
                }
                for i, label in enumerate(LABELS)
            ]
            + [
                {
                    "key": "all_tasks",
                    "label": "Cognitive tasks",
                    "unit": "verified active tasks",
                    "count": 2,
                    "available": True,
                    "section": "center",
                    "note": "",
                }
            ]
            + [
                {
                    "key": f"l{i}",
                    "label": label,
                    "unit": "canonical records",
                    "count": 3,
                    "available": True,
                    "section": "learning",
                    "note": "",
                }
                for i, label in enumerate(
                    [
                        "New sources acquired",
                        "New scientific claims",
                        "New methods identified",
                        "New hypotheses registered",
                        "Negative results preserved",
                        "Institutional beliefs revised",
                    ]
                )
            ],
        }
        unavailable = False

        async def route(req):
            if "/api/knowledge/cognition" not in req.request.url:
                return await req.abort()
            if unavailable:
                return await req.fulfill(status=503, json={"detail": "unavailable"})
            q = parse_qs(urlparse(req.request.url).query)
            response = json.loads(json.dumps(fixture))
            response["window"] = q.get("window", ["current"])[0]
            if "metric" in q:
                m = next(
                    m for m in response["measurements"] if m["key"] == q["metric"][0]
                )
                m["records"] = [
                    {
                        "id": "00000000-0000-0000-0000-000000000001",
                        "object_id": "00000000-0000-0000-0000-000000000002",
                        "kind": "evidence",
                        "label": "Synthetic evidence record",
                        "occurred_at": fixture["as_of"],
                    }
                ]
                m["next_offset"] = None
                response["measurements"] = [m]
            return await req.fulfill(json=response)

        await page.route("**/api/**", route)
        await page.goto(
            "http://127.0.0.1:8799/?demo=1&view=knowledge",
            wait_until="domcontentloaded",
        )
        await page.wait_for_function("state.dashboard && window.InstitutionMotion")
        await page.evaluate("state.demo=false; navigate('knowledge')")
        await page.wait_for_function(
            "document.getElementById('cognitive-count').textContent==='2'"
        )
        assert await page.locator("#cognitive-ring path").count() == 11
        await page.locator("#cognitive-ring path").nth(3).focus()
        await page.keyboard.press("Enter")
        await page.wait_for_selector(".cognitive-record")
        assert "Retrieval" in await page.locator("#cognitive-record-title").inner_text()
        await page.locator("#cognitive-observatory").screenshot(
            path=str(out / "desktop.png")
        )
        await page.locator("#cognitive-window").select_option("7d")
        await page.wait_for_function(
            "document.getElementById('cognitive-count').textContent==='2'"
        )
        await page.emulate_media(reduced_motion="reduce")
        await page.locator("#cognitive-presentation").click()
        title = await page.locator("#cognitive-highlight").inner_text()
        await page.wait_for_timeout(11000)
        assert await page.locator("#cognitive-highlight").inner_text() == title
        await page.set_viewport_size({"width": 390, "height": 844})
        assert not await page.evaluate(
            "document.documentElement.scrollWidth > innerWidth"
        )
        await page.locator("#cognitive-observatory").screenshot(
            path=str(out / "mobile.png")
        )
        unavailable = True
        await page.locator("#cognitive-window").select_option("1d")
        await page.wait_for_function(
            "document.getElementById('cognitive-status').textContent.includes('unavailable')"
        )
        assert await page.locator("#cognitive-count").inner_text() == "\u2014"
        assert await page.locator("#cognitive-ring path").count() == 0
        assert not errors, errors
        await browser.close()
        print(
            "Cognitive UI: keyboard selection, record drill-down, mobile, reduced motion and failure state passed"
        )


asyncio.run(main())
