/* Shared motion controller: snapshot transitions, not fabricated activity. */
(() => {
  const S = window.InstitutionState, esc = escapeHtml;
  let snapshot = null, disconnected = false, events = [], tickerPaused = false;
  let presentation = false, lastRotation = 0, rotation = 0;
  let intensity = 'normal';
  try { intensity = localStorage.getItem('institution-motion') || 'normal'; } catch (_) {}
  if (!['normal','subtle','quiet'].includes(intensity)) intensity = 'normal';
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let paused = false;
  let knowledgeCursor = null, knowledgeBusy = false, knowledgeEvents = [], knowledgeSeen = new Set();
  const observationStarted = Date.now();
  let replayCursor = null, lastReplay = Date.now();
  let lastKnowledgeGraphRefresh = 0;
  const knowledgeLabels = {'evidence.retrieved':'Retrieved evidence', 'context.prepared':'Prepared context', 'knowledge.published':'Published knowledge', 'relationship.traversed':'Graph path returned', 'relationship.published':'Published relationship'};
  function renderKnowledge() {
    const html = knowledgeEvents.slice(0,12).map(e=>`<button class="institution-event" data-knowledge-object="${esc(e.object_id)}"><time>${esc(formatDate(e.occurred_at))}</time><span><strong>${esc(knowledgeLabels[e.kind] || 'Evidence event')}</strong> · ${esc(e.object_type)} · ${esc(e.object_id.slice(0,8))}${e.channels.length ? ` · ${esc(e.channels.join(', '))}` : ''}</span><b>${Date.now()-Date.parse(e.occurred_at)>30000 ? 'Recorded' : 'Recent'}</b></button>`).join('');
    document.getElementById('knowledge-activity-events').innerHTML = html || '<p class="muted">No canonical evidence events in this replay window.</p>';
  }
  async function pollKnowledge() {
    if (knowledgeBusy || state.demo || document.hidden || !['command','swarm','knowledge'].includes(state.activeView)) return;
    knowledgeBusy = true;
    try {
      if (replayCursor && Date.now()-lastReplay >= 60000) {
        knowledgeCursor = replayCursor; lastReplay = Date.now();
        knowledgeEvents=[]; renderKnowledge();
      }
      const page = await request(`/api/knowledge/activity${knowledgeCursor ? `?cursor=${encodeURIComponent(knowledgeCursor)}` : ''}`);
      if (page.schema_version !== 'knowledge-activity-v1' || !Array.isArray(page.items)) throw new Error('Unsupported activity projection');
      const freshEvents = page.items.filter(e=>!knowledgeSeen.has(e.id) && Date.parse(e.occurred_at)>=observationStarted && S.fresh(e.occurred_at,Date.now(),30));
      if (state.activeView === 'knowledge' && state.graphScope === 'canonical' &&
          freshEvents.some(e=>['knowledge.published','relationship.published'].includes(e.kind)) &&
          Date.now()-lastKnowledgeGraphRefresh>30000) {
        lastKnowledgeGraphRefresh=Date.now();
        // Read the existing projection only. Publication never authorizes a rebuild.
        await loadGraph();
      }
      for (const event of page.items) {
        const duplicate = knowledgeSeen.has(event.id);
        knowledgeSeen.add(event.id);
        if (!knowledgeEvents.some(e=>e.id===event.id)) knowledgeEvents.unshift(event);
        const at = Date.parse(event.occurred_at), age = Date.now()-at;
        if (!duplicate && !page.has_more && S.fresh(page.observed_at,Date.now(),30) &&
            at >= observationStarted && age >= 0 && age <= 30000 && state.graphScope === 'canonical') {
          pulse(`[data-graph-node="${CSS.escape(event.object_id)}"]`,'institution-graph-event');
          if (event.kind === 'relationship.published' && event.edge_id) pulse(`[data-graph-edge="${CSS.escape(event.edge_id)}"]`,'institution-graph-event');
          if (event.agent_id) pulse(`[data-institution-agent="${CSS.escape(event.agent_id)}"], .agent-card[data-agent-id="${CSS.escape(event.agent_id)}"], [data-workspace="${CSS.escape(event.agent_id)}"] .agent-observation`);
        }
      }
      knowledgeEvents = knowledgeEvents.slice(0,100);
      if (knowledgeSeen.size > 1000) knowledgeSeen = new Set(knowledgeEvents.map(e=>e.id));
      knowledgeCursor = page.next_cursor;
      replayCursor = page.has_more ? null : page.replay_cursor;
      document.getElementById('knowledge-activity-status').textContent = page.has_more ? 'Replaying recorded events' : `Observed ${formatDate(page.observed_at)}`;
      renderKnowledge();
    } catch (_) {
      // Do not retain potentially inaccessible event metadata after an authorization failure.
      knowledgeEvents=[]; knowledgeSeen.clear(); knowledgeCursor=null; renderKnowledge();
      document.getElementById('knowledge-activity-status').textContent='Evidence activity unavailable';
    } finally {knowledgeBusy=false;}
  }
  function enabled() { return !paused && intensity !== 'quiet' && !reduced.matches && !document.hidden; }
  function applyMotion() {
    document.body.dataset.motion = enabled() ? intensity : 'quiet';
    document.body.classList.toggle('institution-motion-paused', !enabled());
    document.body.classList.toggle('institution-ticker-paused', tickerPaused || !enabled());
    if (!enabled()) document.querySelectorAll('.presentation-focus').forEach(n=>n.classList.remove('presentation-focus'));
    document.querySelectorAll('[data-motion-pause]').forEach(b => {
      b.innerHTML = missionIcon(paused ? 'Play' : 'Pause');
      b.setAttribute('aria-label', paused ? 'Resume motion' : 'Pause motion');
      b.title = paused ? 'Resume motion' : 'Pause motion'; b.setAttribute('aria-pressed', String(paused));
    });
  }
  function pulse(selector, kind = 'institution-event-pulse') {
    if (!enabled()) return;
    [...document.querySelectorAll(selector)].slice(0,3).forEach(el => {
      if (!el.getClientRects().length) return;
      const bounds = el.getBoundingClientRect();
      if (bounds.bottom <= 0 || bounds.top >= innerHeight || bounds.right <= 0 || bounds.left >= innerWidth) return;
      el.classList.remove(kind); void el.offsetWidth; el.classList.add(kind);
      el.addEventListener('animationend', () => el.classList.remove(kind), {once:true});
    });
  }
  function graphControls() {
    const motion = document.querySelector('[data-graph-motion]');
    if (motion) {motion.setAttribute('aria-pressed',String(presentation));motion.innerHTML=missionIcon(presentation?'Pause':'Play');}
    const label = document.querySelector('.graph-motion-label');
    if (label) label.hidden=!presentation;
    const full = document.querySelector('[data-graph-fullscreen]');
    if (full) {full.innerHTML=missionIcon(document.fullscreenElement?'Minimize':'Maximize');full.title=document.fullscreenElement?'Exit fullscreen':'Expand knowledge graph';full.setAttribute('aria-label',full.title);}
  }
  function row(r) {
    const t = r.task;
    return `<button class="institution-agent state-${r.status}" data-institution-agent="${esc(r.agent.id)}" title="Open verified agent profile">
      <span class="institution-light ${r.heartbeat ? 'verified-heartbeat' : ''}" aria-hidden="true"></span>
      <span class="institution-agent-copy"><strong>${esc(agentDisplayName(r.agent))}</strong><small>${esc(t?.title || r.agent.role || 'Role unreported')}</small><span class="institution-stage">${esc(t?.execution_observation?.state || (t ? t.status : 'No current assignment in snapshot'))}</span><span class="institution-stage">Heartbeat ${esc(formatDate(r.agent.last_heartbeat_at))}</span></span>
      <span class="institution-state">${esc(r.status)}</span></button>`;
  }
  function render() {
    if (!snapshot) return;
    const focus = document.activeElement?.dataset.institutionAgent;
    const taskFocus = document.activeElement?.dataset.institutionTask;
    const scrolls = [...document.querySelectorAll('.institution-agent-list')].map(el => el.scrollTop);
    const p = S.project(snapshot, Date.now(), disconnected);
    const researchRunning = p.rows.some(row => row.status === 'active' &&
      row.task?.task_type === 'alpha_research_execution');
    document.getElementById('autonomy-hero').classList.toggle('has-verified-work', researchRunning);
    const summary = document.getElementById('institution-summary');
    summary.innerHTML = S.organizations.map(org => {
      const rows = p.rows.filter(r => r.organization === org), active = rows.filter(r => r.status === 'active').length;
      return `<button class="institution-summary-item ${active ? 'has-verified-work' : ''}" data-organization="${org}"><span class="institution-summary-label">${org}</span><strong>${active}<small> working</small></strong><span>${rows.length} registered · ${rows.filter(r => r.heartbeat).length} current heartbeats</span></button>`;
    }).join('');
    document.getElementById('institution-freshness').textContent = `${state.demo ? 'DEMONSTRATION · ' : ''}${p.stale ? 'Telemetry stale or unavailable' : 'Current snapshot'} · ${p.observedAt ? formatDate(p.observedAt) : 'Observation time unknown'}`;
    const total = document.getElementById('institution-totals');
    const previousCount = total.querySelector('[data-active-total]')?.textContent;
    total.innerHTML = `<div><strong data-active-total>${p.active}</strong><span>Verified working</span></div><div><strong>${p.rows.filter(r => ['blocked','failed','stale'].includes(r.status)).length}</strong><span>Needs attention</span></div><div><strong>${p.rows.filter(r => r.heartbeat).length}</strong><span>Current heartbeats</span></div><div><strong>${p.retired}</strong><span>Retired / disabled</span></div><p>Loaded snapshot: ${p.tasks.length} tasks. Registration is not deployment or execution.</p>`;
    if (previousCount != null && previousCount !== String(p.active)) pulse('[data-active-total]', 'institution-count-change');
    const query = document.getElementById('institution-search').value.toLowerCase();
    const status = document.getElementById('institution-status').value;
    const organizations = [...S.organizations, ...(p.rows.some(r => r.organization === 'Unmapped') ? ['Unmapped'] : [])];
    document.getElementById('institution-organizations').innerHTML = organizations.map(org => {
      const all = p.rows.filter(r => r.organization === org);
      const rows = all.filter(r => (!status || r.status === status) && `${agentDisplayName(r.agent)} ${r.agent.role} ${r.task?.title || ''}`.toLowerCase().includes(query))
        .sort((a,b) => (a.status === 'active' ? -1 : 1) - (b.status === 'active' ? -1 : 1));
      return `<section class="institution-organization" data-org-panel="${org}"><header><span class="section-kicker">${org === 'Knowledge' ? 'Research Intelligence' : org === 'Research' ? 'Questions / Bulletproof BT' : 'Hermes'}</span><h2>${org}</h2><span>${rows.length} visible</span></header><div class="institution-agent-list">${rows.map(row).join('') || '<p class="muted">No matching registered agents in this snapshot.</p>'}</div><footer>Capability-derived grouping · not reporting authority</footer></section>`;
    }).join('');
    document.querySelectorAll('.institution-agent-list').forEach((el,i) => {el.scrollTop=scrolls[i] || 0;});
    if (focus) document.querySelector(`[data-institution-agent="${CSS.escape(focus)}"]`)?.focus({preventScroll:true});
    document.getElementById('institution-operations').innerHTML = (snapshot.operations || []).slice(0,12).map(op => {
      const status = disconnected ? 'disconnected' : S.unavailable(snapshot,Date.now(),['operations']) ? 'stale' : S.operationState(op);
      const measured = op.progress_mode === 'determinate' && Number.isFinite(op.progress_current) && Number.isFinite(op.progress_total) && op.progress_total > 0;
      const pct = measured ? Math.max(0,Math.min(100,op.progress_current/op.progress_total*100)) : null;
      return `<div class="institution-operation state-${status}" data-operation-id="${esc(op.id)}"><div><span class="section-kicker">${esc(op.kind)}</span><strong>${esc(op.title || op.operation_key)}</strong><span>${esc(op.phase || 'Stage unreported')} · ${esc(status)}</span></div>${measured ? `<progress max="100" value="${pct}" aria-label="${esc(op.title)} measured progress"></progress><small>${esc(op.progress_current)} / ${esc(op.progress_total)} ${esc(op.progress_unit || '')}</small>` : '<small>Progress not measured</small>'}${op.error_summary ? `<p>${esc(op.error_summary)}</p>` : ''}</div>`;
    }).join('') || '<p class="muted">No operations in the current snapshot.</p>';
    const tasks = new Map(p.tasks.map(t => [String(t.id), t]));
    const edges = p.tasks.filter(t => t.parent_task_id && tasks.has(String(t.parent_task_id))).slice(0,20);
    document.getElementById('institution-handoffs').innerHTML = edges.length ? edges.map(t => {
      const parent = tasks.get(String(t.parent_task_id));
      return `<div class="institution-handoff" data-handoff-task="${esc(t.id)}"><button data-institution-task="${esc(parent.id)}">${esc(parent.title || parent.task_number)}</button><span class="institution-direction" aria-label="Recorded parent to child">→</span><button data-institution-task="${esc(t.id)}">${esc(t.title || t.task_number)}</button><span class="institution-state">${esc(S.taskState(t,Date.now()))}</span></div>`;
    }).join('') : '<p class="muted">No explicit parent-to-child task links in this loaded snapshot.</p>';
    renderEvents();
    if (taskFocus) document.querySelector(`#swarm [data-institution-task="${CSS.escape(taskFocus)}"]`)?.focus({preventScroll:true});
    applyMotion();
  }
  function renderEvents() {
    const eventRows = events.slice(0,12).map(e => `<button class="institution-event" data-institution-task="${esc(e.taskId)}"><time>${esc(formatDate(e.at))}</time><span>${esc(e.title)}</span><b class="state-${e.status}">${esc(e.status)}</b></button>`).join('');
    document.getElementById('institution-events').innerHTML = eventRows || '<p class="muted">No recorded task changes in this window.</p>';
    const ticker = document.getElementById('institution-ticker');
    const tickerKey = events.slice(0,8).map(e=>e.id).join('|');
    if (ticker.dataset.key !== tickerKey || !ticker.firstChild) {
      ticker.dataset.key = tickerKey;
      ticker.innerHTML = `<div class="institution-ticker-track">${events.slice(0,8).map(e => `<span>${esc(e.title)} <b>${esc(e.status)}</b></span>`).join('') || '<span>Awaiting recorded changes · no activity is simulated</span>'}</div>`;
    }
  }
  function observe(next) {
    const oldOperations = new Map((snapshot?.operations || []).map(o=>[o.id,o]));
    const operationChanges = !disconnected && !S.unavailable(next,Date.now(),['operations']) ? (next.operations || []).filter(o=>oldOperations.has(o.id) && (oldOperations.get(o.id).state!==o.state || oldOperations.get(o.id).phase!==o.phase)) : [];
    snapshot = next; disconnected = false;
    render();
    operationChanges.slice(0,3).forEach(op=>pulse(`[data-operation-id="${CSS.escape(op.id)}"]`));
  }
  document.addEventListener('institution.timeline', ({detail}) => {
    events = detail.records.filter(e => e.source === 'tasks' && e.kind !== 'agent.task.heartbeat')
      .map(e => ({id:e.id, taskId:e.task_id, at:e.occurred_at,
        title: e.task_id.slice(0,8), status:humanize(e.kind.split('.').at(-1))}));
    renderEvents();
  });
  document.getElementById('institution-motion-controls').innerHTML = `<label class="motion-selector">Motion <select id="institution-intensity"><option value="normal">Standard</option><option value="subtle">Subtle</option><option value="quiet">Quiet</option></select></label><button class="icon-button" data-motion-pause title="Pause motion" aria-label="Pause motion"></button>`;
  document.getElementById('institution-intensity').value = intensity;
  document.getElementById('institution-intensity').onchange = e => { intensity=e.target.value; try {localStorage.setItem('institution-motion',intensity);} catch (_) {} applyMotion(); };
  document.getElementById('institution-search').oninput = render;
  document.getElementById('institution-status').onchange = render;
  const tickerButton = document.getElementById('institution-ticker-pause');
  tickerButton.innerHTML = missionIcon('Pause');
  tickerButton.onclick = () => {tickerPaused=!tickerPaused; tickerButton.innerHTML=missionIcon(tickerPaused?'Play':'Pause'); tickerButton.setAttribute('aria-label',tickerPaused?'Resume ticker':'Pause ticker'); tickerButton.title=tickerPaused?'Resume ticker':'Pause ticker'; applyMotion();};
  document.addEventListener('click', async e => {
    const target = e.target.closest('button'); if (!target) return;
    if (target.hasAttribute('data-motion-pause')) {paused=!paused;applyMotion();}
    if (target.dataset.organization) {navigate('swarm');document.querySelector(`[data-org-panel="${target.dataset.organization}"]`)?.scrollIntoView({block:'nearest'});}
    if (target.dataset.institutionAgent) openAgent(target.dataset.institutionAgent);
    if (target.dataset.institutionTask) openTask(target.dataset.institutionTask);
    if (target.dataset.knowledgeObject) {
      navigate('knowledge'); setResearchMode('explore');
      await queryGraphRoot(target.dataset.knowledgeObject);
    }
    if (target.hasAttribute('data-graph-fullscreen')) {
      const graph = document.getElementById('graph');
      try { if (document.fullscreenElement) await document.exitFullscreen(); else await graph.requestFullscreen(); }
      catch (_) { toast('Fullscreen is unavailable in this browser. Use the graph Present control.'); }
    }
    if (target.hasAttribute('data-graph-motion')) {
      presentation=!presentation;
      graphControls();
      if (!presentation) document.querySelectorAll('.presentation-focus').forEach(n=>n.classList.remove('presentation-focus'));
      document.getElementById('graph').classList.toggle('presentation-motion',presentation);
    }
  });
  document.addEventListener('fullscreenchange', () => {
    const button = document.querySelector('[data-graph-fullscreen]');
    if (button) {button.innerHTML=missionIcon(document.fullscreenElement?'Minimize':'Maximize');button.title=document.fullscreenElement?'Exit fullscreen':'Expand knowledge graph';button.setAttribute('aria-label',button.title);}
  });
  reduced.addEventListener('change',applyMotion);
  document.addEventListener('visibilitychange', () => {applyMotion();if (!document.hidden) render();});
  // One slow clock for freshness and explicitly labeled presentation focus; no perpetual force simulation.
  setInterval(() => {
    if (document.hidden) return;
    if (!window.InstitutionTelemetry) pollKnowledge();
    if (snapshot) render();
    if (presentation && enabled() && state.activeView === 'knowledge' && Date.now()-lastRotation>10000) {
      const nodes=[...document.querySelectorAll('.graph-node-svg')];
      nodes.forEach(n=>n.classList.remove('presentation-focus'));
      if (nodes.length) {
        const node = nodes[rotation++ % nodes.length];
        node.classList.add('presentation-focus');
        pulse(`[data-edge-source="${CSS.escape(node.dataset.graphNode)}"]`,'institution-graph-event');
      }
      lastRotation=Date.now();
    }
  }, 10000);
  window.InstitutionMotion = {enabled, observe, disconnect(){disconnected=true;render();}, render, graphControls, refreshKnowledge:pollKnowledge,
    recorded(items) {
      items.filter(event => event.kind !== 'agent.task.heartbeat').slice(0,3).forEach(event => {
        if (state.graphScope === 'canonical' && event.object_id) pulse(`[data-graph-node="${CSS.escape(event.object_id)}"]`, 'institution-graph-event');
        if (state.graphScope === 'canonical' && ['knowledge.relationship.created','knowledge.contradiction.recorded'].includes(event.kind) && event.details?.edge_id) pulse(`[data-graph-edge="${CSS.escape(event.details.edge_id)}"]`, 'institution-graph-event');
        if (event.agent_id) pulse(`[data-institution-agent="${CSS.escape(event.agent_id)}"], .agent-card[data-agent-id="${CSS.escape(event.agent_id)}"], [data-workspace="${CSS.escape(event.agent_id)}"] .agent-observation`);
        if (event.kind.startsWith('experiment.')) pulse('#active-execution');
      });
    }
  };
  if (state.dashboard) observe(state.dashboard);
  if (state.demo) document.getElementById('knowledge-activity-status').textContent='Demonstration mode · canonical events disabled';
  // The unified telemetry controller owns live polling; the legacy reader remains callable for compatibility.
  applyMotion();
})();
