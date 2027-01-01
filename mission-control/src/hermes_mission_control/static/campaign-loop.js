// A campaign sequence orders director events. Task IDs and attempts have their own track.
const host=document.getElementById("campaign-loop"), esc=escapeHtml;
const css=document.createElement("link");
css.rel="stylesheet";css.href=new URL("./campaign-loop.css",import.meta.url);document.head.append(css);
const find=s=>host.querySelector(s);
const hash=v=>typeof v==="string"&&/^[a-f0-9]{64}$/.test(v);
const uuid=v=>typeof v==="string"&&/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(v);
const clock=v=>new Date(v).toLocaleTimeString();
const timeline=()=>window.InstitutionTelemetry?.loopState()||{active:false};
const names={control:"Control",forward:"Advance",review:"Review",rework:"Rework",retry:"Recovery",retained:"Retained",
  failure:"Failure",blocked:"Attention",terminal:"Closed",other:"Record"};
const titles={strategy_correction_created:"Strategy correction",strategy_admission_handoff_correction_created:"Admission correction",
  campaign_reconciliation_failed:"Reconciliation failed",campaign_reconciliation_recovered:"Reconciliation restored",
  method_review_routed:"Method sent for review",campaign_completed_no_candidate:"Closed without candidate"};
const label=e=>e.outcome?humanize(e.outcome)+" outcome":titles[e.type]||humanize(e.type);
let session,selection,choices=[],timer,expiry,observer,preference;
const visible=()=>state.activeView==="autonomy"&&!document.hidden&&!state.demo;
const held=()=>timeline().paused||timeline().windowName!=="live";
const motion=()=>visible()&&timeline().active&&window.InstitutionMotion?.enabled()&&
  !state.dashboard?.control_scopes?.some(c=>c.scope_type==="workflow"&&c.scope_key==="autonomous-research"&&c.is_paused);
