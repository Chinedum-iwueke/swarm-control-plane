/* Read-only durable replay. SSE is a wake-up, never an execution command. */
(() => {
  const version = 'mission-control-telemetry-v1', started = Date.now();
  const status = document.getElementById('knowledge-activity-status');
  const rows = document.getElementById('knowledge-activity-events');
  const observation = document.getElementById('telemetry-observation');
  const more = document.getElementById('telemetry-more');
  const pause = document.getElementById('telemetry-pause');
  let cursor = null, replay = null, snapshot = null, windowName = 'live';
  let records = [], seen = new Set(), busy = false, paused = false, generation = 0;
  let lastFetch = 0, lastReplay = Date.now(), failures = 0, transport = 'connecting';
  let lastSnapshot = 0, lastGraphRefresh = 0, hasMore = false, historicalLoaded = false;
  function render() {
    rows.innerHTML = records.slice(0,100).map(e => `<div class="institution-event"><time>${escapeHtml(formatDate(e.occurred_at))}</time><button data-telemetry-event="${escapeHtml(e.id)}">${escapeHtml(e.kind)}<small> ${escapeHtml((e.task_id || e.object_id || e.source_event_id).slice(0,8))}</small></button>${e.object_id ? `<button data-knowledge-object="${escapeHtml(e.object_id)}" title="Explore recorded evidence">Evidence</button>` : e.task_id ? `<button data-institution-task="${escapeHtml(e.task_id)}" title="Open authoritative task">Task</button>` : '<span>Recorded</span>'}</div>`).join('') || '<p class="muted">No visible recorded events in this page.</p>';
    more.hidden = !hasMore;
    const age = snapshot ? (Date.now()-Date.parse(snapshot.observed_at))/1000 : Infinity;
    observation.textContent = snapshot ? `${state.demo ? 'SYNTHETIC DEMONSTRATION · ' : ''}${age > 30 ? 'Stale' : 'Observed'} snapshot ${formatDate(snapshot.observed_at)} · ${snapshot.tasks.length}${snapshot.tasks_truncated ? '+' : ''} leased/running task records · ${snapshot.agents.length}${snapshot.agents_truncated ? '+' : ''} agent observations. Historical events do not establish current execution.` : 'Current-state observation unavailable.';
  }
  async function get(path) {
    const response = await fetch(path, {cache:'no-store', signal:AbortSignal.timeout(12000)});
    if (!response.ok) { const error = new Error('Telemetry unavailable'); error.status=response.status; throw error; }
    const result = await response.json();
    if (result.schema_version !== version || result.synthetic !== false) throw new Error('Unsupported projection');
    return result;
  }
  function accept(page, animate) {
    const fresh = [];
    for (const event of page.events) {
      const duplicate=seen.has(event.id);
      seen.add(event.id);
      if (!records.some(r=>r.id===event.id)) records.push(event);
      const at = Date.parse(event.occurred_at), age = Date.now()-at;
      if (!duplicate && animate && at >= started && age >= 0 && age < 30000) fresh.push(event);
    }
    records.sort((a,b)=>b.occurred_at.localeCompare(a.occurred_at) || b.id.localeCompare(a.id));
    records = records.slice(0,200);
    // Eviction never causes an old event to animate: occurrence-time eligibility is checked above.
    if (seen.size > 10000) seen = new Set([...seen].slice(-5000));
    if (fresh.length) window.InstitutionMotion?.recorded(fresh);
    if (fresh.some(e=>e.object_id && (e.kind.includes('published') || e.kind.includes('registered') || e.kind==='knowledge.relationship.created')) && state.activeView === 'knowledge' && state.graphScope === 'canonical' && Date.now()-lastGraphRefresh>30000) {
      lastGraphRefresh=Date.now();
      // Read the existing graph projection, never rebuild it from a UI event.
      Promise.resolve(loadGraph()).catch(()=>{});
    }
  }
  async function refresh(force=false) {
    if (state.demo || busy || paused || document.hidden || (windowName !== 'live' && historicalLoaded && !force)) return;
    if (snapshot?.synthetic || records.some(e=>e.synthetic)) {snapshot=null;records=[];seen.clear();cursor=null;replay=null;}
    const delay = Math.min(30000, 5000 * 2 ** Math.min(failures,3));
    if (!force && Date.now()-lastFetch<delay) return;
    busy=true; lastFetch=Date.now(); const epoch=generation;
    try {
      if (!snapshot || Date.now()-lastSnapshot>=15000) {
        const next = await get('/api/telemetry/snapshot');
        if (epoch!==generation) return;
        snapshot=next; lastSnapshot=Date.now();
      }
      if (windowName==='live' && !hasMore && replay && Date.now()-lastReplay>=60000) {
        cursor=replay; lastReplay=Date.now();records=[];
        document.getElementById('telemetry-inspector').hidden=true;
        document.querySelector('#telemetry-inspector pre').textContent='';
      }
      const page=await get(`/api/telemetry/events?window=${windowName}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
      if (epoch!==generation) return;
      accept(page, windowName==='live');
      cursor=page.next_cursor; hasMore=page.has_more; historicalLoaded=true;
      if (!hasMore) replay=page.replay_cursor;
      const degraded=Object.values(page.sources).some(s=>s.state==='degraded');
      failures=degraded ? failures+1 : 0;
      status.textContent=page.retention_gap ? 'Replay gap: older than seven-day window' : degraded ? 'Degraded: one or more sources unavailable' : hasMore ? 'Catching up: more recorded events available' : windowName!=='live' ? 'Historical replay · no activity animation' : `${transport==='connected' ? 'Live' : 'Polling fallback'} · observed ${formatDate(page.observed_at)}`;
      render();
    } catch(error) {
      if (epoch!==generation) return;
      failures++;
      if (error.status===409) {cursor=null;replay=null;snapshot=null;hasMore=false;historicalLoaded=false;}
      // Do not leave potentially revoked metadata in the ambient display.
      records=[];seen.clear();snapshot=null;
      const inspector=document.getElementById('telemetry-inspector');inspector.hidden=true;inspector.querySelector('pre').textContent='';
      render();
      status.textContent=error.status===409 ? 'Replay reset required · reloading bounded history' : 'Disconnected / unavailable · retrying with backoff';
    } finally {busy=false;}
  }
  document.getElementById('telemetry-window').onchange=e=>{
    generation++;windowName=e.target.value;cursor=null;replay=null;records=[];seen.clear();hasMore=false;historicalLoaded=false;
    render(); if (!state.demo) refresh(true);
  };
  more.onclick=()=>refresh(true);
  pause.innerHTML=missionIcon('Pause');
  pause.onclick=()=>{paused=!paused;pause.innerHTML=missionIcon(paused?'Play':'Pause');pause.title=paused?'Resume event updates':'Pause event updates';pause.setAttribute('aria-label',pause.title);pause.setAttribute('aria-pressed',String(paused));status.textContent=paused?'Updates paused': 'Reconnecting';if(!paused) refresh(true);};
  rows.addEventListener('click',e=>{
    const id=e.target.closest('[data-telemetry-event]')?.dataset.telemetryEvent;
    const record=records.find(r=>r.id===id);if(!record)return;
    const inspector=document.getElementById('telemetry-inspector');
    inspector.hidden=false;inspector.open=true;inspector.querySelector('pre').textContent=JSON.stringify(record,null,2);
  });
  document.addEventListener('institution.changed',()=>refresh());
  document.addEventListener('institution.transport',e=>{transport=e.detail;if(transport==='reset') {replay=null;cursor=null;historicalLoaded=false;}refresh();});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
  setInterval(()=>{render();refresh();},5000);
  window.InstitutionTelemetry={refresh};
  if (state.demo) {
    // Fixed data and clock. No requests and no writes to institutional records.
    const time='2026-12-11T00:00:00+00:00';
    snapshot={observed_at:time,tasks:[],agents:[],synthetic:true};
    records=[{schema_version:version,id:'demo:retrieval:1',kind:'knowledge.retrieved',occurred_at:time,observed_at:time,source:'isolated-demo',source_event_id:'1',producer:'deterministic-fixture',project:'demonstration',access_class:'synthetic',fact_class:'synthetic',task_id:null,object_id:null,correlation_id:'demo:episode:1',causation_id:null,provenance:[],details:{},synthetic:true}];
    status.textContent='SYNTHETIC DEMONSTRATION · no live institutional events';render();
  } else refresh(true);
})();
