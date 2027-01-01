const {chromium}=require("playwright-core");
const assert=require("node:assert/strict");
const path=require("node:path");
const root=path.resolve(__dirname,"../src/hermes_mission_control/static");
const id=i=>"11111111-1111-4111-8111-"+String(i).padStart(12,"0");
const hash=i=>i.toString(16).padStart(64,"0");
const campaigns=[1,2].map(i=>({id:id(i),campaign_digest:hash(i),status:"running",campaign_key:"Market response · v"+i}));
const cases=[
  ["campaign_registered","forward"],["campaign_activated","forward"],["method_review_routed","review"],
  ["strategy_correction_created","rework"],["execution_task_created","forward"],
  ["campaign_reconciliation_failed","failure"],["campaign_reconciliation_recovered","retry"],
  ["execution_task_consumed","forward"],["attempt_retained","retained"],["method_review_routed","review"],
  ["strategy_correction_created","rework"],["execution_task_created","forward"]
];
const clock=()=>new Date().toISOString();
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1100}});
    const calls=[],errors=[];
    page.on("pageerror",e=>errors.push(e.stack));
    page.setDefaultTimeout(7500);
    let n=8,mode="normal",block,release;
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url()),p=url.pathname,q=url.searchParams;
      if(url.origin!=="http://localhost")return route.abort();
      if(!p.startsWith("/api/"))return route.fulfill({path:path.join(root,p==="/"?"index.html":p.slice(8))});
      const now=clock(),base={observed_at:now,schema_version:"mission-control-telemetry-v1",synthetic:false};
      if(p.endsWith("/telemetry/snapshot"))return route.fulfill({json:{...base,tasks:[],agents:[]}});
      if(p.endsWith("/telemetry/events"))return route.fulfill({json:{...base,window:"live",retention_gap:false,has_more:false,
        sources:Object.fromEntries(["tasks","knowledge","approvals","health"].map(k=>[k,{state:"current"}])),events:[]}});
      if(!p.startsWith("/api/research/"))return route.abort();
      calls.push(url);
      if(p.endsWith("/inspection")){
        return route.fulfill({json:{observed_at:now,campaign:{id:id(1),key:"Test",digest:hash(1),observation:{},tasks:[]},
          task:{id:id(3),number:"BT-12",attempt:2,latest_attempt:2,events:[],measurements:[]}}});
      }
      if(!p.endsWith("/campaign-loop"))return route.abort();
      const c=campaigns.find(c=>c.id===q.get("campaign_id"));
      assert.equal(q.get("digest"),c.campaign_digest);
      if(block&&c===campaigns[0])await block;
      const before=Number(q.get("before"))||null,end=before?before-1:n;
      const events=cases.slice(0,end).map(([type,category],i)=>({type,category,id:String(110+i),sequence:i+1,at:now,
        previous:i?hash(i+20):null,digest:hash(i+21),...(i===8?{outcome:"negative",attempt_id:id(5),attempt_digest:hash(61)}:{})})).slice(-8);
      if(mode==="gap")events.at(-1).previous=hash(999);
      return route.fulfill({json:{schema_version:"campaign-loop-v1",observed_at:now,campaign_id:c.id,
        digest:mode==="wrong"?hash(100):c.campaign_digest,before,task_before:null,
        observation:{recorded_status:"running",phase:"research_execution",next_action:"review_retained_evidence",freshness:mode==="stale"?"stale":"current"},
        events,more:end>8,more_tasks:false,tasks:["task_started","task_requeued","task_failed"].map((type,i)=>({
          id:String(9007199254740999n-BigInt(i)),at:now,type,stage:"execute",task_id:id(3),number:"BT-12",attempt:i?1:2}))}});
    });
    await page.goto("http://localhost/?demo=1&view=autonomy");
    await page.waitForFunction(()=>state.dashboard?.agents);
    assert.equal(calls.length,0);
    await page.evaluate(async campaigns=>{
      state.demo=false;state.dashboard.alpha_campaigns=campaigns;state.dashboard.control_scopes=[];
      window.moves=0;
      const animate=Element.prototype.animate;
      Element.prototype.animate=function(...args){if(this.matches(".loop-particle"))window.moves++;return animate.apply(this,args);};
      await InstitutionTelemetry.refresh(true);renderAutonomy();
    },campaigns);
    const trace=page.locator("#campaign-loop");
    const event=i=>trace.locator('[data-sequence="'+i+'"]');
    const wake=()=>page.evaluate(()=>document.dispatchEvent(new Event("institution.changed")));
    const moves=()=>page.evaluate(()=>window.moves);
    await event(8).waitFor();
    await trace.scrollIntoViewIfNeeded();
    assert.equal(await moves(),0);
    await event(4).click();
    n=9;await wake();
    await event(9).waitFor();
    assert.equal(await moves(),1);
    assert.equal(await event(4).getAttribute("aria-pressed"),"true");
    await event(9).click();
    await trace.getByText(/Retained negative/).waitFor();
    await trace.screenshot({path:"/tmp/mc008-trace.png"});
    await trace.locator('[data-loop="older"]').click();
    await event(1).waitFor();
    await trace.locator('[data-loop="newer"]').click();
    await event(9).waitFor();
    assert.equal(await moves(),1);
    await page.emulateMedia({reducedMotion:"reduce"});n=10;await wake();await event(10).waitFor();
    assert.equal(await moves(),1);
    await page.emulateMedia({reducedMotion:"no-preference"});mode="stale";n=11;await wake();await event(11).waitFor();
    assert.equal(await moves(),1);
    mode="gap";await wake();await trace.getByText(/inconsistent/).waitFor();
    assert(await trace.locator(".loop-body").isHidden());
    mode="normal";await trace.locator('[data-loop="latest"]').click();await event(11).waitFor();
    await trace.locator("[data-loop-task]").first().click();
    await page.locator("#inspection-status").getByText(/Live read/).waitFor();
    const url=calls.find(url=>url.pathname.endsWith("/inspection"));
    assert.equal(url.searchParams.get("attempt"),"2");
    assert.equal(url.searchParams.get("campaign_id"),id(1));
    assert.equal(url.searchParams.get("task_id"),id(3));
    await page.evaluate(()=>closeInspector());
    await page.setViewportSize({width:390,height:900});
    await page.setViewportSize({width:390,height:1550});
    await trace.screenshot({path:"/tmp/mc008-mobile.png"});
    assert(await trace.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    block=new Promise(r=>release=r);
    const pending=page.waitForRequest("**/campaign-loop?*");
    await trace.locator('[data-loop="latest"]').click();await pending;
    await trace.getByLabel("Trace campaign").selectOption(id(2));await event(11).waitFor();
    release();
    assert.equal(await trace.locator("[data-live-campaign]").first().getAttribute("data-live-campaign"),id(2));
    await page.evaluate(()=>document.getElementById("telemetry-pause").click());
    await trace.getByText(/Updates paused/).waitFor();
    assert.equal(await trace.locator("[data-sequence]").count(),0);
    n=12;
    await page.evaluate(()=>document.getElementById("telemetry-pause").click());
    await event(12).waitFor();
    assert.equal(await moves(),1);
    mode="wrong";await wake();await trace.getByText(/inconsistent/).waitFor();
    assert.equal(await moves(),1);
    assert.deepEqual(errors,[]);
    console.log("Campaign loop identity, event animation, history, reduced motion, stale, gap, exact retry, mobile and selection race passed");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
