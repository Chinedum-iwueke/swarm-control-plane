import {watchActivity} from "./atlas-activity.js";
import {mountMap} from "./atlas-map.js";
import {layout} from "./atlas-layout.js";

const esc=escapeHtml;
const title=type=>humanize(type.replace(/^private_/,""));
const count=n=>n.toLocaleString();
const css=document.createElement("link");
css.rel="stylesheet";css.href=new URL("./knowledge-atlas.css",import.meta.url);document.head.append(css);

function demo(page) {
  const original=state.dashboard?.graph || {nodes:[],edges:[]};
  const all=original.nodes.map(n=>({id:String(n.id),label:n.name,object_type:n.kind,project:"Demonstration"}));
  const links=original.edges.map(e=>({source:String(e.source),target:String(e.target),predicate:e.relation}));
  const edges=links.filter(e=>[e.source,e.target].includes(page.root));
  const types=new Map(all.map(n=>[n.id,n.object_type]));
  const nodes=all.filter(n=>(!page.kind||n.object_type===page.kind) &&
    (!page.q||n.label.toLowerCase().includes(page.q.toLowerCase())) &&
    (!page.root||n.id===page.root||edges.some(e=>[e.source,e.target].includes(n.id))));
  return {nodes,edges,scope:"demo",revision:"demo",root:page.root,
    communities:[...new Set(nodes.map(n=>n.object_type))].map(type=>({type,count:nodes.filter(n=>n.object_type===type).length})),
    bridges:links.map(e=>({source:types.get(e.source),target:types.get(e.target),predicate:e.predicate,count:1}))};
}

function validate(data,scope,page) {
  if(data.scope!==scope || !Array.isArray(data.nodes) || !data.revision ||
    (page.revision && data.revision!==page.revision)) throw Error("Atlas revision changed. Refresh the overview.");
  if(scope==="demo")return;
  const valid=id=>scope==="private"?/^private-(source|entity):[\w-]+$/.test(id):/^[a-f0-9-]{36}$/.test(id);
  if(data.nodes.some(n=>!valid(n.id)||!n.content_digest||typeof n.label!=="string"||
    (scope==="private")!==(n.project==="local-private"&&n.local_only===true)) ||
    (data.edges||[]).some(e=>!valid(e.source)||!valid(e.target)||!valid(e.provenance_object_id)))
    throw Error("The evidence boundary could not be verified.");
  if(page.root && !data.nodes.some(n=>n.id===page.root && (!page.digest||page.digest===n.content_digest)))
    throw Error("Selected revision is unavailable.");
}

async function read(scope,page,signal) {
  if(scope==="demo")return demo(page);
  if(page.root){
    const graph=await request("/api/knowledge/graph/query",{signal,method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({scope,root_ids:[page.root],mode:"neighborhood",direction:"both",max_depth:1,max_nodes:100,page_size:100})});
    return {...graph,root:page.root,revision:graph.corpus_digest,communities:[],bridges:[]};
  }
  const params=new URLSearchParams({scope});
  for(const key of ["kind","q","after","revision"])if(page[key])params.set(key,page[key]);
  return request("/api/knowledge/atlas?"+params,{signal,cache:"no-store"});
}

async function loadExcerpt(target,node,scope,signal) {
  if(scope==="demo"){target.textContent="Synthetic example · no evidence replay.";return;}
  try{
    let text;
    if(scope==="private"){
      if(!node.id.startsWith("private-source:")){
        target.textContent="Local index term. Follow a recorded source link to read the original note.";return;
      }
      const id=node.id.slice("private-source:".length);
      const source=await request("/api/knowledge/sources/private/"+encodeURIComponent(id)+"/content?limit=30",{signal,cache:"no-store"});
      if(source.source_kind!=="private"||source.source_id!==id||source.source_digest!==node.content_digest)throw Error();
      text=source.content;
    }else{
      const {record}=await request("/api/knowledge/evidence/"+encodeURIComponent(node.id),{signal,cache:"no-store"});
      if(record.object_id!==node.id||record.content_digest!==node.content_digest)throw Error();
      const p=record.payload||{};
      text=[p.excerpt,p.normalized_content,p.proposition,p.research_question,p.decision,p.rationale,p.summary,p.title,p.name]
        .filter(v=>typeof v==="string"&&v.trim()).slice(0,2).join("\n");
    }
    if(!signal.aborted)target.textContent=text?truncate(text,1500):"Revision matched. No text excerpt available.";
  }catch{
    if(!signal.aborted)target.textContent="Revision unavailable or changed. Excerpt withheld.";
  }
}

function compute(input,signal){
  return new Promise((resolve,reject)=>{
    let worker;
    try{ worker=new Worker(new URL("./atlas-worker.js",import.meta.url),{type:"module"}); }
    catch {resolve(layout(input));return;}
    const stop=()=>{worker.terminate();reject(new DOMException("Cancelled","AbortError"));};
    signal.addEventListener("abort",stop,{once:true});
    function finish(scene){
      signal.removeEventListener("abort",stop);
      worker.terminate();resolve(scene);
    }
    worker.onmessage=e=>finish(e.data);
    worker.onerror=e=>{e.preventDefault();finish(layout(input));};
    worker.postMessage(input);
  });
}

