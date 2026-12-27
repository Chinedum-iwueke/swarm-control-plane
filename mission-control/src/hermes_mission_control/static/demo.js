function loadDemoConversation() {
  const now = new Date().toISOString();
  const conversation = {
    id: "conversation-demo",
    short_id: "c7a32fb91e20",
    title: "BTC weekend liquidity research",
    project: "bulletproof_bt",
    status: "ready_for_review",
    revision: 4,
    specification_digest: "7dc489f42d1f0dfa45821c76bad2ae17473cad80534f32e2a1d4a8c31c64e9b6",
    current_specification: {
      summary: "Test whether weekend liquidity changes short-horizon momentum net of costs.",
      unresolved_fields: [],
      resolved_defaults: [{ field: "base_ref", value: "main", basis: "repository default" }],
    },
    messages: [
      { role: "founder", channel: "telegram", content: "Test whether BTC weekend liquidity changes short-horizon momentum after costs.", created_at: now },
      { role: "assistant", channel: "telegram", content: "I retained the hypothesis and selected bounded research defaults. The specification is ready for review.", created_at: now },
      { role: "founder", channel: "mission-control", content: "Use the conservative cost tier and retain every negative result.", created_at: now },
    ],
  };
  const task = { ...state.dashboard.tasks[0], conversation_revision: 4, created_at: now };
  const proposal = { ...state.dashboard.proposals[0], conversation_id: conversation.id, conversation_revision: 4 };
  const artifact = state.dashboard.artifacts?.[0];
  state.conversations = [conversation];
  state.activeConversationId = conversation.id;
  state.conversationWorkspace = {
    conversation,
    events: [{ event_type: "conversation_created", resulting_status: "collecting", revision: 1, created_at: now }],
    proposals: [proposal],
    tasks: [{ task, events: [{ event_type: "task_created", message: "Task created from reviewed founder specification.", created_at: now }] }],
    approvals: [],
    artifacts: artifact ? [artifact] : [],
  };
  renderConversations();
}

function demoWorkflowProjection() {
  const operations = state.dashboard?.operations || [];
  return {
    schema_version: "mission-control-workflow-projection-v1",
    items: operations.map((operation) => ({
      instance_id: `operation:${operation.id}`,
      instance_kind: "operation",
      workflow: { name: operation.kind, version: null },
      state: operation.state,
      stale: operation.state === "stalled",
      title: operation.title,
      project: operation.project,
      owner: { type: operation.owner_type, id: operation.owner_id },
      machine: operation.machine,
      stages: [{ name: operation.phase, state: operation.state }],
      current_leaf: ["running", "queued", "waiting_approval", "blocked", "stalled"].includes(operation.state) ? {
        kind: "operation", id: operation.id, state: operation.state, phase: operation.phase, heartbeat_at: operation.heartbeat_at,
      } : null,
      native_backtest: null,
      entry_evidence: { digest: operation.input_digest, source_event_ids: [] },
      exit_evidence: { digest: operation.record_digest, source_event_ids: [] },
      source_event_ids: [],
      blockers: operation.error_summary ? [operation.error_summary] : [],
      retries: { retryable: Boolean(operation.retryable), attempt: null, max_attempts: null },
      terminal_outcome: ["succeeded", "failed", "cancelled"].includes(operation.state) ? operation.state : null,
      updated_at: operation.updated_at || operation.heartbeat_at,
    })),
  };
}

