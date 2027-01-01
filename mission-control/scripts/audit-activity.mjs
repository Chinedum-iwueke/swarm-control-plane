// MC-ALIVE-001. Only aggregate allowlisted fields; never emit raw events or cursors.
import http from 'node:http';
import {pathToFileURL} from 'node:url';
import '../src/hermes_mission_control/static/institution-state.js';
const {version, kinds, eventIssue} = globalThis.ActivityTruth;
const sources = Object.keys(kinds);
const increment = (counts,key) => { counts[key]=(counts[key] || 0)+1; };
export function landscape(graph) {
  if (graph?.scope !== 'canonical' || !Array.isArray(graph.nodes) || !Array.isArray(graph.edges)) return null;
  const nodes = new Set(graph.nodes.map(n=>n.id)), edges = new Set();
  const links = new Map([...nodes].map(id=>[id,[]]));
  for (const e of graph.edges) {
    if (!nodes.has(e.source) || !nodes.has(e.target)) continue;
    links.get(e.source).push(e.target);
    links.get(e.target).push(e.source);
    if (e.id) edges.add(e.id);
  }
  const sizes = [];
  while (links.size) {
    const queue=[links.keys().next().value];
    let size=0;
    while(queue.length) {
      const id=queue.pop();
      if(!links.has(id)) continue;
      queue.push(...links.get(id));
      links.delete(id);
      size++;
    }
    sizes.push(size);
  }
  return {nodes,edges,summary:{built_at:graph.built_at, corpus_nodes:graph.corpus_node_count,
    corpus_edges:graph.corpus_edge_count, nodes:nodes.size, edges:graph.edges.length,
    components:sizes.length, largest:Math.max(0,...sizes), isolated:sizes.filter(n=>n===1).length}};
}
export async function audit(read, windowName, cap) {
  const report={contract:'MC-ALIVE-001',started:new Date().toISOString(),window:windowName,
    page_cap:cap,pages:0,unique:0,duplicates:0,issues:{},counts:{},sources:{},
    bindings:{task:0,agent:0,object:0,edge:0,correlation:0,causation:0},
    retrievals:0,graph_hits:null,edge_hits:null,problems:[]};
  for(const s of sources) report.sources[s]={events:0,states:{}};
  let graph;
  try { graph=landscape(await read('/api/knowledge/graph/landscape',{max_nodes:100,max_edges:240})); }
  catch { graph=null; }
  report.landscape=graph?.summary ?? null;
  if (graph) report.graph_hits=report.edge_hits=report.retrieval_hits=0;
  else report.problems.push('landscape_unavailable');
  try {
    const snapshot=await read('/api/telemetry/snapshot');
    if(snapshot.schema_version!==version || snapshot.synthetic!==false) throw Error();
    const now=Date.now();
    const current=globalThis.InstitutionState.fresh(snapshot.observed_at,now,30);
    const agents=new Set(snapshot.agents.filter(a=>a.enabled && a.observation==='current' &&
      globalThis.InstitutionState.fresh(a.heartbeat_at,now,90)).map(a=>a.id));
    report.snapshot={observed_at:snapshot.observed_at,agents:snapshot.agents.length,
      tasks:snapshot.tasks.length,truncated:!!(snapshot.tasks_truncated||snapshot.agents_truncated),
      verified_running:current?snapshot.tasks.filter(t=>agents.has(t.agent_id) &&
        globalThis.InstitutionState.taskState({status:t.observation?.recorded_status,execution_observation:t.observation},now)==='active').length:null};
    if (!current) report.problems.push('snapshot_clock');
  } catch { report.snapshot=null;report.problems.push('snapshot_unavailable'); }
  const seen=new Set(), cursors=new Set(), retrieved=new Set();
  report.retrieval_bindings={task:0,agent:0,both:0};
  let cursor='';
  for (let i=0;i<cap;i++) {
    let page;
    try {
      page=await read('/api/telemetry/events?window='+windowName+(cursor?'&cursor='+encodeURIComponent(cursor):''));
      if(page.schema_version!==version || page.synthetic!==false || page.window!==windowName ||
        !Array.isArray(page.events) || !page.sources || typeof page.has_more!=='boolean') throw Error();
    } catch { report.problems.push('page_unavailable_or_invalid');break; }
    report.pages++;
    report.since ??= page.since;
    report.until=page.until;
    if(page.retention_gap && !report.problems.includes('retention_gap')) report.problems.push('retention_gap');
    for(const s of sources) {
      const state=page.sources[s]?.state;
      increment(report.sources[s].states,['current','catching_up','degraded','not_authorized'].includes(state)?state:'unknown');
    }
    for(const e of page.events) {
      const issue=eventIssue(e);
      if(issue){increment(report.issues,issue);continue;}
      if(seen.has(e.id)){report.duplicates++;continue;}
      seen.add(e.id);
      report.unique++;
      report.sources[e.source].events++;
      increment(report.counts,e.kind);
      for(const key of Object.keys(report.bindings)) if(e[key+'_id'] || (key==='edge' && e.details?.edge_id)) report.bindings[key]++;
      const hit=graph?.nodes.has(e.object_id);
      if(hit) report.graph_hits++;
      if(graph?.edges.has(e.details?.edge_id)) report.edge_hits++;
      if (e.kind==='knowledge.retrieved') {
        retrieved.add(e.object_id);
        report.retrievals++;
        if (hit) report.retrieval_hits++;
        if (e.task_id) report.retrieval_bindings.task++;
        if (e.agent_id) report.retrieval_bindings.agent++;
        if (e.task_id && e.agent_id) report.retrieval_bindings.both++;
      }
    }
    if(!page.has_more) {
      if (sources.some(s=>page.sources[s]?.state==='catching_up')) report.problems.push('unfinished_source');
      break;
    }
    if(i+1===cap){report.problems.push('page_cap');break;}
    if(!page.next_cursor || cursors.has(page.next_cursor)){report.problems.push('cursor_stalled');break;}
    cursor=page.next_cursor;
    cursors.add(cursor);
  }
  for(const [source,{states}] of Object.entries(report.sources)){
    if(states.degraded || states.unknown || states.not_authorized)report.problems.push(source+'_incomplete');
  }
  if(Object.keys(report.issues).length)report.problems.push('invalid_events');
  report.distinct_retrieved= retrieved.size;
  report.unseen_kinds=Object.values(kinds).flat().filter(k=>!report.counts[k]);
  report.finished=new Date().toISOString();
  return report;
}

