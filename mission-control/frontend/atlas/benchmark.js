import {WIDTH,HEIGHT,engines,annotationLayer,project,resilientSurface} from "./renderers.js";

const query=new URLSearchParams(location.search);
const engine=query.get("engine") || "auto", size=Number(query.get("size") || 2000);
const automated=query.has("run");
const dpr=Math.min(2,window.devicePixelRatio);
const graph=document.querySelector("#graph");
const number=document.querySelector("#number");
const status=document.querySelector("#status");
const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
const now=()=>performance.now();
const heap=()=>performance.memory?.usedJSHeapSize ?? null;
const percentile=(values,p)=>[...values].sort((a,b)=>a-b)[Math.ceil(values.length*p)-1];
const stats=a=>({count:a.length,median:percentile(a,.5),p95:percentile(a,.95),max:Math.max(...a)});
const check=(v,why)=>{if(!v)throw Error(why);};

// Reproducible fixture with 24 clusters, local links and cross-cluster bridges.
// Coordinates are anchored by ID so growing the fixture never moves existing nodes.
export function fixture(n) {
  const xy=new Float32Array(2*n), links=new Uint32Array(4*n);
  const grid=new Map(), cell=(x,y)=>Math.floor(y/16)*100+Math.floor(x/16);
  let seed=310004;
  const random=()=> (seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296;
  for(let i=0;i<n;i++) {
    const cluster=i%24, theta=random()*2*Math.PI, radius=Math.sqrt(random());
    const x=xy[i*2]=100+176*(cluster%6)+73*radius*Math.cos(theta);
    const y=xy[i*2+1]=86+143*Math.floor(cluster/6)+55*radius*Math.sin(theta);
    const key=cell(x,y);
    if(!grid.has(key)) grid.set(key,[]);
    grid.get(key).push(i);
    links.set([i,(i+24)%n,i,(i+(i%17===0 ? 1 : 48))%n],4*i);
  }
  function pick(x,y) {
    let best=-1, min=81;
    for(let j=-1;j<=1;j++) for(let i=-1;i<=1;i++) {
      for(const id of grid.get(cell(x,y)+100*j+i)||[]) {
        const d=(xy[2*id]-x)**2+(xy[2*id+1]-y)**2;
        if(d<min) {best=id;min=d;}
      }
    }
    return best;
  }
  return {size:n,xy,links,pick,landmarks:Array.from({length:64},(_,i)=>i),
    name:i=>["Claim","Evidence","Method","Review"][i%4]+" "+(i+1)};
}

async function run() {
  check([500,2000,10000,25000].includes(size)&&(Object.hasOwn(engines,engine)||(!automated && engine==="auto")),"Invalid scenario");
  document.querySelector("#case").textContent=engine+" · "+size+" nodes · "+size*2+" edges";
  number.max=size;
  const heapStart=heap(), start=now(), scene=fixture(size), built=now();
  const renderer=engine==="auto"
    ? resilientSurface(graph,scene,dpr,name=>{
        document.querySelector("#case").textContent=name+" · "+size+" nodes · "+size*2+" edges";
      })
    : engines[engine](graph,scene,dpr);
  const annotate=annotationLayer(graph,scene,dpr);
  let selected=0,camera={scale:1,x:0,y:0},boxes;
  function select(index) {
    selected=index;
    number.value=index+1;
    document.querySelector("#selected").textContent=scene.name(index)+" · "+(index+1)+" of "+size+
      " · linked to "+[scene.links[4*index+1],scene.links[4*index+3]].map(scene.name).join(" and ");
    boxes=annotate(camera,selected);
  }
  const follow=()=>select(scene.links[4*selected+1]);
  graph.onkeydown=e=>{
    const steps={ArrowLeft:-1,ArrowRight:1,ArrowUp:-1,ArrowDown:1};
    if(Object.hasOwn(steps,e.key)) select((selected+steps[e.key]+size)%size);
    else if(e.key==="Home") select(0);
    else if(e.key==="End") select(size-1);
    else if(e.key==="Enter") follow();
    else return;
    e.preventDefault();
  };
  graph.onpointerdown=e=>{
    const rect=graph.getBoundingClientRect();
    const id=scene.pick(((e.clientX-rect.left)*WIDTH/rect.width-camera.x)/camera.scale,
      ((e.clientY-rect.top)*HEIGHT/rect.height-camera.y)/camera.scale);
    if(id>=0) select(id);
  };
  document.querySelector("form").onsubmit=e=>{e.preventDefault();select(Number(number.value)-1);graph.focus();};
  document.querySelector("#related").onclick=follow;
  renderer.draw(camera);select(0);
  renderer.check?.();
  await frame();await frame();
  const firstPaint=now()-built;
  if(!automated){status.textContent="Interactive fixture · "+boxes.length+" visible labels";return;}
  check(!document.hidden,"Benchmark window hidden");
  const frameTimes=[],submit=[],labelCounts=[],keys=[],pointer=[],handler=[];
  const bounds=[Infinity,Infinity,-Infinity,-Infinity];
  for(let i=0;i<size;i++) {
    const x=scene.xy[i*2],y=scene.xy[i*2+1];
    bounds[0]=Math.min(bounds[0],x);bounds[1]=Math.min(bounds[1],y);
    bounds[2]=Math.max(bounds[2],x);bounds[3]=Math.max(bounds[3],y);
  }
  const warm=10, frames=60;
  let previous=await frame();
  for(let f=0;f<warm+frames;f++) {
    const angle=f*2*Math.PI/frames,scale=1+.018*Math.sin(angle);
    camera={scale,x:WIDTH/2*(1-scale)+9*Math.cos(angle),y:HEIGHT/2*(1-scale)+7*Math.sin(angle)};
    check(bounds[0]*scale+camera.x>2 && bounds[1]*scale+camera.y>2 &&
      bounds[2]*scale+camera.x<WIDTH-2 && bounds[3]*scale+camera.y<HEIGHT-2,"Clipped scene");
    const begin=now();
    renderer.draw(camera);
    boxes=annotate(camera,selected);
    const cost=now()-begin;
    check(boxes[0]?.id===selected,"Lost selected label");
    const timestamp=await frame();
    if(f>=warm) {
      submit.push(cost);
      frameTimes.push(timestamp-previous);
      labelCounts.push(boxes.length);
    }
    previous=timestamp;
    check(!document.hidden,"Window became hidden");
  }
  renderer.check?.();
  check(boxes.every((a,i)=>boxes.slice(i+1).every(b=>Math.abs(a.top-b.top)>=20 ||
    a.left+a.w<=b.left || b.left+b.w<=a.left)),"Label collision");
  graph.focus({preventScroll:true});
  const rect=graph.getBoundingClientRect();
  const actions=["End","Home","ArrowRight","Enter","ArrowLeft","ArrowUp","ArrowDown","End"];
  for(const key of actions) {
    const expected=key==="End"?size-1:key==="Home"?0:key==="Enter"?scene.links[4*selected+1]:
      (selected+size+(["ArrowRight","ArrowDown"].includes(key)?1:-1))%size;
    const t=now();
    graph.dispatchEvent(new KeyboardEvent("keydown",{key,bubbles:true,cancelable:true}));
    handler.push(now()-t);
    check(selected===expected && document.activeElement===graph && boxes[0].id===selected,"Keyboard navigation failed");
    await frame();await frame();keys.push(now()-t);
  }
  for(let i=0;i<8;i++) {
    const id=Math.floor(i*size/8), [x,y]=project(scene.xy[2*id],scene.xy[2*id+1],camera);
    const rect=graph.getBoundingClientRect();
    const event=new PointerEvent("pointerdown",{clientX:rect.left+x*rect.width/WIDTH,clientY:rect.top+y*rect.height/HEIGHT});
    const t=now();
    graph.dispatchEvent(event);
    handler.push(now()-t);
    const distance=Math.hypot(scene.xy[2*id]-scene.xy[2*selected],scene.xy[2*id+1]-scene.xy[2*selected+1]);
    check(distance<2,`Pointer miss at ${i} · ${distance} · selected ${selected} · width ${rect.width} · offset ${event.clientX-rect.left-x*rect.width/WIDTH},${event.clientY-rect.top-y*rect.height/HEIGHT}`);
    await frame();await frame();pointer.push(now()-t);
  }
  check(!document.hidden,"Hidden input test");
  return {browser:navigator.userAgent,device:renderer.device,dpr,cssWidth:rect.width,cssHeight:rect.height,
    fixtureMs:built-start,firstFrameMs:firstPaint,frameMs:stats(frameTimes),submitMs:stats(submit),
    framesOver20ms:frameTimes.filter(v=>v>20).length,labels:stats(labelCounts),minLabels:Math.min(...labelCounts),
    handlerMs:stats(handler),keyToFrameMs:stats(keys),pointerToFrameMs:stats(pointer),
    keyboardChecks:keys.length,selectedLabel:true,domElements:graph.querySelectorAll("*").length,
    sceneBytes:scene.xy.byteLength+scene.links.byteLength,heapStart,heapEnd:heap()};
}

let result;
try {result=await run();} catch(error) {result={error:String(error)};status.textContent=result.error;}
if(automated) {
  const response=await fetch("report",{method:"POST",body:JSON.stringify({engine,size,...result})});
  const next=await response.text();
  if(next) location.replace(next);
  else status.textContent="Benchmark complete";
}
