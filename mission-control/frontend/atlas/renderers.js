// World coordinates stay fixed. All three backends consume the same indexed scene.
export const WIDTH = 1080, HEIGHT = 600;
const colors = ["#364e48", "#9e382a", "#906825", "#426887"];
const edge = "#53534c";
const radius = 1.85;

export function project(x, y, camera) {
  return [x * camera.scale + camera.x, y * camera.scale + camera.y];
}

function surface(host, dpr) {
  const canvas = document.createElement("canvas");
  canvas.width = WIDTH * dpr;
  canvas.height = HEIGHT * dpr;
  canvas.setAttribute("aria-hidden", "true");
  host.append(canvas);
  return canvas;
}

function svg(host, scene) {
  const ns = "http://www.w3.org/2000/svg";
  const root = document.createElementNS(ns, "svg");
  root.setAttribute("viewBox", "0 0 " + WIDTH + " " + HEIGHT);
  root.setAttribute("aria-hidden", "true");
  const layer = document.createElementNS(ns, "g");
  const {xy, links} = scene;
  const marks = [];
  for (let i = 0; i < links.length; i += 2) {
    const s = 2 * links[i], t = 2 * links[i+1];
    marks.push(`<line x1="${xy[s]}" y1="${xy[s+1]}" x2="${xy[t]}" y2="${xy[t+1]}"/>`);
  }
  const lines = document.createElementNS(ns, "g");
  lines.setAttribute("stroke",edge);
  lines.setAttribute("stroke-opacity","0.10");
  lines.innerHTML = marks.join("");
  layer.append(lines);
  marks.length = 0;
  for (let i = 0; i < scene.size; i++) {
    marks.push(`<circle cx="${xy[2*i]}" cy="${xy[2*i+1]}" r="${radius}" fill="${colors[i%4]}"/>`);
  }
  layer.insertAdjacentHTML("beforeend",marks.join(""));
  root.append(layer);
  host.append(root);
  return {
    draw({x, y, scale}) {
      layer.setAttribute("transform", `translate(${x} ${y}) scale(${scale})`);
    }
  };
}

function canvas2d(host, scene, dpr) {
  const ctx = surface(host,dpr).getContext("2d");
  const {xy, links} = scene;
  const lines = new Path2D();
  const dots = colors.map(()=>new Path2D());
  for (let i = 0; i < links.length; i += 2) {
    const s = 2 * links[i], t = 2 * links[i+1];
    lines.moveTo(xy[s],xy[s+1]);
    lines.lineTo(xy[t],xy[t+1]);
  }
  for (let i = 0; i < scene.size; i++) {
    const path = dots[scene.tints?.[i] ?? i%4], x = xy[2*i], y = xy[2*i+1];
    path.moveTo(x+radius,y);
    path.arc(x,y,radius,0,Math.PI*2);
  }
  return {
    draw({x,y,scale}) {
      ctx.resetTransform();
      ctx.clearRect(0,0,ctx.canvas.width,ctx.canvas.height);
      ctx.setTransform(dpr*scale,0,0,dpr*scale,x*dpr,y*dpr);
      ctx.strokeStyle = edge;
      ctx.globalAlpha = 0.10;
      ctx.stroke(lines);
      ctx.globalAlpha = 1;
      dots.forEach((path,i)=>{ctx.fillStyle=colors[i];ctx.fill(path);});
    }
  };
}