function freeze(){
  host.querySelectorAll(".loop-particle").forEach(n=>n.remove());
  host.querySelectorAll(".loop-tasks button").forEach(n=>n.getAnimations().forEach(a=>a.cancel()));
}
function stop(){
  clearTimeout(timer);clearTimeout(expiry);session?.controller?.abort();session=null;
  observer?.disconnect();preference?.disconnect();freeze();host.replaceChildren();host.hidden=true;
}
window.stopCampaignLoop=stop;
function choose(c){
  selection={id:c.id,campaign_digest:c.campaign_digest,campaign_key:c.campaign_key||c.id};
  start();
}
export function mount(campaigns,requested){
  choices=campaigns.filter(c=>uuid(c.id)&&hash(c.campaign_digest));
  const current=requested||selection||choices.find(c=>c.status==="running")||choices[0];
  if(!current||!uuid(current.id)||!hash(current.campaign_digest)){
    stop();host.hidden=false;host.textContent="No campaign with a verified identifier and digest is available.";return;
  }
  const match=choices.find(c=>c.id===current.id&&c.campaign_digest===current.campaign_digest);
  if(!match)choices.unshift({...current,campaign_key:current.campaign_key||current.id});
  if(!session||requested)choose(match||current);
  const menu=find("select");
  const key=JSON.stringify(choices.map(c=>[c.id,c.campaign_digest,c.campaign_key]));
  if(menu.dataset.key!==key){
    menu.replaceChildren(...choices.map(c=>new Option((c.campaign_key||c.id)+" · "+c.id.slice(0,8),c.id)));
    menu.dataset.key=key;
  }
  menu.value=selection.id;
}
function start(history=[],taskHistory=[]){
  host.hidden=false;
  clearTimeout(timer);clearTimeout(expiry);session?.controller?.abort();freeze();
  const s=session={history,taskHistory,started:Date.now(),past:!!(history.length||taskHistory.length)};
  if(!find("select")){
    host.innerHTML=`<header><div><p class="section-kicker">Campaign trace</p><h2>Research loop</h2></div>
      <select aria-label="Trace campaign"></select><button data-loop="home">Focus Home</button><button data-loop="inspect">Inspect live ↗</button></header>
      <div class="loop-tools"><small role="status"></small><button data-loop="latest">Latest</button>
      <button data-loop="newer">Newer</button><button data-loop="older">Earlier</button></div>
      <div class="loop-body" hidden><div class="loop-summary"></div><div class="loop-plane">
        <svg aria-hidden="true"></svg><div class="loop-path" role="group" aria-label="Campaign events in sequence"></div>
        </div><div class="loop-proof"></div>
        <div class="loop-tools"><strong>Task attempts</strong><small>Newest event ID first</small>
        <button data-loop="next">Newer tasks</button><button data-loop="prev">Earlier tasks</button></div>
        <div class="loop-tasks"></div></div>`;
    find("select").onchange=e=>choose(choices[e.target.selectedIndex]);
    observer=new ResizeObserver(()=>draw());
    observer.observe(find(".loop-plane"));
    preference=new MutationObserver(()=>{if(!motion())freeze();});
    preference.observe(document.body,{attributes:true,attributeFilter:["data-motion"]});
  }
  const home=find('[data-loop="home"]');
  home.dataset.focusCampaign=selection.id;home.dataset.digest=selection.campaign_digest;
  const inspect=find('[data-loop="inspect"]');
  inspect.dataset.liveCampaign=selection.id;inspect.dataset.liveDigest=selection.campaign_digest;
  find(".loop-body").hidden=true;
  find('[role="status"]').textContent="Checking campaign records…";
  controls(s);refresh(s);
}
function controls(s){
  for(const [key,enabled] of Object.entries({older:s.data?.more,newer:s.history.length,
      prev:s.data?.more_tasks,next:s.taskHistory.length})){
    find('[data-loop="'+key+'"]').disabled=!enabled;
  }
}
function validate(s,data){
  const {events,tasks}=data;
  if(data.schema_version!=="campaign-loop-v1"||data.campaign_id!==selection.id||data.digest!==selection.campaign_digest||
    data.before!==(s.history.at(-1)?.before??null)||data.task_before!==(s.taskHistory.at(-1)??null)||
    !InstitutionState.fresh(data.observed_at,Date.now(),15)||!Array.isArray(events)||events.length>8||
    !Array.isArray(tasks)||tasks.length>12||events.some((e,i)=>!hash(e.digest)||!Object.hasOwn(names,e.category)||
      !Number.isSafeInteger(e.sequence)||e.sequence<1||!/^\d+$/.test(e.id)||!Number.isFinite(Date.parse(e.at))||
      (i>0&&(e.sequence!==events[i-1].sequence+1||e.previous!==events[i-1].digest)))||
    tasks.some(t=>!uuid(t.task_id)||typeof t.id!=="string"||!/^\d+$/.test(t.id)||!Number.isInteger(t.attempt)||t.attempt<0)||
    (s.history.length&&events.at(-1)?.digest!==s.history.at(-1).digest))throw Error();
  if(s.data){
    const prior=s.data.events.at(-1),head=events.at(-1);
    if(prior&&(!head||head.sequence<prior.sequence||events.some(e=>e.sequence===prior.sequence&&e.digest!==prior.digest)))throw Error();
  }
}
function draw(moving=[]){
  const plane=find(".loop-plane");
  if(!plane?.clientWidth)return;
  const box=plane.getBoundingClientRect(),svg=find("svg");
  const buttons=[...host.querySelectorAll("[data-sequence]")];
  const points=buttons.map(b=>{
    const r=b.querySelector("i").getBoundingClientRect();
    return [r.left-box.left+r.width/2,r.top-box.top+r.height/2];
  });
  svg.replaceChildren();
  for(let i=1;i<points.length;i++){
    const [x,y]=points[i-1],[u,v]=points[i],side=x>box.width/2?box.width-4:4;
    const d=Math.abs(y-v)<2?`M${x},${y} L${u},${v}`:
      `M${x},${y} H${side} V${v} H${u}`;
    const path=document.createElementNS(svg.namespaceURI,"path");
    path.setAttribute("d",d);svg.append(path);
    const arrow=document.createElementNS(svg.namespaceURI,"path");
    const [cx,cy]=Math.abs(y-v)<2?[(x+u)/2,y]:[side,(y+v)/2];
    arrow.setAttribute("d","M-4,-3 L0,0 L-4,3");
    arrow.setAttribute("transform",`translate(${cx} ${cy}) rotate(${Math.abs(y-v)>2?90:u>x?0:180})`);
    svg.append(arrow);
    const n=moving.indexOf(Number(buttons[i].dataset.sequence));
    if(n<0||!motion())continue;
    const dot=document.createElement("span");dot.className="loop-particle";dot.style.offsetPath='path("'+d+'")';
    plane.append(dot);
    const animation=dot.animate([{offsetDistance:"0%",opacity:1},{offsetDistance:"100%",opacity:1}],
      {duration:540,delay:n*560,easing:"ease-in-out"});
    animation.onfinish=animation.oncancel=()=>dot.remove();
  }
}
function proof(s){
  const e=s.data.events.find(e=>e.sequence===s.selected)||s.data.events.at(-1);
  host.querySelectorAll("[data-sequence]").forEach(b=>b.setAttribute("aria-pressed",String(+b.dataset.sequence===e?.sequence)));
  const panel=find(".loop-proof");
  if(!e){panel.textContent="No recorded campaign transitions.";return;}
  panel.innerHTML=`<div><strong>#${e.sequence} · ${esc(humanize(e.type))}</strong><small>${esc(new Date(e.at).toLocaleString())}
     ${e.outcome?" · Retained "+esc(e.outcome):""}</small></div>
    <details><summary>Event evidence</summary><small>Campaign ${esc(selection.id)} · ${esc(selection.campaign_digest)}
      <br>Event ${esc(e.id)} · ${esc(e.digest)}<br>Previous · ${esc(e.previous||"Origin")}
      ${e.attempt_id?"<br>Research attempt "+esc(e.attempt_id)+" · "+esc(e.attempt_digest):""}</small></details>`;
}
function render(s,data){
  const old=s.data;
  s.data=data;
  const o=data.observation;
  const status=find('[role="status"]');
  status.textContent=(s.past?"History · fixed page":"Observed")+" · "+clock(data.observed_at);
  find(".loop-body").hidden=false;
  find(".loop-summary").textContent=(s.past?"State at read time · ":"Latest campaign state · ")+[o.recorded_status,o.phase,o.next_action].map(humanize).join(" / ")+
    " · Reconciliation "+o.freshness;
  controls(s);
  const head=old?.events.at(-1);
  const canMove=old&&s.wasLive&&!s.past&&motion()&&o.freshness==="current"&&old.observation.freshness==="current"&&
    InstitutionState.fresh(old.observed_at,Date.now(),15);
  s.wasLive=motion();
  const recent=e=>Date.parse(e.at)>=s.started&&InstitutionState.fresh(e.at,Date.now(),15);
  if(!old||head?.digest!==data.events.at(-1)?.digest){
    const offset=data.events.findIndex(e=>e.digest===head?.digest);
    const incoming=data.events.slice(offset+1);
    const move=canMove&&offset>=0&&head.category!=="other"&&incoming.every(e=>recent(e)&&e.category!=="other")?incoming.map(e=>e.sequence):[];
    if(head&&offset<0)status.textContent+=" · Prior event outside this page. Browse earlier records.";
    const focus=document.activeElement?.dataset.sequence;
    const path=find(".loop-path");
    path.innerHTML=data.events.map(e=>`<button data-sequence="${e.sequence}" data-category="${esc(e.category)}">
      <i aria-hidden="true"></i><small>#${e.sequence} · ${names[e.category]}</small>
      <strong>${esc(label(e))}</strong><time>${clock(e.at)}</time></button>`).join("");
    if(focus)find('[data-sequence="'+focus+'"]')?.focus({preventScroll:true});
    proof(s);draw(move);
  }
  if(!canMove)freeze();
  const tasks=find(".loop-tasks");
  if(!old||old.tasks[0]?.id!==data.tasks[0]?.id){
    const focus=document.activeElement?.dataset.loopTask;
    tasks.innerHTML=data.tasks.map(t=>`<button data-loop-task="${esc(t.id)}" data-task-event="${esc(t.type)}" data-live-campaign="${esc(selection.id)}"
      data-live-digest="${esc(selection.campaign_digest)}" data-live-task="${esc(t.task_id)}"
      ${t.attempt?'data-live-attempt="'+t.attempt+'"':""}>
      <small>${esc(t.number)} · ${t.attempt?"Attempt "+t.attempt:"Before first attempt"}</small>
      <strong>${t.stage?esc(humanize(t.stage))+" · ":""}${esc(humanize(t.type.replace(/^task_/,"")))} ↗</strong><time>${esc(formatDate(t.at))} · #${esc(t.id)}</time></button>`).join("")||
      "No bound task activity on this page.";
    if(focus)find('[data-loop-task="'+focus+'"]')?.focus({preventScroll:true});
    const index=data.tasks.findIndex(t=>t.id===old?.tasks[0]?.id);
    if(canMove&&index>0)for(const t of data.tasks.slice(0,index).filter(recent)){
      find('[data-loop-task="'+t.id+'"]').animate([{backgroundColor:"#fae8c7"},{backgroundColor:"transparent"}],900);
    }
  }
}
function clear(s,message){
  freeze();s.data=null;s.started=Date.now();controls(s);
  find(".loop-body").hidden=true;
  for(const selector of [".loop-summary",".loop-path",".loop-proof",".loop-tasks","svg"])find(selector).replaceChildren();
  find('[role="status"]').textContent=message;
}
function schedule(delay){
  clearTimeout(timer);
  if(session&&!session.past&&visible()&&!held())timer=setTimeout(()=>refresh(session),delay);
}
async function refresh(s){
  if(!s||session!==s||!visible()||s.busy)return;
  if(held())return clear(s,"Timeline paused or historical · resume live updates to trace");
  s.busy=true;s.last=Date.now();s.controller=new AbortController();
  const controller=s.controller,timeout=setTimeout(()=>controller.abort(),8000);
  const params=new URLSearchParams({campaign_id:selection.id,digest:selection.campaign_digest});
  if(s.history.length)params.set("before",s.history.at(-1).before);
  if(s.taskHistory.length)params.set("task_before",s.taskHistory.at(-1));
  try{
    const data=await request("/api/research/campaign-loop?"+params,{cache:"no-store",signal:controller.signal});
    if(session!==s||controller!==s.controller||!visible()||held())return;
    validate(s,data);render(s,data);
    clearTimeout(expiry);
    if(!s.past)expiry=setTimeout(()=>{if(session===s)clear(s,"Observation expired · refreshing");},
      15001-(Date.now()-Date.parse(data.observed_at)));
  }catch{
    if(session===s&&controller===s.controller)clear(s,"Campaign trace unavailable or inconsistent · refresh latest");
  }finally{
    clearTimeout(timeout);s.busy=false;
    if(session===s){if(!s.controller&&visible()&&!held())refresh(s);else schedule(4000);}
  }
}
host.addEventListener("click",e=>{
  const b=e.target.closest("button"),s=session;
  if(!s||!b)return;
  const {history:h,taskHistory:t}=s;
  if(b.dataset.sequence){s.selected=+b.dataset.sequence;proof(s);return;}
  switch(b.dataset.loop){
    case "latest":return start();
    case "older":return start([...h,{before:s.data.events[0].sequence,digest:s.data.events[0].previous}],t);
    case "newer":return start(h.slice(0,-1),t);
    case "prev":return start(h,[...t,s.data.tasks.at(-1).id]);
    case "next":return start(h,t.slice(0,-1));
  }
});
document.addEventListener("institution.changed",()=>{
  if(session&&!session.busy)schedule(Math.max(80,900-(Date.now()-session.last)));
});
function sync(){
  const s=session;
  if(!s)return;
  if(!motion()){s.wasLive=false;freeze();}
  if(held()||!visible()){
    clearTimeout(timer);s.controller?.abort();s.controller=null;
    clear(s,"Updates paused · return to the live timeline");
  }else if(!s.controller&&!s.busy)refresh(s);
}
document.addEventListener("visibilitychange",sync);
window.addEventListener("institution.timeline-state",sync);
document.getElementById("refresh-autonomy").addEventListener("click",()=>{if(session)start();});
