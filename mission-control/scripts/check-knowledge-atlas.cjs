// Offline end-to-end interaction against the production module with synthetic API responses.
const assert=require("node:assert/strict");
const path=require("node:path");
const {chromium}=require("playwright-core");
const root=path.resolve(__dirname,"../src/hermes_mission_control/static");
const types=["claim","decision","result","method","source","review","dataset","run","hypothesis","belief","edition","research_candidate"];
const ids=i=>"11111111-1111-4111-8111-"+String(i+1).padStart(12,"0");
const nodes=Array.from({length:1250},(_,i)=>({id:ids(i),object_type:types[i%types.length],project:"research",
  content_digest:"b".repeat(64),label:["Microstructure cost hypothesis","Reject model at high spread","Spread sensitivity results"][i]||"Research record "+(i+1)}));
const edges=[{id:ids(5000),record_digest:"d".repeat(64),source:ids(1),target:ids(0),predicate:"decides_on",provenance_object_id:ids(2)},
  {source:ids(2),target:ids(0),predicate:"supports",provenance_object_id:ids(2)}];
const privateNode={id:"private-source:abcdefghijklmnopqrst",object_type:"private_source",project:"local-private",
  content_digest:"f".repeat(64),label:"My private note",local_only:true};
const revision="a".repeat(64);
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM,args:["--enable-unsafe-swiftshader"]});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1050}});
    const calls=[],errors=[];
    page.on("pageerror",e=>errors.push(e.stack));
    page.setDefaultTimeout(7000);
    let mismatch=false,hold,events=[],access="current";
    function event(i,kind,index,detail={}){
      const now=new Date().toISOString();
      return {schema_version:"mission-control-telemetry-v1",id:"knowledge:"+ids(i),source:"knowledge",
        source_event_id:ids(i),synthetic:false,fact_class:"recorded_event",object_id:ids(index),kind,
        correlation_id:ids(6500),project:"research",occurred_at:now,observed_at:now,
        provenance:[{source:"knowledge",record_id:ids(i)}],
        details:{object_type:"claim",content_digest:"b".repeat(64),...detail}};
    }
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url()), p=url.pathname;
      if(url.origin!=="http://localhost")return route.abort();
      if(!p.startsWith("/api/")){
        const file=p==="/"?"index.html":p.slice("/static/".length);
        return route.fulfill({path:path.join(root,file)});
      }
      if(p==="/api/telemetry/events")return route.fulfill({json:{
        schema_version:"mission-control-telemetry-v1",synthetic:false,window:"live",events,
        observed_at:new Date().toISOString(),retention_gap:false,has_more:false,
        sources:Object.fromEntries(["tasks","knowledge","health","approvals"].map(k=>[k,{state:k==="knowledge"?access:"current"}]))}});
      if(!p.startsWith("/api/knowledge/"))return route.abort();
      const payload=route.request().postDataJSON();
      calls.push(url.pathname+url.search);
      if(p.endsWith("/atlas")){
        const scope=url.searchParams.get("scope");
        if(scope==="private"&&hold)await hold;
        const items=(scope==="private"?[privateNode]:nodes).filter(n=>
          (!url.searchParams.get("kind")||n.object_type===url.searchParams.get("kind"))&&
          n.label.toLowerCase().includes((url.searchParams.get("q")||"").toLowerCase()));
        const communities=[...new Set(items.map(n=>n.object_type))].map(type=>({type,count:items.filter(n=>n.object_type===type).length}));
        return route.fulfill({json:{scope,nodes:items,communities,revision,observed_at:"2026-12-31T10:30:00Z",
          bridges:scope==="private"?[]:types.map((type,i)=>({source:type,target:types[(i+3)%types.length],predicate:"supports",count:500}))}});
      }
      if(p.endsWith("/graph/query")){
        const local=payload.scope==="private";
        assert.equal(local,payload.root_ids[0].startsWith("private-"));
        return route.fulfill({json:{scope:payload.scope,corpus_digest:revision,nodes:local?[privateNode]:nodes.slice(0,3),edges:local?[]:edges}});
      }
      if(p.includes("/evidence/")){
        const id=p.split("/").at(-1);
        assert(!id.startsWith("private"));
        return route.fulfill({json:{record:{object_id:id,content_digest:(mismatch?"e":"b").repeat(64),payload:{proposition:"Exact revision "+id}}}});
      }
      if(p.includes("/sources/private/"))return route.fulfill({json:{source_kind:"private",source_id:"abcdefghijklmnopqrst",source_digest:"f".repeat(64),content:"Private note contents"}});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=knowledge");
    await page.waitForFunction(()=>state.dashboard?.agents);
    await page.evaluate(()=>{state.demo=false;setResearchMode("explore");});
    const atlas=page.locator(".knowledge-atlas");
    const ink=atlas.locator(".atlas-ink");
    await ink.waitFor();
    await atlas.getByText("WebGL 2").waitFor();
    await page.evaluate(()=>document.fonts.ready);
    await page.waitForTimeout(260);
    await atlas.screenshot({path:"/tmp/mc005-atlas.png",animations:"disabled"});
    await ink.press("Home");
    await ink.press("ArrowRight");
    await ink.press("Enter");
    await atlas.locator(".atlas-list button").filter({hasText:"Reject model at high spread"}).waitFor();
    await atlas.locator(".atlas-list button").first().click();
    await atlas.getByText("Exact revision "+ids(1)).waitFor();
    await atlas.getByRole("button",{name:/Outgoing/}).click();
    await atlas.getByText("Exact revision "+ids(0)).waitFor();
    await page.waitForTimeout(280);
    await atlas.screenshot({path:"/tmp/mc005-record.png",animations:"disabled"});
    // Count only the moving point of a bound traversal in the production canvas.
    await page.evaluate(()=>{
      window.points=0;
      const arc=CanvasRenderingContext2D.prototype.arc;
      CanvasRenderingContext2D.prototype.arc=function(...args){
        if(this.canvas.matches(".atlas-ink") && args[2]===7) window.points++;
        return arc.apply(this,args);
      };
    });
    const edge={edge_id:ids(5000),target_id:ids(0),edge_digest:"d".repeat(64),target_digest:"b".repeat(64),
      predicate:"decides_on",object_type:"decision"};
    const refresh=()=>page.evaluate(()=>InstitutionTelemetry.refresh(true));
    const feed=atlas.locator(".atlas-activity");
    events=[event(7000,"knowledge.retrieved",5001),event(7001,"knowledge.relationship.created",1,edge),
      event(7002,"knowledge.relationship.traversed",1,{...edge,direction:"incoming",step:1,edge_digest:"0".repeat(64)})];
    await refresh();
    await feed.getByText("Retrieval returned").waitFor();
    await page.waitForTimeout(150);
    assert.equal(await page.evaluate(()=>points),0);
    await feed.locator("[data-tone=read]").click();
    await feed.getByText("Exact revision "+ids(5001)).waitFor();
    assert.match(await feed.locator("[data-tone=read]").innerText(),/Outside this view/);
    await feed.getByText("Close").click();
    events=[event(7003,"knowledge.relationship.traversed",1,{...edge,direction:"incoming",step:1})];
    await refresh();
    await page.waitForFunction(()=>points>1);
    await feed.locator("[data-tone=path]").first().click();
    await feed.getByText(/against the recorded direction/).waitFor();
    assert.equal(await feed.locator("article small").first().innerText().then(t=>t.split("\n")[0]),ids(0));
    await atlas.screenshot({path:"/tmp/mc006-activity.png"});
    await page.waitForTimeout(1700);
    const stopped=await page.evaluate(()=>points);
    await refresh();
    await page.waitForTimeout(180);
    assert.equal(await page.evaluate(()=>points),stopped);
    await page.emulateMedia({reducedMotion:"reduce"});
    events=[event(7004,"knowledge.relationship.traversed",1,{...edge,direction:"outgoing",step:1})];
    await refresh();
    await page.waitForTimeout(220);
    assert.equal(await page.evaluate(()=>points),stopped);
    await page.emulateMedia({reducedMotion:"no-preference"});
    events=[];access="not_authorized";
    await refresh();
    await feed.getByText(/No revision-bound/).waitFor();
    assert(!((await feed.innerText()).includes("Exact revision")));
    mismatch=true;
    await atlas.getByText("Inspect provenance ↗").first().click();
    await atlas.getByText(/Excerpt withheld/).waitFor();
    assert(!(await atlas.innerText()).includes("Exact revision"));
    await atlas.locator("[data-back]").click();
    await atlas.getByRole("searchbox").fill("nonexistent");
    await atlas.getByRole("searchbox").press("Enter");
    await atlas.getByText(/No visible records/).waitFor();
    const scope=atlas.getByLabel("Atlas scope");
    await scope.selectOption("private");
    await atlas.locator(".atlas-list button").first().click();
    assert(await feed.isHidden());
    await atlas.getByText("My private note").click();
    await atlas.getByText("Private note contents").waitFor();
    await scope.selectOption("canonical");
    assert(!(await atlas.innerText()).includes("Private note contents"));
    await ink.waitFor();
    let release;
    hold=new Promise(r=>release=r);
    const inflight=page.waitForRequest("**/atlas?scope=private");
    await scope.selectOption("private");
    await inflight;
    await scope.selectOption("canonical");
    await ink.waitFor();
    release();
    await page.setViewportSize({width:390,height:844});
    await atlas.screenshot({path:"/tmp/mc005-mobile.png"});
    assert(await atlas.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    assert.equal(await scope.inputValue(),"canonical");
    assert(!calls.some(url=>url.includes("canonical")&&url.includes("private")));
    assert.deepEqual(errors,[]);
    console.log("Atlas navigation, provenance, mismatched revisions, private scope isolation, stale response and mobile checks passed");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
