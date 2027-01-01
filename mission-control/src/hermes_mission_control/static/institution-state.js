/* Read-only projections. Organizational mapping is a capability-derived view,
   never an authority grant or an inferred reporting hierarchy. */
(function (root) {
  const organizations = ['Research', 'Engineering', 'Knowledge', 'Governance', 'Production'];
  const rules = [
    ['Governance', ['alpha-strategy-review-strategy_spec', 'alpha-strategy-review-causality_leakage', 'alpha-strategy-review-method_adjudication', 'founder-intake']],
    ['Research', ['alpha-method-design', 'research-proposal', 'candidate-ranking', 'data-representation', 'alpha-research-execution']],
    ['Knowledge', ['research-memory-sync', 'operational-memory', 'knowledge-retrieval', 'research-ingestion']],
    ['Engineering', ['alpha-strategy-engineering', 'alpha-data-admission', 'deployment-architecture', 'infrastructure-observation', 'fleet-observation', 'testing']],
    ['Research', ['research-audit', 'research-experiment']],
    ['Production', ['venue-execution', 'order-execution', 'execution-reconciliation']],
  ];
  function organization(agent) {
    if (organizations.includes(agent.organization)) return agent.organization;
    return rules.find(([, caps]) => caps.some(c => (agent.capabilities || []).includes(c)))?.[0] || 'Unmapped';
  }
  function fresh(value, now, seconds) {
    const age = now - Date.parse(value);
    return Number.isFinite(age) && age >= 0 && age <= seconds * 1000;
  }
  function unavailable(snapshot, now, keys = ['agents','tasks']) {
    if (!fresh(snapshot.provenance?.generated_at,now,90)) return true;
    const sources = snapshot.provenance?.sources;
    // A stale unrelated feed must not erase verified activity in a current feed.
    const states = sources ? keys.map(key=>sources[key]?.freshness || 'unknown') : [snapshot.provenance?.freshness];
    return states.some(s => s !== 'current');
  }
  function taskState(task, now) {
    const status = task.status;
    if (['running', 'leased', 'in_progress'].includes(status)) {
      const o = task.execution_observation || {};
      if (['authority_expired','blocked'].includes(o.state)) return 'blocked';
      if (['stalled', 'stale', 'lease_expired'].includes(o.state)) return 'stale';
      if (!['running', 'awaiting_start'].includes(o.state)) return 'unknown';
      if (!fresh(o.execution_heartbeat_at, now, 180) || !fresh(o.observed_at, now, 180)
          || !(Date.parse(o.lease_expires_at) > now)) return 'stale';
      return o.state === 'running' ? 'active' : 'waiting';
    }
    return ({succeeded:'completed', failed:'failed', queued:'queued', pending_approval:'waiting',
      blocked:'blocked', cancelled:'cancelled', deferred:'blocked'})[status] || 'unknown';
  }
  function project(snapshot, now = Date.now(), disconnected = false) {
    const agents = snapshot.agents || [], tasks = snapshot.tasks || [];
    const stale = disconnected || unavailable(snapshot,now);
    const rows = agents.filter(a => a.is_enabled !== false && a.enabled !== false && a.status !== 'revoked').map(agent => {
      const assigned = tasks.filter(t => String(t.assigned_agent_id) === String(agent.id));
      const priority = ['running','in_progress','leased','blocked','deferred','pending_approval','queued'];
      const task = assigned.filter(t => priority.includes(t.status)).sort((a,b) => priority.indexOf(a.status)-priority.indexOf(b.status))[0];
      let status = task ? taskState(task, now) : 'idle';
      if (!fresh(agent.last_heartbeat_at, now, 90)) status = agent.last_heartbeat_at ? 'stale' : 'unknown';
      if (agent.presence === 'offline') status = 'disconnected';
      if (stale) status = disconnected ? 'disconnected' : 'stale';
      return {agent, task, status, organization: organization(agent),
        heartbeat: !stale && fresh(agent.last_heartbeat_at, now, 90)};
    });
    return {rows, stale, active: rows.filter(r => r.status === 'active').length,
      retired: agents.length - rows.length, tasks, observedAt: snapshot.provenance?.generated_at};
  }
  function transitions(previous, snapshot, now = Date.now()) {
    if (!previous || unavailable(previous,now) || unavailable(snapshot,now)) return [];
    const old = new Map((previous.tasks || []).map(t => [String(t.id),t]));
    return (snapshot.tasks || []).filter(t => old.has(String(t.id)) && old.get(String(t.id)).status !== t.status)
      .map(t => ({id: `${t.id}:${t.status}:${t.updated_at || snapshot.provenance.generated_at}`,
        taskId: String(t.id), agentId: t.assigned_agent_id, title: t.title || t.task_number || 'Task',
        status: taskState(t, now), recordedAt: t.updated_at, at: t.updated_at || snapshot.provenance.generated_at,
        parentId: t.parent_task_id || null,
        // Only explicit references may illuminate graph context.
        references: Array.isArray(t.knowledge_references) ? t.knowledge_references.filter(x => typeof x === 'string').slice(0,50) : [],
        type: t.task_type || 'unknown'})).slice(0,30);
  }
  function operationState(operation, now = Date.now()) {
    if (['running','active'].includes(operation.state)) return fresh(operation.heartbeat_at,now,90) ? 'active' : 'stale';
    return ({succeeded:'completed',completed:'completed',failed:'failed',blocked:'blocked',queued:'queued',waiting_approval:'waiting',cancelled:'cancelled'})[operation.state] || 'unknown';
  }
  // MC-ALIVE-001. Keep in sync with mission_control_telemetry.py. Unknown facts
  // remain inspectable records but cannot drive ambient motion.
  const kinds = {
    tasks: ['task.created', 'agent.task.assigned', 'agent.task.released', 'agent.task.started', 'agent.task.heartbeat',
      'agent.task.completed', 'agent.task.failed', 'task.cancelled', 'task.authority_denied',
      'task.authority_expired', 'task.capacity_deferred', 'task.lease_expired', 'task.requeued',
      'task.resumed', 'review.requested', 'experiment.completed', 'experiment.failed'],
    knowledge: ['knowledge.relationship.traversed', 'knowledge.retrieved', 'knowledge.context.prepared', 'knowledge.relationship.created',
      'evidence.published', 'knowledge.source.registered', 'knowledge.claim.published',
      'research.hypothesis.registered', 'research.question.published', 'knowledge.belief.published',
      'governance.decision.published', 'knowledge.contradiction.recorded'],
    approvals: ['governance.approval.requested', 'governance.approval.recorded'],
    health: ['system.alert.routing', 'system.health.changed'],
  };
  for (const entries of Object.values(kinds)) Object.freeze(entries);
  Object.freeze(kinds);
  const version = 'mission-control-telemetry-v1';
  function eventIssue(e) {
    if (e?.schema_version !== version || e.synthetic !== false || e.fact_class !== 'recorded_event') return 'unverified';
    if (!Object.hasOwn(kinds,e.source) || !kinds[e.source].includes(e.kind)) return 'unmapped';
    if (!e.source_event_id || e.id !== e.source + ':' + e.source_event_id ||
        !Array.isArray(e.provenance) || !e.provenance.some(p => p?.source === e.source && p.record_id === e.source_event_id)) return 'unbound';
    if (!Number.isFinite(Date.parse(e.occurred_at)) || !(Date.parse(e.occurred_at) <= Date.parse(e.observed_at))) return 'clock';
    if ((e.source === 'tasks' || e.source === 'approvals') && !e.task_id) return 'missing_task';
    if (e.source === 'knowledge' && !e.object_id) return 'missing_object';
    if (e.kind === 'knowledge.relationship.traversed') {
      const d=e.details;
      if (!d?.edge_id || !d.target_id || !e.correlation_id ||
          !['incoming','outgoing'].includes(d.direction) || !Number.isInteger(d.step) || d.step<1 || d.step>5 ||
          ![d.content_digest,d.target_digest,d.edge_digest].every(v=>/^[a-f0-9]{64}$/.test(v))) return 'unbound_path';
    }
    if (e.kind === 'knowledge.relationship.created' && (!e.details?.edge_id || !e.details?.target_id)) return 'missing_edge';
    if (e.kind.startsWith('experiment.') && !/^[a-f0-9]{64}$/.test(e.details?.receipt_digest)) return 'missing_receipt';
    return null;
  }
  function eventMotion(e, page, since, now) {
    return page?.schema_version === version && page.synthetic === false && page.window === 'live' &&
      page.retention_gap === false && page.sources?.[e?.source]?.state === 'current' &&
      !eventIssue(e) && fresh(page.observed_at,now,30) && fresh(e.observed_at,now,30) &&
      Date.parse(e.occurred_at) >= since && fresh(e.occurred_at,now,30);
  }
  function pageState(page, now) {
    if (!page) return 'unavailable';
    if (page.retention_gap) return 'gap';
    if (page.window !== 'live') return 'history';
    if (!fresh(page.observed_at,now,30)) return 'stale';
    const states = Object.keys(kinds).map(key => page.sources?.[key]?.state);
    if (states.some(s => !['current','catching_up','not_authorized'].includes(s))) return 'degraded';
    if (states.every(s => s === 'not_authorized')) return 'restricted';
    if (page.has_more || states.includes('catching_up')) return 'catching_up';
    return 'current';
  }
  root.ActivityTruth = Object.freeze({version, kinds, eventIssue, eventMotion, pageState});
  root.InstitutionState = {organizations, organization, fresh, taskState, project, transitions, operationState, unavailable};
})(typeof window === 'undefined' ? globalThis : window);
