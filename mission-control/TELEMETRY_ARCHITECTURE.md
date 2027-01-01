# Mission Control Telemetry Architecture

Audit and implementation: 2026-12-11. This is a projection, not a scheduler,
execution authority, scientific evaluator or replacement for canonical evidence.
Implementation and commissioning are separate; see Verification below.
Observed results and remaining rollout gates are in the
[2026-12-11 verification receipt](TELEMETRY_COMMISSIONING_20261211.md).

The [MC-ALIVE-001 visual truth contract and coverage audit](docs/mc-alive-001/README.md)
records the December 31 baseline and supersedes earlier UI motion assumptions.

## Source Inventory

The existing architecture is PostgreSQL-backed durable logs plus HTTP read APIs.
Mission Control already has a bounded SSE overview invalidation broker; there is
no need to introduce another research-critical event bus for this increment.
Redis availability does not imply that institutional events are delivered through it.

Inspected implementation:

- `backend/app/models/task.py`, `task_event.py`, `services/tasks.py::append_task_event`:
  tasks, attempts, leases and transactional task events. Task completion alone
  proves neither a native backtest nor scientific success.
- `models/agent.py`, `services/task_observation.py::execution_observation`:
  registry and latest heartbeats. Registration is not deployment; a recent agent
  heartbeat is not proof that its assigned task is making progress.
- `worker/src/swarm_worker/api_client.py::{send_agent_heartbeat,heartbeat_task,complete_task}`
  and `service.py::send_task_heartbeat`: workers use the existing authenticated
  task-runtime API. Heartbeat progress is a general dictionary, not a safe typed
  tool-action or percentage contract; the ambient stream deliberately omits it.
- `worker/src/swarm_worker/executors/alpha_research.py` constructs the native
  receipt digest, attempt/gate report and encoded publication handoff. The event
  reader qualifies terminal native evidence rather than interpreting every
  successful executor wrapper as a completed scientific experiment.
- `models/evidence.py`, `services/knowledge_activity.py`, `services/retrieval.py`,
  `services/agent_context.py`, `services/graph.py`: canonical objects, edges,
  lifecycle, successful retrieval and locked context manifests. The audit log
  records identity, not model consumption or private reasoning.
  Activity and cognition now use the same inactive-state exclusion as canonical
  retrieval; older objects without lifecycle rows are not silently hidden.
- `models/ingestion.py`, `corpus.py`, `corpus_sync.py`, `surveillance.py`:
  ingestion/recovery state and publication. A canonical source publication is
  not necessarily a new external acquisition; a claim publication is not proof
  of a particular extraction operation.
- `models/alpha_discovery.py`, `alpha_campaign.py`, `research.py`,
  `quantitative_receipt.py`, `laboratory.py`, `services/backtest_activity.py`:
  research lifecycle, native receipt qualification and laboratory publication.
  Publication, review, memory and promotion are separate facts.
- `models/governance.py`, `authority.py`, `control.py`, `conversation.py`:
  approvals, delegations, control scopes and conversation work events.
- `models/operation.py`, `observability.py`, `fleet.py`, `execution_telemetry.py`:
  current operation progress, routed alert events, fleet observations and venue
  replay. Their distinct clocks, authority and replay coverage must be retained.
- `mission-control/src/hermes_mission_control/control_plane.py::_load_dashboard`:
  actual dashboard API inventory, optional-source failure handling and caching.
  `app.py` adds the private local library and local process observation.
- `overview_events.py::OverviewEventBroker`: one dashboard poller, bounded SSE
  fan-out, reconnect notifications. This is not the durable event store.

**Audit finding repaired:** `/v1/observability/overview` invoked the SLO evaluator
and could advance breach counters merely when a dashboard refreshed. It now reads
persisted, current-catalog observations in a read-only transaction. Freshness uses
actual evaluation times, not GET time. Fleet ingestion and explicit POST evaluation
remain the producers. The telemetry stream reads existing `AlertRoutingEvent`
records and cannot advance SLO counters.

## Architecture

