const {chromium}=require("playwright-core");
const assert=require("node:assert/strict");
const path=require("node:path");
const assets=path.resolve(__dirname,"../src/hermes_mission_control/static");
const id=i=>String(i).padStart(8,"0")+"-1111-4111-8111-111111111111";
const hash=i=>i.toString(16).padStart(64,"0");
const version="mission-control-telemetry-v1",task=id(1),agent=id(2);
const stamp=ms=>new Date(ms).toISOString();
const baseline=Date.now()-60000;
function record(i,now){
  const key=String(i+100);
  return {schema_version:version,synthetic:false,fact_class:"recorded_event",source:"tasks",source_event_id:key,id:"tasks:"+key,
    occurred_at:stamp(baseline+i*1000),observed_at:now,task_id:task,agent_id:agent,
    kind:["agent.task.failed","agent.task.started","agent.task.completed","agent.task.released"][i],
    details:{attempt:i?2:1,source_event_type:i===2?"task_completed":"task_started",journal_source:i===2?"alpha_discovery":null},
    provenance:[{source:"tasks",record_id:key}]};
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  try{
    const page=await browser.newPage({viewport:{width:1360,height:960}});
    const errors=[],writes=[];
    let n=2,gap=false,bad=false,denied=false,hold,release;
    page.on("pageerror",e=>errors.push(e.stack));
    page.setDefaultTimeout(6000);
    await page.route("**/*",async route=>{
      const u=new URL(route.request().url()),p=u.pathname,q=u.searchParams;
      if(u.origin!=="http://localhost")return route.abort();
      if(!p.startsWith("/api/"))return route.fulfill({path:path.join(assets,p==="/"?"index.html":p.slice(8))});
      if(route.request().method()!=="GET")writes.push(p);
      const now=stamp(Date.now()-1),base={schema_version:version,synthetic:false,observed_at:now};
      if(p.endsWith("/snapshot"))return route.fulfill({json:{...base,tasks:[],agents:[]}});
      if(p.endsWith("/events")){
        const follow=q.get("follow"),win=q.get("window");
        const sources=Object.fromEntries(["tasks","knowledge","approvals","health"].map(k=>[k,{state:"current"}]));
        if(!follow)return route.fulfill({json:{...base,window:win,sources,events:[record(1,now)],has_more:false,next_cursor:"global",retention_gap:false}});
        if(hold&&follow.startsWith("task:"))await hold;
        if(denied)return route.fulfill({status:403,json:{}});
        const first=win!=="live"&&!q.has("cursor");
        const events=(win==="live"?[0,1,2,3].slice(0,n):first?[0,1]:[1,2,3]).map(i=>record(i,now));
        return route.fulfill({json:{...base,window:win,follow,sources,events,has_more:first,next_cursor:first?"part":"done",
          retention_gap:gap,since:stamp(baseline-10000),until:stamp(baseline+10000)}});
      }
      if(p.endsWith("/decision-journal/102"))return route.fulfill({json:{event_id:"102",task_id:task,agent_id:agent,
        attempt:bad?1:2,task_type:"alpha_discovery",receipt:hash(7),recorded_at:stamp(baseline+2000),status:"recorded",
        entries:[{decision:"Request another session",rationale:"Opening auction coverage is incomplete",next_action:"Check the raw sample",
          alternatives:["Hold the candidate"],checks:[],evidence:[],id:"102/choice"}]}});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=swarm");
    await page.waitForFunction(()=>state.dashboard?.tasks);
    await page.evaluate(()=>{state.demo=false;InstitutionTelemetry.refresh(true);});
    await page.locator("[data-telemetry-event]").first().click();
    await page.locator(".follow-options [data-follow^='task']").click();
    const root=page.locator("#follow-panel"),action=k=>root.locator('[data-do="'+k+'"]');
    await root.getByText("2 / 2").waitFor();
    n=3;
    await page.evaluate(()=>document.dispatchEvent(new Event("institution.changed")));
    await root.getByText("Request another session").waitFor();
    assert(!/failed/i.test(await root.locator("article ol").innerText()));
    await root.locator("select").selectOption("1h");
    await root.getByText("1 / 4").waitFor();
    await action("play").click();
    await root.getByText("2 / 4").waitFor();
    await action("play").click();
    await action("choice").click();
    await root.getByText("Request another session").waitFor();
    assert.equal(await root.locator('[data-journal="task"]').count(),0);
    await root.evaluate(el=>el.scrollIntoView({block:"start"}));
    await root.screenshot({path:"/tmp/mc11-desktop.png"});
    await page.setViewportSize({width:375,height:900});
    assert(await root.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await root.screenshot({path:"/tmp/mc11-mobile.png"});
    bad=true;
    await action("back").click();await action("next").click();
    await root.getByText(/Decisions withheld/).waitFor();
    gap=true;
    await root.locator("select").selectOption("7d");
    await root.getByText("1 / 4").waitFor();
    assert(await action("play").isDisabled());
    assert.match(await root.innerText(),/Retention gap/);
    gap=false;bad=false;
    await action("live").click();
    await root.getByText("3 / 3").waitFor();
    assert.equal(await page.locator("#telemetry-window").inputValue(),"live");
    hold=new Promise(r=>release=r);
    const pending=page.waitForRequest(r=>new URL(r.url()).searchParams.get("follow")==="task:"+task);
    await page.evaluate(()=>document.dispatchEvent(new Event("institution.changed")));
    await pending;
    await root.locator("[data-follow^='agent']").click();
    await root.getByText("3 / 3").waitFor();release();
    assert.match(await root.innerText(),/Following agent/);
    await page.emulateMedia({reducedMotion:"reduce"});
    await page.evaluate(()=>navigate("tasks"));
    assert.equal(await page.evaluate(()=>workspaceScrollBehavior()),"instant");
    assert.equal(await root.evaluate(el=>el.open),false);
    await root.locator(":scope > summary").click();
    await action("previous").click();
    await root.getByText("3 / 3").waitFor();
    assert.match(await root.innerText(),/Following task/);
    await root.locator("[data-follow^='agent']").click();
    await root.getByText("3 / 3").waitFor();
    assert(await action("previous").isVisible());
    await page.evaluate(()=>window.dispatchEvent(new CustomEvent("institution.access-change",{detail:{tasks:{state:"not_authorized"}}})));
    assert.equal(await root.locator("article").innerText(),"");
    assert(await action("previous").isHidden());
    denied=true;
    await action("reload").click();
    await root.getByText(/history cleared/).waitFor();
    assert.equal(await root.locator("article").innerText(),"");
    await action("stop").click();
    assert(await root.isHidden());
    assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
    console.log("Follow, scoped pages, replay, attempt-bound journals, gap, mobile, return to live, selection race and revocation passed");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
