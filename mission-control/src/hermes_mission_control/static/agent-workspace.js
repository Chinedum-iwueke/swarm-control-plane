// The timeline owns the only live subscription. Task status events can invalidate
// an observation, but cannot establish execution in the absence of a valid lease.
const css=document.createElement("link");
css.rel="stylesheet";css.href=new URL("./agent-workspace.css",import.meta.url);document.head.append(css);
const esc=escapeHtml;
const short=id=>String(id).slice(0,8);
const agent=id=>state.dashboard?.agents?.find(a=>String(a.id)===id);
const name=id=>agent(id)?agentDisplayName(agent(id)):short(id);
function taskName(id){
  const lease=state.agentDetail?.current_lease;
  return (lease?.id===id&&lease.title)||state.dashboard?.tasks?.find(t=>String(t.id)===id)?.title||short(id);
}
const taskLink=(id,label=taskName(id))=>`<button data-institution-task="${esc(id)}">${esc(label)} ↗</button>`;
const agentLink=id=>agent(id)?`<button data-institution-agent="${esc(id)}">${esc(name(id))}</button>`:esc(short(id));
const stamp=value=>Number.isFinite(Date.parse(value))?new Date(value).toLocaleTimeString():"Unavailable";
const endKinds=new Set(["agent.task.released","agent.task.completed","agent.task.failed","task.cancelled","task.lease_expired",
  "task.requeued","task.authority_expired","task.capacity_deferred","experiment.completed","experiment.failed"]);
const labels={active:"Verified running",waiting:"Leased · awaiting start",stale:"Expired or stale",
  unknown:"Execution unverified",changed:"Awaiting new observation",retired:"Retired",idle:"No observed lease"};

function handoff(e){
  const d=e.details,h=d?.handoff;
  const proof=(source,id)=>id && e.provenance.some(p=>p?.source===source && p.record_id===id);
  return e.kind==="agent.task.assigned" && d?.source_event_type==="task_leased" && e.agent_id &&
    h?.from_agent_id && h.from_task_id && h.from_task_id!==e.task_id &&
    /^[a-f0-9]{64}$/.test(h.record_digest) && Number.isSafeInteger(h.from_attempt) && h.from_attempt>0 &&
    Number.isSafeInteger(d.attempt) && d.attempt>0 && proof("tasks",h.completion_id) &&
    proof("alpha_discovery_events",h.record_id) && ["intelligence/intelligence","intelligence/hypothesis","hypothesis/representation"]
      .includes(h.from_stage+"/"+h.to_stage);
}

function model({snapshot,records},now){
  const current=snapshot && InstitutionState.fresh(snapshot.observed_at,now,30);
  const byAgent=new Map();
  if(current)for(const t of snapshot.tasks){
    if(!t.id||!t.agent_id)continue;
    const o=t.observation||{};
    let status=InstitutionState.taskState({status:o.recorded_status,execution_observation:o},now);
    if(!["running","leased"].includes(o.recorded_status)||o.observed_at!==snapshot.observed_at ||
      (status==="active"&&o.recorded_status!=="running") || Date.parse(o.execution_heartbeat_at)>Date.parse(o.observed_at))status="unknown";
    if(records.some(e=>e.task_id===t.id && e.source==="tasks" &&
        (e.details?.attempt>t.attempt || (e.details?.attempt===t.attempt &&
          (endKinds.has(e.kind) || (e.kind==="agent.task.assigned"&&e.agent_id!==t.agent_id))))))status="changed";
    if(!byAgent.has(t.agent_id))byAgent.set(t.agent_id,[]);
    byAgent.get(t.agent_id).push({t,o,status});
  }
  function view(id){
    const worker=snapshot?.agents.find(a=>a.id===id);
    const items=byAgent.get(id)||[];
    const retired=worker?.enabled===false || (agent(id)&&agentIsRetired(agent(id)));
    const verified=current && worker?.enabled===true && worker.observation==="current" &&
      InstitutionState.fresh(worker.heartbeat_at,now,90) && Date.parse(worker.heartbeat_at)<=Date.parse(snapshot.observed_at);
    const tasks=items.map(item=>({...item,status:retired?"retired":!verified&&["active","waiting"].includes(item.status)?"unknown":item.status}));
    const first=tasks.find(i=>i.status==="active")||tasks[0];
    const status=retired?"retired":first?.status||(verified&&!snapshot.tasks_truncated?"idle":"unknown");
    return {tasks,status,worker,first};
  }
  return {current,view,transfers:records.filter(handoff)};
}

