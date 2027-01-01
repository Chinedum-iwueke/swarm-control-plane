import test from 'node:test';
import assert from 'node:assert/strict';
import {audit,landscape} from '../scripts/audit-activity.mjs';

const T=globalThis.ActivityTruth;
const now=Date.now(), stamp=new Date(now).toISOString();
const event={schema_version:T.version, id:'knowledge:x', kind:'knowledge.retrieved',
  source:'knowledge',source_event_id:'x',fact_class:'recorded_event',
  provenance:[{source:'knowledge',record_id:'x'}], occurred_at:stamp,observed_at:stamp,
  object_id:'private-object-name',synthetic:false};
const page={schema_version:T.version, synthetic:false, window:'live',retention_gap:false,has_more:false,
  observed_at:stamp,sources:Object.fromEntries(Object.keys(T.kinds).map(k=>[k,{state:'current'}])),events:[event]};
const graph={scope:'canonical',nodes:[{id:event.object_id},{id:'b'},{id:'c'}],edges:[{id:'link',source:'b',target:'c'}]};
test('separate a recorded moment from current work',()=>{
  const permitted=(e={},p={},start=now-1)=>T.eventMotion({...event,...e},{...page,...p},start,now);
  assert(permitted());
  for(const patch of [{synthetic:true},{provenance:[]},{fact_class:'inferred'},{id:'wrong'},
      {kind:'task.created'},{kind:'unknown'},{occurred_at:'bad'}, {observed_at:'bad'},
      {occurred_at:new Date(now+1).toISOString()}, {observed_at:new Date(now+1).toISOString()},
      {object_id:null},{kind:'knowledge.relationship.created'}]) assert(!permitted(patch));
  for(const patch of [{window:'1h'},{synthetic:true},{retention_gap:true},{sources:{}},
      {observed_at:new Date(now-31000).toISOString()}]) assert(!permitted({},patch));
  for(const state of ['degraded','not_authorized','catching_up']) assert(!permitted({},{sources:{knowledge:{state}}}));
  assert(!permitted({},{},now+1));
  assert(!T.eventMotion(event,page,now,now+30001));
  const partial={...page,sources:{...page.sources,health:{state:'degraded'}}};
  assert.equal(T.pageState(partial,now),'degraded');
  assert(permitted({},partial));
  assert.equal(T.pageState({...page,events:[]},now),'current');
  assert.equal(T.pageState(page,now+30001),'stale');
  assert.equal(T.pageState(null,now),'unavailable');
});
test('experiment motion requires a native receipt binding',()=>{
  const e={...event,id:'tasks:x',source:'tasks',kind:'experiment.completed',task_id:'t',
    provenance:[{source:'tasks',record_id:'x'}]};
  assert.equal(T.eventIssue(e),'missing_receipt');
  assert.equal(T.eventIssue({...e,details:{receipt_digest:'a'.repeat(64)}}),null);
});
test('coverage follows pages, deduplicates, separates unmatched and unavailable, redacts IDs',async()=>{
  const read=async path=>path.includes('landscape')?graph:path.includes('snapshot')?
    {...page,tasks:[],agents:[]}:path.includes('cursor=')?{...page,events:[event,{...event,id:'knowledge:y',source_event_id:'y',
      provenance:[{source:'knowledge',record_id:'y'}],object_id:'unseen'}]}:{...page,has_more:true,next_cursor:'private-cursor'};
  const report=await audit(read,'live',4);
  assert.equal(report.retrieval_hits,1);
  assert.equal(report.retrievals,2);
  assert.equal(report.duplicates,1);
  assert.deepEqual(report.problems,[]);
  assert(!JSON.stringify(report).includes('private-'));
  assert.equal(landscape(graph).summary.isolated,1);
  assert.equal(landscape({...graph,scope:'private'}),null);
  assert.deepEqual((await audit(read,'live',1)).problems,['page_cap']);
  const failure=await audit(async()=>{throw Error('secret');},'live',1);
  assert.equal(failure.graph_hits,null);
  assert.equal(failure.problems.length,3);
  assert(!JSON.stringify(failure).includes('secret'));
});
test('coverage flags gaps, missing sources, unknown activity and repeated cursors',async()=>{
  const report=await audit(async path=>path.includes('landscape')?graph:path.includes('snapshot')?
    {...page,tasks:[],agents:[]}:{...page,events:[{...event,kind:'unknown'}],sources:{},retention_gap:true,has_more:true,next_cursor:'a'},'live',5);
  assert.equal(report.pages,2);
  for (const issue of ['knowledge_incomplete','retention_gap','invalid_events','cursor_stalled'])assert(report.problems.includes(issue));
  assert.equal(report.unique,0);
});
test('a traversal needs a directed, revision-bound hop',()=>{
  const digest='b'.repeat(64);
  const e={...event,kind:'knowledge.relationship.traversed',correlation_id:'path',
    details:{target_id:'b',edge_id:'ab',step:1,direction:'outgoing',content_digest:digest,
      target_digest:digest,edge_digest:digest}};
  assert(T.eventMotion(e,page,now-1,now));
  for(const patch of [{step:0},{direction:'both'},{edge_digest:null},{target_digest:null},
    {content_digest:null},{target_id:null},{edge_id:null}]) {
    assert(!T.eventMotion({...e,details:{...e.details,...patch}},page,now-1,now));
  }
  assert(!T.eventMotion({...e,correlation_id:null},page,now-1,now));
});
