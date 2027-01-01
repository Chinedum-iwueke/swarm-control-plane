// This view has a dedicated cursor. It never inserts replay events into live projections.
const css=document.createElement("link");
css.rel="stylesheet";css.href=new URL("./follow.css",import.meta.url);document.head.append(css);
const esc=escapeHtml, telemetry=window.InstitutionTelemetry;
const root=document.createElement("details");
root.style.scrollMarginTop="84px";root.id="follow-panel";root.hidden=true;
document.getElementById("demo-banner").after(root);
root.innerHTML=`<summary><strong></strong><span role="status"></span></summary>
  <div class="follow-tools">
    <button data-do="previous" hidden></button>
    <label>Shared timeline <select></select></label>
    <button data-do="live">Return to live</button>
    <button data-do="reload">Reload</button><button data-do="stop">Stop following</button>
  </div>
  <small class="follow-window"></small>
  <div class="follow-player">
    <button data-do="back">Previous</button><button data-do="play">Play</button><button data-do="next">Next</button>
    <input type="range" aria-label="Recorded event" min="0" step="1" value="0" max="0">
    <output></output><button data-do="choice">Next journal</button><button data-do="more">Load more</button>
  </div>
  <div class="follow-grid"><div class="follow-list" aria-label="Recorded events"></div>
    <article></article></div>`;
const find=q=>root.querySelector(q),control=k=>find('[data-do="'+k+'"]');
const picker=find("select"),shared=document.getElementById("telemetry-window");
picker.innerHTML=shared.innerHTML;
const slider=find("input"),list=find(".follow-list"),detail=find("article");
const message=value=>find("summary span").textContent=value;
const utc=v=>new Date(v).toISOString().replace("T"," ").replace("Z"," UTC");
const title=e=>humanize(e.kind.replace(/^agent\.task\./,"task.").replaceAll(".","_"));
const journal=e=>telemetry.journalRow(e);
const sources={agent:["tasks","knowledge"],task:["tasks","knowledge","approvals"],object:["knowledge"]};
const alive=s=>s===session&&!document.hidden&&!state.demo&&!telemetry.loopState().paused;
let session;
// Retain only identifiers in memory. A return always rechecks the current access boundary.
const trail=[];
function updateTrail(){
  const button=control("previous"),last=trail.at(-1);
  button.hidden=!last;
  const [kind,id]=(last||"").split(":");
  button.textContent=last?"← "+(kind==="object"?"evidence":kind)+" · "+id.slice(0,8):"";
}
function clearTrail(){trail.length=0;updateTrail();}
control("previous").onclick=()=>{
  const target=trail.pop();
  if(target){updateTrail();reset(target);find("summary").focus();}
};
document.addEventListener("institution.workspace-change",()=>{
  if(!session)return;
  pause(session);
  root.open=false;
});