```mermaid
flowchart LR
    Workers[Authorized workers and services] --> Tasks[(Task events)]
    Knowledge[Retrieval / context / canonical publication] --> Evidence[(Evidence audit)]
    Governance[Approval service] --> Approvals[(Approval events)]
    Monitor[SLO evaluator] --> Alerts[(Alert routing events)]
    Tasks --> Read[Read-only telemetry projection]
    Evidence --> Read
    Approvals --> Read
    Alerts --> Read
    Registry[(Tasks and agent registry)] --> Snapshot[Read-only current snapshot]
    Read --> Proxy[Mission Control authenticated server proxy]
    Snapshot --> Proxy
    Overview[Existing overview SSE invalidations] --> Browser[Bounded browser reader]
    Proxy --> Browser
    Browser --> History[Recorded history and provenance inspector]
    Browser --> Motion[Fresh exact-identity motion]
    Fixtures[Isolated deterministic demo fixtures] -. synthetic mode only .-> Browser
```

There is deliberately no arrow from the projection or browser to research
execution. Existing explicit mutation controls retain their own authorization.

## Wire Contract

`GET /v1/mission-control/telemetry/snapshot` and `/events` require the existing
orchestrator credential. Mission Control proxies them at `/api/telemetry/*`;
the credential never enters the browser. Production routes use the existing
operator access context. Service functions also enforce project/public access
for scoped callers; there is no new unimplemented per-user login system.

Each event contains:

- `schema_version`, stable `id = source:source_event_id`, `source`, `producer`;
- `occurred_at` from the durable row and `observed_at` from projection time;
- project/access classification, fact class and `synthetic: false`;
- optional task, agent and canonical object identities;
- correlation, explicit provenance and **null causation when not recorded**;
- allowlisted details, never arbitrary event payload/message, query text,
  prompts, model reasoning, credentials, paths or source excerpts.

Ambient evidence is public/internal, currently active and project-visible.
Edges additionally require visible endpoints/provenance and valid time bounds.
Global registry/health information is withheld from project-only contexts.
The envelope conservatively labels ambient metadata `internal`; public-source
objects do not automatically make operational correlations public.

### Vocabulary and Claim Boundaries

| Requested concept | Projected vocabulary / support |
| --- | --- |
| Agent started / heartbeat | Current sampled registry in snapshot; **no invented durable start or heartbeat journal** |
| Agent assignment / start / completion / failure | `agent.task.assigned`, `.started`, `.heartbeat`, `.completed`, `.failed` from explicit TaskEvents |
| Agent handoff | Explicit parent-task identity retained; **no inferred causal handoff event** |
| Source ingested | `knowledge.source.registered`; acquisition/ingestion-specific semantics remain a gap |
| Claim extracted | `knowledge.claim.published`; extraction-specific semantics remain a gap |
| Knowledge retrieved | `knowledge.retrieved`; returned object/channel identity, not evidence use |
| Prepared model context | `knowledge.context.prepared`; manifest/task binding, not model consumption |
| Relationship created | `knowledge.relationship.created`; exact recorded edge |
| Contradiction detected | `knowledge.contradiction.recorded` only for explicit `contradicts` relationships |
| Belief revised | `knowledge.belief.published`; revision needs an explicit prior-belief relation |
| Research question / hypothesis | `research.question.published`, `research.hypothesis.registered` for canonical types |
| Experiment start / progress | Task/operation observations remain separate; native runner start/progress journal not yet federated |
| Experiment complete / failed | Native-receipt-qualified terminal execution tasks only; never card/draft task success |
| Evidence published | `evidence.published` for other canonical types |
| Review requested | `review.requested` for strategy-review task creation; not every research finding's review obligation |
| Governance | `governance.approval.requested`, `.recorded`, `governance.decision.published` |
| System health | `system.health.changed` for fired/reopened/recovered alerts; other routing is `system.alert.routing` |

Terminal experiment qualification reuses `_has_native_receipt`, requires execution
stage and matching current attempt. Old attempts cannot borrow a newer receipt.
This is a receipt-qualified projection, not an independent validation of native
artifacts or a promotion decision. A retried task's older receipt must be inspected
through immutable receipt history, not reconstructed from its current task result.

## Delivery and Resource Contract

- Read-only SQL transactions. No rebuilding, reconciling, scheduling or writes
  in the new read endpoints. Two concurrent readers per API process; overload
  returns 503. Each source has a 1.2-second statement timeout; snapshot has 1.5s.
- Four independently paged sources, at most 25 records each (100 total/page).
  A timed-out source retains its cursor and reports degraded while others advance.
  Queries retrieve metadata, not large task input contracts.
