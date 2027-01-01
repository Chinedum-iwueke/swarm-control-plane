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
      await page.locator('.nav-item[data-view="command"]').click();
      // Desktop used to clip the last stages behind the inspector.
      await page.locator(".autonomy-hero-main").click();
      const canvas = page.locator("#autonomy-canvas");
      const last = canvas.locator('[data-autonomy-stage="admit"]');
      const inspector = page.locator("#autonomy-inspector");
      const right = page.getByRole("button", {name:"Scroll stages right"});
      const left = page.getByRole("button", {name:"Scroll stages left"});
      for (const width of [1440, 1280, 390, 320]) {
        await page.setViewportSize({width,height:850});
        await canvas.evaluate(el => el.scrollLeft = 0);
        await right.press("Enter");
        await page.waitForFunction(() => document.querySelector("#autonomy-canvas").scrollLeft > 0);
        await canvas.evaluate(el => el.scrollLeft = el.scrollWidth);
        assert(await last.evaluate(el => el.getBoundingClientRect().right <= el.closest("#autonomy-canvas").getBoundingClientRect().right - 4));
        await last.click();
        await page.evaluate(() => renderAutonomy());
        assert.equal(await inspector.locator("h2").innerText(), "Promote");
        assert(await canvas.evaluate(el => el.scrollLeft + el.clientWidth >= el.scrollWidth - 1));
        assert(await inspector.evaluate(el => el.scrollWidth <= el.clientWidth));
        assert(await inspector.locator(".status").first().evaluate(el => getComputedStyle(el).display === "inline-flex" || getComputedStyle(el).display === "flex"));
        await left.click();
        await page.waitForFunction(() => {
          const el = document.querySelector("#autonomy-canvas");
          return el.scrollLeft + el.clientWidth < el.scrollWidth;
        });
      }
      await page.setViewportSize({width:1280,height:850});
      await page.locator('.nav-item[data-view="command"]').click();
      await page.evaluate(() => {
        const long = "x".repeat(220);
        state.dashboard.proposals = Array.from({length:9}, (_, id) => ({
          id, status:"proposed", proposal:{summary:"Review proposal " + id + " " + long, recommended_action:"review"}
        }));
        state.dashboard.control_scopes = Array.from({length:6}, (_, i) => ({
          scope_key:"Scope " + i + long, scope_type:"workflow", is_paused:i === 5, reason:long
        }));
        renderAttention();
        renderControls();
      });
      const queue = page.locator("#attention-list");
      const scopes = page.locator("#controls");
      const rail = page.locator(".attention-rail");
      assert.equal(await queue.locator("details").count(), 4);
      assert.equal(await queue.locator("details button:visible").count(), 0);
      await queue.locator("summary").first().press("Enter");
      await queue.locator("summary").nth(1).click();
      assert.equal(await queue.locator("details[open]").count(), 1);
      await queue.getByText("Next").click();
      await queue.locator("summary").first().click();
      await page.evaluate(() => {
        state.dashboard.proposals.unshift({...state.dashboard.proposals[0], id:99});
        renderAttention();
      });
      assert.equal(await queue.locator("details[open]").getAttribute("data-key"), "proposal:4");
      assert.equal(await queue.locator("details[open] button").innerText(), "Review proposal");
      assert.equal(await scopes.isVisible(), false);
      await rail.getByText("Governance", {exact:false}).first().click();
      assert.match(await scopes.locator("summary").first().innerText(), /Paused/);
      await scopes.locator("summary").first().click();
      for (const width of [1440, 1100, 390, 320]) {
        await page.setViewportSize({width,height:850});
        assert(await scopes.isVisible());
        assert(await rail.evaluate(el => el.scrollWidth <= el.clientWidth), "rail overflow at "+width);
      }
      await page.setViewportSize({width:1280,height:850});
      await queue.locator("details[open] button").click();
      assert.match(await page.locator("#inspector-title").innerText(), /^Review proposal 4 /);
      await page.locator("#close-inspector").click();
      await page.locator("#attention-count").click();
      assert.equal(await queue.isVisible(),false);
      await page.reload();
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
      await page.waitForSelector(".atlas-ink");
      await page.locator('[data-tool="classic"]').click();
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
      await page.waitForSelector(".atlas-ink");
      await page.locator('[data-tool="classic"]').click();
      await page.waitForSelector("#graph svg");
      assert.deepEqual(errors,[]);
      console.log("All navigation tabs, graph deep link, reader and thread list passed");
    } finally { if(errors.length) console.error(errors); }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
