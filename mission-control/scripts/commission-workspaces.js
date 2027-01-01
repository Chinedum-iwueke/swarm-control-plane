// Executed only by the loopback commissioning server in an isolated demonstration.
window.addEventListener("DOMContentLoaded",async()=>{
  const endpoint=location.pathname, report=JSON.parse(sessionStorage.getItem("atlas"))||{};
  let stage="demo startup";
  const visible=()=>{if(document.hidden)throw Error("Background tab during "+stage);};
  const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  async function until(predicate){
    for(let i=0;i<150;i++){visible();if(predicate())return;await delay(50);}
    throw Error("Timeout during "+stage);
  }
  try{
    await until(()=>state.demo&&state.dashboard?.agents);
    report.views=[];
    for(const view of ["tasks","agents","swarm","command"]){
      stage=view;
      const start=performance.now();
      document.querySelector('.nav-item[data-view="'+view+'"]').click();
      await until(()=>document.getElementById(view).classList.contains("active"));
      await Promise.race([
        new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))),
        delay(3000).then(()=>{throw Error("No frame during "+view);})
      ]);
      visible();
      report.views.push([view,Math.round(performance.now()-start),document.documentElement.scrollWidth<=innerWidth+1]);
    }
    // Keep the synthetic dashboard fixed while testing the real EventSource retry path.
    state.demo=false;
    state.dashboardLoading=true;
    state.overviewEventCursor=null;
    const events=[];
    document.addEventListener("institution.changed",()=>events.push(state.overviewEventCursor));
    const start=performance.now();
    stage="disconnect";
    startOverviewEvents();
    await until(()=>state.overviewPollingFallback);
    report.fallback=streamState(state);
    stage="cursor resume";
    await until(()=>events.includes("42"));
    report.reconnectMs=Math.round(performance.now()-start);
    report.events=events;
    report.resumed=streamState(state);
  }catch(error){report.failure=String(error).slice(0,100);}
  finally{
    window.stopOverviewEvents?.();
    await fetch(endpoint,{method:"POST",body:JSON.stringify(report)});
    location.replace("about:blank");
  }
});
