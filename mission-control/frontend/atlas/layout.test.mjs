import assert from "node:assert/strict";
import test from "node:test";
import {layout} from "../../src/hermes_mission_control/static/atlas-layout.js";

const groups=["claim","decision","source","result","method","review"].map((type,i)=>({type,count:6-i}));
const nodes=Array.from({length:2000},(_,i)=>({id:"n"+i,object_type:groups[i%groups.length].type}));
const scene={groups,nodes,mode:"overview",edges:[],pins:[]};
test("scope-local pins keep all existing records fixed when a community arrives",()=>{
  const a=layout(scene);
  const b=layout({...scene,pins:a.anchors,groups:[{type:"dataset",count:7000},...groups]});
  assert.deepEqual(a.xy,b.xy);
  assert.equal(b.anchors.length,7);
  for(let i=0;i<a.xy.length;i++)assert(a.xy[i]>=0 && a.xy[i]<=(i%2?600:1080));
});
test("page and record order cannot change coordinates",()=>{
  for(const mode of ["overview","members","record"]){
    const a=layout({...scene,mode,root:"n2"});
    const b=layout({...scene,mode,root:"n2",nodes:[...nodes].reverse()});
    for(let i=0;i<nodes.length;i++){
      const slot=nodes.length-1-i;
      assert.deepEqual(a.xy.slice(2*i,2*i+2),b.xy.slice(2*slot,2*slot+2));
    }
  }
});
