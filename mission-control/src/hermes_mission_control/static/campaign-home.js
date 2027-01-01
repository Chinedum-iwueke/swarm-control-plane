// One exact revision drives all panels. Timeline changes only wake a new read.
const get=id=>document.getElementById(id),esc=escapeHtml;
const root=get("command"),bar=get("home-scope"),board=get("home-campaign"),queue=get("home-queue");
const css=document.createElement("link");
css.rel="stylesheet";css.href=new URL("./campaign-home.css",import.meta.url);document.head.append(css);
const uuid=id=>/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(id);
const hash=id=>/^[a-f0-9]{64}$/.test(id);
const valid=c=>uuid(c?.id)&&hash(c.campaign_digest);
const same=(a,b)=>a?.id===b?.id&&a?.campaign_digest===b?.campaign_digest;
const live=()=>state.activeView==="command"&&!state.demo&&!document.hidden;
const held=()=>{const t=window.InstitutionTelemetry?.loopState();return t?.paused||t?.windowName!=="live";};
const storeKey="mission-control.home-campaign";
let pinned,session,choices=[],timer,expiry,deadline,selected=null;
try{const p=JSON.parse(sessionStorage.getItem(storeKey));if(valid(p))pinned=p;}catch{}
bar.innerHTML=`<label for="home-picker">Home focus</label><select id="home-picker"></select>
  <small role="status"></small><button class="secondary" data-whole>Whole institution</button>`;
const menu=get("home-picker"),status=bar.querySelector("small");
function redraw(){
  const net=board.querySelector(".home-network");
  if(!net?.clientWidth)return;
  const svg=net.querySelector("svg"),box=net.getBoundingClientRect();
  svg.replaceChildren();
  const points=new Map([...net.querySelectorAll("[data-node]")].map(node=>[node.dataset.node,node.getBoundingClientRect()]));
  for(const [from,to,type] of net.links||[]){
    const a=points.get(from),b=points.get(to);
    if(!a||!b)continue;
    const p=document.createElementNS(svg.namespaceURI,"path");
    const x=a.right-box.left,y=a.top-box.top+a.height/2,u=b.left-box.left,v=b.top-box.top+b.height/2;
    const mid=(x+u)/2;
    p.setAttribute("d",type==="relation"?
      `M${x},${y} C${x+26},${y} ${x+26},${v} ${x},${v}`:
      `M${x},${y} C${mid},${y} ${mid},${v} ${u},${v}`);
    p.setAttribute("class",type);svg.append(p);
  }
}
const observer=new ResizeObserver(redraw);
function clear(message){
  clearTimeout(expiry);clearTimeout(deadline);observer.disconnect();
  if(session){session.data=null;session.started=Date.now();}
  board.replaceChildren();get("home-queue-list").replaceChildren();
  get("home-queue-count").textContent="–";status.textContent=message;
}
function stop(){
  clearTimeout(timer);session?.controller?.abort();session=null;clear("");
}
window.stopCampaignHome=stop;
root.querySelector(".autonomy-hero-main").addEventListener("click",event=>{
  if(!session)return;
  event.stopImmediatePropagation();
  requestedLoop={id:session.id,campaign_digest:session.campaign_digest};
  navigate("autonomy");
},true);
function choose(c){
  const changed=!same(c,pinned);
  stop();
  pinned=c?{id:c.id,campaign_digest:c.campaign_digest}:null;
  if(changed){selected=null;queue.open=true;get("home-queue-list").dataset.page=0;}
  try{if(pinned)sessionStorage.setItem(storeKey,JSON.stringify(pinned));else sessionStorage.removeItem(storeKey);}catch{}
  root.classList.toggle("is-focused",!!pinned);
  queue.hidden=board.hidden=bar.querySelector("button").hidden=!pinned;
  menu.value=pinned?.id||"";
  if(!pinned){status.textContent="Fleet, missions and all founder requests";return;}
  session={...pinned};
  clear("Checking campaign bindings…");read(session);
}
export function mount(rows,requested){
  const current=valid(requested)?requested:pinned;
  choices=rows.filter(valid);
  if(current&&!choices.some(c=>same(c,current)))choices=[current,...choices.filter(c=>c.id!==current.id)];
  bar.hidden=!choices.length;
  const key=JSON.stringify(choices.map(c=>[c.id,c.campaign_digest,c.campaign_key]));
  if(menu.dataset.key!==key){
    menu.replaceChildren(new Option("Whole institution",""),...choices.map(c=>new Option(
      (c.campaign_key||"Pinned campaign")+" · "+c.id.slice(0,8),c.id)));
    menu.dataset.key=key;menu.value=current?.id||"";
  }
  if(requested||(!session&&current)||!bar.dataset.ready){bar.dataset.ready="1";choose(current);}
}
menu.onchange=()=>choose(choices.find(c=>c.id===menu.value));
bar.querySelector("button").onclick=()=>choose(null);

