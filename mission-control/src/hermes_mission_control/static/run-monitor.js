// The server returns newest first. Keep the producer order and each counter's own units.
const css=document.createElement("link");
css.rel="stylesheet";css.href=new URL("./run-monitor.css",import.meta.url);document.head.append(css);
const esc=v=>escapeHtml(String(v));
const time=at=>new Date(at).toLocaleTimeString();
const labels={variant_outputs:"Variant performance files",completed_steps:"Completed steps",
  completed_trials:"Completed trials",completed_variants:"Completed variants",completed_units:"Completed units"};
const count=n=>Number.isSafeInteger(n)&&n>=0;
const digest=v=>typeof v==="string"&&/^[a-f0-9]{64}$/.test(v);
const cell=(name,value,tone="")=>`<div class="run-cell ${tone}"><small>${esc(name)}</small><strong>${esc(value)}</strong></div>`;
const series=(t,key)=>t.worker_conflict||!t.worker?[]:t.measurements.filter(m=>count(m.values[key])).reverse();

function chart(t,key){
  const rows=series(t,key);
  if(!rows.length)return "";
  const last=rows.at(-1),value=last.values[key];
  const total=key==="completed_steps"&&last.values.total_steps;
  const peak=Math.max(1,...rows.map(r=>r.values[key]));
  let reset=false;
  const points=rows.map((r,i)=>{
    const v=r.values[key],x=rows.length===1?310:10+i*300/(rows.length-1),y=65-55*v/peak;
    const continuous=i&&v>=rows[i-1].values[key]&&Date.parse(r.at)>Date.parse(rows[i-1].at)&&
      (key!=="completed_steps"||r.values.total_steps===rows[i-1].values.total_steps);
    if(i&&!continuous)reset=true;
    return {x,y,continuous,caption:esc(time(r.at)+" · "+v)};
  });
  return `<section class="run-plot" data-counter="${key}">
    <header><strong>${labels[key]}</strong><b>${value}${total?" / "+total:""}</b></header>
    <svg viewBox="0 0 320 74" role="img" aria-label="${labels[key]} in sample order, ${rows.map(r=>r.values[key]).join(", ")}">
    <path class="grid" d="M10 10H310 M10 37.5H310 M10 65H310"/>
    <path class="trace" d="${points.map(p=>(p.continuous?"L":"M")+p.x+" "+p.y).join(" ")}"/>
    ${points.map(p=>`<circle cx="${p.x}" cy="${p.y}" r="3.5"><title>${p.caption}</title></circle>`).join("")}</svg>
    <footer><span>${time(rows[0].at)}</span><span>${rows.length} sample${rows.length===1?"":"s"} · in order</span><span>${time(last.at)}</span></footer>
    ${t.observation?.state==="running"&&!InstitutionState.fresh(last.at,Date.now(),180)?"<small>Last measurement is stale. Check the execution heartbeat below.</small>":""}
    ${reset?"<small>Trace split at a counter, clock or step total change.</small>":""}
    ${key==="variant_outputs"?"<small>Files can appear before validation or a failed run.</small>":""}</section>`;
}

