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
      await page.goto("http://localhost/?demo=1&view=autonomy");
      await page.waitForSelector(".autonomy-stage");
      await page.evaluate(()=>{
        state.workflows={items:["running","queued","waiting_approval"].map((state,i)=>({
          title:"Hypothesis discovery review", instance_id:String(i),state
        }))};
        renderAutonomy();
      });
      assert.equal(await page.locator(".autonomy-connector.is-live,.autonomy-stage.stage-active").count(),0);
      const version="mission-control-telemetry-v1";
      let source="current", count=0, status=200, hold=null;
      const id=()=>String(count);
      await page.route("**/api/telemetry/**",async route=>{
        const url=new URL(route.request().url());
        const now=new Date().toISOString();
        const base={schema_version:version,observed_at:now,synthetic:false};
        if(url.pathname.endsWith("/snapshot"))return route.fulfill({json:{...base,tasks:[],agents:[]}});
        if(hold)await hold;
        if(status!==200)return route.fulfill({status,json:{}});
        return route.fulfill({json:{...base,window:url.searchParams.get("window"),retention_gap:false,
          sources:Object.fromEntries(["tasks","knowledge","approvals","health"].map(k=>[k,{state:k==="knowledge"?source:"current"}])),
          events:[{...base,source:"knowledge",source_event_id:id(),id:"knowledge:"+id(),occurred_at:now,
            kind:"knowledge.retrieved",fact_class:"recorded_event",object_id:"object",
            provenance:[{source:"knowledge",record_id:id()}]}],has_more:false}});
      });
      await page.evaluate(()=>{
        navigate("swarm");
        state.demo=false;
        window.pulses=[];
        InstitutionMotion.recorded=events=>pulses.push(...events.map(e=>e.id));
      });
      const refresh=()=>page.evaluate(()=>InstitutionTelemetry.refresh(true));
      const received=()=>page.evaluate(()=>pulses.slice());
      const label=page.locator("#knowledge-activity-status");
      await refresh();await refresh();
      assert.deepEqual(await received(),["knowledge:0"]);
      for(source of ["degraded","catching_up"]){
        count++;await refresh();
        assert((await label.innerText()).includes(source.replace("_"," ")));
      }
      source="current";
      count++;
      await page.locator("#telemetry-window").selectOption("1d");
      await page.waitForFunction(()=>document.querySelector("#knowledge-activity-status").textContent.includes("Historical"));
      assert.deepEqual(await received(),["knowledge:0"]);
      status=409;
      await page.locator("#telemetry-window").selectOption("live");
      await page.waitForFunction(()=>document.querySelector("#knowledge-activity-status").textContent.includes("reset"));
      status=503;
      await refresh();
      assert.match(await label.innerText(),/Disconnected/);
      assert.equal(await page.locator("[data-telemetry-event]").count(),0);
      status=200;
      let release;
      hold=new Promise(r=>release=r);
      const inflight=page.waitForRequest("**/api/telemetry/events*");
      const done=refresh();
      await inflight;
      await page.locator("#telemetry-pause").click();
      release();
      await done;
      assert.match(await label.innerText(),/paused/);
      assert.deepEqual(await received(),["knowledge:0"]);
      assert.deepEqual(errors,[]);
      console.log("Activity truth passed: workflow, duplicate, degraded, backlog, history, reset, disconnect, pause race.");
    } finally {if(errors.length)console.error(errors);}
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