function validate(data,s){
  if(data.schema_version!=="campaign-home-v1"||data.campaign_id!==s.id||data.digest!==s.campaign_digest||
    !InstitutionState.fresh(data.observed_at,Date.now(),15)||data.observation?.observed_at!==data.observed_at||
    !["tasks","decisions","agents","references","edges","approvals","events"].every(k=>Array.isArray(data[k])))throw Error();
  const ids=new Set(data.tasks.map(t=>t.id));
  const refs=new Map(data.references.map(r=>[r.object_id,r.content_digest]));
  if(ids.size!==data.tasks.length||data.tasks.some(t=>!uuid(t.id)||t.observation?.observed_at!==data.observed_at||
      (t.terminal&&(t.terminal.attempt!==t.attempt||!uuid(t.terminal.agent_id)||!/^\d+$/.test(t.terminal.event_id))))||
    [...data.decisions,...data.references,...data.approvals].some(r=>!ids.has(r.task_id))||
    data.decisions.some(d=>!hash(d.receipt)||!/^\d+$/.test(d.event_id))||
    data.references.some(r=>!uuid(r.object_id)||!hash(r.content_digest)||r.content_digest!==refs.get(r.object_id))||
    data.edges.some(e=>!refs.has(e.source)||!refs.has(e.target)||!hash(e.digest))||
    data.approvals.some(a=>!uuid(a.id)||!hash(a.plan_digest)))throw Error();
}
function paint(el,html){
  if(el.saved===html)return;
  const active=el.contains(document.activeElement)?document.activeElement.dataset.keep:null;
  const scroll=el.scrollTop;
  el.innerHTML=html;el.saved=html;
  if(active)el.querySelector('[data-keep="'+CSS.escape(active)+'"]')?.focus({preventScroll:true});
  el.scrollTop=scroll;
}
const agentName=(d,id)=>d.agents.find(a=>a.id===id)?.name||id?.slice(0,8)||"Unattributed";
function execution(t,d,now){
  const worker=d.agents.find(a=>a.id===t.agent_id);
  if(t.status!=="running"&&t.status!=="leased")return t.status;
  const o=t.observation;
  if(!worker?.enabled||!InstitutionState.fresh(worker.heartbeat,now,90)||o.recorded_status!==t.status||
     Date.parse(worker.heartbeat)>Date.parse(d.observed_at)||Date.parse(o.execution_heartbeat_at)>Date.parse(d.observed_at))return "unverified";
  const kind=InstitutionState.taskState({status:t.status,execution_observation:o},now);
  if(kind==="active")return t.status==="running"?"verified_running":"unverified";
  return kind==="waiting"?"awaiting_start":kind;
}
function graph(d,tasks,decisions,refs){
  const net=board.querySelector(".home-network");
  const work=tasks.slice(0,4),shown=new Set(work.map(t=>t.id));
  const evidence=[...new Map(refs.filter(r=>shown.has(r.task_id)).map(r=>[r.object_id,r])).values()].slice(0,5);
  const links=[];
  for(const t of work)if(t.agent_id)links.push(["a"+t.agent_id,"t"+t.id,"assignment"]);
  for(const r of decisions)if(r.agent_id&&shown.has(r.task_id))links.push(["a"+r.agent_id,"t"+r.task_id,"author"]);
  for(const t of work){
    const id=t.terminal?.agent_id;
    if(id&&!links.some(([from,to])=>from==="a"+id&&to==="t"+t.id))links.push(["a"+id,"t"+t.id,"worker"]);
  }
  const agents=[...new Set(links.map(l=>l[0].slice(1)))].slice(0,5);
  for(const r of refs)links.push(["t"+r.task_id,"e"+r.object_id,r.source]);
  for(const e of d.edges)links.push(["e"+e.source,"e"+e.target,"relation"]);
  const node=(k,id,top,bottom)=>`<button data-keep="${esc(k+id)}" data-node="${esc(k+id)}">
    <small>${esc(top)}</small><strong>${esc(bottom)}</strong></button>`;
  paint(net,`<svg aria-hidden="true"></svg><div>${agents.map(id=>node("a",id,work.some(t=>t.agent_id===id)?"Assigned":decisions.some(r=>shown.has(r.task_id)&&r.agent_id===id)?"Journal author":"Recorded worker",agentName(d,id))).join("")||"No bound agent"}</div>
    <div>${work.map(t=>node("t",t.id,t.number,truncate(t.title,42))).join("")||"No work"}</div>
    <div>${evidence.map(r=>node("e",r.object_id,humanize(r.object_type),r.object_id.slice(0,8))).join("")||"No bound evidence"}</div>`);
  net.links=links;redraw();
}
function render(s){
  const d=s.data;
  if(!d)return;
  const now=Date.now();
  if(!board.children.length){
    board.innerHTML=`<header><div><p class="section-kicker">Campaign overview</p><h2></h2></div>
      <button class="secondary" data-open-loop="${s.id}" data-digest="${s.campaign_digest}">Research loop ↗</button></header>
      <div class="home-summary"></div>
      <section class="home-map"><header><h3>Evidence map</h3><button data-all>All work</button></header>
      <div class="home-network"></div><small class="home-legend"></small></section>
      <div class="home-pair"><section><h3>Work &amp; agents</h3><div class="home-work"></div></section>
      <section><h3>Decision journal</h3><div class="home-decisions"></div></section></div>
      <section><h3>Knowledge &amp; evidence</h3><div class="home-refs"></div></section>`;
    observer.observe(board.querySelector(".home-network"));
  }
  const find=selector=>board.querySelector(selector);
  find("h2").textContent=d.key;
  const current=d.tasks.find(t=>t.id===selected);
  const scope=r=>!selected||r.task_id===selected;
  const work=selected?d.tasks.filter(t=>t.id===selected):d.tasks;
  const decisions=d.decisions.filter(scope),refs=d.references.filter(scope);
  const last=d.events.at(-1);
  find(".home-summary").textContent=[humanize(d.observation.recorded_status),humanize(d.observation.phase),
    "Reconciliation "+d.observation.freshness,d.hypotheses+" hypotheses",d.trials+" trials",
    last?"#"+last.sequence+" "+humanize(last.type):"No recorded transition"].join(" · ");
  find("[data-all]").disabled=!selected;
  const preview=selected?work:[...work].sort((a,b)=>Number(refs.some(r=>r.task_id===b.id))-Number(refs.some(r=>r.task_id===a.id)));
  graph(d,preview,decisions,refs);
  find(".home-legend").textContent=(selected?(current?.number||"Selected task outside this window"):"Up to four tasks · Select a task to focus")+
    " · Solid lines show assignments, recorded workers or citations. Dashed lines show authorship or prepared context.";
  paint(find(".home-work"),d.tasks.map(t=>{
    const v=execution(t,d,now);
    return `<article><button data-keep="w${t.id}" data-work="${t.id}" aria-pressed="${t.id===selected}">
      <small data-state="${esc(v)}">${esc(humanize(v))} · ${esc(t.number)}</small><strong>${esc(t.title)}</strong></button>
      ${t.agent_id?`<button data-keep="a${t.id}" data-person="${esc(t.agent_id)}">${esc(agentName(d,t.agent_id))} ↗</button>`:""}
      ${!t.agent_id&&t.terminal?`<button data-keep="a${t.id}" data-person="${esc(t.terminal.agent_id)}">Attempt ${esc(t.attempt)} · ${esc(agentName(d,t.terminal.agent_id))} ↗</button>`:""}
      <button data-keep="f${t.id}" data-follow="task:${t.id}">Follow</button>
      <button data-keep="t${t.id}" data-institution-task="${t.id}">Task ↗</button></article>`;
  }).join("")||"No bound work.");
  paint(find(".home-decisions"),decisions.map(r=>`<article><button data-keep="j${r.event_id}" data-choice="${r.event_id}">
    <small>${esc(agentName(d,r.agent_id))} · Attempt ${esc(r.attempt)} · ${esc(formatDate(r.recorded_at))}</small>
    <strong>${esc(r.decision)} ↗</strong>${esc(r.rationale||"No stated rationale")}
    <small>${r.count}${r.truncated?"+":""} recorded choices</small></button></article>`).join("")||"No verified choices in recent completions.");
  const ids=new Set(refs.map(r=>r.object_id));
  paint(find(".home-refs"),refs.map(r=>`<button data-keep="${esc(r.record_id+r.object_id)}" data-ref="${r.object_id}">
    ${r.source==="citation"?"Cited":"Prepared"} · ${esc(humanize(r.object_type))} · ${r.object_id.slice(0,8)} ↗</button>`).join("")+
    d.edges.filter(e=>ids.has(e.source)&&ids.has(e.target)).map(e=>`<small>${e.source.slice(0,8)} → ${esc(humanize(e.predicate))} → ${e.target.slice(0,8)}</small>`).join("")||
    "No visible citations or prepared records for this selection.");
  renderQueue(s);
  clearTimeout(deadline);
  const next=Math.min(...[...d.agents.map(a=>Date.parse(a.heartbeat)+90001),...d.tasks.flatMap(t=>[
    Date.parse(t.observation.execution_heartbeat_at)+180001,Date.parse(t.observation.lease_expires_at)])].filter(v=>v>now));
  if(next-now<15000)deadline=setTimeout(()=>{if(session===s)render(s);},next-now+1);
}

