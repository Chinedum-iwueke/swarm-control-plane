"""Browser smoke with a completely local synthetic operator API."""

import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(
    not os.getenv("ARM_A_CHROMIUM"),
    reason="Set ARM_A_CHROMIUM to a local headless browser",
)
def test_paper_console_browser(tmp_path):
    static = Path(__file__).parents[1] / "src/hermes_mission_control/static"
    controls = (
        (static / "index.html")
        .read_text()
        .split('id="paper-pilot"', 1)[1]
        .split('id="paper-message"', 1)[0]
    )
    page = tmp_path / "console.html"
    page.write_text(
        '<section id="paper-pilot"'
        + controls
        + 'id="paper-message"></p></section><script>'
        + """
const recorded=[];
const agents=Array.from({length:5},(_,i)=>({
  agent_id:"a"+i,slot:i+1,mandate:"m"+i,identity:"test"+i,configured:true,online:true,active:true,
  revision:i+10,action:"start",state:"active",health:{competency_ok:true,specs_until:900000,quote_ms:1000,watchdog:true,journal:true,capacity:true,revision:i+10,quantity:"0"},
  activity:{counts:{launches:5,critics:1,unknown_usage:1,missing_traces:2,valid:3},latency_ms:{grant:{n:1,p50:246,p95:246}},outcomes:{journaled:3},rejections:{drift:1},last:{observed_ms:1000,stage:"grant",reason:"drift",http_status:409}},
  now_ms:1234,end_ms:5000,max_age:5000,calls:2,limit:10,episodes:["e"+i],margin:{},veto_reasons:[],universe:["BTC"],coverage:["BTC"],reviews:{pending:1}
}));
agents[0].endowment=500000;
agents[0].one_step={objective:"Daily profit",progress:{days:1},rules:["Static floor"],breaches:[{time:1000,rule:"daily_loss"}],reviews:[],inactivity_ms:123456,
  days:[{date_ms:0,net:100,credited:100,qualified:true,blocked:[{time:500,listing:"BTC",reason:"low_cap"}],
  trades:[{time:200,decision:"b",review:{state:"late",assessment:"Recheck costs"}}],decisions:[{time:100,why_now:"Entry reason <img src=x>"}]}]};
agents[0].health.public_storage={ok:true,limit:2**30,used:1,forecast:2**31,free:2**35,floor:0};
window.confirm=()=>true;
const intervals=[];
window.setInterval=(fn,ms)=>intervals.push(fn);
let fleetReads=0,releaseFirst;
const delayed=new Promise(r=>releaseFirst=r);
window.fetch=async(url,options)=>{
  if(url.endsWith("fleet")&&++fleetReads===1)await delayed;
  if(url.endsWith("risk-policies"))return {ok:true,json:async()=>({order_rights:false,as_of:1500,model_validation:{status:"research_only",eligible:false,renewal_due:true},forward_reports:[{digest:"prospective",settled:1200,locked_answers:5,expected:6,calibration:{n:5,coverage:.8,mae_bp:1.6},arms:{guided:{n:6,mean_net_bp:-2,score:-2,max_drawdown_bp:12,cash:1}}}],architect_exams:[{candidate:{architect:"chief",model:"offline",release:"v1"},status:"failed",current:true,score:{points:90,maximum:104,critical:["x"],hits:{value:12},cases:13,misses:[{domain:"margin",fields:["value"]}]}}],certifications:[{status:"blocked",control:"trial",at:1000,digest:"cert",books:{},blockers:["missing seal"],outstanding:["LIVE-001 approval"]}],policies:[{
    cash_outcome:{allocation_bps:0},portfolio:{at:1000,gross_cents:500,loss_cents:100,drawdown_cents:0,factor:5000,members:{},last_change:{trigger:"drawdown",delta:-5000,at:990,until:2000}},
    state:"awaiting founder",verified:true,authority:{pool:{gross_cents:1000,loss_cents:200},agents:["a2"],products:["BTCUSDT"],start_ms:2000,end_ms:9000,objective:"<img src=x>",contract:"paper"},
    events:[{kind:"proposal",recorded_ms:500,digest:"signed",choice:{},report:{investigation:{reserved_cents:25,steps:[{index:1,start_ms:1,end_ms:5,request:{tool:"history",hypothesis:"<img src=x>",rival:"Alternative view",expression:"x-y",start:0,stop:30},result:{mean:"1",lower_tail_mean:"-8"}}]},history:{},alternatives:{},rules_until:1000,reasons:[]},
      cases:{BTC:{sizing:{binding:"depth"},stress:{matrix:{outage:{headroom_cents:300}}}}}}]}]})};
  if(url.endsWith("audits")){
    const plan={agent:"a2",mandate:"m2",spread_bps:1,abstention_bps:5000,benchmark:"BTC"};
    return {ok:true,json:async()=>[
      {plan,gate:{status:"insufficient_history",regimes:{},reasons:["tight_span"]}},
      {plan,gate:{status:"eligible",regimes:{}},report:{market:{n:0},correlations:{},calibration:[],proposals:[],lesson_tests:[],
        cases:[{episode:"e2",listing:"BTC",errors:[],objection:"<img src=x>",forecast:"uncertain"}]}}]};
  }
  if(url.endsWith("comparisons"))return {ok:true,json:async()=>[{
    plan:{factor:"baseline",objective:"<img src=x>",start:0,end:2592000000},cohort:"test",
    status:"collecting",review:"pending",failures:[],fresh:true,
    report:{matured:1,expected:720,as_of:3600000,paper_account:{fills:0,closes:0,risk:{return_pct:3}},control:{count:0,net_usdt:{},notional_cents:1000},diagnostics:{vetoes:0},
    challenge:{self:{},challenge:{},alternatives:{}},
    hypothetical:{A:{},B:{},C:{},cash:{},rule:{}},pairs:{"A-B":{},"A-C":{},"A-cash":{},"A-rule":{}},skipped:{},blockers:["window_open"]}
  }]};
  const body=options.body&&JSON.parse(options.body);
  if(body)recorded.push([url,body]);
  if(body?.action==="start"&&body.mandate==="m0")return {ok:false,json:async()=>({detail:"stale"})};
  if(body?.template)return {ok:true,json:async()=>({terms:{objective:body.objective,experiment:{cohort:"self_managed",policy:null,challenge:null}},interpretation:"Independent",digest:"draft"})};
  return {ok:true,json:async()=>url.endsWith("fleet")?{mode:"paper_only",aggregate:{states:{active:5}},agents}:
    url.includes("episode")?{agent_id:"a2",mandate:"m2",episode_id:"e2",timeline:[
      {observed_ms:1000,decision_id:"d",cutoff_ms:1000,stage:"Decision",audit:{group:"challenge",snapshot:"abc"},debate:{review:{finding:"none_supported",explanation:"No new evidence <img src=x>"}},answer:{listing:"BTC",action:"enter",forecast:"<img src=x>",horizon_ms:1000}},
      {observed_ms:1100,stage:"Risk",sizing:{binding:"tier",permitted:0.2,requested:1,worst_headroom_cents:200},metrics:{maintenance:"3"}},
      {observed_ms:1200,stage:"Execution",execution:{listing:"BTC",fill_quantity:"1",fill_price:"102"}},
      {observed_ms:2000,decision_id:"d",stage:"Assessment",phase:"horizon",report:{forecast:"<img src=x>",unresolved:[],price_path:[{ms:1100,mid:"100"},{ms:2000,mid:"103"}]}}]}:
    url.includes("settings")?{terms:{objective:"old",paper_risk:{leverage:1},experiment:{cohort:"generalist"}}}:{digest:"abc",interpretation:"bounded"}};
};
window.addEventListener("error",e=>document.title=e.message);
"""
        + (static / "arm-a-pilot.js").read_text()
        + (static / "arm-risk.js").read_text()
        + (static / "arm-a-comparison.js").read_text()
        + (static / "arm-a-audit.js").read_text()
        + """
const wait=()=>new Promise(r=>setTimeout(r,40));
(async()=>{
  for(const poll of intervals)poll();
  if(fleetReads!==1)throw Error("overlapping fleet polls");
  releaseFirst();
  await wait();
  for(const value of ["Static floor","5000 USDT initial","daily loss","blocked · BTC","Recheck costs","Entry reason","5 recorded Codex starts","1 critic starts","HTTP 409","drift","246","2 proposals without a trace","Finishes without launch telemetry · 1"]){
    if(!document.querySelector("#paper-activity").textContent.includes(value))throw Error("activity "+value);
  }
  if(!document.querySelector("#paper-volumes").textContent.includes("projected shortfall"))throw Error("archive forecast");
  if(!document.querySelector("#paper-health").textContent.includes("Valid until"))throw Error("specification health");
  document.querySelector("#paper-policies").open=true;
  await wait();
  const policy=document.querySelector("#paper-policy-results").textContent;
  if(!policy.includes("Q06 · research_only · renewal due")||!policy.includes("New Architect authority blocked")||!policy.includes("Q05 · BTCUSDT shadow · 5/6")||!policy.includes("coverage 80.0%")||!policy.includes("guided · net -2.00 bp")||!policy.includes("Cash comparator")||!policy.includes("lower tail -8")||!policy.includes("25 internal cents")||!policy.includes("Q01 · chief · failed")||!policy.includes("margin · value")||!policy.includes("50% of approved limits")||!policy.includes("missing seal")||!policy.includes("awaiting founder")||!policy.includes("outage")||!policy.includes("Historical or stale")||document.querySelector("img"))throw Error("policy");
  document.querySelector("#paper-audits").open=true;
  await wait();
  if(!document.querySelector("#paper-audit-results").textContent.includes("Insufficient history") || !document.querySelector("#paper-audit-results a").href.includes("arm_episode=e2"))throw Error("audit history");
  document.querySelector("#paper-comparisons").open=true;
  await wait();
  if(!document.querySelector("#paper-results").textContent.includes("No matched evidence") || document.querySelectorAll("#paper-results tr").length!==6) throw Error("comparison");
  document.querySelectorAll("#paper-roster button")[2].click();
  await wait();
  document.querySelector("#paper-open").click();
  await wait();
  if(!document.querySelector("#paper-replay").textContent.includes("binding rule tier")) throw Error("sizing");
  if(!document.querySelector("#paper-replay canvas") || document.querySelector("img")) throw Error("chart");
  document.querySelector("#paper-config").open=true;
  await wait();
  if(!document.querySelector("#paper-replay").textContent.includes("none_supported") || !document.querySelector("#paper-results").textContent.includes("Randomized challenge"))throw Error("audit");
  document.querySelector("#paper-critic").click();
  for(const [field,value] of [["rate",5000],["timeout",15000],["extra",40]]){
    const el=document.querySelector("#paper-"+field);
    el.value=value;
    el.dispatchEvent(new Event("input",{bubbles:true}));
  }
  if(JSON.parse(document.querySelector("#paper-terms").value).experiment.challenge.timeout_ms!==15000)throw Error("configure");
  document.querySelector("#paper-critic").click();
  document.querySelector("#paper-objective").value="new";
  document.querySelector("#paper-preview").click();
  await wait();
  document.querySelector('[data-pilot="pause"]').click();
  await wait();
  document.querySelector('[data-group="pause"]').click();
  await wait();
  document.querySelector("#paper-kill").click();
  await wait();
  const results=document.querySelector("#paper-results").textContent;
  if(!results.includes("Matched risk")||!results.includes("Marked return 3%"))throw Error("comparison");
  agents[0].action=agents[1].action="pause";
  agents[4].mandate=null;agents[4].configured=false;
  document.querySelectorAll("#paper-roster button")[4].click();
  await wait();
  document.querySelector("#paper-config").open=true;
  await wait();
  if(document.querySelector("#paper-control-builder").hidden)throw Error("missing builder");
  for(const id of ["template","objective","exam","portfolio"])document.querySelector("#paper-"+id).value=id;
  document.querySelector("#paper-build").click();
  await wait();
  if(recorded.length!==5 || recorded[4][1].agent_id!=="a4" || recorded[4][1].objective!=="objective" ||
     !document.querySelector("#paper-audit").hidden ||
     JSON.parse(document.querySelector("#paper-terms").value).experiment.cohort!=="self_managed" ||
     !document.querySelector("#paper-interpretation").textContent.includes("Unapproved digest draft"))throw Error("control draft");
  document.querySelector('[data-group="start"]').click();
  await wait();
  if(recorded.slice(5).map(x=>x[1].mandate).join(",")!=="m0,m1"||!document.querySelector("#paper-message").textContent.includes("1 of 2"))throw Error("independent starts");
  document.querySelectorAll("#paper-roster button")[2].click();
  await wait();
  document.querySelector("#paper-config").open=true;
  await wait();
  const lev=document.querySelector("#paper-leverage");
  if(lev.value!=="1")throw Error("leverage default");
  lev.value="3";lev.dispatchEvent(new Event("change"));
  document.querySelector("#paper-preview").click();
  await wait();
  document.querySelector("#paper-approve-leverage").click();
  await wait();
  const request=recorded.at(-1);
  if(!request[0].endsWith("/leverage")||request[1].leverage!==3||request[1].digest!=="abc"||request[1].agent_id!=="a2")throw Error("leverage consent");
  if(recorded[0][1].terms.experiment.challenge===null && recorded[0][1].terms.objective==="new" && recorded[0][1].agent_id==="a2" &&
    recorded[1][1].mandate==="m2" && recorded[1][1].revision===12 &&
    Object.keys(recorded[2][1].revisions).length===5 && recorded[3][0].endsWith("stop-all"))
    document.title="console-passed";
})().catch(e=>document.title="failed "+e.message);
</script>"""
    )
    result = subprocess.run(
        [
            os.environ["ARM_A_CHROMIUM"],
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-background-networking",
            "--user-data-dir=" + str(tmp_path / "profile"),
            "--virtual-time-budget=1500",
            "--dump-dom",
            page.as_uri(),
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    assert "<title>console-passed</title>" in result.stdout, result.stdout[:200]