function demoVenueEventHistory() {
  const base = Date.now() - 38_000;
  const digest = (character) => character.repeat(64);
  const evidence = (eventCharacter) => ({
    replay_id: "c2107e96-4c87-4ca0-a09e-d1bb244cf338",
    replay_path: "/v1/execution/replays/c2107e96-4c87-4ca0-a09e-d1bb244cf338",
    receipt_id: "db0bb60f-60f8-49ad-ac26-3a25ce34894f",
    receipt_path: "/v1/research/quantitative-receipts/db0bb60f-60f8-49ad-ac26-3a25ce34894f",
    receipt_digest: digest("d"), projection_digest: digest("b"), event_digest: digest(eventCharacter), raw_reference_digest: digest("a"),
  });
  const common = { venue: "bybit", environment: "demo", account_pseudonym: "bybit-demo-71f2", instrument_id: "bybit:linear:BTCUSDT", stream: "private-orders", correction_of: null, reconciliation_id: null };
  const make = (sequence, event_type, source_kind, payload, ids = {}) => ({
    ...common, event_id: `demo-event-${sequence}`, event_type, source_kind, payload, ...ids,
    exchange_time: new Date(base + sequence * 4_000).toISOString(), observed_time: new Date(base + sequence * 4_000 + 84 + sequence * 7).toISOString(), sequence, cursor: String(sequence), evidence: evidence(String(sequence)),
  });
  const allEvents = [
    make(1, "signal_decision", "decision", { decision_domain: "signal", verdict: "enter", symbol: "BTCUSDT" }, { correlation_id: "demo-trace-024", client_order_id: null, venue_order_id: null, execution_id: null }),
    make(2, "risk_decision", "decision", { decision_domain: "risk", verdict: "allow", bounded_notional: "5.00" }, { correlation_id: "demo-trace-024", client_order_id: null, venue_order_id: null, execution_id: null }),
    make(3, "oms_command", "intent", { action: "submit", side: "buy", quantity: "0.001" }, { correlation_id: "demo-trace-024", client_order_id: "mc-demo-024", venue_order_id: null, execution_id: null }),
    make(4, "venue_acknowledgement", "order", { status: "new", side: "buy", quantity: "0.001" }, { correlation_id: "demo-trace-024", client_order_id: "mc-demo-024", venue_order_id: "venue-8f210", execution_id: null }),
    make(5, "fill", "fill", { fill_status: "partial", side: "buy", quantity: "0.0004", price: "66420.5" }, { correlation_id: "demo-trace-024", client_order_id: "mc-demo-024", venue_order_id: "venue-8f210", execution_id: "exec-a31" }),
    make(6, "fill", "fill", { fill_status: "filled", side: "buy", quantity: "0.0006", price: "66421.0" }, { correlation_id: "demo-trace-024", client_order_id: "mc-demo-024", venue_order_id: "venue-8f210", execution_id: "exec-a32" }),
    make(7, "position", "position", { quantity: "0.001", entry_price: "66420.8" }, { correlation_id: "demo-trace-024", client_order_id: "mc-demo-024", venue_order_id: "venue-8f210", execution_id: null }),
    { ...make(8, "reconciliation", "reconciliation", { positions: { "bybit:linear:BTCUSDT": "0.001" }, cash: { USDT: "99.92" } }, { correlation_id: "demo-trace-024", client_order_id: "mc-demo-024", venue_order_id: "venue-8f210", execution_id: null }), reconciliation_id: "demo-recon-024" },
  ];
  const events = state.executionEnvironment === "all" || state.executionEnvironment === "demo" ? allEvents : [];
  return {
    schema_version: "mission-control-venue-event-history-v1", generated_at: new Date().toISOString(), environment: state.executionEnvironment === "all" ? null : state.executionEnvironment, venue: null, replay_id: null, events,
    counts: { events: events.length, replays: events.length ? 1 : 0, complete_replays: events.length ? 1 : 0, legacy_summary_only_replays: 0, duplicates_suppressed: 1 },
    replay_coverage: events.length ? [{ replay_id: evidence("1").replay_id, venue: "bybit", environment: "demo", account_pseudonym: common.account_pseudonym, coverage: "complete", event_count: allEvents.length, duplicates_suppressed: 1, source_receipt_digest: evidence("1").receipt_digest, reason: null }] : [],
    claim_boundary: "Demonstration-only immutable replay. No live capital or order authority.",
  };
}