function transfer(e){
  const h=e.details.handoff;
  return `<article class="agent-transfer">
    <small>${esc(formatDate(e.occurred_at))} · Receiving lease · Attempt ${e.details.attempt}</small>
    <div><div>${agentLink(h.from_agent_id)}${taskLink(h.from_task_id,humanize(h.from_stage))}</div>
    <span aria-label="Passed to">→</span>
    <div>${agentLink(e.agent_id)}${taskLink(e.task_id,humanize(h.to_stage))}</div></div>
    <button data-transfer-journal="${esc(e.id)}">Source journal ↗</button>
    <details><summary>Transfer record</summary><small>Completion ${esc(h.completion_id)} · Attempt ${h.from_attempt}<br>
    Director event ${esc(h.record_id)} · ${esc(h.record_digest)}<br>Lease event ${esc(e.source_event_id)}</small></details>
  </article>`;
}

function update(el,html){
  if(el._content===html)return;
  const focus=document.activeElement;
  const key=el.contains(focus)?focus.closest("[data-event]")?.dataset.event:null;
  const expanded=new Set([...el.querySelectorAll("details[open]")].map(n=>n.closest("[data-event]")?.dataset.event));
  el._content=html;el.innerHTML=html;
  for(const row of el.querySelectorAll("[data-event]")){
    const details=row.querySelector("details");
    if(details&&expanded.has(row.dataset.event))details.open=true;
    if(key===row.dataset.event)[...row.querySelectorAll("button,summary")].find(b=>b.textContent===focus.textContent)?.focus({preventScroll:true});
  }
}
const transfers=list=>list.map(e=>`<div data-event="${esc(e.id)}">${transfer(e)}</div>`).join("")||
  '<p class="muted">No verified transfers in the retained timeline.</p>';

function workspace(panel,feed,m){
  const id=panel.dataset.workspace,{tasks,status,worker}=m.view(id);
  if(!panel.querySelector(".agent-observation"))panel.innerHTML=`
    <div class="agent-observation"></div>
    <header><h3>Discovery handoffs</h3></header><div class="agent-transfers"></div>
    <header><h3>Recorded activity</h3><button data-all-decisions>All decisions ↗</button></header>
    <small class="agent-feed-status"></small><div class="agent-log"></div>`;
  panel.querySelector("[data-all-decisions]").onclick=()=>document.getElementById("agent-tab-journal")?.click();
  panel.querySelector(".agent-feed-status").textContent=feed.status;
  const evidence=panel.querySelector(".agent-observation");
  evidence.dataset.state=status;
  update(evidence,`<header><strong>${esc(labels[status])}</strong><small>${m.current?"Observed "+stamp(feed.snapshot.observed_at):"No current snapshot"}</small></header>
    <small>Agent heartbeat · ${m.current?esc(formatDate(worker?.heartbeat_at)):"Unavailable"}</small>
    ${tasks.map(({t,o,status})=>`<div data-event="${esc(t.id)}">${taskLink(t.id)}
      <small>${esc(humanize(t.task_type||"task"))} · Attempt ${esc(t.attempt)} · ${esc(labels[status])}</small>
      ${state.agentDetail?.current_lease?.id===t.id&&state.agentDetail.current_lease.objective?
        `<details><summary>Recorded goal</summary>${esc(state.agentDetail.current_lease.objective)}</details>`:""}
      <div class="agent-clocks"><span>Execution heartbeat<b>${stamp(o.execution_heartbeat_at)}</b></span>
      <span>Lease expires<b>${stamp(o.lease_expires_at)}</b></span></div></div>`).join("")}
    ${m.current&&(feed.snapshot.tasks_truncated||feed.snapshot.agents_truncated)?"<small>Partial snapshot · some records omitted</small>":""}`);
  update(panel.querySelector(".agent-transfers"),transfers(m.transfers.filter(e=>e.agent_id===id||e.details.handoff.from_agent_id===id)));
  const rows=feed.records.filter(e=>e.agent_id===id && e.kind!=="agent.task.heartbeat");
  update(panel.querySelector(".agent-log"),rows.map(e=>`<div data-event="${esc(e.id)}">
    <small>${esc(formatDate(e.occurred_at))}${e.details?.attempt?" · Attempt "+esc(e.details.attempt):""}</small>
    <strong>${esc(humanize(e.kind.replaceAll(".","_")))}</strong>
    ${e.task_id?taskLink(e.task_id):""}
    ${feed.journalRow(e)?`<button data-timeline-journal="${esc(e.id)}">Decision journal ↗</button>`:""}
    ${e.kind==="knowledge.context.prepared"&&e.object_id?`<button data-knowledge-object="${esc(e.object_id)}">Prepared evidence ↗</button>`:""}</div>`).join("")||
      '<p class="muted">No attributed activity in this window.</p>');
}