export function mountAtlas(host,openClassic) {
  let scope=state.demo?"demo":state.graphScope;
  let controller, map, current={}, history=[], pins=[], groups=[], revision, disposed=false;
  host.innerHTML=`<header class="atlas-header"><div><p class="section-kicker">Research intelligence</p><h2>Knowledge atlas</h2></div>
    <div class="atlas-tools">${state.demo?'<small>Synthetic demonstration</small>':'<select aria-label="Atlas scope"><option value="canonical">Canonical evidence</option><option value="private">Private notes</option></select>'}
    <button data-tool="refresh">Refresh</button><button data-tool="classic">Path explorer ↗</button></div></header>
    <div class="atlas-nav"><nav aria-label="Atlas location"></nav><form role="search"><input type="search" maxlength="120" placeholder="Find a record by title" aria-label="Search this evidence boundary"><button>Search</button></form></div>
    <section class="atlas-activity" hidden></section><div class="atlas-body"></div>`;
  const find=s=>host.querySelector(s),body=find(".atlas-body"),nav=find("nav"),search=find("input");
  function release(){
    controller?.abort();map?.dispose();map=null;body.replaceChildren();
    state.atlasSummary=null;renderResearchWorkspaceStatus();
  }
  function reset(clear=false){
    history=[];revision=null;search.value="";
    if(clear){pins=[];groups=[];}
    return show({});
  }
  function go(next) {
    history.push(current);if(history.length>32)history.shift();
    return show({...next,revision});
  }
  const open=item=>item.type?go({kind:item.type}):go({root:item.id,digest:item.content_digest});
  const scopeMenu=find("select");
  const feed=watchActivity(find(".atlas-activity"),open,loadExcerpt);
  if(scopeMenu){
    scopeMenu.value=scope;
    scopeMenu.onchange=()=>{
      scope=scopeMenu.value;state.graphScope=scope;
      state.graphEvidenceCache.clear();state.graphSelectedId=null;state.graphPath=[];state.graphData=null;
      reset(true);
    };
  }
  find('[data-tool="refresh"]').onclick=()=>reset();
  find('[data-tool="classic"]').onclick=()=>openClassic(current.root);
  find("form").onsubmit=e=>{
    e.preventDefault();
    const q=search.value.trim();
    if(q)go({q});else reset();
  };
  async function show(page){
    release();feed.bind(scope);
    current=page;
    const mode=page.root?"record":page.q||page.kind?"members":"overview";
    const overview=mode==="overview";
    const label=page.root?"Evidence record":page.q?"Search results":page.kind?title(page.kind):"Communities";
    nav.innerHTML=`${history.length?'<button data-back>← Back</button>':""}<button data-home>Atlas</button><span aria-hidden="true">/</span><strong>${esc(label)}</strong>`;
    nav.querySelector("[data-home]").onclick=()=>reset();
    if(history.length)nav.querySelector("[data-back]").onclick=()=>show(history.pop());
    search.value=page.q||"";
    controller=new AbortController();
    const {signal}=controller;
    body.innerHTML='<p role="status">Reading the authorized projection…</p>';
    try{
      const data=await read(scope,page,signal);
      if(signal.aborted||disposed)return;
      validate(data,scope,page);
      revision=data.revision;
      if(overview){
        groups=data.communities;
        pins=pins.filter(([type])=>groups.some(g=>g.type===type));
      }
      state.atlasSummary={projection_version:title(scope)+" atlas",nodeCount:data.nodes.length,
        edgeCount:overview?data.bridges.length:page.root?data.edges.length:data.communities.reduce((s,g)=>s+g.count,0),
        caption:overview?"Records / relationship groups":page.root?"Records / relationships":"Page / matching records"};
      renderResearchWorkspaceStatus();
      if(!data.nodes.length){
        body.innerHTML='<p role="status">No visible records match this selection.</p>';
        return;
      }
      const scene=await compute({nodes:data.nodes.map(({id,object_type})=>({id,object_type})),
        edges:data.edges||[],groups,mode,root:page.root,pins},signal);
      if(signal.aborted||disposed)return;
      if(overview)pins=scene.anchors;
      const total=data.communities.reduce((sum,g)=>sum+g.count,0);
      const root=data.nodes.find(n=>n.id===page.root);
      const links=(data.edges||[]).filter(e=>e.source===page.root||e.target===page.root);
      const sum=data.bridges.reduce((n,b)=>n+b.count,0);
      const summary=root?`${links.length} direct relationships${data.truncated?" · bounded neighborhood":""}`:
        `${count(data.nodes.length)} of ${count(total)} records${overview?" · "+count(sum)+(data.bridges_truncated?"+":"")+" relationships":""}`;
      body.innerHTML=`<div class="atlas-board"><section class="atlas-figure">
        <div class="atlas-caption"><strong>${esc(summary)}</strong><small class="atlas-engine"></small></div>
        <div class="atlas-field"><div class="atlas-topology" aria-hidden="true"></div>
          <canvas class="atlas-ink" tabindex="0" role="group" aria-label="Knowledge map. Arrow keys to browse, Enter to open, plus and minus to zoom."></canvas>
          <div class="atlas-zoom"><button data-zoom="1.3" aria-label="Zoom in">+</button><button data-zoom="0.76923" aria-label="Zoom out">−</button><button data-zoom="fit">Fit</button></div>
        </div><div class="atlas-readout" role="status"></div>
        <footer>${overview?"Dots represent sampled records. Curves connect types with recorded relationships.":root?"Lines show recorded relationships. Direction and provenance appear in the list.":"Positions are stable by record ID. Select a record to trace its evidence."}</footer>
        <small>${scope==="demo"?"Synthetic demonstration":esc(scope==="private"?"Local notes":"Canonical evidence")+" · "+esc(revision.slice(0,12))+(data.observed_at?" · "+esc(formatDate(data.observed_at)):"")}</small>
        </section><aside class="atlas-side" aria-label="Atlas directory"></aside></div>`;
      const side=find(".atlas-side"),readout=find(".atlas-readout");
      function describe(item) {
        readout.textContent=item ? (item.type?title(item.type)+" · "+count(item.count)+" records":item.label) :
          "Drag to pan · Select to inspect · Use + and − to zoom";
      }
      describe();
      const entries=overview?groups:data.nodes;
      if(root){
        side.innerHTML=`<p class="section-kicker">${esc(title(root.object_type))} · ${esc(root.project)}</p><h3>${esc(root.label)}</h3>
          ${scope==="canonical"?`<button data-follow="object:${esc(root.id)}">Follow evidence</button>`:""}
          <div class="atlas-excerpt" role="status">Checking revision…</div>
          <details><summary>Record identity</summary><code>${esc(root.id)}</code><code>${esc(root.content_digest)}</code></details>
          <h4>Direct relationships</h4><div class="atlas-links"></div>`;
        void loadExcerpt(find(".atlas-excerpt"),root,scope,signal);
        const byId=new Map(data.nodes.map(n=>[n.id,n]));
        const list=find(".atlas-links");
        for(const e of links){
          const outgoing=e.source===root.id;
          const other=byId.get(outgoing?e.target:e.source);
          if(!other)continue;
          const item=document.createElement("article");
          item.innerHTML=`<button><small>${outgoing?"Outgoing →":"Incoming ←"} ${esc(humanize(e.predicate))}</small>${esc(other.label)}</button>
            ${e.provenance_object_id?'<button class="atlas-origin">Inspect provenance ↗</button>':""}`;
          item.firstElementChild.onclick=()=>open(other);
          item.onmouseenter=()=>map?.highlight(data.nodes.indexOf(other));
          item.onmouseleave=()=>map?.highlight(-1);
          if(e.provenance_object_id)item.lastElementChild.onclick=()=>go({
            root:e.provenance_object_id,digest:byId.get(e.provenance_object_id)?.content_digest
          });
          list.append(item);
        }
        if(!links.length)list.textContent="No direct relationships in this projection.";
      }else{
        side.innerHTML=`<p class="section-kicker">${overview?"Grouped by evidence type":"Record directory"}</p>
          <h3>${overview?groups.length+" communities":esc(label)}</h3><div class="atlas-list"></div><div class="atlas-pages"></div>`;
        const limit=10;
        function directory(offset){
          const list=find(".atlas-list"),pages=find(".atlas-pages");
          list.replaceChildren();pages.replaceChildren();
          page.offset=offset;
          entries.slice(offset,offset+limit).forEach((item,i)=>{
            const b=document.createElement("button");
            b.innerHTML=overview?`<span>${esc(title(item.type))}</span><b>${count(item.count)}</b>`:
              `<span><small>${esc(title(item.object_type))} · ${esc(item.project)}</small>${esc(truncate(item.label,90))}</span>↗`;
            b.onfocus=b.onmouseenter=()=>{map?.highlight(i+offset);describe(item);};
            b.onblur=b.onmouseleave=()=>{map?.highlight(-1);describe();};
            b.onclick=()=>open(item);list.append(b);
          });
          const add=(text,fn)=>{const b=document.createElement("button");b.textContent=text;b.onclick=fn;pages.append(b);};
          if(offset)add("Previous",()=>directory(offset-limit));
          if(offset+limit<entries.length)add("Next",()=>directory(offset+limit));
          if(data.next)add("Next 500 →",()=>go({...page,offset:0,after:data.next}));
        }
        directory(page.offset||0);
      }
      try{map=mountMap(find(".atlas-figure"),scene,data,mode,open,describe);}
      catch{readout.textContent="Graphics unavailable. Browse the text directory.";}
      feed.bind(scope,data,map);
    }catch(error){
      if(!signal.aborted){
        state.atlasSummary=null;renderResearchWorkspaceStatus();
        body.innerHTML='<p role="alert"></p>';
        body.firstChild.textContent="Atlas unavailable. "+error.message+" Refresh to read the latest projection.";
      }
    }
  }
  const ready=reset();
  return {ready,refresh:()=>show(current),dispose(){disposed=true;feed.dispose();release();host.replaceChildren();}};
}
