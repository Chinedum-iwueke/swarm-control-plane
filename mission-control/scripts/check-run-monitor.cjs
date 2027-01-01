const {chromium}=require("playwright-core");
const assert=require("node:assert/strict");
const path=require("node:path");
const root=path.resolve(__dirname,"../src/hermes_mission_control/static");
const id=i=>String(i).padStart(8,"0")+"-1111-4111-8111-111111111111";
const hash=i=>i.toString(16).padStart(64,"0");
let mode="running", n=3;
let baseTime;
function read(q){
  const now=new Date().toISOString(),experiment=q.get("task_id")===id(2),old=q.get("attempt")==="1";
  const terminal=mode==="terminal"||experiment;
  const task={id:mode==="mismatch"?id(3):q.get("task_id"),number:"BT-312",attempt:old?1:2,latest_attempt:2,max_attempts:3,
    type:experiment?"research_experiment":"alpha_research_execution",worker:{id:id(5),slug:"worker",machine:"vm1"},
    observation:old?null:{state:terminal?"terminal":mode==="stalled"?"stalled":"running",reason:terminal?"recorded_terminal_state":"valid_lease_and_execution_heartbeat",recorded_status:terminal?"succeeded":"running",
      observed_at:now,execution_heartbeat_at:now,lease_expires_at:new Date(Date.now()+60000).toISOString()},
    measurements:old||mode==="empty"?[]:Array.from({length:n},(_,i)=>({event_id:String(90+i),
      values:experiment?{completed_steps:i,total_steps:6}:{variant_outputs:i},
      at:new Date(baseTime+i*1000).toISOString()})).reverse(),
    events:old?[{id:"23",type:"task_failed",at:now}]:[]};
  if(experiment)task.experiment={event_id:"104",digest:hash(8),out_of_sample:{trades:0,annualized_sharpe:-0.51,maximum_drawdown:0.19},
    verdict:"rejected",audit:false};
  else task.native=terminal&&!old?{state:"native_terminal_receipt",event_id:"987",receipt:{present:true,digest:hash(7)},trials:3,
    outcome:"failed",gates:{truth_certified:"failed",coverage:"passed",independent_review:"not_run"},evidence:[]}:{state:"no_matched_receipt"};
  return {observed_at:now,task};
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  try{
    const page=await browser.newPage({viewport:{width:1400,height:1050}});
    const errors=[],writes=[];
    page.on("pageerror",e=>errors.push(e.stack));
    page.setDefaultTimeout(6000);
    await page.route("**/*",async route=>{
      const u=new URL(route.request().url()),p=u.pathname;
      if(u.origin!=="http://localhost")return route.abort();
      if(!p.startsWith("/api/"))return route.fulfill({path:path.join(root,p==="/"?"index.html":p.slice(8))});
      if(route.request().method()!=="GET")writes.push(p);
      if(p.endsWith("/inspection"))return route.fulfill({json:read(u.searchParams)});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=research");
    await page.waitForFunction(()=>state.dashboard?.tasks);
    await page.evaluate(ids=>{
      state.dashboard.tasks=[{id:ids[1],task_type:"research_experiment",title:"Held-out test",status:"succeeded"}];
      state.backtestPage={items:[{task_id:ids[0],question:"Market open",task_number:"BT-312",category:"running"}]};
      renderResearch();state.demo=false;
    },[id(1),id(2)]);
    const monitor=page.locator(".run-monitor");
    const wake=()=>page.evaluate(()=>document.dispatchEvent(new Event("institution.changed")));
    baseTime=Date.now()-6000;
    await page.locator("#backtest-items [data-live-task]").click();
    await monitor.getByText("Running",{exact:true}).waitFor();
    assert.equal(await monitor.locator("circle").count(),3);
    await page.evaluate(()=>{
      window.originalState=InstitutionTelemetry.loopState;
      InstitutionTelemetry.loopState=()=>({active:true,paused:false,windowName:"live"});
      window.advances=0;
      const animate=Element.prototype.animate;
      Element.prototype.animate=function(...args){
        if(this.matches(".run-monitor circle"))window.advances++;
        return animate.apply(this,args);
      };
    });
    n=4;await wake();
    await monitor.locator("circle").nth(3).waitFor();
    assert.equal(await page.evaluate(()=>window.advances),1);
    await page.emulateMedia({reducedMotion:"reduce"});
    n=5;await wake();
    await monitor.locator("circle").nth(4).waitFor();
    assert.equal(await page.evaluate(()=>window.advances),1);
    await page.evaluate(()=>{InstitutionTelemetry.loopState=window.originalState;});
    await page.waitForTimeout(300);
    await page.locator("#inspector").screenshot({path:"/tmp/mc10-live.png"});
    mode="stalled";await wake();
    await monitor.getByText("Stalled").waitFor();
    mode="empty";await wake();
    await monitor.getByText(/No measured work/).waitFor();
    assert.equal(await monitor.locator("svg").count(),0);
    mode="terminal";await wake();
    await monitor.getByText(/Native receipt/).waitFor();
    assert.match(await monitor.innerText(),/Not run/i);
    await page.locator("#inspector").screenshot({path:"/tmp/mc10-terminal.png"});
    await page.locator('[data-inspect="older"]').click();
    await monitor.getByText(/Task failed/).waitFor();
    assert(!/Validation gates/.test(await monitor.innerText()));
    await page.locator("#close-inspector").click();
    await page.locator("#research-list [data-live-task]").click();
    await monitor.getByText("Rejected").waitFor();
    await monitor.getByText("Task succeeded").waitFor();
    assert.match(await monitor.innerText(),/-0.51/);
    await page.setViewportSize({width:375,height:870});
    assert(await monitor.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.locator("#inspector").screenshot({path:"/tmp/mc10-mobile.png"});
    await page.evaluate(()=>{window.savedLoop=InstitutionTelemetry.loopState;InstitutionTelemetry.loopState=()=>({paused:true});window.dispatchEvent(new Event("institution.timeline-state"));});
    assert.equal(await monitor.count(),0);
    mode="mismatch";
    await page.evaluate(()=>{InstitutionTelemetry.loopState=window.savedLoop;window.dispatchEvent(new Event("institution.timeline-state"));});
    await page.locator("#inspection-status").getByText(/unavailable/).waitFor();
    assert.equal(await monitor.count(),0);
    assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
    console.log("Run counters, missing measurements, native gates, failed retry, rejected experiment, pause, mismatch and mobile checks passed");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