function pause(s){
  clearInterval(s.play);s.play=null;
  control("play").textContent="Play";
}
function discard(){
  if(session){
    pause(session);clearTimeout(session.timer);clearTimeout(session.expiry);
    session.controller?.abort();session=null;
  }
  list.replaceChildren();detail.replaceChildren();
  find(".follow-window").textContent="";
  find(".follow-player").hidden=true;
}
function reset(target){
  discard();
  const [kind,id]=target.split(":");
  const mode=shared.value;
  picker.value=mode;
  control("live").hidden=mode==="live";
  session={target,kind,id,mode,live:mode==="live",events:[],cursor:null,index:0,tail:true,
    pages:0,held:false,started:Date.now(),seen:new Map()};
  find("summary strong").textContent="Following "+(kind==="object"?"evidence":kind)+" · "+id.slice(0,8);
  if(!alive(session)){message("Paused · resume timeline updates");session.held=true;return;}
  message("Reading authorized activity…");read(session);
}
export function start(target){
  if(state.demo||!/^(agent|task|object):[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(target))return;
  if(session&&!session.failed&&session.target!==target){
    trail.push(session.target);
    if(trail.length>8)trail.shift();
    updateTrail();
  }
  closeInspector();root.hidden=false;root.open=true;
  reset(target);
  find("summary").focus({preventScroll:true});
  root.scrollIntoView({block:"start"});
}
function stop(){
  clearTrail();discard();root.hidden=true;
  if(shared.value!=="live")setWindow("live");
}
function setWindow(mode){
  if(shared.value!==mode){shared.value=mode;shared.dispatchEvent(new Event("change"));}
  else if(session)reset(session.target);
}
function unavailable(s,reason){
  if(s!==session)return;
  const {target,live}=s;
  clearTrail();discard();session={target,mode:shared.value,held:false,failed:true};
  message(reason);
  const failed=session;
  if(live)failed.timer=setTimeout(()=>{if(alive(failed))reset(target);},10000);
}

function verify(s,p){
  if(p.follow!==s.target||p.synthetic!==false||p.schema_version!==ActivityTruth.version||
      typeof p.retention_gap!=="boolean"||typeof p.has_more!=="boolean"||
      p.window!==s.mode||!p.next_cursor||!Array.isArray(p.events)||p.events.length>75||
      !InstitutionState.fresh(p.observed_at,Date.now(),30)||!(Date.parse(p.since)<=Date.parse(p.until))||
      !(Date.parse(p.until)<=Date.parse(p.observed_at))||(!s.live&&s.until&&p.until!==s.until)||
      (p.has_more&&s.cursor===p.next_cursor))throw Error();
  const allowed=sources[s.kind];
  for(const k of allowed){
    const status=p.sources?.[k]?.state;
    if(status==="not_authorized")throw Error("restricted");
    if(!["current","catching_up","degraded"].includes(status))throw Error();
    if(status==="catching_up"&&!p.has_more)throw Error();
    if(status==="degraded")s.degraded=true;
  }
  for(const e of p.events){
    if(ActivityTruth.eventIssue(e)||!allowed.includes(e.source)||e[s.kind+"_id"]!==s.id||
       e.observed_at!==p.observed_at||Date.parse(e.occurred_at)<Date.parse(p.since)||
       Date.parse(e.occurred_at)>Date.parse(p.until))throw Error();
  }
}

async function read(s){
  if(!alive(s)||s.busy||s.failed)return;
  clearTimeout(s.timer);
  s.busy=true;s.last=Date.now();
  const params=new URLSearchParams({window:s.mode,follow:s.target});
  if(s.cursor)params.set("cursor",s.cursor);
  const controller=s.controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),10000);
  try{
    const response=await fetch("/api/telemetry/events?"+params,{cache:"no-store",signal:controller.signal});
    if([401,403,409].includes(response.status))throw Error("restricted");
    if(!response.ok)throw Error();
    const page=await response.json();
    if(!alive(s))return;
    verify(s,page);
    s.gap ||= page.retention_gap===true;
    s.until=page.until;s.since??=page.since;
    if(s.live){
      for(const [id,row] of s.seen)if(Date.parse(row.occurred_at)<Date.parse(page.since)){
        s.seen.delete(id);
      }
      s.since=page.since;
    }
    s.cursor=page.next_cursor;s.more=page.has_more;s.pages++;
    const pin=s.events[s.index]?.id;
    for(const e of page.events)s.seen.set(e.id,e);
    s.events=[...s.seen.values()].sort((a,b)=>Date.parse(a.occurred_at)-Date.parse(b.occurred_at)||
      a.occurred_at.localeCompare(b.occurred_at)||a.id.localeCompare(b.id));
    if(s.events.length>2000){
      s.trimmed=true;
      s.events=s.live?s.events.slice(-2000):s.events.slice(0,2000);
      s.seen=new Map(s.events.map(e=>[e.id,e]));
    }
    if(pin&&s.live&&!s.tail&&!s.seen.has(pin))return unavailable(s,"Selection outside the retained window · reload");
    s.index=s.live&&s.tail?Math.max(0,s.events.length-1):Math.max(0,s.events.findIndex(e=>e.id===pin));
    const batch=s.more&&s.pages<12&&!s.degraded&&(!s.trimmed||s.live);
    if(!s.more)s.pages=0;
    s.partial=s.more||s.gap||s.degraded||s.trimmed;
    const flags=[s.gap&&"Retention gap",s.degraded&&"Source unavailable",s.trimmed&&"2,000 event limit",
      s.more&&(batch?"Loading pages":"More pages available")].filter(Boolean);
    message([s.live?"Live window":"Historical replay",s.events.length+" events",...flags].join(" · "));
    find(".follow-window").textContent=utc(s.since)+" — "+utc(s.until)+" · "+
      (s.partial?"Incomplete history · ":"")+"Recorded order only. Playback advances one event per second. Other panels show their own observations.";
    render(s);
    clearTimeout(s.expiry);
    s.expiry=setTimeout(()=>unavailable(s,s.live?"Reading expired · reconnecting":"History expired · reload to recheck access"),
      s.live?30000-Math.max(0,Date.now()-Date.parse(page.observed_at)):300000);
    if(batch)s.timer=setTimeout(()=>read(s),120);
    else if(s.live&&!s.more){
      if(Date.now()-s.started>=60000&&page.replay_cursor){s.cursor=page.replay_cursor;s.started=Date.now();}
      s.timer=setTimeout(()=>read(s),5000);
    }
  }catch(error){
    unavailable(s,error.message==="restricted"?"Access or cursor changed · history cleared":"Read unavailable · history cleared");
  }finally{clearTimeout(timeout);s.busy=false;}
}

