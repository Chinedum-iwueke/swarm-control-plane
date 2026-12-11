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
    return states.some(s=>['stale','unavailable','unknown'].includes(s));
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
    if (!previous || unavailable(snapshot,now)) return [];
    const old = new Map((previous.tasks || []).map(t => [String(t.id),t]));
    return (snapshot.tasks || []).filter(t => old.has(String(t.id)) && old.get(String(t.id)).status !== t.status)
      .map(t => ({id: `${t.id}:${t.status}:${t.updated_at || snapshot.provenance.generated_at}`,
        taskId: String(t.id), agentId: t.assigned_agent_id, title: t.title || t.task_number || 'Task',
        status: taskState(t, now), at: t.updated_at || snapshot.provenance.generated_at,
        parentId: t.parent_task_id || null,
        // Only explicit references may illuminate graph context.
        references: Array.isArray(t.knowledge_references) ? t.knowledge_references.filter(x => typeof x === 'string').slice(0,50) : [],
        type: t.task_type || 'unknown'})).slice(0,30);
  }
  function operationState(operation, now = Date.now()) {
    if (['running','active'].includes(operation.state)) return fresh(operation.heartbeat_at,now,90) ? 'active' : 'stale';
    return ({succeeded:'completed',completed:'completed',failed:'failed',blocked:'blocked',queued:'queued',waiting_approval:'waiting',cancelled:'cancelled'})[operation.state] || 'unknown';
  }
  root.InstitutionState = {organizations, organization, fresh, taskState, project, transitions, operationState, unavailable};
})(typeof window === 'undefined' ? globalThis : window);
