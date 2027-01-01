// No external traffic. With --postgres use the isolated migrated fixture for real outbox clocks.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(__dirname, "../src/hermes_mission_control/static");
const postgres = process.argv.includes("--postgres");
(async () => {
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  let child;
  try {
    const fixture=[];
    if(postgres) {
      child=require("node:child_process").spawn(path.resolve(root,"../../../../backend/.venv/bin/python"),
        [path.resolve(__dirname,"../operations/timeline_fixture.py")],{stdio:["pipe","pipe","inherit"]});
      require("node:readline").createInterface({input:child.stdout}).on("line",line=>fixture.shift()(JSON.parse(line)));
      child.on("exit",()=>{if(fixture.length) fixture.shift()(null);});
      assert((await new Promise(resolve=>fixture.push(resolve)))?.ready);
    }
    const send=msg=>new Promise(resolve=>{fixture.push(resolve);child.stdin.write(JSON.stringify(msg)+"\n");});
    const page=await browser.newPage({viewport:{width:1280,height:880}});
    page.setDefaultTimeout(7000);
    const errors=[], cursors=[];
    page.on("pageerror",e=>errors.push(e.stack));
    let events=[], more=false, sequence=0, failed=false;
    const version="mission-control-telemetry-v1";
    const sources=Object.fromEntries(["tasks","knowledge","approvals","health"].map(k=>[k,{state:"current"}]));
    const stamp=()=>new Date().toISOString();
    const completion=id=>{
      const now=stamp();
      return {id:"tasks:"+id,source_event_id:id,source:"tasks",kind:"agent.task.completed",
        schema_version:version,synthetic:false,fact_class:"recorded_event",occurred_at:now,
        observed_at:now,enqueued_at:now,task_id:"t",agent_id:"a",provenance:[{source:"tasks",record_id:id}],
        details:{source_event_type:"task_completed",attempt:2,journal_source:"alpha_discovery"}};
    };
    await page.route("**/*", async route=>{
      const url=new URL(route.request().url());
      if(url.origin!=="http://localhost")return route.abort();
      if(!url.pathname.startsWith("/api/")) {
        const file=url.pathname==="/"?"index.html":url.pathname.slice("/static/".length);
        return route.fulfill({path:path.join(root,file)});
      }
      assert.equal(route.request().method(),"GET");
      const base={schema_version:version,observed_at:stamp(),synthetic:false};
      if(url.pathname.endsWith("/snapshot"))return route.fulfill({json:{...base,tasks:[],agents:[]}});
      if(url.pathname.endsWith("/events")) {
        const cursor=url.searchParams.get("cursor");
        cursors.push(cursor);
        if(postgres)return route.fulfill({json:await send({cursor})});
        if(failed){failed=false;return route.fulfill({status:409,json:{}});}
        const pending=more;
        more=false;
        return route.fulfill({json:{...base,window:url.searchParams.get("window"),sources,retention_gap:false,
          has_more:pending,next_cursor:"c"+(++sequence),events}});
      }
      if(url.pathname==="/api/decision-journal")return route.fulfill({json:{items:[]}});
      if(url.pathname.startsWith("/api/decision-journal/"))return route.fulfill({json:{
        event_id:url.pathname.split("/").at(-1),task_id:"t",agent_id:"a",attempt:2,status:"recorded",
        entries:[{decision:"Await data",alternatives:[],checks:[],evidence:[],rationale:"Incomplete series"}]}});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=agents");
    await page.waitForFunction(()=>state.dashboard?.agents);
    await page.evaluate(async()=>{
      state.demo=false;
      window.seenPulses=[];
      InstitutionMotion.recorded=items=>seenPulses.push(...items.map(e=>e.id));
      await InstitutionTelemetry.refresh(true);
    });
    const samples=()=>page.evaluate(()=>InstitutionTelemetry.latencySamples());
    if(postgres) {
      for(let i=0;i<8;i++) {
        await page.waitForTimeout(60+85*i);
        const {id}=await send({publish:true});
        await page.locator(`#agents [data-timeline-id="tasks:${id}"]`).waitFor();
        await page.waitForFunction(n=>InstitutionTelemetry.latencySamples().length>=n,i+1);
      }
      const values=await samples();
      console.log("PostgreSQL outbox to Chromium visible frame (ms)", JSON.stringify(values));
      assert.equal(values.length,8);
      assert(Math.max(...values)<=2000);
    } else {
      await page.getByRole("button",{name:"Decision journal",exact:true}).click();
      await page.getByText("No matching completions recorded.").waitFor();
      const id="9007199254740993";
      events=[completion(id)];more=true;
      await page.evaluate(()=>{for(let i=0;i<10;i++)document.dispatchEvent(new Event("institution.changed"));});
      await page.locator('[data-completion="'+id+'"]').waitFor();
      await page.waitForFunction(()=>InstitutionTelemetry.latencySamples().length);
      await page.waitForTimeout(180);
      assert(cursors.includes("c2"));
      for(const view of ["agents","activity","swarm"]) {
        assert.equal(await page.locator(`#${view} [data-timeline-id="tasks:${id}"]`).count(),1);
      }
      await page.evaluate(()=>InstitutionTelemetry.refresh(true));
      assert.deepEqual(await page.evaluate(()=>seenPulses),["tasks:"+id]);
      assert.equal((await samples()).length,1);
      await page.getByText("Incomplete series").waitFor();
      const next="9007199254740994";
      events=[completion(next)];
      await page.evaluate(()=>InstitutionTelemetry.refresh(true));
      assert.equal(await page.locator("[data-completion]").count(),2);
      assert.equal(await page.locator('[data-completion="'+id+'"][open]').count(),1);
      assert.equal(await page.locator('[data-completion="'+next+'"][open]').count(),0);
      await page.evaluate(()=>closeInspector());
      await page.locator("#agents [data-timeline-journal]").first().click();
      await page.getByText("Incomplete series").waitFor();
      await page.evaluate(()=>{closeInspector();navigate("swarm");});
      failed=true;
      await page.evaluate(()=>InstitutionTelemetry.refresh(true));
      await page.waitForFunction(()=>document.querySelector("[data-telemetry-event]"));
      assert.equal(cursors.at(-1),null);
      assert.match(await page.locator("#knowledge-activity-status").innerText(),/gap/i);
      assert.deepEqual(await page.evaluate(()=>seenPulses),["tasks:"+id,"tasks:"+next]);
      await page.locator("#telemetry-window").selectOption("1d");
      await page.waitForFunction(()=>document.querySelector("#knowledge-activity-status").textContent.includes("Historical"));
      assert.deepEqual(await page.evaluate(()=>seenPulses),["tasks:"+id,"tasks:"+next]);
      await page.setViewportSize({width:375,height:790});
      await page.evaluate(()=>navigate("agents"));
      assert(await page.locator("#agents .timeline-strip").evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      console.log("Timeline sync, catch-up, deduplication, journal, cursor recovery and history passed");
    }
    assert.deepEqual(errors,[]);
  } finally {await browser.close();child?.stdin.end();}
})().catch(error=>{console.error(error);process.exitCode=1;});
