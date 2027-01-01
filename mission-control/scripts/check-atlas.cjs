// Exercise real keyboard and pointer input against the isolated renderer fixtures.
const assert = require("node:assert/strict");
const path = require("node:path");
const {chromium} = require("playwright-core");
(async()=>{
  const browser = await chromium.launch({executablePath:process.env.ARM_A_CHROMIUM,
    args:["--enable-unsafe-swiftshader"]});
  try {
    const page=await browser.newPage({viewport:{width:1200,height:850},deviceScaleFactor:2});
    page.setDefaultTimeout(6000);
    const errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("**/*",route=>{
      const url=new URL(route.request().url());
      const name=url.pathname.slice(1);
      if(url.origin!=="http://localhost" || !["index.html","benchmark.js","renderers.js"].includes(name)) return route.abort();
      return route.fulfill({path:path.resolve(__dirname,"../frontend/atlas",name)});
    });
    for(const engine of ["svg","canvas2d","webgl2","cached"]) {
      await page.goto("http://localhost/index.html?engine="+engine+"&size=25000");
      await page.waitForFunction(()=>document.querySelector("#status").textContent.length);
      assert.match(await page.locator("#status").innerText(),/Interactive fixture/);
      const graph=page.getByRole("group",{name:"Knowledge graph"});
      const selected=page.locator("#selected");
      await page.keyboard.press("Tab");
      assert(await graph.evaluate(el=>el===document.activeElement));
      await page.keyboard.press("End");
      assert.match(await selected.innerText(),/25000 of 25000/);
      await page.keyboard.press("ArrowRight");
      assert.match(await selected.innerText(),/1 of 25000/);
      await page.keyboard.press("Enter");
      assert.match(await selected.innerText(),/25 of 25000/);
      await page.getByRole("spinbutton",{name:"Record number"}).fill("14003");
      await page.getByRole("button",{name:"Locate"}).click();
      assert.match(await selected.innerText(),/14003 of 25000/);
      const tree=await page.locator("body").ariaSnapshot();
      assert(tree.includes("14003 of 25000") && tree.includes("Follow connection"));
      const coordinate=await page.evaluate(async()=>{
        const {fixture}=await import("./benchmark.js");
        const scene=fixture(25000), prefix=fixture(500);
        if(!prefix.xy.every((x,i)=>x===scene.xy[i])) throw Error("Coordinate drift");
        return {x:scene.xy[0],y:scene.xy[1]};
      });
      await graph.click({position:coordinate});
      assert.match(await selected.innerText(),/1 of 25000/);
      if(engine==="webgl2") {
        const session=await page.context().newCDPSession(page);
        const {data}=await session.send("Page.captureScreenshot");
        const ink=await page.evaluate(async encoded=>{
          const image=new Image();image.src="data:image/png;base64,"+encoded;await image.decode();
          const canvas=document.createElement("canvas");
          canvas.width=image.width;canvas.height=image.height;
          const ctx=canvas.getContext("2d");
          ctx.drawImage(image,0,0);
          const rect=document.querySelector("#graph").getBoundingClientRect();
          const {data}=ctx.getImageData(rect.x*2,rect.y*2,rect.width*2,rect.height*2);
          let n=0;
          for(let i=0;i<data.length;i+=4) if(data[i]<165 && data[i+1]<130 && data[i+2]<145)n++;
          return n;
        },data);
        assert(ink>150000,"Missing WebGL marks");
      }
      console.log(engine,"25k graph, stable coordinates, ARIA, pointer, keyboard and connection passed");
    }
    await page.goto("http://localhost/index.html?engine=auto&size=500");
    await page.waitForFunction(()=>document.querySelector("#status").textContent.includes("Interactive"));
    await page.locator("#graph").press("End");
    await page.evaluate(()=>document.querySelector("#graph canvas").getContext("webgl2")
      .getExtension("WEBGL_lose_context").loseContext());
    await page.waitForFunction(()=>document.querySelector("#case").textContent.includes("Cached canvas"));
    assert.match(await page.locator("#selected").innerText(),/500 of 500/);
    await page.keyboard.press("Home");
    assert.match(await page.locator("#selected").innerText(),/1 of 500/);
    console.log("GPU context loss preserved focus and selection");
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