function renderQueue(s){
  const d=s.data,rows=[];
  if(d.observation.recorded_status==="awaiting_activation"){
    rows.push({key:"activation",severity:"pending",title:"Campaign activation",detail:d.key,action:"Review activation",
      onAction:()=>reviewCampaign(s,()=>session===s&&s.data?.observation.recorded_status==="awaiting_activation").catch(e=>toast(e.message))});
  }
  for(const a of d.approvals){
    const task=d.tasks.find(t=>t.id===a.task_id);
    rows.push({key:a.id,severity:"pending",title:task.title,detail:task.number+" · "+(a.matches_plan?"Approval pending":"Plan changed"),
      action:"Review request",onAction:()=>review(s,a)});
  }
  for(const t of d.tasks.filter(t=>["failed","blocked"].includes(t.status))){
    rows.push({key:t.id,severity:"critical",title:t.title,detail:t.number+" · "+humanize(t.status),action:"Inspect task",onAction:()=>openTask(t.id)});
  }
  if(d.observation.recorded_status==="shadow_candidate"||d.observation.recorded_status==="needs_attention"){
    rows.push({key:"attention",severity:"critical",title:humanize(d.observation.next_action),detail:d.key,action:"Inspect campaign",
      onAction:()=>board.querySelector("[data-open-loop]").click()});
  }
  get("home-queue-count").textContent=rows.length+(d.partial?"+":"");
  renderRail("home-queue-list",rows,d.partial?"No requests in the loaded task window.":"No pending approvals or flagged work for this campaign.");
}
async function review(s,a){
  const valid=()=>session===s&&s.data?.approvals.some(r=>r.id===a.id&&r.task_id===a.task_id&&r.plan_digest===a.plan_digest);
  try{
    if(!valid())return;
    await openDecision(a.id,"review",{...a,valid});
    const dialog=get("decision-dialog"),form=get("decision-form");
    if(!valid()||!dialog.open||form.elements.approval_id.value!==a.id||!a.matches_plan)return;
    if(!dialog.querySelector(".decision-ready"))return;
    const actions=document.createElement("div");
    for(const action of ["approve","reject"]){
      const button=document.createElement("button");
      button.type="button";button.className="secondary";button.textContent=humanize(action)+"…";
      button.onclick=()=>{
        dialog.close();
        if(valid())openDecision(a.id,action,{...a,valid}).catch(e=>toast(e.message));
        else toast("Refresh the campaign before reviewing.");
      };
      actions.append(button);
    }
    get("decision-summary").append(actions);
  }catch(e){toast(e.message);}
}
async function inspectRef(s,id){
  const r=s.data.references.find(x=>x.object_id===id);
  if(!r)return;
  openInspector("Canonical evidence",humanize(r.object_type),'<section class="detail-section" id="home-excerpt">Checking revision…</section>');
  const panel=get("home-excerpt");
  try{
    const {record}=await request("/api/knowledge/evidence/"+encodeURIComponent(id),{cache:"no-store"});
    if(!panel.isConnected||s!==session)return;
    if(!s.data?.references.some(x=>x.object_id===id&&x.content_digest===r.content_digest)||
      record.object_id!==id||record.content_digest!==r.content_digest)throw Error();
    const p=record.payload||{};
    const text=[p.proposition,p.excerpt,p.summary,p.decision,p.title,p.name].find(v=>typeof v==="string"&&v.trim());
    panel.innerHTML=`<p>${esc(text?truncate(text,1400):"No excerpt available.")}</p>
      <p class="mono">${esc(id)}<br>${esc(r.content_digest)}</p><button class="secondary">Explore graph ↗</button>`;
    panel.querySelector("button").onclick=()=>{closeInspector();navigate("knowledge");setResearchMode("explore");queryGraphRoot(id);};
  }catch{panel.textContent="Revision unavailable or changed. Excerpt withheld.";}
}
board.addEventListener("click",async event=>{
  const b=event.target.closest("button"),s=session;
  if(!b||!s?.data)return;
  const {node="",work,person,ref,choice}=b.dataset;
  if(node.startsWith("a")||person){
    const id=person||node.slice(1);
    return openAgent(id,"now",{id,display_name:agentName(s.data,id)});
  }
  if(node.startsWith("e")||ref)return inspectRef(s,ref||node.slice(1));
  if(b.hasAttribute("data-all")||node.startsWith("t")||work){
    selected=work||node.slice(1)||null;render(s);return;
  }
  if(choice){
    const row=s.data.decisions.find(d=>d.event_id===choice);
    if(!row)return;
    openInspector("Completion · attempt "+row.attempt,"Decision journal",'<section class="decision-journal">Verifying receipt…</section>');
    const panel=document.querySelector("#inspector-body .decision-journal");
    try{
      const {expand}=await import("./decision-journal.js");
      if(panel.isConnected&&session===s)await expand(panel,row);
    }catch{panel.textContent="Journal unavailable.";}
  }
});
function schedule(ms){
  clearTimeout(timer);
  if(session&&live()&&!held())timer=setTimeout(()=>read(session),ms);
}
async function read(s){
  if(!s||s!==session||s.controller)return;
  if(!live()||held())return sync();
  s.paused=false;
  const controller=s.controller=new AbortController();
  s.last=Date.now();
  const timeout=setTimeout(()=>controller.abort(),8000);
  try{
    const params=new URLSearchParams({campaign_id:s.id,digest:s.campaign_digest});
    const data=await request("/api/research/campaign-home?"+params,{cache:"no-store",signal:controller.signal});
    if(session!==s||s.controller!==controller||!live()||held())return;
    validate(data,s);
    if(s.data&&Date.parse(s.data.observed_at)>Date.parse(data.observed_at))throw Error();
    const previous=s.data?.events.at(-1);
    s.data=data;render(s);
    status.textContent=(data.partial?"Partial · ":"")+"Observed "+new Date(data.observed_at).toLocaleTimeString()+" · "+data.digest.slice(0,10);
    const head=data.events.at(-1);
    if(previous&&head?.previous===previous.digest&&head.category!=="other"&&Date.parse(head.at)>=s.started&&head.sequence===previous.sequence+1&&
      InstitutionState.fresh(head.at,Date.now(),15)&&data.observation.freshness==="current"&&
      window.InstitutionTelemetry.loopState().active&&window.InstitutionMotion?.enabled()){
      board.querySelector(".home-summary").animate([{backgroundColor:"#fae8c7"},{backgroundColor:"transparent"}],950);
    }
    clearTimeout(expiry);
    expiry=setTimeout(()=>{if(session===s)clear("Observation expired · refreshing");},15001-(Date.now()-Date.parse(data.observed_at)));
  }catch{
    if(s===session&&s.controller===controller)clear("Campaign overview unavailable · retrying");
  }finally{
    clearTimeout(timeout);
    if(session===s&&s.controller===controller){s.controller=null;schedule(5000);}
  }
}
function sync(){
  const s=session;
  if(!s)return;
  if(!live()||held()){
    if(s.paused)return;
    clearTimeout(timer);s.controller?.abort();s.controller=null;
    clear("Timeline paused or historical · resume live updates");s.paused=true;
  }else if(s.paused){s.paused=false;read(s);}
}
document.addEventListener("visibilitychange",sync);
window.addEventListener("institution.timeline-state",sync);
document.addEventListener("institution.changed",()=>{
  if(session&&!session.controller)schedule(Math.max(80,1200-(Date.now()-session.last)));
});
get("refresh").addEventListener("click",()=>{if(session)read(session);});
