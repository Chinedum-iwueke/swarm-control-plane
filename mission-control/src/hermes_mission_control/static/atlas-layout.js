// Coordinates depend on the stable key and scale, never array position within a page.
function fraction(key) {
  let h = 2166136261;
  for (const c of key) h = Math.imul(h ^ c.charCodeAt(0),16777619);
  h = Math.imul(h ^ (h >>> 16),0x45d9f3b);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

export function layout({nodes,edges,groups,mode,root,pins}) {
  const size=nodes.length,xy=new Float32Array(2*size),tints=new Uint8Array(size);
  const index=new Map(nodes.map((n,i)=>[n.id,i]));
  const anchors=new Map(pins);
  const total=groups.length;
  const largest=Math.max(1,...groups.map(g=>g.count));
  const base=Math.min(170,250/Math.sqrt(total));
  // Place the largest groups first. Leave already visible anchors fixed.
  const pending=[...groups].sort((a,b)=>b.count-a.count||a.type.localeCompare(b.type));
  for(const {type,count} of pending){
    if(anchors.has(type))continue;
    const radius=base*(.57+.53*Math.log(1+count)/Math.log(1+largest));
    const start=fraction(type)*Math.PI*2;
    let best=-Infinity, chosen;
    for(let i=0;i<180;i++){
      const theta=start+i*2.399963, r=Math.sqrt(i/180);
      const x=540+Math.cos(theta)*r*(488-radius*.72);
      const y=290+Math.sin(theta)*r*(268-radius*.77);
      let space=Infinity;
      for(const [u,v,other] of anchors.values()){
        space=Math.min(space,Math.hypot(x-u,(y-v)*1.19)/(radius+other));
      }
      const score=Math.min(1.53,space)-.25*r;
      if(score>best){best=score;chosen=[x,y,radius];}
    }
    anchors.set(type,chosen);
  }
  const orbit=new Map(nodes.filter(n=>n.id!==root).sort((a,b)=>a.id.localeCompare(b.id)).map((n,i)=>[n.id,i]));
  const links=[];
  for(const edge of edges) {
    const a=index.get(edge.source),b=index.get(edge.target);
    if(edges.length>240 && a!==undefined && b!==undefined) links.push(a,b);
  }
  nodes.forEach(({id,object_type:type},i)=>{
    const a=fraction("angle"+id)*Math.PI*2, distance=Math.sqrt(fraction("distance"+id));
    const [x,y,r]=anchors.get(type)||[540,300,180];
    let dx,dy;
    if(mode==="overview") {
      const spread=distance*(.8+.22*Math.cos(3*a+fraction(type)*6));
      dx=x+r*spread*Math.cos(a);
      dy=y+r*spread*Math.sin(a)*.84;
    } else if(mode==="record") {
      const slot=orbit.get(id)||0;
      const ring=id===root ? 0 : size<10 ? .82 : .38+.58*distance;
      const angle=size<10 ? -.55+Math.PI*2*slot/Math.max(1,size-1) : slot*2.399963;
      dx=540+Math.cos(angle)*425*ring;
      dy=300+Math.sin(angle)*239*ring;
    } else {
      dx=540+Math.cos(a)*435*distance;
      dy=300+Math.sin(a)*247*distance;
    }
    xy.set([dx,dy],2*i);
    tints[i]=/decision|contradict|review/.test(type)?1:/claim|belief|hypothesis/.test(type)?2:/dataset|run|method|result/.test(type)?3:0;
  });
  return {xy,tints,size,links:new Uint32Array(links),anchors:[...anchors]};
}
