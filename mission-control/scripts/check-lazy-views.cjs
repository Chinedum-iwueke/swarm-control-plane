// Offline Chromium smoke test. All network requests use the local static tree.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(__dirname, "../src/hermes_mission_control/static");
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.stack));
    page.setDefaultTimeout(6000);
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if(url.origin !== "http://localhost" || url.pathname.startsWith("/api/")) return route.abort();
      const file = url.pathname === "/" ? "index.html" : url.pathname.slice("/static/".length);
      return route.fulfill({path:path.join(root, file)});
    });
    try {
      await page.goto("http://localhost/?demo=1&view=work");
      await page.waitForSelector("#work.active .conversation-list-item",{state:"attached"});
      assert.equal(await page.locator("#close-inspector").count(),1);
      assert.equal(await page.locator("#graph, #library-reader").count(),0);
      // Exercise the real composer against an isolated list response.
      const writes = [];
      page.on("request", req => { if (req.method() === "POST") writes.push(req.url()); });
      await page.route("**/api/conversations", route => route.fulfill({json: []}));
      assert.equal(await page.locator("#intake-dialog, #intake-form").count(), 0);
      for (const view of ["command","missions","tasks","proposals"]) {
        await page.locator('.nav-item[data-view="'+view+'"]').click();
        await page.evaluate(() => { state.demo = false; });
        const loaded = page.waitForResponse("**/api/conversations");
        await page.locator("#"+view+" [data-new-request]").click();
        await loaded;
        await page.waitForSelector("#work.active #conversation-message:enabled:focus");
        assert.equal(await page.locator("#conversation-title").textContent(), "New thread");
        assert.equal(new URL(page.url()).searchParams.get("view"), "work");
        await page.evaluate(() => { state.demo = true; });
      }
      assert.deepEqual(writes, []);
      await page.locator('[data-view="knowledge"]').click();
      await page.locator("#research-tab-explore").click();
      await page.waitForSelector("#graph svg");
      await page.locator("#research-tab-library").click();
      await page.locator("[data-library-id]").first().click();
      await page.waitForSelector("#library-reader-back");
      await page.locator("#library-reader-back").click();
      for(const view of await page.locator(".nav-item").evaluateAll(items=>items.map(i=>i.dataset.view))){
        await page.locator('.nav-item[data-view="'+view+'"]').click();
        await page.waitForSelector("#"+view+".active");
      }
      await page.goto("http://localhost/?demo=1&view=knowledge&workspace=explore");
      await page.waitForSelector("#graph svg");
      assert.deepEqual(errors,[]);
      console.log("All navigation tabs, graph deep link, reader and thread list passed");
    } finally { if(errors.length) console.error(errors); }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