- Scope/window-bound vector cursors, maximum 4096 characters. Each stream uses
  `(created_at, id)`. Historical windows have a fixed upper bound. Invalid,
  changed-scope or expired cursors return 409 and require a fresh snapshot/replay.
- Initial state is a bounded snapshot (100 tasks/100 agents, explicit truncation).
  Events never overwrite task status. Current detail APIs remain authoritative.
- UI reuses existing SSE as a wake-up, with at most one in-flight telemetry read
  and five-second minimum cadence; errors back off to 30 seconds. Hidden tabs
  suspend reads. Pause suppresses updates. Snapshot refresh is at most every 15s.
- Live replay initially covers five minutes. Minutely overlap replay catches
  bounded late commits and refreshes evidence permissions. Explicit replay offers
  one hour, one day and seven days, with bounded pages and a load-next control.
- Browser retains 200 records (100 displayed), at most 10,000 dedup identities,
  and no persistent event cache. History is not an unlimited audit export.
- Seven-day **projection read horizon**, not deletion of authoritative records.
  Older data remains subject to existing canonical retention/lifecycle policy.
- Ordering is recorded time plus source identity, **not global commit or causal
  order**. Transactions committed more than five minutes late require explicit
  historical replay; a complete arbitrary-delay audit feed would require a
  commit-ordered outbox/CDC consumer. That stronger guarantee is not implemented.
- Existing SSE keeps 128 invalidations, 12 subscribers, queue size 16. Overflow
  now closes the affected subscriber so it can reconnect; future/old cursors
  force reset. Epoch-based IDs and reset detection address process restarts.
- No raw event messages are rendered. All displayed metadata is escaped; the
  inspector uses text content. No event provides execution authority.

Only unseen events occurring after the browser started and within 30 seconds
can pulse a visible exact node/edge. Replays do not animate activity. A task's
reference no longer animates every outgoing graph edge. Quiet/reduced-motion,
pause and hidden-tab settings remain effective. Presentation mode remains labeled.

## Failure Isolation

Supplemental retrieval/context/relationship activity uses a nested savepoint.
Authoritative parent changes are flushed outside that savepoint: their failures
must not be swallowed. Optional activity database failures are logged without
sensitive detail and cannot roll back otherwise valid work. A genuine database
outage can still prevent the authoritative transaction; this is not a claim of
independent storage availability. Required canonical audit is not made optional.

UI errors cannot publish or mutate research. Failed reads clear ambient cached
event metadata and the provenance inspector; the UI states disconnected/degraded,
not zero activity. Browser-loaded history is a point-in-time authorized view, not
instantaneous revocation push. Existing task and operation freshness contracts
continue to distinguish leased, working, stalled, waiting, terminal and unknown.

## Coverage Matrix

`D` means existing overview invalidation / dashboard refresh; `T` means new
bounded telemetry read (5s minimum, backoff); `O` means on-demand detail read.
The paths in this matrix are Mission Control proxy paths unless prefixed `/v1`.
An acceptance entry states the test obligation; it does not claim every existing
subsystem has been commissioned live in this increment.

