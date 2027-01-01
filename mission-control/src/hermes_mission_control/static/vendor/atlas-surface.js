var g=["#364e48","#9e382a","#906825","#426887"],p="#53534c";function E(f,n){let e=document.createElement("canvas");return e.width=1080*n,e.height=600*n,e.setAttribute("aria-hidden","true"),f.append(e),e}function x(f,n,e){let o=E(f,e).getContext("2d"),{xy:t,links:a}=n,c=new Path2D,i=g.map(()=>new Path2D);for(let r=0;r<a.length;r+=2){let l=2*a[r],s=2*a[r+1];c.moveTo(t[l],t[l+1]),c.lineTo(t[s],t[s+1])}for(let r=0;r<n.size;r++){let l=i[n.tints?.[r]??r%4],s=t[2*r],m=t[2*r+1];l.moveTo(s+1.85,m),l.arc(s,m,1.85,0,Math.PI*2)}return{draw({x:r,y:l,scale:s}){o.resetTransform(),o.clearRect(0,0,o.canvas.width,o.canvas.height),o.setTransform(e*s,0,0,e*s,r*e,l*e),o.strokeStyle=p,o.globalAlpha=.1,o.stroke(c),o.globalAlpha=1,i.forEach((m,u)=>{o.fillStyle=g[u],o.fill(m)})}}}function A(f,n,e){let t=E(f,e).getContext("webgl2",{antialias:!1,depth:!1});if(!t)throw Error("WebGL 2 unavailable");let a=t.createProgram();function c(u,h){let d=t.createShader(u);if(t.shaderSource(d,h),t.compileShader(d),!t.getShaderParameter(d,t.COMPILE_STATUS))throw Error(t.getShaderInfoLog(d));t.attachShader(a,d),t.deleteShader(d)}if(c(t.VERTEX_SHADER,`#version 300 es
    layout(location=0) in vec2 xy;
    layout(location=1) in float category;
    uniform bool typed;
    uniform vec3 camera;
    uniform float diameter;
    uniform vec3 palette[4];
    out vec3 tint;
    void main(){
      vec2 p = xy * camera.z + camera.xy;
      gl_Position = vec4(p / vec2(1080.0, 600.0) * vec2(2,-2) + vec2(-1,1),0,1);
      gl_PointSize = diameter;
      tint = palette[typed ? int(category) : gl_VertexID % 4];
    }`),c(t.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    uniform bool points;
    in vec3 tint;
    out vec4 pixel;
    void main(){
      if(points && distance(gl_PointCoord,vec2(0.5)) > 0.5) discard;
      pixel = points ? vec4(tint,1) : vec4(0.325,0.325,0.298,0.10);
    }`),t.linkProgram(a),!t.getProgramParameter(a,t.LINK_STATUS))throw Error(t.getProgramInfoLog(a));t.useProgram(a);let i=u=>t.getUniformLocation(a,u),r=i("camera"),l=i("diameter"),s=i("points");t.uniform3fv(i("palette[0]"),g.flatMap(u=>u.slice(1).match(/../g).map(h=>parseInt(h,16)/255))),t.bindBuffer(t.ARRAY_BUFFER,t.createBuffer()),t.bufferData(t.ARRAY_BUFFER,n.xy,t.STATIC_DRAW),t.enableVertexAttribArray(0),t.vertexAttribPointer(0,2,t.FLOAT,!1,0,0),t.uniform1i(i("typed"),n.tints?1:0),n.tints&&(t.bindBuffer(t.ARRAY_BUFFER,t.createBuffer()),t.bufferData(t.ARRAY_BUFFER,n.tints,t.STATIC_DRAW),t.enableVertexAttribArray(1),t.vertexAttribPointer(1,1,t.UNSIGNED_BYTE,!1,0,0)),t.bindBuffer(t.ELEMENT_ARRAY_BUFFER,t.createBuffer()),t.bufferData(t.ELEMENT_ARRAY_BUFFER,n.links,t.STATIC_DRAW),t.enable(t.BLEND),t.blendFuncSeparate(t.SRC_ALPHA,t.ONE_MINUS_SRC_ALPHA,t.ONE,t.ONE_MINUS_SRC_ALPHA);let m=t.getExtension("WEBGL_debug_renderer_info");return{dispose(){t.getExtension("WEBGL_lose_context")?.loseContext()},device:m?t.getParameter(m.UNMASKED_RENDERER_WEBGL):"undisclosed",draw({x:u,y:h,scale:d}){if(t.isContextLost())throw Error("WebGL context lost");t.clear(t.COLOR_BUFFER_BIT),t.uniform3f(r,u,h,d),t.uniform1f(l,e*d*1.85*2),t.uniform1i(s,0),t.drawElements(t.LINES,n.links.length,t.UNSIGNED_INT,0),t.uniform1i(s,1),t.drawArrays(t.POINTS,0,n.size)},check(){if(t.getError()!==t.NO_ERROR)throw Error("WebGL draw error")}}}function v(f,n,e){let o=document.createDocumentFragment();x(o,n,e).draw({x:0,y:0,scale:1});let a=o.firstChild,c=E(f,e),i=c.getContext("2d");return{draw({x:r,y:l,scale:s}){i.resetTransform(),i.clearRect(0,0,c.width,c.height),i.setTransform(s,0,0,s,r*e,l*e),i.drawImage(a,0,0)}}}function T(f,n,e,o){let t=document.createElement("div");t.style.display="contents",f.append(t);let a,c,i=!1;function r(){i||(i=!0,t.replaceChildren(),a=v(t,n,e),c&&a.draw(c),o("Cached canvas"))}try{a=A(t,n,e),t.firstElementChild.addEventListener("webglcontextlost",r,{once:!0}),o("WebGL 2")}catch{r()}return{dispose(){t.firstElementChild?.removeEventListener("webglcontextlost",r),a.dispose?.(),t.remove()},draw(l){c=l;try{a.draw(l)}catch(s){if(i)throw s;r()}}}}export{T as resilientSurface};
