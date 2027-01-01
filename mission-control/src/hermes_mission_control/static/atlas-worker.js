import {layout} from "./atlas-layout.js";
self.onmessage=({data})=>{
  const scene=layout(data);
  self.postMessage(scene,[scene.xy.buffer,scene.tints.buffer,scene.links.buffer]);
};
