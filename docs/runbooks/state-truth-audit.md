# State Truth Audit

Audit date: 2026-12-10 UTC. Scope: the control plane and Mission Control source
checkout. This is an inventory, initial path audit and regression-tested backend
repair slice, **not certification that every displayed state is correct**.
Remote services, all browser views and every failure interleaving have not been
exercised. No trading, production failure injection or authority changes are part
of this audit.

## State Contract

State must distinguish three things:

1. **Recorded lifecycle:** the last committed business transition, such as an
   open campaign, approved proposal, or completed task. Preserve this history.
2. **Observed activity:** current lease, heartbeat, active child task and terminal
   receipt evidence. An open campaign is not a running process. A lease is not a
   started task. A successful task is not a scientifically completed backtest.
3. **Observation health:** source timestamp, observation time, freshness bound,
   reconciliation failure, missing evidence or contradictory records. Polling an
   old record does not refresh its evidence.

Required invariants:

- Missing, future-dated, expired or stale activity evidence cannot prove running.
- Registration, enablement, package deployment and online presence are distinct.
- Pending review cannot be displayed after its exact reviews are terminal.
- Supersession, revocation and expiry remove actionability without erasing history.
- Authority must be checked at the action boundary even when a UI was just loaded.
- A failed reconciliation is observable outside its rolled-back transaction.
- Repeated identical failures do not create endless duplicate events. Recovery
  references the failure it resolves and does not erase it.
- Failed observation does not itself grant retry, execution or approval authority.
- Counts, filters and rows must use the same predicate and observation time.
- Out-of-order or cached observations cannot silently overwrite newer terminal
  evidence. Reconnection must expose its uncertainty until a fresh snapshot.
- Unknown is a supported outcome, not a reason to display a reassuring default.
- Mutable summaries cannot substitute for source-bound BT-009, review, admission
  or execution receipts.

## Reproducible Inventory

Run `python3 scripts/audit_state_surfaces.py --summary` for counts, or omit
`--summary` for source paths, symbols and line locations. The initial inventory
found 105 state-bearing model classes, 455 attribute writes and 1,111 attribute or
dictionary-get reads. Counts can change as repairs land.

This AST inventory scans backend and Mission Control Python. It is deliberately
not called a complete data-flow proof: dynamic SQL, JSON mutation, JavaScript,
remote processes and semantic reachability need separate examination. In
particular, the JavaScript renderer and Python projections can independently
reinterpret the same raw status.

## Producer and Consumer Map

Paths below are relative to this repository. Backend service names abbreviate
`backend/app/services/`; API routes are under `backend/app/api/routes/`.
Mission Control modules abbreviate
`mission-control/src/hermes_mission_control/`.