function socketReader(socketPath) {
  return (path,query)=>new Promise((resolve,reject)=>{
    const req=http.request({socketPath,path,method:query?'POST':'GET',
      headers:query?{'Content-Type':'application/json'}:{}},res=>{
      let data='';
      res.setEncoding('utf8');
      res.on('error',reject);
      res.on('data',part=>{data+=part;if(data.length>8_000_000)req.destroy(new Error());});
      res.on('end',()=>{
        try {if(res.statusCode!==200)throw Error();resolve(JSON.parse(data));} catch {reject(new Error());}
      });
    });
    req.on('error',reject);
    req.setTimeout(30000,()=>req.destroy(new Error()));
    req.end(query?JSON.stringify(query):undefined);
  });
}
if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  const [, , socket, windowName='1d', pages='12']=process.argv;
  if (!socket || !['live','1h','1d','7d'].includes(windowName) || !/^(?:[1-9]|[1-4][0-9]|50)$/.test(pages)) {
    console.error('Usage: node scripts/audit-activity.mjs SOCKET [live|1h|1d|7d] [1-50]');
    process.exitCode=1;
  } else {
    const report=await audit(socketReader(socket),windowName,Number(pages));
    console.log(JSON.stringify(report,null,2));
    if(report.problems.length)process.exitCode=2;
  }
}
