/* Read-only durable replay. SSE is a wake-up, never an execution command. */
(() => {
  const truth = window.ActivityTruth, version = truth.version;
  let liveSince = Date.now(), lastPage = null;
  const status = document.getElementById('knowledge-activity-status');
  const rows = document.getElementById('knowledge-activity-events');
  rows.insertAdjacentHTML('beforebegin',`<div class="telemetry-controls"><label>History <select id="telemetry-window"><option value="live">Live</option><option value="1h">One hour</option><option value="1d">One day</option><option value="7d">Seven days</option></select></label><button id="telemetry-pause" class="icon-button" title="Pause event updates" aria-label="Pause event updates"></button><button id="telemetry-more" hidden>Load next page</button></div><p id="telemetry-observation" class="muted"></p>`);
  const observation = document.getElementById('telemetry-observation');
  const more = document.getElementById('telemetry-more');
  const pause = document.getElementById('telemetry-pause');
  let cursor = null, replay = null, snapshot = null, windowName = 'live';
  let records = [], seen = new Set(), busy = false, paused = false, generation = 0;
  let lastFetch = 0, lastReplay = Date.now(), failures = 0, transport = 'connecting';
  let lastSnapshot = 0, lastGraphRefresh = 0, hasMore = false, historicalLoaded = false;
  const strips = [];
  let observationChanged=false;
  let snapshotPending=false, gap = false, scheduled = null, queued = false, burst = 0, publishedKey = null;
  const samples = [];
  let newCompletions = [];
  const esc = escapeHtml;
  const latency = document.createElement('small');
  latency.className = 'muted';
  observation.after(latency);
  for (const [anchor, tasksOnly] of [['#activity-summary',false], ['#agents .agent-toolbar',true]]) {
    const strip = document.createElement('section');
    strip.className = 'timeline-strip';
    strip.innerHTML = '<header><strong>Recorded activity</strong><small></small><button type="button" class="secondary">Full timeline</button></header><div></div>';
    strip.querySelector('button').onclick = () => {
      navigate('swarm');
      document.getElementById('telemetry-panel').scrollIntoView({block:'start'});
    };
    document.querySelector(anchor).after(strip);
    strips.push({strip,tasksOnly});
  }
  function journalRow(e) {
    if (truth.eventIssue(e) || e.kind !== 'agent.task.completed' || e.source !== 'tasks' ||
        e.details?.source_event_type !== 'task_completed' || !Number.isSafeInteger(e.details.attempt) ||
        !['alpha_discovery','alpha_strategy_review'].includes(e.details.journal_source)) return null;
    return {event_id:e.source_event_id, task_id:e.task_id, attempt:e.details.attempt, agent_id:e.agent_id,
      recorded_at:e.occurred_at, task_type:e.details.journal_source, task_title:humanize(e.details.journal_source)};
  }
  function label(e) {
    const name = e.agent_id && state.dashboard?.agents?.find(a=>a.id===e.agent_id);
    return [humanize(e.kind.replaceAll('.', '_')), name ? agentDisplayName(name) : e.agent_id?.slice(0,8),
      (e.task_id || e.object_id || e.source_event_id).slice(0,8)].filter(Boolean).join(' · ');
  }
  function action(e) {
    if (journalRow(e)) return `<button data-timeline-journal="${esc(e.id)}">Journal</button>`;
    if (e.object_id) return `<button data-knowledge-object="${esc(e.object_id)}">Evidence</button>`;
    if (e.task_id) return `<button data-institution-task="${esc(e.task_id)}">Task</button>`;
    return '';
  }
  function row(e) {
    const follow=e.task_id?"task:"+e.task_id:e.object_id?"object:"+e.object_id:null;
    const link=follow&&!state.demo&&!truth.eventIssue(e)?`<button data-follow="${esc(follow)}">Follow</button>`:"";
    return `<div class="institution-event" data-timeline-id="${esc(e.id)}"><time>${esc(formatDate(e.occurred_at))}</time><button data-telemetry-event="${esc(e.id)}">${esc(label(e))}</button><span>${action(e)} ${link}</span></div>`;
  }
  document.addEventListener('click', async event=>{
    const target=event.target.closest('[data-timeline-journal]');
    if (!target) return;
    const record=records.find(e=>e.id===target.dataset.timelineJournal);
    const source=record && journalRow(record);
    if (!source || state.demo) return;
    openInspector('Completion · attempt '+source.attempt, 'Decision journal', '<section class="decision-journal">Checking completion…</section>');
    const root=document.querySelector('#inspector-body .decision-journal');
    try {
      const {expand}=await import('./decision-journal.js');
      if(root.isConnected) await expand(root,source);
    } catch {root.textContent='Journal unavailable.';}
  });
  function agentState() {
    const current=!state.demo && !document.hidden && !paused && !gap && windowName==='live' &&
      lastPage?.sources?.tasks?.state==='current' && !lastPage.has_more &&
      InstitutionState.fresh(lastPage.observed_at,Date.now(),30);
    return {status:status.textContent, snapshot:current && snapshot?.synthetic===false ? snapshot : null,
      records:state.demo?[]:records.filter(e=>!truth.eventIssue(e) &&
        (e.source==='tasks'||e.kind==='knowledge.context.prepared')),
      journalRow};
  }
  function knowledgeState() {
    const allowed=!state.demo && lastPage?.sources?.knowledge?.state !== 'not_authorized';
    return {status:status.textContent, windowName,
      active:allowed && !paused && !gap && truth.pageState(lastPage,Date.now())==='current' &&
        lastPage?.sources?.knowledge?.state==='current',
      records:allowed ? records.filter(e=>e.source==='knowledge' && !truth.eventIssue(e)) : []};
  }
  function loopState(){
    return {paused,windowName,active:!state.demo && !paused && !gap && windowName==="live" &&
      lastPage?.sources?.tasks?.state==="current" && truth.pageState(lastPage,Date.now())==="current"};
  }
  function synchronize() {
    window.dispatchEvent(new Event("institution.timeline-state"));
    window.dispatchEvent(new Event('institution.knowledge'));
    window.dispatchEvent(new Event('institution.agents'));
    const verified=records.filter(e=>!truth.eventIssue(e));
    const key=JSON.stringify([windowName,verified.map(e=>e.id)]);
    for (const {strip,tasksOnly} of strips) {
      strip.querySelector('small').textContent=status.textContent;
      if(key===publishedKey) continue;
      const list=verified.filter(e=>e.kind!=='agent.task.heartbeat' && (!tasksOnly || e.source==='tasks')).slice(0,3);
      strip.lastElementChild.innerHTML=list.map(e=>`<div data-timeline-id="${esc(e.id)}">
        <time>${esc(formatDate(e.occurred_at))}</time><span>${esc(label(e))}</span>${action(e)}</div>`).join('') ||
        '<p class="muted">No recorded changes in this window.</p>';
    }
    const journal=document.querySelector('.journal-pages');
    if(journal) journal.dispatchEvent(new CustomEvent('timeline', {detail:{
      status:status.textContent, completions:windowName==='live' && !paused ? newCompletions : []
    }}));
    newCompletions=[];
    if(key===publishedKey) return;
    publishedKey=key;
    document.dispatchEvent(new CustomEvent('institution.timeline',{detail:{records:verified,window:windowName}}));
  }
  function measure(items,epoch) {
    if(!items.length) return;
    // The second animation frame follows a paint opportunity. Ignore offscreen rows.
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
      if(epoch!==generation || document.hidden || paused || windowName!=='live') return;
      const now=Date.now();
      for(const e of items) {
        const start=Date.parse(e.enqueued_at);
        if(!Number.isFinite(start) || start<liveSince || start>now || start>Date.parse(e.observed_at)) continue;
        const visible=[...document.querySelectorAll(`[data-timeline-id="${CSS.escape(e.id)}"]`)].some(el=>{
          const box=el.getBoundingClientRect();
          return box.width && box.height && box.top<innerHeight && box.bottom>0;
        });
        if(!visible) continue;
        samples.push(now-start);
        if(samples.length>100) samples.shift();
      }
      if(!samples.length) return;
      const p95=[...samples].sort((a,b)=>a-b)[Math.ceil(samples.length*.95)-1];
      latency.textContent=`Outbox to visible frame · p95 ${p95} ms · ${samples.length} samples · ${p95<=2000?'within':'above'} 2 s target`;
    }));
  }
  function wake(delay=60) {
    if (paused || document.hidden || state.demo || windowName!=='live' || scheduled!==null) return;
    if (busy) {queued=true;return;}
    scheduled=setTimeout(()=>{scheduled=null;void refresh(true);},delay);
  }
  function render() {
    latency.hidden=windowName!=="live";
    const key=JSON.stringify(records.map(e=>e.id));
    if(rows.dataset.revision!==key) {
      rows.dataset.revision=key;
      rows.innerHTML = records.slice(0,100).map(row).join('') || '<p class="muted">No visible recorded events in this page.</p>';
    }
    more.hidden = !hasMore;
    const now = Date.now();
    const current = window.InstitutionState.fresh(snapshot?.observed_at,now,30);
    if (lastPage && !paused) {
      const mode = truth.pageState(lastPage,now);
      const messages = {
        gap: 'Replay gap · history incomplete', history: 'Historical replay · no activity animation',
        stale: 'Stale or invalid observation · live activity withheld',
        degraded: 'Degraded · some sources unavailable', restricted: 'No permitted sources',
        catching_up: 'Catching up · recorded activity',
        current: transport==='connected' ? 'Live' : 'Polling fallback',
      };
      const issues = Object.entries(lastPage.sources).filter(([,s])=>s.state!=='current')
        .map(([key,s])=>key+' '+s.state.replaceAll('_',' '));
      status.textContent = [gap && mode!=='gap' ? 'Replay gap · '+messages[mode] : messages[mode], ...issues, formatDate(lastPage.observed_at)].join(' · ');
    }
    synchronize();
    observation.textContent = snapshot ? `${state.demo ? 'SYNTHETIC DEMONSTRATION · ' : ''}${current ? 'Observed' : 'Stale or invalid'} snapshot ${formatDate(snapshot.observed_at)} · ${snapshot.tasks.length}${snapshot.tasks_truncated ? '+' : ''} leased/running task records · ${snapshot.agents.length}${snapshot.agents_truncated ? '+' : ''} agent observations. Historical events do not establish current execution.` : 'Current-state observation unavailable.';
  }
  async function get(path) {
    const response = await fetch(path, {cache:'no-store', signal:AbortSignal.timeout(12000)});
    if (!response.ok) { const error = new Error('Telemetry unavailable'); error.status=response.status; throw error; }
    const result = await response.json();
    if (result.schema_version !== version || result.synthetic !== false) throw new Error('Unsupported projection');
    return result;
  }
  function clearDetails() {
    const inspector = document.getElementById('telemetry-inspector');
    inspector.querySelector(".follow-options")?.remove();
    inspector.hidden=true;
    inspector.querySelector('pre').textContent='';
  }
  function accept(page, animate) {
    const fresh = [], timed = [], now = Date.now();
    for (const event of page.events) {
      const duplicate=seen.has(event.id);
      seen.add(event.id);
      if (!records.some(r=>r.id===event.id)) records.push(event);
      if (!duplicate && animate && !truth.eventIssue(event)) {
        if (truth.eventMotion(event,page,liveSince,now)) fresh.push(event);
        if (page.sources[event.source].state==='current' && page.retention_gap===false) timed.push(event);
        const completion=journalRow(event);
        if(completion && ['current','catching_up'].includes(page.sources.tasks.state)) newCompletions.push(completion);
      }
    }
    records.sort((a,b)=>Date.parse(b.occurred_at)-Date.parse(a.occurred_at) ||
      b.occurred_at.localeCompare(a.occurred_at) || b.id.localeCompare(a.id));
    records = records.slice(0,200);
    // Move the boundary before evicting IDs, even during a high-volume burst.
    if (seen.size > 10000) { liveSince = now+1; seen = new Set([...seen].slice(-5000)); }
    const pulses=fresh.filter(e=>e.source!=='knowledge' || (!gap && truth.pageState(page,now)==='current'));
    if(pulses.length)window.InstitutionMotion?.recorded(pulses);
    if (fresh.length && !gap && truth.pageState(page,now)==='current') {
      const transfers=pulses.filter(e=>e.kind==='agent.task.assigned'&&e.details?.handoff);
      if(transfers.length)window.dispatchEvent(new CustomEvent('institution.transfers',{detail:transfers}));
      window.dispatchEvent(new CustomEvent('institution.knowledge-motion',
        {detail:fresh.filter(e=>e.source==='knowledge')}));
    }
    if(fresh.some(e=>e.source==='tasks' && e.kind!=='agent.task.heartbeat')) observationChanged=true;
    measure(timed,generation);
    if (fresh.some(e=>e.object_id && (e.kind.includes('published') || e.kind.includes('registered') || e.kind==='knowledge.relationship.created')) && state.activeView === 'knowledge' && state.graphScope === 'canonical' && !document.querySelector('.knowledge-atlas:not([hidden])') && Date.now()-lastGraphRefresh>30000) {
      lastGraphRefresh=Date.now();
      // Read the existing graph projection, never rebuild it from a UI event.
      Promise.resolve(loadGraph()).catch(()=>{});
    }
  }
  async function observeSnapshot(epoch) {
    if(snapshotPending || (lastSnapshot && Date.now()-lastSnapshot<(observationChanged?2000:15000))) return;
    snapshotPending=true;observationChanged=false;
    try {
      const next=await get('/api/telemetry/snapshot');
      if(epoch===generation)snapshot=Array.isArray(next.tasks) && Array.isArray(next.agents)?next:null;
    } catch {
      if(epoch===generation) snapshot=null;
    } finally {
      snapshotPending=false;
      if(epoch===generation){lastSnapshot=Date.now();render();}
    }
  }
  async function refresh(force=false) {
    if (state.demo || busy || paused || document.hidden || (windowName !== 'live' && historicalLoaded && !force)) return;
    if (snapshot?.synthetic || records.some(e=>e.synthetic)) {snapshot=null;records=[];seen.clear();cursor=null;replay=null;}
    const delay = failures ? Math.min(30000, 1000 * 2 ** Math.min(failures,5)) : 950;
    if (!force && Date.now()-lastFetch<delay) return;
    clearTimeout(scheduled); scheduled=null; busy=true; lastFetch=Date.now(); const epoch=generation;
    try {
      void observeSnapshot(epoch);
      if (windowName==='live' && !failures && !hasMore && replay && Date.now()-lastReplay>=60000) {
        cursor=replay; lastReplay=Date.now();
      }
      const page=await get(`/api/telemetry/events?window=${windowName}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
      if (epoch!==generation) return;
      if (page.window !== windowName || !Array.isArray(page.events) || !page.sources ||
          page.events.some(e => e.synthetic !== false || e.schema_version !== version ||
            !e.id || !e.source_event_id || typeof e.occurred_at !== 'string' ||
            !['current','catching_up','degraded'].includes(page.sources[e.source]?.state))) throw new Error('Invalid activity page');
      if (!Object.keys(truth.kinds).every(k=>['current','degraded','catching_up','not_authorized'].includes(page.sources[k]?.state))) throw new Error("Incomplete source status");
      if (Object.values(page.sources).some(s => s.state === 'not_authorized')) {
        window.dispatchEvent(new CustomEvent("institution.access-change",{detail:page.sources}));
        records=records.filter(e=>page.sources[e.source]?.state !== 'not_authorized');
        clearDetails();
      }
      if (page.has_more && (!page.next_cursor || page.next_cursor===cursor)) throw new Error('Replay cursor stalled');
      gap ||= page.retention_gap===true;
      lastPage=page;
      accept(page, windowName==='live' && !document.hidden && !paused && !state.demo);
      cursor=page.next_cursor; hasMore=page.has_more; historicalLoaded=true;
      const degraded=Object.values(page.sources).some(s=>s.state==='degraded');
      failures=degraded ? failures+1 : 0;
      if (!hasMore) burst=0;
      if (!degraded && !hasMore) replay=page.replay_cursor;
      render();
    } catch(error) {
      if (epoch!==generation) return;
      const resume=windowName==='live' && replay && !hasMore && !failures;
      failures++; lastPage=null; liveSince=Date.now()+1;
      hasMore=false;historicalLoaded=false;
      if(error.status===409 || error.status===401 || error.status===403) {
        window.dispatchEvent(new Event("institution.access-change"));
        cursor=null;replay=null;gap=true;queued=error.status===409;
      } else if (resume) {
        // Retry from the last fully drained overlap. Never jump past a backlog.
        cursor=replay;
      } else if (failures===1) {
        gap=true;
      }
      // Do not leave potentially revoked metadata in the ambient display.
      records=[];snapshot=null;lastSnapshot=0;
      clearDetails();
      status.textContent=error.status===409 ? 'Replay reset required · reloading bounded history' : 'Disconnected / unavailable · retrying with backoff';
      render();
    } finally {
      busy=false;
      const pending=queued;queued=false;
      if(epoch!==generation && !paused && !document.hidden) void refresh(true);
      else if(hasMore || pending) wake(failures ? Math.min(30000,1000*2**Math.min(failures,5)) : hasMore && ++burst%8===0 ? 500 : 60);
    }
  }
  document.getElementById('telemetry-window').onchange=e=>{
    clearDetails();
    snapshot=null;lastSnapshot=0;gap=false;generation++;liveSince=Date.now()+1;lastPage=null;status.textContent=paused?'Updates paused':'Loading recorded activity';windowName=e.target.value;cursor=null;replay=null;records=[];seen.clear();hasMore=false;historicalLoaded=false;
    render(); if (!state.demo) refresh(true);
  };
  more.onclick=()=>refresh(true);
  pause.innerHTML=missionIcon('Pause');
  pause.onclick=()=>{paused=!paused;snapshot=null;lastSnapshot=0;generation++;liveSince=Date.now()+1;lastPage=null;pause.innerHTML=missionIcon(paused?'Play':'Pause');pause.title=paused?'Resume event updates':'Pause event updates';pause.setAttribute('aria-label',pause.title);pause.setAttribute('aria-pressed',String(paused));status.textContent=paused?'Updates paused': 'Reconnecting';render();if(!paused) refresh(true);};
  rows.addEventListener('click',e=>{
    const id=e.target.closest('[data-telemetry-event]')?.dataset.telemetryEvent;
    const record=records.find(r=>r.id===id);if(!record)return;
    const inspector=document.getElementById('telemetry-inspector');
    clearDetails();
    const options=document.createElement("div");
    options.className="follow-options";
    if(!state.demo&&!truth.eventIssue(record)){
      for(const kind of ["task","agent","object"]){
        const value=record[kind+"_id"];
        if(value)options.insertAdjacentHTML("beforeend",`<button class="secondary" data-follow="${kind}:${esc(value)}">Follow ${kind==="object"?"evidence":kind}</button>`);
      }
    }
    inspector.prepend(options);
    inspector.hidden=false;inspector.open=true;inspector.querySelector('pre').textContent=JSON.stringify(record,null,2);
    inspector.scrollIntoView({block:"center"});
  });
  document.addEventListener('institution.changed',()=>{if(!failures) wake();});
  document.addEventListener('institution.transport',e=>{
    const previous=transport;
    transport=e.detail;
    if(transport==='reset') {
      generation++;liveSince=Date.now()+1;lastPage=null;replay=null;cursor=null;historicalLoaded=false;gap=true;
      clearDetails();records=[];snapshot=null;hasMore=false;
      if(!paused) status.textContent='Replay reset required · reloading bounded history';
      if(!paused && !document.hidden) void refresh(true);
    } else if (previous!==transport && transport==='connected') wake();
    render();
  });
  document.addEventListener('visibilitychange',()=>{
    liveSince=Date.now()+1;
    snapshot=null;lastSnapshot=0;
    window.dispatchEvent(new Event('institution.agents'));
    if(document.hidden) {generation++;clearTimeout(scheduled);scheduled=null;}
    else if(windowName==='live') wake(0);
    else if(!historicalLoaded) void refresh(true);
  });
  setInterval(()=>{
    if (!document.hidden && !paused && !state.demo && scheduled===null) void refresh();
  },500);
  setInterval(()=>{if(!document.hidden && !state.demo)render();},5000);
  document.addEventListener("click",async event=>{
    const target=event.target.closest("[data-follow]");
    if(!target)return;
    if(state.demo)return toast("Follow requires a connected control plane.");
    const id=target.dataset.follow;
    try{
      const module=await import("./follow.js");
      module.start(id);
    }catch{toast("Follow workspace unavailable.");}
  });
  window.InstitutionTelemetry={journalRow,loopState,agentState,knowledgeState,refresh,latencySamples:()=>samples.slice()};
  if (state.demo) {
    // Fixed data and clock. No requests and no writes to institutional records.
    const time='2026-12-11T00:00:00+00:00';
    snapshot={observed_at:time,tasks:[],agents:[],synthetic:true};
    records=[{schema_version:version,id:'demo:retrieval:1',kind:'knowledge.retrieved',occurred_at:time,observed_at:time,source:'isolated-demo',source_event_id:'1',producer:'deterministic-fixture',project:'demonstration',access_class:'synthetic',fact_class:'synthetic',task_id:null,object_id:null,correlation_id:'demo:episode:1',causation_id:null,provenance:[],details:{},synthetic:true}];
    status.textContent='SYNTHETIC DEMONSTRATION · no live institutional events';render();
  } else refresh(true);
})();