| State family | Producer / authoritative boundary | Consumers examined | Findings and remaining verification |
| --- | --- | --- | --- |
| Agent registration, enablement and presence | `agents.py:calculate_presence`, agent heartbeat/revoke routes | Agent API, `agent_detail.py`, `static/app.js` | Presence ages independently of metadata. Future heartbeats return unknown. Current assignments now require execution observations; fallback operations require fresh heartbeat evidence. Specialized grant/registration views remain separate work. |
| Credentials, identity, grants and charters | `workload_identity.py`, `agent_governance.py`, credential expiry/revocation | Identity/governance API, `agent_detail.py:_active_for_agent`, `_all_active` | Profile helpers select active labels without testing expiry. Enforcement and displayed eligibility must be separately verified; active charter does not prove living worker. |
| Task lifecycle, leases and attempts | `tasks.py:lease_next_task`, `verify_task_lease`, `reap_expired_leases`; task-runtime start/heartbeat/release/complete routes | Task API, operations, backtest activity, agent history | Lease and approval guards exist. New execution observation separates recorded state from lease/heartbeat evidence; no task lifecycle is rewritten on GET. All direct ORM response paths must be checked for bypass of `serialize_task`. |
| Operations and progress | `operations.py:upsert_operation`, `reconcile_task_operations`, `mark_stalled_operations` | Operation list and summary; workflow projection | Old task projection inferred running from missing heartbeat and ignored lease expiry. Fixed backend mapping; summary now reconciles before counts. Non-task producers still need source-specific heartbeat/terminal checks. |
| Proposals, task approvals and notifications | `proposals.py`, `governance.py`, `approval_center.py`, `founder_notifications.py` | Approval Center, conversation layer, Telegram | Approval Center checks current scope/digest and predecessor/mission state. Pending task approval has no lease expiry until approved; do not confuse expired Telegram links with rejected proposals. Existing tests cover superseded review digests and notification recovery. All notification templates and proposal lifecycle displays remain to be replayed. |
| Mandates, authority exceptions and delegations | `alpha_discovery.py`, `authority.py`; lease-time validity checks | Discovery overview, approval UI, task leasing | Lease predicates require active status and unexpired mandate/approval. An unreconciled active label is not proof of current authority. Read-side expiry projection and all monthly/weekly views need dedicated tests. |
| Discovery cycles and founder ideas | `alpha_discovery.py`, discovery director | Discovery overview and dashboard cycle list | Phase and next action are stored separately. Director failure/freshness needs the same durable observation pattern as campaigns; not fixed by campaign-only changes. |
| Campaigns, method episodes and handoffs | `alpha_campaign.py`, `alpha_method_tasks.py`, campaign director | Campaign API, `workflow_projection.py`, `static/app.js` | New accepted-method transitions use method_handoff. Durable failure/recovery events feed API observations, workflow freshness and campaign badges. Historical stored phases are not silently rewritten. |
| Candidate admission, deferral and coverage recovery | `alpha_candidate_blockers.py`, `alpha_data_prerequisites.py`, `alpha_coverage_successor.py`, `alpha_disposition.py` | Deferred/blocked views and campaign progression | Candidate blocker is distinct from sibling campaign progress. Need replay of recovery condition satisfaction, unchanged evidence, successor closure and duplicate admission. Current missing clock is provenance, not proof of unavailable market data. |
| Evaluator profiles, routes and assignments | `evaluator_routing.py`, method/code review controllers | Review routes and campaign summaries | Registration is not reviewer availability. Both review results must bind current packet; historical acceptance cannot imply acceptance of changed inputs. Current accepted method result verified live, but route-loss and stale assignment display need fault tests. |
| Engineering missions, task graphs and sessions | `missions.py`, `task_graphs.py`, `supervision.py`, `autonomous_research.py` | Mission and workflow views, task queue | Session alive, child task running, supervision approved and budget remaining are separate. Existing supervision invokes lease reaping. Full terminal-child/failed-parent and deadline reconciliation tests remain. |
| Native backtests, publication and promotion | `backtest_activity.py`, `alpha_publication.py`, `alpha_execution_preparation.py` | Backtest activity and live workflow graph | Receipt gate distinguishes task success from native completion. Rows, live filter, running counts and frontend live-leaf selection require valid lease/heartbeat; leased is waiting. BT-009 is not demo admission or live authorization. |
| Provider capacity and authentication | `provider_capacity.py`, `codex_auth.py` | Capacity API, auth panels, task leasing | Circuit open/probing/closed is not model job activity. Existing tests cover probe expiry, healthy closure and notification supersession. Read-only probe expiry and auth-code expiry display need coverage independently of enforcement. |
| Corpus ingestion, quarantine and recovery | `scientific_ingestion.py`, `ingestion_recovery.py`, `corpus_sync.py`, `corpus.py` | Library, ingestion queue, corpus health | Parsing success is not canonical publication or retrieval readiness. Stale recovery claims have requeue logic. Full queue-to-library and unrecoverable-document displays need live read-only verification. |
| Retrieval, graph, curricula and derived rebuilds | `derived_state.py:derived_state_status`, graph/retrieval publication | Knowledge graph, library, rebuild status | Currentness compares corpus/projection epochs and curriculum receipts. A single successful phase does not prove entire rebuild complete. Latest-run running label still requires separate stale-heartbeat interpretation. |
| Fleet, service catalog, incidents and SLOs | `fleet.py`, `observability.py`, `platform.py` | Fleet cards and service health | Fresh telemetry and agent presence are distinct. Future machine observation no longer counts current. Three-sample breach/recovery rules intentionally differ from immediate presence. No remote-host crash was injected. |
| Execution/venue telemetry, risk and demo/live state | `execution_telemetry.py`, institutional lifecycle and risk/OMS schema services | Venue telemetry and promotion UI | Replay validation/schema registration is not proof a live venue adapter is connected. Telemetry already tracks current/stale/degraded. Actual live execution, risk and promotion safety are not exercised in this audit. |
| Conversations, work events and transport | `conversations.py`, `conversation_work_events.py`, notification services | Chat threads, Telegram, SSE/dashboard transport | Response delivered, task complete and scientific outcome are distinct. Event sequence, reconnect and dropped-event tests must be included before system-wide assurance. |
| Memory, evidence lifecycle and artifacts | `memory.py`, `evidence.py`, `lifecycle.py`, `lifecycle_consequence.py`, `research_evidence.py` | Library, graph, receipts and artifact navigation | Lawful deletion can retain dossier while removing payload. Expired edge, artifact verification and current evidence availability must not collapse into one status. Cache/rebuild propagation still needs end-to-end tests. |
| Registries and scientific records | Adapter/candidate/demo/execution/OMS/risk/portfolio/venue schema registries; scientific fidelity, calibration, selection audit, falsification, symbolic/statistical search, RL and factor programs | Their registry APIs, laboratory and research views | Model inventory includes these; active registration is not live execution or scientific acceptance. Individual transition implementations have not all been traced. This is an explicit residual scope, not a certification claim. |
| Packages, runbooks, policies and operational notes | `packages.py`, `runbook_packages.py`, `prompt_policy.py`, `operational_notes.py` | Deployment, agent profile and notes views | Active deployment records do not prove the current process runs that image. API/director image parity was checked during the preceding rollout, not for every machine/service here. Notes are user-maintained lifecycle records, not runtime observations. |

