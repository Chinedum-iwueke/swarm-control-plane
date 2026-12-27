// Run with Playwright against a trusted local Mission Control instance.
const {chromium} = require("playwright-core");
(async () => {
  const browser = await chromium.launch();
  try {
    for (let i=0; i<3; i++) {
      const page = await browser.newPage({viewport:{width:1440,height:900}});
      const errors = [];
      page.on("pageerror", e => errors.push(e.name));
      page.on("pageerror", e => console.error(e.stack?.slice(0,300)));
      page.on("response", r => {if (r.status()>=400) console.error(r.status(),new URL(r.url()).pathname.split("/").slice(0,3));});
      await page.route("**/*", route => {
        const req=route.request();
        return req.method()==="GET" || new URL(req.url()).pathname==="/api/knowledge/graph/landscape"
          ? route.continue() : route.abort();
      });
      await page.goto("http://127.0.0.1:8792/?view=work", {waitUntil:"domcontentloaded"});
      await page.waitForSelector("#work.active .conversation-list-item", {state:"attached",timeout:25000});
      const metrics=await page.evaluate(async () => {
        const paint=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        await paint();
        const entries=performance.getEntriesByType("resource");
        const assets=[performance.getEntriesByType("navigation")[0], ...entries.filter(e=>e.name.includes("/static/"))];
        const result={
          fcp:Math.round(performance.getEntriesByName("first-contentful-paint")[0]?.startTime),
          threads:Math.round(performance.now()),
          assetBytes:assets.reduce((n,e)=>n+e.encodedBodySize,0),
          graphAtStartup:entries.some(e=>/knowledge-layout|graph-explorer|knowledge\/graph/.test(e.name))
        };
        for(const view of ["command","work","knowledge"]){
          const start=performance.now();
          document.querySelector('.nav-item[data-view="'+view+'"]').click();
          await paint();
          if(!document.getElementById(view).classList.contains("active")) throw Error(view);
          result[view]=Math.round(performance.now()-start);
        }
        return result;
      });
      console.log(JSON.stringify({...metrics,errors}));
      await page.close();
    }
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