function render(s){
  const i=s.index,rows=s.events,e=rows[i];
  find(".follow-player").hidden=!e&&!s.more;
  control("more").hidden=!s.more||(!s.live&&s.trimmed);
  control("back").disabled=!i;
  control("next").disabled=!e||i===rows.length-1;
  control("choice").disabled=!rows.slice(i+1).some(journal);
  control("play").disabled=s.live||s.partial||!e||i===rows.length-1;
  if(control("play").disabled)pause(s);
  slider.max=Math.max(0,rows.length-1);slider.value=i;slider.disabled=!e;
  find("output").textContent=(e?i+1:0)+" / "+rows.length;
  control("live").hidden=s.live&&s.tail;
  if(!e){
    list.replaceChildren();s.shown=null;
    detail.textContent="No visible events in the loaded window.";return;
  }
  const first=Math.max(0,Math.min(i-3,rows.length-8));
  const focused=list.contains(document.activeElement);
  list.innerHTML=rows.slice(first,first+8).map((item,j)=>`<button data-at="${first+j}" aria-current="${first+j===i}">
    <small>${utc(item.occurred_at).slice(5,19)} UTC${journal(item)?" · Journal":""}</small>${esc(title(item))}</button>`).join("");
  if(focused)list.querySelector('[aria-current="true"]').focus({preventScroll:true});

  const source=journal(e);
  const related=source?rows.slice(0,i).filter(r=>r.source==="tasks"&&r.task_id===e.task_id&&
    r.details?.attempt===source.attempt&&Date.parse(r.occurred_at)<Date.parse(e.occurred_at)).slice(-5):[];
  const selected=list.querySelector('[aria-current="true"]');
  if(list.scrollWidth>list.clientWidth)list.scrollLeft=selected.offsetLeft-list.firstElementChild.offsetLeft;
  const key=JSON.stringify([e.id,...related.map(r=>r.id)]);
  if(s.shown===key)return;
  s.shown=key;
  detail.innerHTML=`<small>${utc(e.occurred_at)} · ${esc(e.id)}</small><h3>${esc(title(e))}</h3>
    <div class="follow-links">${Object.keys(sources).filter(k=>e[k+"_id"]).map(k=>{
      const id=e[k+"_id"];
      return k===s.kind?`<span>${k} · ${esc(id.slice(0,8))}</span>`:
        `<button data-follow="${k}:${esc(id)}">Follow ${k} · ${esc(id.slice(0,8))}</button>`;
    }).join("")}</div>
    ${source?`<h4>Decision reconstruction · Attempt ${source.attempt}</h4>
      <small>Earlier records for this task attempt</small>
      <ol>${related.map(r=>`<li>${utc(r.occurred_at).slice(11,19)} UTC · ${esc(title(r))}</li>`).join("")||"No earlier records in this selection."}</ol>
      <section class="decision-journal">Checking completion…</section>`:""}
    <details><summary>Event provenance</summary><pre>${esc(JSON.stringify(e,null,2))}</pre></details>`;
  detail.scrollTop=0;
  if(source){
    const panel=detail.querySelector(".decision-journal");
    import("./decision-journal.js").then(({expand})=>{
      if(panel.isConnected&&alive(s))return expand(panel,{...source,replay:true});
    }).catch(()=>{panel.textContent="Journal unavailable.";});
  }
}

function seek(index,playing=false){
  const s=session;
  if(!s?.events?.[index]||!alive(s))return;
  if(!playing)pause(s);
  s.tail=false;s.index=index;render(s);
}
slider.oninput=()=>seek(Number(slider.value));
list.onclick=e=>{const b=e.target.closest("[data-at]");if(b)seek(Number(b.dataset.at));};
picker.onchange=()=>setWindow(picker.value);
control("stop").onclick=stop;
control("live").onclick=()=>setWindow("live");
control("reload").onclick=()=>reset(session.target);
control("back").onclick=()=>seek(session.index-1);
control("next").onclick=()=>seek(session.index+1);
control("choice").onclick=()=>seek(session.events.findIndex((e,i)=>i>session.index&&journal(e)));
control("more").onclick=()=>{session.pages=0;read(session);};
control("play").onclick=()=>{
  const s=session;
  if(s.play)return pause(s);
  control("play").textContent="Pause";
  s.play=setInterval(()=>seek(s.index+1,true),1000);
};
root.ontoggle=()=>{if(!root.open&&session)pause(session);};
function sync(){
  if(!session)return;
  if(state.demo)return stop();
  const held=!alive(session);
  if(session.mode!==shared.value||session.held!==held)reset(session.target);
}
window.addEventListener("institution.timeline-state",sync);
window.addEventListener("institution.access-change",event=>{
  clearTrail();
  const s=session;
  if(s&&!s.failed&&(!event.detail||sources[s.kind].some(k=>event.detail[k]?.state==="not_authorized")))
    unavailable(s,"Access or cursor changed · history cleared");
});
document.addEventListener("visibilitychange",sync);
document.addEventListener("institution.transport",event=>{
  if(session&&event.detail==="reset"){clearTrail();reset(session.target);}
});
document.addEventListener("institution.changed",()=>{
  const s=session;
  if(!s?.live||!alive(s)||s.busy||s.more)return;
  clearTimeout(s.timer);s.timer=setTimeout(()=>read(s),Math.max(0,1200-(Date.now()-s.last)));
});
