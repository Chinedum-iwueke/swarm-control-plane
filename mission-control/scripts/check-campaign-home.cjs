const {chromium}=require("playwright-core");
const assert=require("node:assert/strict");
const path=require("node:path");
const root=path.resolve(__dirname,"../src/hermes_mission_control/static");
const id=i=>String(i).padStart(8,"0")+"-1111-4111-8111-111111111111";
const hash=i=>i.toString(16).padStart(64,"0");
const campaigns=[1,2].map(i=>({id:id(i),campaign_digest:hash(i),status:"running",campaign_key:["","Liquidity after market open","Overnight volatility"][i]}));
let changed=false,mismatch=false,badRef=false;
function snapshot(i){
  const c=campaigns[i-1],now=new Date().toISOString();
  const tasks=["Check data coverage","Draft the hypothesis","Review execution assumptions"].map((title,k)=>({
    id:id(i*100+k),number:"BT-"+(i*100+k),title,status:["succeeded","running","pending_approval"][k],
    observation:{observed_at:now,recorded_status:k===1?"running":"inactive",execution_heartbeat_at:now,
      lease_expires_at:new Date(Date.now()+120000).toISOString(),state:k===1?"running":"inactive"},
    terminal:k===0?{agent_id:id(40+i),event_id:"127",attempt:1}:null,
    attempt:1,agent_id:k===1?id(50+i):null
  }));
  return {schema_version:"campaign-home-v1",observed_at:now,observation:{observed_at:now,recorded_status:"running",phase:"hypothesis",freshness:"current"},
    campaign_id:c.id,digest:mismatch?hash(999):c.campaign_digest,key:c.campaign_key,trials:changed?21:16,hypotheses:3,
    events:[{sequence:4,type:"method_review_routed",digest:hash(71),at:now}],tasks,partial:false,
    agents:[{id:id(40+i),name:i===1?"Evidence analyst":"Session analyst",enabled:true,heartbeat:now},
      {id:id(50+i),name:"Strategy engineer",enabled:true,heartbeat:now}],
    decisions:[{event_id:"900719925474099"+i,agent_id:id(40+i),recorded_at:now,attempt:1,count:2,
      decision:i===1?"Explore the opening window":"Defer overnight model",rationale:"Coverage is sufficient for a bounded comparison.",
      task_id:tasks[0].id,task_type:"alpha_discovery",receipt:hash(65)}],
    references:["claim","source"].map((type,j)=>({object_id:id(600+i*10+j),content_digest:hash(600+i*10+j),
      object_type:type,task_id:tasks[j].id,source:j?"context":"citation",record_id:String(30+j)})),
    edges:[{source:id(600+i*10),target:id(601+i*10),predicate:"derived_from",digest:hash(7)}],
    approvals:[{id:id(80+i),task_id:tasks[2].id,plan_digest:hash(65),matches_plan:true}]};
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1100}});
    const errors=[],reads=[],writes=[];
    page.on("pageerror",e=>errors.push(e.stack));
    page.setDefaultTimeout(6500);
    let release,hold;
    await page.route("**/*",async route=>{
      const u=new URL(route.request().url()),p=u.pathname,q=u.searchParams;
      if(u.origin!=="http://localhost")return route.abort();
      if(!p.startsWith("/api/"))return route.fulfill({path:path.join(root,p==="/"?"index.html":p.slice(8))});
      if(route.request().method()!=="GET")writes.push(p);
      if(p.endsWith("/campaign-home")){
        reads.push(u);
        const i=campaigns.findIndex(c=>c.id===q.get("campaign_id"))+1;
        assert.equal(q.get("digest"),hash(i));
        if(i===1&&hold)await hold;
        return route.fulfill({json:snapshot(i)});
      }
      if(p.includes("/decision-journal/"))return route.fulfill({json:{...snapshot(1).decisions[0],status:"recorded",
        entries:[{decision:"Inspect opening spreads",alternatives:[],checks:[],evidence:[]}]}});
      if(p.includes("/knowledge/evidence/"))return route.fulfill({json:{record:{object_id:id(610),content_digest:hash(badRef?650:610),payload:{proposition:"Verified claim"}}}});
      if(p.includes("/approvals/"))return route.fulfill({json:{approval:{...snapshot(1).approvals[0],status:"pending",risk_level:1},
        task:{...snapshot(1).tasks[2],plan_digest:hash(65),input_contract:{}},current:true,actionable:true,review_digest:hash(90)}});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=command");
    await page.waitForFunction(()=>state.dashboard?.agents);
    assert.equal(reads.length,0);
    await page.evaluate(c=>{state.demo=false;state.dashboard.alpha_campaigns=c;renderCommand();},campaigns);
    const pick=page.locator("#home-picker"),board=page.locator("#home-campaign"),queue=page.locator("#home-queue");
    await page.evaluate(()=>{window.savedState=InstitutionTelemetry.loopState;InstitutionTelemetry.loopState=()=>({paused:true});});
    await pick.selectOption(id(1));
    await page.getByText(/Timeline paused or historical/).waitFor();
    assert.equal(reads.length,0);
    await page.evaluate(()=>{InstitutionTelemetry.loopState=window.savedState;window.dispatchEvent(new Event("institution.timeline-state"));});
    await board.getByText("Liquidity after market open").waitFor();
    assert.match(await board.locator(".home-work").innerText(),/Attempt 1 · Evidence analyst/i);
    assert.deepEqual(await board.locator(".home-work [data-follow]").evaluateAll(buttons=>buttons.map(b=>b.dataset.follow)),
      snapshot(1).tasks.map(t=>"task:"+t.id));
    assert.equal(await board.locator("svg path").count(),5);
    await board.getByText(/Verified Running/).waitFor();
    await queue.locator("details summary").click();
    await page.locator("#home-scope").scrollIntoViewIfNeeded();
    await page.waitForTimeout(300);
    await page.screenshot({path:"/tmp/mc009-home.png"});
    await queue.getByText("Review request").click();
    await page.locator("#decision-dialog").getByText("Approve…").click();
    await page.locator("#decision-title").getByText("Authorize bounded task").waitFor();
    await page.keyboard.press("Escape");
    await board.locator("[data-choice]").click();
    await page.locator("#inspector").getByText("Inspect opening spreads").waitFor();
    await page.evaluate(()=>closeInspector());
    const work=board.locator("[data-work]").first();
    await work.click();
    assert.equal(await board.locator("[data-ref]").count(),1);
    changed=true;
    await page.evaluate(()=>{renderCommand();document.dispatchEvent(new Event("institution.changed"));});
    await board.getByText(/21 trials/).waitFor();
    assert.equal(await work.getAttribute("aria-pressed"),"true");
    assert(await work.evaluate(el=>el===document.activeElement));
    assert(await queue.locator("details").evaluate(el=>el.open));
    badRef=true;
    await board.locator("[data-ref]").click();
    await page.getByText(/Excerpt withheld/).first().waitFor();
    await page.evaluate(()=>closeInspector());
    await page.setViewportSize({width:375,height:900});
    assert(await board.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    hold=new Promise(r=>release=r);
    const inflight=page.waitForRequest("**/campaign-home?*");
    await page.evaluate(()=>document.dispatchEvent(new Event("institution.changed")));
    await inflight;
    await pick.selectOption(id(2));
    await board.getByText("Defer overnight model").waitFor();
    release();
    await page.waitForTimeout(100);
    assert(!(await board.innerText()).includes("Evidence analyst"));
    assert(!(await queue.innerText()).includes("BT-102"));
    await page.evaluate(()=>{navigate("agents");navigate("command");});
    await board.getByText("Overnight volatility").waitFor();
    assert.equal(await pick.inputValue(),id(2));
    mismatch=true;
    await page.evaluate(()=>document.dispatchEvent(new Event("institution.changed")));
    await page.getByText(/Campaign overview unavailable/).waitFor();
    assert.equal(await board.innerText(),"");
    assert.equal(await queue.locator("details").count(),0);
    await pick.selectOption("");
    assert(await board.isHidden());
    assert(await page.locator(".command-canvas").isVisible());
    assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);
    console.log("Home sync, graph bindings, exact journal, read-only approval review, mobile, focus, late response and mismatch checks passed");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
