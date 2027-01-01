const esc=escapeHtml;
const uuid=value=>/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(value);
const digest=value=>/^[a-f0-9]{64}$/.test(value);
const labels={
  "knowledge.retrieved":"Retrieval returned",
  "knowledge.context.prepared":"Context prepared",
  "knowledge.relationship.traversed":"Path returned",
  "knowledge.relationship.created":"Relationship published",
  "knowledge.contradiction.recorded":"Contradiction recorded"
};
function activity(e,nodes,edges){
  const d=e.details||{};
  const path=e.kind==="knowledge.relationship.traversed";
  const relation=path||["knowledge.relationship.created","knowledge.contradiction.recorded"].includes(e.kind);
  const refs=[{id:e.object_id,content_digest:d.content_digest}];
  if(relation)refs.push({id:d.target_id,content_digest:d.target_digest});
  if(!refs.every(r=>uuid(r.id)&&digest(r.content_digest)))return null;
  const edge=edges.get(d.edge_id);
  const bound=refs.every(r=>nodes.get(r.id)?.content_digest===r.content_digest) &&
    (!relation || (uuid(d.edge_id)&&digest(d.edge_digest)&&edge?.source===e.object_id&&
      edge.target===d.target_id&&edge.predicate===d.predicate&&edge.record_digest===d.edge_digest));
  const type=humanize(d.object_type||"record");
  const label=labels[e.kind]||type+" published";
  const reverse=path&&d.direction==="incoming";
  const name=r=>nodes.get(r.id)?.content_digest===r.content_digest?nodes.get(r.id).label:r.id.slice(-10);
  const caption=relation?(reverse?[...refs].reverse():refs).map(name).join(" → "):type+" · "+name(refs[0]);
  const tone=path?"path":e.kind==="knowledge.retrieved"?"read":e.kind==="knowledge.context.prepared"?"context":"write";
  return {e,refs,bound,label,caption,tone,reverse};
}

