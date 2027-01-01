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
      await page.goto("http://localhost/?demo=1&view=approvals");
      await page.waitForSelector("#approval-kind");
      const posts=[];
      const c={id:"a",campaign_digest:"c".repeat(64),objective:"Review example",campaign_key:"sample",blocker:""};
      const m={id:"b",mandate_digest:"a".repeat(64),status:"awaiting_approval",objective:"M",valid_from:"2020-01-01",valid_until:"2099-01-01",specification:{mandate_kind:"thematic"},budget:{limit:2}};
      await page.route("**/api/approvals/**",route=>{
        const req=route.request();
        if(req.method()==="POST"){posts.push([req.url(),req.postDataJSON()]);return route.fulfill({status:409,json:{detail:"Changed"}})}
        return route.fulfill({json:req.url().endsWith("/research")?{campaigns:[c,{...c,id:"blocked",blocker:"Linked mandate is expired."}],mandates:[m]}:c});
      });
      await page.evaluate(async()=>{
        state.demo=false;
        Object.assign(state.dashboard,{
          authority:{policy:{version:"revision-"+"a".repeat(45),status:"active",manifest_digest:"1".repeat(64)}},
          missions:[{id:"mission",supervision_enabled:true,supervision_status:"pending_approval",manifest_digest:"1".repeat(64),manifest:{},objective:"Test plan"}],
          research_cycles:[{id:"question",status:"awaiting_brief",question:"Review this question",question_digest:"2".repeat(64)}],
          proposals:[{id:"proposal",status:"proposed",proposal:{summary:"Review this idea"}}]
        });
        await refreshResearchInbox();
      });
      for(const width of [1440,1100,390,320]){
        await page.setViewportSize({width,height:850});
        assert(await page.locator(".policy-panel").evaluate(el=>el.scrollWidth<=el.clientWidth && [...el.querySelectorAll(".policy-row strong")].every(s=>s.getBoundingClientRect().right<=s.nextElementSibling.getBoundingClientRect().left)));
      }
      await page.setViewportSize({width:1440,height:900});
      await page.locator("#approval-kind").selectOption("Campaign");
      await page.locator('[data-approval-view="blocked"]').click();
      assert.match(await page.locator("#approval-list").innerText(),/Linked mandate is expired/);
      await page.locator('[data-approval-view="actionable"]').click();
      await page.getByRole("button",{name:"Review campaign"}).click();
      const dialog=page.locator("dialog[open]");
      await dialog.locator("textarea").fill("Synthetic test rationale");
      await dialog.getByText("Activate campaign").click();
      assert.equal(posts.length,0);
      await dialog.locator('input[type="checkbox"]').check();
      await dialog.getByText("Activate campaign").click();
      await dialog.locator("[role=alert]").waitFor();
      assert.deepEqual(posts,[["http://localhost/api/approvals/campaigns/a/activate",{expected_campaign_digest:c.campaign_digest,acknowledge_no_capital:true,reason:"Synthetic test rationale"}]]);
      await page.keyboard.press("Escape");
      for(const kind of ["Mandate","Mission","Question","Proposal"]){
        await page.locator("#approval-kind").selectOption(kind);
        await page.locator("[data-founder-review]").first().click();
        if(kind==="Proposal")await page.locator("#inspector.open").waitFor();
        else {await dialog.waitFor();await page.keyboard.press("Escape");}
      }
      assert.equal(posts.length,1);
      assert.deepEqual(errors,[]);
      console.log("Approval routes and policy layout passed");
    } finally {if(errors.length) console.error(errors);}
  } finally {await browser.close();}
})().catch(e=>{console.error(e); process.exitCode=1;});