function verdict(t){
  const n=t.native,r=t.experiment;
  if(t.attempt===t.latest_attempt&&n?.state==="native_terminal_receipt"&&n.receipt?.present&&digest(n.receipt.digest)){
    const gates=Object.entries(n.gates);
    return `<h3>Native receipt · ${n.recovered?"Recovered":"Recorded"}</h3>
      <div class="run-grid">${cell("Outcome",humanize(n.outcome||"unknown"),n.outcome==="failed"?"bad":"")}
      ${cell("Trials",count(n.trials)?n.trials:"Unknown")}</div>
      <h3>Validation gates</h3><div class="run-grid">${gates.map(([key,v])=>cell(humanize(key),
      v==="passed"?"Passed":v==="failed"?"Failed":"Not run",v==="passed"?"good":v==="failed"?"bad":"")).join("")}</div>`;
  }
  if(t.attempt===t.latest_attempt&&r&&digest(r.digest)){
    const e=r.out_of_sample;
    return `<h3>Out-of-sample evaluation</h3><div class="run-grid">
      ${cell("Finding",humanize(r.verdict),r.verdict==="rejected"?"bad":"")}
      ${cell("Audit",r.audit===true?"Passed":r.audit===false?"Failed":"Unknown",r.audit===false?"bad":"")}
      ${cell("Annualized Sharpe",e.annualized_sharpe?.toFixed(2)??"—")}
      ${cell("Max drawdown",e.maximum_drawdown==null?"—":(100*e.maximum_drawdown).toFixed(2)+"%")}
      ${cell("Trades",e.trades??"—")}${cell("Observations",e.observations??"—")}</div>
      <small>Completion #${esc(r.event_id)} · Evidence SHA-256</small><code>${esc(r.digest)}</code>`;
  }
  return `<p>${n?"No matched native receipt":"No matched experiment report"} for this attempt.</p>`;
}

export function monitor({task:t,campaign:c}){
  const o=t.observation;
  const execution=o?InstitutionState.taskState({status:o.recorded_status,execution_observation:o},Date.now()):"historical";
  const plots=Object.keys(labels).map(k=>chart(t,k)).join("");
  const step=t.measurements[0]?.step;
  const failed=t.events.find(e=>e.type==="task_failed");
  const stateLabel=execution==="active"?(t.worker&&!t.worker_conflict?"Running":"Worker unverified"):
    execution==="stale"?"Stalled":o?.state==="terminal"?"Task "+humanize(o.recorded_status).toLowerCase():humanize(execution);
  return `<section class="run-monitor" aria-label="Run monitor">
    <header><div><small>${esc(t.number)} · Attempt ${esc(t.attempt)}</small>
    <h2>${t.type==="research_experiment"?"Experiment":"Native backtest"}</h2></div>
    <strong>${esc(stateLabel)}</strong></header>
    <button class="secondary" data-follow="task:${esc(t.id)}">Follow task</button>
    ${failed||o?.recorded_status==="failed"?`<p class="bad">Task failed · ${esc(t.failure_category||"Cause unavailable")}${failed?" · #"+esc(failed.id):""}</p>`:""}
    ${step?`<p>Last reported step · ${esc(humanize(step))}</p>`:""}
    ${plots?"<small>Last sampled values · "+esc(new Date(t.measurements[0].at).toLocaleString())+"</small>":""}
    ${plots||"<p>No measured work in recent heartbeats. Contact alone cannot establish progress.</p>"}
    ${verdict(t)}
    <p class="run-boundary">${c?.observation?.recorded_status==="shadow_candidate"?"Campaign awaiting shadow review. ":""}Promotion and trading authority are separate decisions.</p>
  </section>`;
}

export function animateAdvance(el,previous,t){
  if(!previous||previous.id!==t.id||previous.attempt!==t.attempt||previous.worker?.id!==t.worker?.id||
    !window.InstitutionTelemetry?.loopState().active||!window.InstitutionMotion?.enabled()||
    InstitutionState.taskState({status:t.observation?.recorded_status,execution_observation:t.observation},Date.now())!=="active")return;
  for(const plot of el.querySelectorAll("[data-counter]")){
    const key=plot.dataset.counter,rows=series(t,key),a=series(previous,key).at(-1),b=rows.at(-1);
    if(a?.event_id&&b&&rows.at(-2)?.event_id===a.event_id&&b.event_id!==a.event_id&&
      Date.parse(b.at)>Date.parse(a.at)&&InstitutionState.fresh(b.at,Date.now(),15)&&
      a.values.total_steps===b.values.total_steps&&b.values[key]>a.values[key])
      plot.querySelector("circle:last-child").animate([{r:"8px",opacity:.35},{r:"3.5px",opacity:1}],620);
  }
}