export function watchActivity(host,open,excerpt){
  let nodes=new Map(),edges=new Map(),map,scope,offset=0,selected,controller,key;
  host.innerHTML=`<header><strong>Evidence activity</strong><small role="status"></small>
    <select aria-label="Filter evidence activity"><option value="">All activity</option>
      <option value="read">Retrieval</option><option value="context">Preparation</option>
      <option value="path">Traversal</option><option value="write">Publication</option></select>
    <button aria-label="Newer activity">←</button><span></span><button aria-label="Older activity">→</button></header>
    <div class="atlas-stream"></div><section hidden></section>`;
  const [newer,older]=host.querySelectorAll("button"),filter=host.querySelector("select");
  const status=host.querySelector("small"),counter=host.querySelector("span");
  const list=host.querySelector(".atlas-stream"),detail=host.querySelector("section");
  const snapshot=()=>window.InstitutionTelemetry?.knowledgeState();
  function close(){
    controller?.abort();selected=null;detail.hidden=true;detail.replaceChildren();
    list.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed","false");
  }
  function inspect(item,button){
    const {e,refs,label,reverse,tone}=item,d=e.details;
    const same=selected===e.id;
    close();if(same)return;
    selected=e.id;button.setAttribute("aria-pressed","true");
    controller=new AbortController();
    const note={
      read:"Search returned this record. Use is unconfirmed.",
      context:"Prepared for the manifest. Model consumption is unconfirmed.",
      write:"Publication recorded. Refresh the atlas to check the latest projection.",
      path:"Graph query · step "+d.step+" · "+(reverse?"against":"along")+" the recorded direction"
    }[tone];
    detail.hidden=false;
    detail.innerHTML=`<button class="atlas-close">Close</button><strong>${esc(label)}</strong> · ${esc(note)}
      <small>${esc(e.project)} · ${esc(e.occurred_at)} · ${e.agent_id?"Agent "+esc(e.agent_id):"Unattributed"}${e.task_id?" · Task "+esc(e.task_id):""}</small>
      ${refs.length>1?"<small>Recorded edge · "+esc(e.object_id)+" → "+esc(humanize(d.predicate||"relationship"))+" → "+esc(d.target_id)+"</small>":""}
      <details><summary>Audit binding</summary><small></small></details><div></div>`;
    detail.querySelector("button").onclick=close;
    detail.querySelector("details small").textContent=[e.id,e.correlation_id,d.manifest_id,d.edge_id,d.edge_digest,
      ...(Array.isArray(d.channels)?d.channels:[]),...refs.map(r=>r.content_digest)].filter(Boolean).join(" · ");
    for(const ref of reverse?[...refs].reverse():refs){
      const block=document.createElement("article");
      block.innerHTML=`<button>Open neighborhood ↗</button><small>${esc(ref.id)}</small>
        <div class="atlas-excerpt" role="status">Checking revision…</div>`;
      block.querySelector("button").onclick=()=>open(ref);
      detail.lastElementChild.append(block);
      void excerpt(block.lastElementChild,ref,"canonical",controller.signal);
    }
  }
  function update(){
    host.hidden=scope!=="canonical"||state.demo;
    const snap=host.hidden?null:snapshot();
    status.textContent=snap?.status||"Waiting for telemetry";
    if(!snap?.active)map?.stop();
    const records=snap?.records||[];
    if(selected&&!records.some(e=>e.id===selected))close();
    const signature=JSON.stringify([offset,filter.value,records.map(e=>e.id)]);
    if(key===signature)return;
    key=signature;
    const rows=records.map(e=>activity(e,nodes,edges)).filter(Boolean)
      .filter(r=>!filter.value||r.tone===filter.value);
    offset=Math.min(offset,Math.max(0,Math.floor((rows.length-1)/3)*3));
    newer.disabled=!offset;older.disabled=offset+3>=rows.length;
    counter.textContent=rows.length?(offset+1)+"–"+Math.min(rows.length,offset+3)+" / "+rows.length:"0";
    list.replaceChildren();
    for(const item of rows.slice(offset,offset+3)){
      const b=document.createElement("button");
      b.dataset.tone=item.tone;b.setAttribute("aria-pressed",String(item.e.id===selected));
      b.innerHTML=`<strong>${esc(item.label)}${item.tone==="path"?" · "+item.e.details.step:""}</strong>
        <span>${esc(item.caption)}</span><small>${item.bound?"In projection":"Outside this view"} · ${esc(formatDate(item.e.occurred_at))}</small>`;
      b.onclick=()=>inspect(item,b);list.append(b);
    }
    if(!rows.length)list.textContent="No revision-bound activity in this window.";
  }
  function motion({detail:events}){
    if(scope!=="canonical"||state.graphScope!==scope||!map||!host.getClientRects().length||
      !snapshot()?.active||!window.InstitutionMotion?.enabled())return;
    const retained=new Set(snapshot().records.map(e=>e.id));
    const visible=events.filter(e=>retained.has(e.id)).map(e=>activity(e,nodes,edges)).filter(i=>i?.bound);
    if(visible.length)map.animate(visible);
  }
  newer.onclick=()=>{offset-=3;update();};older.onclick=()=>{offset+=3;update();};
  filter.onchange=()=>{offset=0;close();update();};
  window.addEventListener("institution.knowledge",update);
  window.addEventListener("institution.knowledge-motion",motion);
  return {
    bind(next,data={},surface){
      close();key=null;map=surface;
      if(scope!==next){offset=0;filter.value="";}
      scope=next;
      nodes=new Map((data.nodes||[]).map(n=>[n.id,n]));
      edges=new Map((data.edges||[]).map(e=>[e.id,e]));
      update();
    },
    dispose(){
      close();window.removeEventListener("institution.knowledge",update);
      window.removeEventListener("institution.knowledge-motion",motion);
    }
  };
}