function webgl2(host, scene, dpr) {
  const canvas = surface(host,dpr);
  const gl = canvas.getContext("webgl2",{antialias:false, depth:false});
  if (!gl) throw Error("WebGL 2 unavailable");
  const program = gl.createProgram();
  function attach(type,code) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader,code);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program,shader);
    gl.deleteShader(shader);
  }
  attach(gl.VERTEX_SHADER,`#version 300 es
    layout(location=0) in vec2 xy;
    layout(location=1) in float category;
    uniform bool typed;
    uniform vec3 camera;
    uniform float diameter;
    uniform vec3 palette[4];
    out vec3 tint;
    void main(){
      vec2 p = xy * camera.z + camera.xy;
      gl_Position = vec4(p / vec2(${WIDTH}.0, ${HEIGHT}.0) * vec2(2,-2) + vec2(-1,1),0,1);
      gl_PointSize = diameter;
      tint = palette[typed ? int(category) : gl_VertexID % 4];
    }`);
  attach(gl.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    uniform bool points;
    in vec3 tint;
    out vec4 pixel;
    void main(){
      if(points && distance(gl_PointCoord,vec2(0.5)) > 0.5) discard;
      pixel = points ? vec4(tint,1) : vec4(0.325,0.325,0.298,0.10);
    }`);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const uniform = name => gl.getUniformLocation(program,name);
  const camera = uniform("camera"), diameter = uniform("diameter"), points = uniform("points");
  gl.uniform3fv(uniform("palette[0]"),colors.flatMap(c=>c.slice(1).match(/../g).map(v=>parseInt(v,16)/255)));
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER,scene.xy,gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0);
  gl.uniform1i(uniform("typed"),scene.tints ? 1 : 0);
  if(scene.tints) {
    gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER,scene.tints,gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1,1,gl.UNSIGNED_BYTE,false,0,0);
  }
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,scene.links,gl.STATIC_DRAW);
  gl.enable(gl.BLEND);
  gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
  const gpu = gl.getExtension("WEBGL_debug_renderer_info");
  return {
    dispose() { gl.getExtension("WEBGL_lose_context")?.loseContext(); },
    device:gpu ? gl.getParameter(gpu.UNMASKED_RENDERER_WEBGL) : "undisclosed",
    draw({x,y,scale}) {
      if (gl.isContextLost()) throw Error("WebGL context lost");
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform3f(camera,x,y,scale);
      gl.uniform1f(diameter,dpr*scale*radius*2);
      gl.uniform1i(points,0);
      gl.drawElements(gl.LINES,scene.links.length,gl.UNSIGNED_INT,0);
      gl.uniform1i(points,1);
      gl.drawArrays(gl.POINTS,0,scene.size);
    },
    check() {
      if (gl.getError() !== gl.NO_ERROR) throw Error("WebGL draw error");
    }
  };
}

// Cache only static topology at the native backing resolution. The transform
// applies to this small zoom range. A new scale band requires a fresh raster.
function cached(host,scene,dpr) {
  const staging = document.createDocumentFragment();
  const source = canvas2d(staging,scene,dpr);
  source.draw({x:0,y:0,scale:1});
  const bitmap = staging.firstChild;
  const canvas = surface(host,dpr);
  const ctx = canvas.getContext("2d");
  return {
    draw({x,y,scale}) {
      ctx.resetTransform();
      ctx.clearRect(0,0,canvas.width,canvas.height);
      ctx.setTransform(scale,0,0,scale,x*dpr,y*dpr);
      ctx.drawImage(bitmap,0,0);
    }
  };
}

export const engines = {svg, canvas2d, webgl2, cached};

// Shared label budget and selected-node overlay. Measure once per candidate.
export function annotationLayer(host,scene,dpr) {
  const ctx = surface(host,dpr).getContext("2d");
  ctx.scale(dpr,dpr);
  ctx.font="12px system-ui";
  const widths = new Map();
  return function draw(camera,selected) {
    ctx.clearRect(0,0,WIDTH,HEIGHT);
    const boxes=[];
    const candidates = new Set([selected,...scene.landmarks]);
    for (const id of candidates) {
      const [x,y]=project(scene.xy[2*id],scene.xy[2*id+1],camera);
      const name=scene.name(id);
      if(!widths.has(name)) widths.set(name,Math.ceil(ctx.measureText(name).width)+12);
      const w=widths.get(name), left=x+w+10>WIDTH ? x-w-7 : x+7, top=y-10;
      if(left<0 || top<0 || left+w>WIDTH || top+20>HEIGHT) continue;
      if(boxes.some(b=>left<b.left+b.w+3 && left+w+3>b.left && top<b.top+23 && top+23>b.top)) continue;
      boxes.push({id,left,top,w});
      ctx.fillStyle=id===selected?"#8d3024":"#fffdf6";
      ctx.fillRect(left,top,w,20);
      ctx.fillStyle=id===selected?"white":"#2e3834";
      ctx.fillText(name,left+6,top+14);
      if (id===selected) {
        ctx.strokeStyle="#8d3024";
        ctx.lineWidth=2;
        ctx.beginPath();ctx.arc(x,y,5,0,2*Math.PI);ctx.stroke();
      }
      if(boxes.length===32) break;
    }
    return boxes;
  };
}

// Interactive architecture probe only. Timed runs always use the named engine
// directly, so a fallback can never be scored as a WebGL frame.
export function resilientSurface(host,scene,dpr,onBackend) {
  const layer=document.createElement("div");
  layer.style.display="contents";
  host.append(layer);
  let current, camera, fallback=false;
  function useCache() {
    if(fallback) return;
    fallback=true;
    layer.replaceChildren();
    current=cached(layer,scene,dpr);
    if(camera) current.draw(camera);
    onBackend("Cached canvas");
  }
  try {
    current=webgl2(layer,scene,dpr);
    layer.firstElementChild.addEventListener("webglcontextlost",useCache,{once:true});
    onBackend("WebGL 2");
  } catch {
    useCache();
  }
  return {
    dispose() {
      layer.firstElementChild?.removeEventListener("webglcontextlost",useCache);
      current.dispose?.();
      layer.remove();
    },
    draw(next) {
      camera=next;
      try { current.draw(next); }
      catch(error) {
        if(fallback) throw error;
        useCache();
      }
    }
  };
}
