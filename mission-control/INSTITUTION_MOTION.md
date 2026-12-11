# Institutional Motion

## Implementation

This UI increment preserves Mission Control's existing typography, palette and
graph layout. The reference recording informed independent panel activity,
brief row illumination, measured counters and an event ticker, not the colors.

- Home: five organizational summaries, opening the Institution view.
- Institution: capability-derived Research, Engineering, Knowledge, Governance
  and Production groupings. Unknown mappings remain separate. Grouping is not
  authority, a reporting hierarchy or proof of deployment.
- Agent rows: observed task, execution state and heartbeat; click opens the
  existing canonical profile/history/workflow/permission inspector.
- Recorded parent-task relationships: directional pulses on observed changes.
  No inferred causal links between organizations are drawn.
- Operations: existing phase, state and measured progress. No invented progress.
- Knowledge: native fullscreen, existing pan/zoom/adjacency/inspector, and an
  explicitly labeled presentation focus rotation. Rotation is not research.
- Shared global pause, intensity settings, ticker pause/hover/focus stop,
  reduced-motion handling, and suspended clock work while the tab is hidden.

## Evidence Boundary

`static/institution-state.js` projects the already authorized dashboard. Active
work requires a running execution observation, unexpired lease, recent execution
heartbeat and agent heartbeat, and a current snapshot. A heartbeat alone is not
work. Cancellation is not completion. Stale and disconnected states remove
active counts. Disabled/revoked agents are excluded from active organizations;
the existing catalogue retains their profiles.

`static/institution.js` consumes dashboard refreshes driven by the existing SSE
notification/re-fetch path. It never creates work, resumes autonomy or changes
authority. Initial snapshots do not fabricate events. Observed task transitions
are deduplicated and bounded to 80 browser-local entries; durable task evidence
remains in the existing backend/task inspector. This ticker is not a complete
audit log and cannot recover events missed between snapshots.

Graph activity uses only explicit `knowledge_references` matching visible node
identities. Generic task activity is not proof of a retrieval. No unrestricted
prompt, model reasoning or credential endpoint is introduced.

## Remaining Instrumentation

The December 11 deployment adds a typed canonical knowledge activity feed; see
[`knowledge-activity-telemetry.md`](../docs/runbooks/knowledge-activity-telemetry.md).
It covers retrieval returns, prepared contexts, canonical publication and explicit
edge registration. API/director image parity and the Mac authenticated health
check passed. Comprehensive live-event commissioning remains separate.

This is not certification of every event requested in the design brief. The
deployed dashboard does not currently provide a complete typed stream connecting each
retrieval, accepted literature item, extracted claim/contradiction, experiment
receipt and agent tool call to graph object IDs. Those animations require an
authorized, replayable producer contract before they can be enabled truthfully.
Absent per-agent runtime/resource/tool metrics are not estimated. Registered
Production capabilities may be absent; an empty group is not filled with planned
agents. Task counts reflect the loaded bounded snapshot, not all historical work.

## Verification

- `npm run test:motion`: freshness, lease expiry, mapping, cancellation,
  deduplication inputs and reference filtering.
- `npm run test:graph`: existing seeded graph layout regressions.
- `scripts/check_institution_motion.py`: Playwright against a local preview,
  explicitly synthetic fixtures, all `/api/` calls blocked. Checks transitions,
  duplicate delivery, disconnect, fullscreen, redraw continuity, reduced motion,
  pause and mobile overflow; writes screenshots outside the repository.
- Python Mission Control suite: 202 passed; pre-existing asset budget failure
  remains (`app.js` at baseline already exceeded 350,000 bytes). Do not increase
  that budget merely to hide the failure.

No production deployment or live-event commissioning is claimed by these checks.