| UI component | Required information | Current producer | Existing event / API | Missing capability | Required instrumentation | Refresh policy | Permission boundary | Failure behavior | Acceptance test |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Home fleet / connectivity | Machine health, sample age | Fleet samples, local process | `/api/dashboard`, `/v1/fleet/health` | Durable fleet transitions in unified stream | Federate sampled fleet transitions, not synthetic heartbeats | D | Operator / machine metadata | Stale/disconnected, never green by default | Expire sample; working count cannot remain live |
| Home autonomy controls | Pause/drain scope, queued/running work | Control scopes, discovery directors | `/v1/control/scopes`, alpha-discovery overview | Control-event federation | Explicit recorded scope changes | D/O; controls remain mutation-gated | Founder control authority | Unknown on missing scope | Failed read must not resume work |
| Institution organizations | Who works, role, task, health | Agent registry + task observation | Snapshot, TaskEvents, `/api/agents/{id}/detail` | Explicit organizational/reporting authority | Registry mapping; retain capability-derived label | D+T | Operator; global registry | Inactive/stale/unknown distinguished | Lease expiry removes verified-working claim |
| Agent profile / history | Task history, permissions, workflows | Agent/task registries | `/api/agents/{id}/detail`, `/v1/tasks/agent-history/{id}` | Complete tool/resource journal | Versioned safe tool and cost events | O+D | Agent/task scoped | Unavailable distinct from no history | No task borrowed from another identity |
| Task board / inspector | Status, attempt, lease, parent, evidence | Task service | TaskEvents; `/api/tasks/{id}` | Native execution milestones for all workers | Typed stage/attempt progress records | D+T/O | Project filter; no contracts in ambient stream | Terminal state separate from execution observation | Old attempt cannot supply current receipt |
| Activity / Backtests | Native outcomes, receipts, tier | Bulletproof adapter, publication | `/api/research/backtests`, task terminal events | Full native runner start/progress history | Attempt-bound native milestones | D+T/O | Project/receipt access | Card success never counts as completed BT | Native receipt fixture vs draft task |
| Active execution panel | Real stage and measured progress | Operation snapshots, runner | `/api/dashboard` operations | Unified operation-event adapter | Preserve units/denominator; no estimated percentage | D | Operator/project | Indeterminate if no measurement | Missing denominator renders no percent |
| Workflows / autonomous flow | Membership, stage, dependencies | Task graph/campaign/discovery | `/api/workflows`, alpha overview | Explicit causal handoff ledger | Correlated parent/result/consumer receipts | D/O | Project/authority | Current status with age, not inferred motion | Reference does not animate unrelated edges |
| Missions / research programs | Objectives, children, completion | Mission/research-program services | `/v1/missions`, `/v1/research-programs` | Unified mission lifecycle adapter | Existing lifecycle event projection | D/O | Operator/project | Section unavailable on source error | Missing source does not imply completed mission |
| Proposals | Current proposal, predecessor, disposition | Proposal registry | `/v1/proposals` | Unified supersession events | Explicit revision/supersession identities | D/O | Proposal authority | Superseded cannot appear actionable | Old proposal excluded from pending controls |
| Approvals / mandates | Exact digest, expiry, eligibility | Governance/authority | ApprovalEvents, Approval Center | Mandate/campaign authority-event federation | Explicit mandate and activation linkage | D+T/O | Founder approval paths unchanged | Expired != actionable | Approval routing event cannot authorize task |
| Deferred & Blocked | Candidate reason, owner, retry condition | Campaign/blocker projection | `/api/research/candidate-blockers` | All recovery transitions in stream | Typed disposition/reconsideration events | D/O | Project/review evidence | Preserve historical deferrals | Advancing sibling retains blocked candidate |
| Chat & Work threads | Observable progress, tool actions, results | Conversation work-event service | `/api/conversations/{id}/work-events` | Federation with institutional cursor | Reuse its existing durable contract | Thread polling/O | Conversation access; no private reasoning | Recover via existing thread cursor | Reconnect does not duplicate assistant result |
| Infrastructure services | Registered services, alerts, readiness | Service catalog/SLO/fleet | `/v1/observability/overview`, health stream | Per-service transition journal beyond routed alerts | GET now reads persisted state; evaluator remains fleet/POST driven | D+T | Global operator | Missing samples not healthy | Dashboard read never invokes evaluator |
| Venue telemetry / demo proof | Orders/fills/replay coverage, environment | Venue publisher / EXEC-011 | `/api/execution/events`, execution overview | Unified venue adapter | Preserve venue/environment/replay IDs | D/O | Execution data access, no order authority | Stale/degraded with coverage boundary | Demo/live data cannot be mixed |
| Research Intelligence / surveillance | Runs, evidence, proposals, intake stage | RI runs, RI-017 publications, DISC-010 | Dashboard + surveillance replay | Explicit cognitive operation milestones | Task/source-bound operation journal | D/O+T canonical publication | Source/lifecycle/project permissions | No claim that retrieval means use | Returned source ID resolves to permitted evidence |
| Library / uploaded titles | Canonical/private inventory, ingestion state | Canonical catalog + local library | `/api/knowledge/catalog`, ingestion/recoveries | Acquisition/extraction journal | Bind ingest job and published source/claim | O; publication wake-up | Private local content stays local | 410 lifecycle state not fabricated content | Deleted source not emitted as active |
| Knowledge graph | Nodes, edges, provenance, projection age | Canonical graph projection | `/api/knowledge/graph`, edge audit | Projection-publication watermark | Bind accepted edge to projection receipt | O; refresh max30s on publication | Both endpoints/provenance visible | Missing node stays absent; no fake edge | Only exact recorded edge can pulse |
| Evidence Focus / inspector | Excerpts, lineage, lifecycle | Canonical object and lineage APIs | `/api/knowledge/evidence/{id}`, lifecycle | None required for metadata event link | Keep content on authorized detail path | O | Restricted evidence never in ambient feed | Denied/deleted explicit | Metadata stream contains no excerpts/prompts |
| Episode Replay | Explicit episode, tasks, context, receipts | Episode projection | `/api/knowledge/episodes/{id}/replay` | Unified episode correlation on all producers | Explicit episode IDs, not inferred narratives | O | Episode/context access | Missing connections remain unknown | No fabricated causal path |
| Cognitive ring | Comparable operations/window | Cognitive read model | `/api/knowledge/cognition` | Experiment analysis, contradiction investigation | MCUX-025/026 typed activity | Existing cognition cadence + O | Permission-filtered canonical inputs | Explicit unavailable, not zero | Each available count resolves to records |
| Institutional learning | Acquisition, claims, methods, results, reuse | Cognitive read model + graph | `/api/knowledge/cognition` | MCUX-027/028/029 receipt-qualified completions, review obligations, efficient reuse | See existing backlog | Windowed/O | Current evidence lifecycle | Unsupported metric stays unavailable | Native result not task-card count |
| Notes / memory | Operator notes, dossiers, exports | OperationalNote, memory exports | `/v1/operational-notes`, dossier replay | Explicit belief revision/reuse adapter | Prior/new belief link and evidence receipt | D/O | Note/evidence scope | Missing memory not claimed retained | Revision cannot be inferred from publication |
| Evidence / artifacts | Paths/digests/manifest, receipt authority | Artifact registry / canonical receipts | `/v1/artifacts`, `/api/knowledge/receipts/{id}` | Unified noncanonical artifact-event mapping | Digest-bound manifest pointer only | D/O+T canonical events | No protected URI/payload in ambient feed | Missing payload remains explicit | Publication event not proof of validation |
| Provider/auth status | Capacity circuit, reset/probe, login | Provider/auth recovery services | Dashboard auth recoveries | Unified capacity/auth adapter | Safe circuit transition metadata only | D/O | Never OTP/token in ambient events | Capacity deferred, not failed science | Rate-limit state cannot trigger fake progress |
| Presentation / walkthrough | Selected path, replay, synthetic label | Read-only UI and walkthrough service | `/api/investor-walkthrough` | Exhaustive real-event demo coverage | Commission real producers separately | Manual/presentation clock | Same read permissions | Synthetic unmistakably labeled | Demo triggers zero live telemetry requests |

