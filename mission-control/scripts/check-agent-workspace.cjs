const assert=require("node:assert/strict");
const path=require("node:path");
const {chromium}=require("playwright-core");
const root=path.resolve(__dirname,"../src/hermes_mission_control/static");
const base={schema_version:"mission-control-telemetry-v1",synthetic:false};
const at=(seconds=0)=>new Date(Date.now()+seconds*1000).toISOString();
const agents=["Evidence analyst","Hypothesis designer","Data specialist","Research reviewer"].map((display_name,i)=>({
  id:"agent"+i,display_name,role:"Research",machine:"Test fleet",last_heartbeat_at:at(),presence:"online",capabilities:[]}));
const title=["Evaluate source coverage","Draft a testable hypothesis","Assess market data","Review the proposed method"];
const tasks=title.map((title,i)=>({id:"task"+i,title,assigned_agent_id:"agent"+i,status:"running"}));
const h={record_id:"100",record_digest:"a".repeat(64),from_agent_id:"agent0",from_task_id:"task0",
  completion_id:"9007199254740993",from_attempt:1,from_stage:"intelligence",to_stage:"hypothesis"};
const lease={...base,source:"tasks",id:"tasks:21",source_event_id:"21",kind:"agent.task.assigned",fact_class:"recorded_event",
  occurred_at:at(-12),observed_at:at(),agent_id:"agent1",task_id:"task1",details:{source_event_type:"task_leased",attempt:2,handoff:h},
  provenance:[{source:"tasks",record_id:"21"},{source:"alpha_discovery_events",record_id:h.record_id},{source:"tasks",record_id:h.completion_id}]};
const invalid={...lease,id:"tasks:22",source_event_id:"22",provenance:[{source:"tasks",record_id:"22"}]};
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
    const errors=[];
    page.on("pageerror",e=>errors.push(e.stack));
    page.setDefaultTimeout(6500);
    let expires;
    let events=[lease,invalid],revoked=false,release,delay;
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url()),p=url.pathname;
      if(url.origin!=="http://localhost")return route.abort();
      if(!p.startsWith("/api/"))return route.fulfill({path:path.join(root,p==="/"?"index.html":p.slice(8))});
      const now=at();
      if(p.endsWith("/telemetry/snapshot"))return route.fulfill({json:{...base,observed_at:now,
        agents:agents.map(a=>({id:a.id,heartbeat_at:now,enabled:true,observation:"current"})),
        tasks:tasks.map((t,i)=>({id:t.id,agent_id:t.assigned_agent_id,task_type:"alpha_discovery",attempt:2,
          observation:{observed_at:now,execution_heartbeat_at:at(i===3?-240:-4),lease_expires_at:i===2?(expires??=at(2)):at(i===0?-4:180),
            state:i===2?"awaiting_start":"running",recorded_status:i===2?"leased":"running"}}))}});
      if(p.endsWith("/telemetry/events"))return route.fulfill({json:{...base,observed_at:now,window:"live",
        sources:Object.fromEntries(["knowledge","health","tasks","approvals"].map(k=>[k,{state:revoked&&k==="tasks"?"not_authorized":"current"}])),
        events,has_more:false,retention_gap:false}});
      if(p.endsWith("/detail")){
        const agent=agents.find(a=>p.includes(a.id));
        if(delay&&agent.id==="agent0")await delay;
        return route.fulfill({json:{agent,heartbeat_history:{availability:"available"},task_history:{items:[]}}});
      }
      if(p.endsWith(h.completion_id))return route.fulfill({json:{event_id:h.completion_id,task_id:"task0",attempt:1,
        task_type:"alpha_discovery",agent_id:"agent0",status:"recorded",entries:[{decision:"Collect broader coverage",
        checks:[],alternatives:[],evidence:[]}]}});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=agents");
    await page.waitForFunction(()=>state.dashboard?.agents);
    await page.evaluate(({agents,tasks})=>{
      state.demo=false;state.dashboard={...state.dashboard,agents,tasks};renderAgents();
      return InstitutionTelemetry.refresh(true);
    },{agents,tasks});
    await page.getByText("1 verified running",{exact:true}).waitFor();
    assert.equal(await page.locator(".agent-assignment[data-state=stale]").count(),2);
    assert.equal(await page.locator(".agent-assignment[data-state=waiting]").count(),1);
    const workspace=page.locator("#inspector.open .agent-workspace");
    await page.locator('.agent-card[data-agent-id="agent1"]').click();
    await workspace.getByText("Verified running",{exact:true}).waitFor();
    assert.equal(await workspace.locator(".agent-transfer").count(),1);
    await page.waitForTimeout(400);
    await page.screenshot({path:"/tmp/mc007-workspace.png"});
    await page.waitForFunction(()=>document.querySelector('.agent-card[data-agent-id="agent2"] .agent-assignment')?.dataset.state==="stale");
    await workspace.getByText("Source journal ↗").click();
    await page.getByText("Collect broader coverage").waitFor();
    delay=new Promise(r=>release=r);
    const pending=page.waitForRequest("**/agents/agent0/detail**");
    await page.evaluate(()=>{void openAgent("agent0")});
    await pending;
    await page.evaluate(()=>openAgent("agent1"));
    release();
    await page.setViewportSize({width:375,height:780});
    await workspace.waitFor();
    assert.equal(await workspace.getAttribute("data-workspace"),"agent1");
    assert(await workspace.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    events=[{...lease,id:"tasks:23",source_event_id:"23",kind:"agent.task.completed",details:{attempt:2,
      source_event_type:"task_completed",journal_source:"alpha_discovery"},provenance:[{source:"tasks",record_id:"23"}]}];
    await page.evaluate(()=>InstitutionTelemetry.refresh(true));
    await workspace.getByText("Awaiting new observation",{exact:true}).waitFor();
    assert.equal(await workspace.locator("[data-timeline-journal]").count(),1);
    events=[];revoked=true;
    await page.evaluate(()=>InstitutionTelemetry.refresh(true));
    await workspace.getByText("Execution unverified",{exact:true}).waitFor();
    assert.equal(await workspace.locator(".agent-transfer,[data-timeline-journal]").count(),0);
    assert.deepEqual(errors,[]);
    console.log("Agent lease, heartbeat, handoff, journal, selection race, mobile, terminal and access checks passed");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