## Initial Repairs and Evidence

Implemented, with release/deployment verification recorded below:

- `task_observation.py:execution_observation`: read-only observation includes
  lifecycle, reason, sample time, lease expiry, heartbeat and freshness bound.
- Task API exposes that observation; operations reuse it and do not call a leased
  task running. Missing/future heartbeats are not replaced with an inferred start.
- Backtest rows and running filter/count use current execution evidence, with one
  observation time across a response. Raw lifecycle counts remain separately
  available as `recorded_status_counts`.
- `campaign_observation.py` records first/changed reconciliation failures outside
  the failed savepoint and records recovery referencing the failure digest. Error
  payloads retain an error class/hash, not potentially secret exception text.
  Campaigns remain eligible for retry; observations do not change authority.
- Method handoff phase no longer says independent review after both approvals.
- Operation summary reconciles before computing counts, matching the list path.
- Future agent/fleet timestamps do not count as current activity evidence.

Regression coverage includes missing evidence, exact lease expiry, future and
stale heartbeat, leased/not-started, terminal supersession, worker recovery,
idempotent reconciliation failure, failure isolation, explicit recovery, and
summary ordering. Existing approval/provider tests exercise expired lease
authority, stale digests and successful probe notification supersession.
These are deterministic unit/service tests, not a distributed chaos test.

Verification for this slice: 288 tests passed across state truth, operation
ledger, campaign worker, method controller, backtest activity, fleet,
Approval Center, lease approval filters, release/retry handling, provider
capacity, derived state, execution telemetry and agent task history.
`git diff --check` passed. The complete backend suite and browser/runtime
fault-injection suite have not been run for this slice.

## Remaining Acceptance Work

1. Complete remaining consumer migration. `workflow_projection.py`,
   `agent_detail.py`, task badges, backtest badges and campaign badges now consume
   explicit observations and reject expired cached liveness. Remaining specialized
   registry, discovery, grants, notification and authority views still need the
   family-specific checks above; adding backend fields alone is insufficient.
2. Extend durable reconciliation health to discovery and other directors. Preserve
   transaction boundaries and retry eligibility; never simply label all exceptions
   terminal failures.
3. Introduce read-side validity for grants, mandates, codes and approvals where a
   stored active label can outlive a deadline. Keep enforcement at mutation time.
4. Replay dashboard counts/list/detail, agent assignment, approval cards, workflow
   graph, Telegram and conversations against the same timestamped snapshots.
5. Exercise controlled worker loss and recovery, director crash between commit and
   publication, expired authority, stale cache, out-of-order events and reconnect.
   Assert no fresh-running claim without evidence and no lost terminal receipt.
6. Finish registry/service-specific semantic tracing for the inventory above.
   Verify real remote services read-only; do not infer implementation from model
   names or registration records.

System-wide acceptance requires all six, with UI proof and retained receipts.
Do not close this audit because the initial backend tests pass.

### Consumer Verification

The consumer slice passed 202 Mission Control tests with one existing static
asset-budget test excluded. The full run confirmed that failure: the previously
committed app.js was already 361,172 bytes against a 350,000-byte limit. The limit
was not weakened. Backend verification: 288 focused tests plus 140 campaign and
observation tests (overlapping suites, not 428 unique tests). JavaScript syntax
and diff whitespace checks passed. This is not a claim of full UI certification.

### Deployment Verification, December 10

Release `36dd9cb` was pushed to main. VM2 API and all three backend directors
run image `sha256:57df554f3936adb25fc55f8bec7a8fa148bde7947fc2c040b8f9ed4e16adff1d`;
the runtime parity checker returned ready with no errors. API health is healthy.
Mission Control was installed and restarted on the Mac; `/api/status` responds
and its served JavaScript contains the new task observation renderer.

Governed coverage task `5492a031-98d9-4e7b-baea-a1ab7dd60815` exercised the live
contract: queued/inactive, then running with valid lease and fresh heartbeat,
then succeeded/terminal with lease cleared. No model call or backtest was involved.
This verifies one real task lifecycle, not all state families or browser views.