function demoDashboard() {
  const now = new Date().toISOString();
  const task = {
    id: "4e2feecf-3dbc-4946-9bbf-1613ddf211ce",
    task_number: "M8-RESEARCH-20260730T125144329740Z",
    project: "bulletproof_bt",
    task_type: "research_experiment",
    title: "M8 synthetic momentum research pilot",
    objective: "Execute and independently audit one predeclared synthetic research hypothesis.",
    status: "succeeded",
    risk_level: 1,
    attempt_count: 1,
    max_attempts: 1,
    updated_at: now,
    input_contract: { repository: "bulletproof_bt", workflow: "research-experiment", base_ref: "main", hypothesis: "lagged-return-momentum", dataset: "synthetic-regime-v1", seed: 20260730 },
    result: {
      success: true,
      workflow: "research-experiment",
      base_commit: "10b8870ad5e80b6dab6e7362ad1d4033302266db",
      summary: {
        program_id: "M8-SYNTHETIC-MOMENTUM",
        hypothesis_id: "M8-H1-LAGGED-MOMENTUM",
        verdict: "accepted",
        production_eligible: false,
        audit_passed: true,
        evidence_sha256: "a68317817f2b39c760f1c4743050ad6a5d5719b51db543c5b0eb9983b4d398c8",
        out_of_sample: { annualized_sharpe: 6.24037808, maximum_drawdown: 0.02786945, trades: 121, observations: 420 },
      },
    },
  };
  return {
    health: { status: "ok" },
    tasks: [
      task,
      { id: "infra-1", task_number: "VM2-RESTART-20260730", project: "swarm-control-plane", task_type: "infrastructure_operation", title: "Approved controlled VM2 API restart", objective: "Restart only the control-plane API with pre/post checks.", status: "succeeded", risk_level: 3, attempt_count: 1, max_attempts: 1, updated_at: now, input_contract: { operation: "restart-control-plane-api" }, result: { success: true, workflow: "vm2-infrastructure" } },
      { id: "mission-1", task_number: "M9-PLANNER-001", project: "swarm-control-plane", task_type: "founder_request", title: "Design the next autonomous planning milestone", objective: "Prepare M9 for founder review.", status: "queued", risk_level: 0, attempt_count: 0, max_attempts: 1, updated_at: now, input_contract: { request_kind: "mission" }, result: {} },
      { id: "code-1", task_number: "M6-ENGINEERING-004", project: "swarm-control-plane", task_type: "engineering_mission", title: "Validate infrastructure evidence registration", objective: "Add bounded artifact evidence.", status: "succeeded", risk_level: 1, attempt_count: 1, max_attempts: 1, updated_at: now, input_contract: { workflow: "engineering-mission" }, result: { success: true, workflow: "engineering-mission", base_commit: "510883dcd35bdc81ebfe9ed3c2559ab47f042109" } },
      { id: "failed-1", task_number: "M8-RESEARCH-DISCOVERY", project: "bulletproof_bt", task_type: "research_experiment", title: "M8 validation-boundary discovery", objective: "Run the first supervised pilot.", status: "failed", risk_level: 1, attempt_count: 1, max_attempts: 1, updated_at: new Date(Date.now() - 3600000).toISOString(), input_contract: { workflow: "research-experiment" }, result: {} },
    ],
    agents: [
      { id: "agent-eng", slug: "vm1-developer-coder", display_name: "VM1 Engineering Worker", machine: "vm1-developer", role: "Restricted engineering", status: "online", is_enabled: true, risk_ceiling: 1, capabilities: ["git", "python", "testing", "backtesting"] },
      { id: "23c62000-1fad-48bb-8ce5-3f4cb26f3779", slug: "vm1-research-runner", display_name: "VM1 Research Runner", machine: "vm1-developer", role: "Restricted research", status: "online", is_enabled: true, risk_ceiling: 1, capabilities: ["git", "python", "backtesting", "research-audit"] },
      { id: "agent-infra", slug: "vm2-infrastructure-operator", display_name: "VM2 Infrastructure Operator", machine: "vm2-deployment", role: "Approved infrastructure runbooks", status: "online", is_enabled: true, risk_ceiling: 3, capabilities: ["infrastructure-observation", "service-health", "controlled-restart"] },
      { id: "agent-vps1", slug: "vps1-execution-fleet-observer", display_name: "VPS1 Execution Fleet Observer", machine: "vps1-execution", role: "Read-only venue-host observability", status: "online", is_enabled: true, risk_ceiling: 0, capabilities: ["fleet-observation", "resource-health", "service-health"] },
      { id: "agent-mac", slug: "mac-founder-control", display_name: "Mac Founder Control", machine: "mac-founder", role: "Founder command surface", status: "online", is_enabled: true, risk_ceiling: 0, capabilities: ["founder-intake", "knowledge-search"] },
    ],
    approvals: [
      { id: "approval-demo", status: "pending", risk_level: 3, created_at: now, plan_digest: "bc50ba1014ff33e68defbba9a1c727e2513d782fa1473547834d62cba1c16879", scope: { project: "swarm-control-plane", task_type: "infrastructure_operation" } },
    ],
    approval_center: {
      generated_at: now,
      counts: { pending: 1, actionable: 1, blocked: 0, decided: 0 },
      items: [{
        approval: { id: "approval-demo", task_id: "infra-1", status: "pending", risk_level: 3, created_at: now, updated_at: now, plan_digest: "bc50ba1014ff33e68defbba9a1c727e2513d782fa1473547834d62cba1c16879", scope: { project: "swarm-control-plane", task_type: "infrastructure_operation" }, requested_by: "founder-operator", decided_by: null, decision_reason: null, issued_at: null, expires_at: null, consumed_at: null },
        task: { id: "infra-1", task_number: "VM2-RESTART-20260730", title: "Approved controlled VM2 API restart", objective: "Restart only the control-plane API with pre/post checks.", project: "swarm-control-plane", task_type: "infrastructure_operation", status: "pending_approval", risk_level: 3, plan_digest: "bc50ba1014ff33e68defbba9a1c727e2513d782fa1473547834d62cba1c16879", input_contract: { operation: "restart-control-plane-api" }, acceptance_criteria: ["Preflight and post-checks remain healthy."], expected_outputs: ["infrastructure evidence"], required_capabilities: ["controlled-restart"], allowed_machines: ["vm2-deployment"], max_attempts: 1 },
        review_digest: "4f197ff22b523dd4a79cf9fe4c7f8c8bbeb580160b1a8f0d3879eb3b4a08b855",
        current: true, executable: true, actionable: true, blocked_by: [], changed_fields: [], prerequisites: [], mission: null,
        authority_policy: { version: "1.0.0", manifest_digest: "a".repeat(64) }, notification: { state: "pending" }, notification_duplicates: 0, events: [],
        claim_boundary: "The approval authorizes one bounded task lease and grants no broader execution or capital authority.",
      }],
    },
    proposals: [
      {
        id: "proposal-demo",
        source_task_id: "mission-1",
        planner_agent_id: "agent-planner",
        status: "proposed",
        proposal_digest: "d24a51f4db52eb5365ac17534a2189d4d353350292efd17048e12a9c64f75561",
        created_at: now,
        proposal: {
          schema_version: 1,
          summary: "Plan a bounded Mission Control agent-profile enhancement",
          interpretation: "Expose each active role package as the authoritative task and permission envelope, then validate the dashboard without deploying production changes.",
          recommended_action: "create_task",
          assumptions: ["The signed deployment registry remains the permission source of truth."],
          clarification_questions: [],
          target_role: "Restricted VM1 engineering worker",
          target_role_reason: "The change is isolated engineering work in swarm-control-plane.",
          safety_constraints: ["No primary checkout writes.", "No remote repository write.", "Founder review precedes task creation."],
          proposed_task: {
            project: "swarm-control-plane",
            task_type: "engineering_mission",
            title: "Expand Mission Control agent profiles",
            objective: "Implement and validate complete role and permission inspection.",
            priority: 70,
            risk_level: 1,
            input_contract: { repository: "swarm-control-plane", workflow: "engineering-mission", base_ref: "main" },
            expected_outputs: ["patch", "validation logs"],
            acceptance_criteria: ["Every agent profile shows its effective signed permissions."],
            approval_policy: { kind: "automatic", risk: 1 },
            approval_required: false,
            required_capabilities: ["git", "python", "testing"],
            allowed_machines: ["vm1-developer"],
            max_attempts: 1,
          },
        },
      },
    ],
    package_deployments: [
      demoDeployment("agent-eng", "vm1-engineering-worker", "Restricted VM1 engineering worker", ["code_validation", "engineering_mission"], ["code-validation", "engineering-mission"], ["swarm-control-plane", "bulletproof_bt", "invariance_research"], 1, ["workspace"]),
      demoDeployment("23c62000-1fad-48bb-8ce5-3f4cb26f3779", "vm1-research-runner", "Restricted VM1 reproducible research runner", ["research_experiment"], ["research-experiment"], ["bulletproof_bt"], 1, ["workspace"]),
      demoDeployment("agent-infra", "vm2-infrastructure-operator", "Restricted VM2 infrastructure observer and controlled operator", ["infrastructure_observation", "infrastructure_operation"], ["infrastructure-observer", "controlled-restart"], ["swarm-control-plane"], 3, ["infrastructure-workspace"]),
    ],
    operation_summary: { counts: { running: 1, waiting_approval: 1, succeeded: 4, failed: 1 }, active_total: 2, terminal_total: 5 },
    fleet_health: {
      generated_at: now,
      machines: [
        { machine: "vm1-developer", status: "healthy", last_observed_at: now, metrics: { cpu_utilization_percent: 12, memory_available_percent: 64, disk_used_percent: 42, cpu_pressure_avg10: 0, io_pressure_avg10: 0 }, incidents: [] },
        { machine: "vm2-deployment", status: "healthy", last_observed_at: now, metrics: { cpu_utilization_percent: 18, memory_available_percent: 71, disk_used_percent: 28, cpu_pressure_avg10: 0, io_pressure_avg10: 0, control_plane_backup_verified: true, control_plane_backup_failed: false, control_plane_backup_age_seconds: 3600 }, incidents: [] },
        { machine: "vps1-execution", status: "healthy", last_observed_at: now, metrics: { cpu_utilization_percent: 3, memory_available_percent: 88, disk_used_percent: 6, cpu_pressure_avg10: 0, io_pressure_avg10: 0 }, incidents: [] },
      ],
    },
    operations: [
      { id: "op-rebuild", operation_key: "graph-rebuild:demo", kind: "knowledge_graph_rebuild", title: "Rebuild canonical knowledge graph", project: "systematic-research", machine: "vm2-deployment", owner_type: "service", owner_id: "swarm-api", state: "running", phase: "project-edges", progress_mode: "determinate", progress_current: 684210, progress_total: 1368759, progress_unit: "edges", heartbeat_at: now, started_at: new Date(Date.now() - 16 * 60_000).toISOString(), completed_at: null, cancellable: false, retryable: false, error_summary: null, links: {}, detail: {}, input_digest: null, record_digest: "b".repeat(64), created_at: now, updated_at: now },
      { id: "op-approval", operation_key: "task:demo-approval", kind: "infrastructure_operation", title: "Rotate the application database certificate", project: "invariance-research", machine: "vm2-deployment", owner_type: "task", owner_id: "demo-approval", state: "waiting_approval", phase: "approval", progress_mode: "indeterminate", progress_current: null, progress_total: null, progress_unit: null, heartbeat_at: now, started_at: null, completed_at: null, cancellable: false, retryable: false, error_summary: null, links: {}, detail: {}, input_digest: "c".repeat(64), record_digest: "d".repeat(64), created_at: now, updated_at: now },
      { id: "op-complete", operation_key: "task:demo-complete", kind: "research_experiment", title: "Validate the bounded BTC momentum hypothesis", project: "bulletproof_bt", machine: "vm1-developer", owner_type: "task", owner_id: "demo-complete", state: "succeeded", phase: "complete", progress_mode: "determinate", progress_current: 1, progress_total: 1, progress_unit: "task", heartbeat_at: now, started_at: new Date(Date.now() - 25 * 60_000).toISOString(), completed_at: now, cancellable: false, retryable: false, error_summary: null, links: {}, detail: {}, input_digest: "e".repeat(64), record_digest: "f".repeat(64), created_at: now, updated_at: now },
    ],
    execution_telemetry: {
      generated_at: now,
      environment: null,
      counts: { current: 1, stale: 0, degraded: 0 },
      claim_boundary: "Canonical replay evidence only. Displayed venue state grants no capital, allocation, promotion, or order authority.",
      venues: [{
        id: "replay-demo", receipt_digest: "8".repeat(64), projection_digest: "9".repeat(64), schema_digest: "7".repeat(64),
        venue: "bybit", environment: "demo", account_pseudonym: "acct-demo-7", observed_at: now, status: "current",
        projection: {
          event_count: 9, duplicate_event_count: 1, stale: false, sequence_gaps: [], reconciliation_discrepancies: [],
          event_head_digest: "6".repeat(64), fees: "0.10", funding: "-0.02", incidents: [],
          orders: [{ client_order_id: "o1", status: "filled", side: "buy", quantity: "1" }],
          fills: [{ execution_id: "f1", client_order_id: "o1", side: "buy", quantity: "1", price: "100" }],
          positions: [{ instrument_id: "bybit:linear:BTCUSDT", quantity: "0", entry_price: "0" }],
          cash: [{ asset: "USDT", balance: "1009.88" }],
          trade_episodes: [{ instrument_id: "bybit:linear:BTCUSDT", opened_at: now, closed_at: now, side: "long", quantity: "1", entry_price: "100", exit_price: "110", gross_pnl: "10", status: "closed" }],
        },
      }],
    },
    artifacts: [
      { id: "artifact-evidence", task_id: task.id, attempt_number: 1, artifact_type: "result", name: "research-evidence.json", size_bytes: 1917, sha256: "a68317817f2b39c760f1c4743050ad6a5d5719b51db543c5b0eb9983b4d398c8", source_commit: task.result.base_commit, workflow: "research-experiment", workflow_version: "1.0.0", verification_status: "verified", location: "workspace-local" },
      { id: "artifact-audit", task_id: task.id, attempt_number: 1, artifact_type: "evidence", name: "research-audit.json", size_bytes: 818, sha256: "3c34b883b29be9214640e66e8103051e334f1cabd7570a2ffcf3d29b698c8b88", source_commit: task.result.base_commit, workflow: "research-experiment", workflow_version: "1.0.0", verification_status: "verified", location: "workspace-local" },
      { id: "artifact-report", task_id: task.id, attempt_number: 1, artifact_type: "report", name: "research-report.md", size_bytes: 876, sha256: "7743669b2813b5acf4cdb081f3ca0e578251139fee58cfe2c088000ef5c90fc1", source_commit: task.result.base_commit, workflow: "research-experiment", workflow_version: "1.0.0", verification_status: "verified", location: "workspace-local" },
    ],
    control_scopes: [],
    knowledge: { sources: 2, chunks: 209, entities: 7, edges: 5 },
    graph: {
      projection_version: "demonstration-knowledge-landscape-v1",
      corpus_node_count: 6,
      corpus_edge_count: 5,
      node_facets: [
        { value: "source", count: 1 }, { value: "claim", count: 1 }, { value: "dataset", count: 1 },
        { value: "run", count: 1 }, { value: "review", count: 1 }, { value: "result", count: 1 },
      ],
      selection: { strategy: "representative-landscape-v1", semantic_node_count: 5, source_node_count: 1, edition_node_count: 0, other_node_count: 0, visible_node_limit: 100, visible_edge_limit: 240 },
      nodes: [
        { id: 1, name: "Market microstructure study", kind: "source" },
        { id: 2, name: "Liquidity predicts short-horizon reversal", kind: "claim" },
        { id: 3, name: "Point-in-time perpetual bars", kind: "dataset" },
        { id: 4, name: "Bounded walk-forward run", kind: "run" },
        { id: 5, name: "Independent leakage review", kind: "review" },
        { id: 6, name: "Negative result retained", kind: "result" },
      ],
      edges: [
        { source: 2, target: 1, relation: "derived_from" },
        { source: 4, target: 2, relation: "derived_from" },
        { source: 4, target: 3, relation: "uses_dataset" },
        { source: 5, target: 4, relation: "reviews" },
        { source: 6, target: 4, relation: "produced_result" },
      ],
    },
  };
}

function demoDeployment(agentId, name, role, taskTypes, workflows, repositories, riskCeiling, writableRoots) {
  return {
    deployment: { agent_id: agentId, is_active: true },
    package: {
      name,
      version: "1.0.0",
      source_commit: "309b48d5d412282a3e5f12ec7c2889f7adbffe23",
      manifest_digest: "a".repeat(64),
      manifest: {
        role,
        task_types: taskTypes,
        workflows: workflows.map((workflow) => ({ name: workflow })),
        allowed_machines: [agentId === "agent-infra" ? "vm2-deployment" : agentId === "agent-vps1" ? "vps1-execution" : "vm1-developer"],
        risk_ceiling: riskCeiling,
        permission_profile: { name: name.replaceAll("vm1-", "restricted-"), network_access: "control-plane", privileged_operations: false, writable_roots: writableRoots },
        repository_profile: { repositories, primary_checkout_write: false, remote_write: false },
      },
    },
  };
}

export { loadDemoConversation, demoDashboard, demoWorkflowProjection, demoVenueEventHistory };
