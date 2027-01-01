import {resilientSurface} from "./vendor/atlas-surface.js";

const palette=["#28644f","#a52435","#95641e","#395e8a"];
const clamp=(x,min,max)=>Math.max(min,Math.min(x,max));
const name=key=>humanize(key.replace(/^private_/,""));

export function mountMap(host,scene,data,mode,open,describe) {
  const overview=mode==="overview", anchors=new Map(scene.anchors);
  const dpr=Math.min(2,devicePixelRatio);
  const base=host.querySelector(".atlas-topology");
  const ink=host.querySelector("canvas");
  const ctx=ink.getContext("2d");
  const items=overview?data.communities:data.nodes;
  const map=new Map(data.nodes.map((n,i)=>[n.id,i]));
  const colors=new Map(data.nodes.map((n,i)=>[n.object_type,palette[scene.tints[i]]]));
  const svgStatus=host.querySelector(".atlas-engine");
  const surface=resilientSurface(base,scene,dpr,label=>{svgStatus.textContent=label;});
  let camera={scale:1,x:0,y:0}, hover=-1, keyboard=0, drag, frame=0, hits=[];
  let width,height;
  const point=(x,y)=>[(camera.x+x*camera.scale)*width/1080,(camera.y+y*camera.scale)*height/600];
  const pos=i=>point(scene.xy[i*2],scene.xy[i*2+1]);
  const anchor=type=>point(...anchors.get(type));
  function circle(x,y,r,color) {
    ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
  }
  function line([x,y],[u,v],color,weight,relation) {
    ctx.beginPath();ctx.moveTo(x,y);
    ctx.quadraticCurveTo((x+u)/2+(v-y)*.09,(v+y)/2-(u-x)*.09,u,v);
    ctx.strokeStyle=color;ctx.lineWidth=weight;ctx.stroke();
    if(!relation)return;
    const angle=Math.atan2(v-y,u-x);
    const mx=(x+u)/2+(v-y)*.045, my=(y+v)/2-(u-x)*.045;
    ctx.save();ctx.translate(mx,my);ctx.rotate(angle);
    ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(5,0);ctx.lineTo(-5,4);ctx.lineTo(-5,-4);ctx.fill();
    ctx.restore();
    if(width>520 && Math.hypot(u-x,v-y)>145){
      ctx.font='500 11px "IBM Plex Sans", sans-serif';
      const w=ctx.measureText(relation).width+12;
      ctx.fillStyle="#faf8f2f5";ctx.fillRect(mx-w/2,my-26,w,18);
      ctx.fillStyle="#534f49";ctx.fillText(relation,mx-w/2+6,my-13);
    }

  }
  let pulses=[];
  function activity(){
    if(!pulses.length)return;
    const now=performance.now();
    if(!window.InstitutionMotion?.enabled()||!ink.getClientRects().length)pulses=[];
    pulses=pulses.filter(p=>now-p.start<1550);
    for(const {start,item} of pulses){
      const t=(now-start)/1550;
      const color={path:"#a52435",write:"#28644f",context:"#95641e",read:"#395e8a"}[item.tone];
      const [[x,y],end]=item.refs.map(r=>pos(map.get(r.id)));
      ctx.save();ctx.globalAlpha=1-t*t;
      if(item.tone==="path"){
        const [u,v]=end, f=item.reverse?1-t:t, bend=.18*f*(1-f);
        line([x,y],end,color,2);
        const a=x+(u-x)*f+(v-y)*bend,b=y+(v-y)*f-(u-x)*bend;
        circle(a,b,7,"#fffaf0");circle(a,b,5,color);
      }else{
        if(end)line([x,y],end,color,2);
        const radius=item.tone==="read"?23-16*t:7+16*t;
        ctx.beginPath();ctx.arc(x,y,radius,0,2*Math.PI);
        ctx.strokeStyle=color;ctx.lineWidth=2.5;ctx.stroke();
      }
      ctx.restore();
    }
    if(pulses.length)invalidate();
  }
  function paint() {
    frame=0;
    if(!width||!height)return;
    surface.draw(camera);
    ctx.clearRect(0,0,width,height);
    hits=[];
    const active=hover>=0?hover:document.activeElement===ink?keyboard:-1;
    const boxes=[];
    function label(i,text,x,y,color,selected) {
      ctx.font=(selected?"600 ":"500 ")+(width<500?"11px":"12px")+' "IBM Plex Sans", sans-serif';
      const w=ctx.measureText(text).width+16;
      if(x<0||x>width||y<0||y>height)return;
      const l=clamp(x-w/2,3,width-w-3),top=clamp(y-12,3,height-27);
      if(!selected && boxes.some(b=>l<b.l+b.w+3 && l+w+3>b.l && Math.abs(b.top-top)<27))return;
      boxes.push({l,w,top});
      ctx.fillStyle=selected?color:"#fffcf5f5";
      ctx.beginPath();ctx.roundRect(l,top,w,24,5);ctx.fill();
      ctx.strokeStyle=selected?color:"#dad3c5";ctx.lineWidth=1;ctx.stroke();
      ctx.fillStyle=selected?"#fff":color;
      ctx.fillText(text,l+8,top+16);
      hits.push({l,top,w,i});
    }
    if(overview) {
      for(const b of data.bridges) {
        if(b.source===b.target || !anchors.has(b.source)||!anchors.has(b.target))continue;
        const hot=[b.source,b.target].includes(items[active]?.type);
        line(anchor(b.source),anchor(b.target),hot?"#a52435bc":active>=0?"#68574311":"#68574340",Math.min(3,.6+Math.log2(b.count+1)*.22),hot&&data.bridges.length<=24?humanize(b.predicate)+" · "+b.count:null);
      }
      for(const [i,g] of items.entries()){
        const [x,y]=anchor(g.type), color=colors.get(g.type)||palette[0];
        const r=anchors.get(g.type)[2]*width/1080*camera.scale;
        const glow=ctx.createRadialGradient(x,y,0,x,y,r*1.22);
        glow.addColorStop(0,color+(active===i?"45":"23"));glow.addColorStop(1,color+"00");
        circle(x,y,r*1.22,glow);
        ctx.strokeStyle=color+(active===i?"af":"48");ctx.setLineDash([2,5]);
        ctx.beginPath();ctx.ellipse(x,y,r,r*.83,-.14,0,Math.PI*2);ctx.stroke();ctx.setLineDash([]);
        circle(x,y,6,"#fffaf0");circle(x,y,4,color);
      }
    } else {
      for(const edge of data.edges||[]) {
        const a=map.get(edge.source),b=map.get(edge.target);
        if(a===undefined||b===undefined)continue;
        const hot=active===a||active===b;
        if(scene.links.length && !hot)continue;
        line(pos(a),pos(b),edge.predicate==="contradicts"?"#b00020a0":hot?"#28644f":"#48625690",hot?2:1.3,
          hot||data.edges.length<=6?humanize(edge.predicate):null);
      }
      for(let i=0;i<scene.size;i++){
        const [x,y]=pos(i);
        const color=palette[scene.tints[i]];
        const selected=active===i||data.nodes[i].id===data.root;
        if(selected){
          if(data.nodes[i].id===data.root){
            const gradient=ctx.createRadialGradient(x,y,0,x,y,95);
            gradient.addColorStop(0,color+"27");gradient.addColorStop(1,color+"00");
            circle(x,y,95,gradient);
            for(const r of [24,42]){
              ctx.strokeStyle=color+"50";ctx.setLineDash([2,4]);ctx.beginPath();
              ctx.arc(x,y,r,0,2*Math.PI);ctx.stroke();ctx.setLineDash([]);
            }
          }
          circle(x,y,13,color+"28");circle(x,y,8,"#fffaf0");
        }
        if(scene.size<150||selected)circle(x,y,selected?5:3,color);
      }
    }
    activity();
    const order=new Set([active,map.get(data.root),...items.keys()]);
    for(const i of order){
      if(!items[i]||boxes.length>=32)continue;
      const g=items[i], [x,y]=overview?anchor(g.type):pos(i);
      const text=overview?name(g.type)+" · "+g.count.toLocaleString():truncate(g.label,active===i?38:23);
      label(i,text,x,g.id===data.root&&data.root?y+52:y+20,overview?colors.get(g.type)||palette[0]:palette[scene.tints[i]],active===i||g.id===data.root&&!!data.root);
    }
  }
  function invalidate(){if(!frame) frame=requestAnimationFrame(paint);}
  function resize(){
    width=ink.clientWidth;height=ink.clientHeight;
    ink.width=width*dpr;ink.height=height*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);
    invalidate();
  }
  const observer=new ResizeObserver(resize);
  observer.observe(ink);resize();
  function under(event){
    const x=event.offsetX,y=event.offsetY;
    const hit=hits.find(h=>h.l<=x&&h.l+h.w>=x&&h.top<=y&&h.top+24>=y);
    if(hit)return hit.i;
    let index=-1,min=Infinity;
    items.forEach((item,i)=>{
      const [a,b]=overview?anchor(item.type):pos(i);
      const d=Math.hypot(x-a,y-b);
      const radius=overview?Math.max(14,anchors.get(item.type)[2]*width/1080*camera.scale):12;
      if(d<=radius && d<min){index=i;min=d;}
    });
    return index;
  }
  function zoom(factor,x=width/2,y=height/2){
    const scale=clamp(camera.scale*factor,.7,6),ratio=scale/camera.scale;
    camera={scale,x:camera.x*ratio+x*1080/width*(1-ratio),y:camera.y*ratio+y*600/height*(1-ratio)};
    invalidate();
  }
  ink.onwheel=e=>{
    if(!e.ctrlKey&&!e.metaKey)return;
    e.preventDefault();zoom(e.deltaY<0?1.16:1/1.16,e.offsetX,e.offsetY);
  };
  ink.onpointerdown=e=>{
    drag={x:e.clientX,y:e.clientY,at:camera,moved:false};
    ink.setPointerCapture(e.pointerId);
  };
  ink.onpointermove=e=>{
    if(drag){
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(Math.hypot(dx,dy)>4)drag.moved=true;
      if(drag.moved){camera={scale:drag.at.scale,x:drag.at.x+dx*1080/width,y:drag.at.y+dy*600/height};invalidate();}
    }else{
      const i=under(e);
      if(hover!==i){hover=i;ink.style.cursor=i<0?"grab":"pointer";describe(items[i]);invalidate();}
    }
  };
  ink.onpointerup=e=>{const i=under(e);if(drag&&!drag.moved&&i>=0)open(items[i]);drag=null;};
  ink.onpointercancel=()=>{drag=null;};
  ink.onpointerleave=()=>{hover=-1;describe();invalidate();};
  ink.onfocus=()=>{describe(items[keyboard]);invalidate();};
  ink.onblur=()=>{describe();invalidate();};
  ink.onkeydown=e=>{
    if(!items.length)return;
    if(e.key==="Enter")return open(items[keyboard]);
    if(e.key==="+"||e.key==="=")return zoom(1.3);
    if(e.key==="-")return zoom(1/1.3);
    if(e.key==="Home")keyboard=0;
    else if(e.key==="End")keyboard=items.length-1;
    else if(e.key.startsWith("Arrow"))keyboard=(keyboard+items.length+(/Right|Down/.test(e.key)?1:-1))%items.length;
    else return;
    e.preventDefault();hover=-1;
    const [x,y]=overview?anchor(items[keyboard].type):pos(keyboard);
    if(x<15||x>width-15||y<15||y>height-15)camera={scale:1,x:0,y:0};
    describe(items[keyboard]);invalidate();
  };
  host.querySelectorAll("[data-zoom]").forEach(b=>b.onclick=()=>{
    if(b.dataset.zoom==="fit"){camera={scale:1,x:0,y:0};invalidate();}
    else zoom(Number(b.dataset.zoom));
  });
  return {
    animate(items){
      const start=performance.now();
      pulses=[...items.slice(0,12).map(item=>({start,item})),...pulses].slice(0,12);
      invalidate();
    },
    stop(){if(pulses.length){pulses=[];invalidate();}},
    highlight(index){hover=index;invalidate();},dispose(){
    observer.disconnect();cancelAnimationFrame(frame);surface.dispose();
  }};
}