let expiry;
function expireAtBoundary(snapshot,now){
  clearTimeout(expiry);
  if(!snapshot)return;
  const boundaries=[Date.parse(snapshot.observed_at)+30001,
    ...snapshot.agents.map(a=>Date.parse(a.heartbeat_at)+90001),
    ...snapshot.tasks.flatMap(t=>[Date.parse(t.observation?.lease_expires_at),
      Date.parse(t.observation?.execution_heartbeat_at)+180001])];
  const delay=Math.min(...boundaries.filter(t=>t>now))-now;
  if(Number.isFinite(delay))expiry=setTimeout(render,delay+1);
}
export function render(){
  const panel=document.querySelector("#inspector.open .agent-workspace");
  if(!panel&&!["agents","swarm"].includes(state.activeView))return;
  const feed=window.InstitutionTelemetry?.agentState();
  if(!feed)return;
  const now=Date.now(),m=model(feed,now);
  expireAtBoundary(feed.snapshot,now);
  if(panel)workspace(panel,feed,m);
  if(state.activeView==="swarm")update(document.getElementById("discovery-transfers"),transfers(m.transfers));
  if(state.activeView!=="agents")return;
  const counts={active:0,waiting:0,other:0};
  for(const card of document.querySelectorAll("#agent-matrix .agent-card")){
    const id=card.dataset.agentId,{status,first}=m.view(id);
    counts[Object.hasOwn(counts,status)?status:"other"]++;
    const slot=card.querySelector(".agent-assignment");
    slot.dataset.state=status;
    const last=feed.records.find(e=>e.agent_id===id&&e.kind!=="agent.task.heartbeat");
    update(slot,`<span>${esc(labels[status])}</span><strong>${first?esc(taskName(first.t.id)):last?
      esc(humanize(last.kind.replaceAll(".","_"))+" · "+stamp(last.occurred_at)):"Open workspace ↗"}</strong>`);
  }
  if(!m.current){
    update(document.getElementById("agent-execution"),state.demo?"Demonstration · live execution unavailable":"Execution unverified · "+esc(feed.status));
    return;
  }
  update(document.getElementById("agent-execution"),`<strong>${counts.active} verified running</strong>
    <span>${counts.waiting} awaiting start</span><span>${counts.other} without verified work</span>
    <small>${(feed.snapshot.tasks_truncated||feed.snapshot.agents_truncated?"Partial":"Observed")+" · "+stamp(feed.snapshot.observed_at)}</small>`);
}
window.addEventListener("institution.agents",render);
window.addEventListener("institution.transfers",({detail})=>{
  if(!window.InstitutionMotion?.enabled())return;
  const incoming=detail.filter(handoff);
  if(!incoming.length)return;
  render();
  for(const e of incoming.slice(0,3)){
    for(const arrow of document.querySelectorAll(`[data-event="${CSS.escape(e.id)}"] .agent-transfer>div>span`)){
      if(arrow.getClientRects().length)arrow.classList.add("transfer-arrived");
    }
  }
});

document.addEventListener("click",async event=>{
  const button=event.target.closest("[data-transfer-journal]");
  if(!button||state.demo)return;
  const transfer=window.InstitutionTelemetry.agentState().records.find(e=>e.id===button.dataset.transferJournal);
  if(!transfer||!handoff(transfer))return;
  const h=transfer.details.handoff;
  openInspector("Source completion · attempt "+h.from_attempt,"Decision journal",'<section class="decision-journal">Checking source…</section>');
  const root=document.querySelector("#inspector-body .decision-journal");
  try{
    const {expand}=await import("./decision-journal.js");
    if(root.isConnected)await expand(root,{event_id:h.completion_id,agent_id:h.from_agent_id,
      task_id:h.from_task_id,attempt:h.from_attempt,task_type:"alpha_discovery"});
  }catch{root.textContent="Source journal unavailable.";}
});
