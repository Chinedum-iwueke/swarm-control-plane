const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(__dirname, "../src/hermes_mission_control/static");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM});
  try {
    const page = await browser.newPage({viewport:{width:375,height:780}});
    const errors = [], calls = [];
    page.on("pageerror", e => errors.push(e.stack));
    page.setDefaultTimeout(6000);
    const row = {event_id:"9007199254740993", task_id:"task", agent_id:"author",
      attempt:2, recorded_at:new Date().toISOString(), task_type:"alpha_discovery",task_title:"Research gap"};
    const ref = {object_id:"exact", content_digest:"a".repeat(64),status:"bound"};
    let mismatch = true;
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin !== "http://localhost") return route.abort();
      if(!url.pathname.startsWith("/api/")) {
        const file = url.pathname === "/" ? "index.html" : url.pathname.slice("/static/".length);
        return route.fulfill({path:path.join(root, file)});
      }
      calls.push(url.pathname + url.search);
      assert.equal(route.request().method(),"GET");
      if(url.pathname === "/api/decision-journal") return route.fulfill({json:
        url.searchParams.has("before") ? {items:[]} : {items:[row],before:row.event_id}});
      if(url.pathname.endsWith(row.event_id)) return route.fulfill({json:{...row,status:"recorded",
        receipt:"a".repeat(64),entries:[{decision:"Defer",rationale:"<img src=x> weak support",
          alternatives:["Exclude"],checks:[],evidence:[ref],next_action:"Await replication"}]}});
      if(url.pathname.endsWith("exact")) return route.fulfill({json:{record:{...ref,
        content_digest:mismatch?"b".repeat(64):ref.content_digest,payload:{excerpt:"Matched evidence"}}}});
      return route.abort();
    });
    await page.goto("http://localhost/?demo=1&view=agents");
    await page.waitForFunction(()=>state.dashboard?.agents);
    const button = page.getByRole("button",{name:"Decision journal",exact:true});
    await button.click();
    await page.getByText(/unavailable in demonstration mode/).first().waitFor();
    assert(!calls.some(p=>p.includes("decision-journal")));
    await page.evaluate(()=>{closeInspector();state.demo=false;});
    await button.click();
    await page.getByText("Research gap",{exact:true}).waitFor();
    const panel = page.locator(".decision-journal");
    await panel.getByText("Await replication").waitFor();
    assert.equal(await panel.locator("img").count(),0);
    assert(await panel.evaluate(el=>el.scrollWidth <= el.clientWidth+1));
    const inspect = panel.getByText("Inspect revision");
    await inspect.click();
    await panel.getByText(/Revision mismatch/).waitFor();
    assert(!(await panel.innerText()).includes("Matched evidence"));
    mismatch=false;
    await inspect.click();
    await panel.getByText("Matched evidence").waitFor();
    await panel.getByText("Older completions").click();
    await panel.getByText(/No matching completions/).waitFor();
    assert(calls.includes("/api/decision-journal?before="+row.event_id));
    await page.evaluate(()=>{
      state.agentDetail = {agent:{id:"author",display_name:"Author"}};
      state.agentDetailTab="journal";
      renderAgentInspector();
    });
    await panel.getByText("Research gap",{exact:true}).waitFor();
    assert(calls.includes("/api/decision-journal?agent_id=author"));
    assert.deepEqual(errors,[]);
    console.log("Decision journal browser checks passed");
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