## Remaining Work

1. Federate existing operation, conversation, mandate/control, laboratory,
   venue and provider-capacity journals through explicitly permissioned adapters.
   They remain available in their existing panels, not lost or invented.
2. Add native attempt-bound start/progress milestones, model dispatch/consumption
   receipts, tool/resource events and explicit handoff causation where absent.
3. Add ingest-job/source acquisition and extraction identity, belief revision
   lineage and review-obligation records. MCUX-025 through MCUX-030 remain open.
4. Commission late commit, permission revocation, worker loss and burst behavior
   against production-sized logs. A five-minute overlap is not CDC.
5. Commission the separated SLO read path against live fleet evaluation cadence.
6. Full live end-to-end rollout verification is separate from isolated browser
   fixtures or read-only real-log probes. Do not call those production delivery.

## Verification

- Backend unit tests: `backend/tests/test_mission_control_telemetry.py` and
  `test_knowledge_activity.py`: cursor scope/retention, source isolation,
  permissions, native attempt binding, metadata allowlists and optional writes.
- Transport: `mission-control/tests/test_overview_events.py`: restart/reset,
  bounded fan-out, overflow disconnect, replay/dedup.
- Browser: `mission-control/scripts/check_telemetry.py`: isolated synthetic API,
  exact-node pulse, duplicate suppression, history/provenance, disconnection,
  reset, pause, desktop/mobile and zero demo API calls.
- Required live receipt: an authorized retrieval, its durable source event,
  projected event identity, browser delivery, matching visible canonical node,
  then historical inspection. Record real IDs and timing in a commissioning
  receipt without storing private query text or copied evidence payloads.

No backtest, trading action, mandate renewal or research resume is required to
deploy this projection. Synthetic fixtures never enter institutional storage.
