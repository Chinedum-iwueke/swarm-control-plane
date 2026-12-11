# Knowledge Activity Telemetry

The unified projection and current UI delivery contract are documented in
[`mission-control/TELEMETRY_ARCHITECTURE.md`](../../mission-control/TELEMETRY_ARCHITECTURE.md).
That increment replaces automatic standalone activity polling with shared
bounded replay and isolates supplemental activity inserts using savepoints.
The original deployment record below is retained as historical evidence.

## Scope and Source Audit

Deployed December 11, 2026 as `34c1e54d9`. VM2 migration
`e1b3c6f94d82` reached head; the API and all three already-running directors
passed image-parity verification. The Mac Mission Control installation passed
its authenticated control-plane check. This verifies deployment, not every
producer's live-event commissioning.

The existing durable `canonical_evidence_audit_events` table already records
canonical publication. `AgentContextManifest` records prepared source selection,
but it does not prove that a model consumed the manifest. Hybrid retrieval had
no equivalent durable identity-only return event. Graph edge registration had
immutable edges but no activity entry for the UI.

This increment reuses those records, without a new event bus or model calls:

| Fact | Producer | Event meaning |
| --- | --- | --- |
| Canonical object registration | `register_evidence_object` | `knowledge.published`; includes accepted ingestion objects and canonical run/result/review records |
| Successful nonempty retrieval | `hybrid_search` | `evidence.retrieved`; exact returned object IDs and channels, not evidence use |
| Locked agent context | `create_context` | `context.prepared`; manifest, task and agent IDs, not model consumption |
| Explicit relationship registration | `register_edge` | `relationship.published`; exact edge identity, not an inferred relationship |

Scoped recovery retrieval supplies its existing task ID, resolved against the task
record to attach the assigned agent. General search/discovery preparation without
an explicit task binding stays unattributed. Do not guess an agent from its role.
Retrieval hits share a correlation UUID. Each hit is its own bounded event; result
count remains governed by the existing retrieval limit. Producer writes join the
caller's transaction; rollback leaves no committed activity. The public retrieval
route commits the audit records before returning its response.

## Read Contract

`GET /v1/research/retrieval/activity` requires orchestrator authentication.
Mission Control forwards it through `GET /api/knowledge/activity` using its
protected server-side credential. No credential is sent to the browser.

`KnowledgeActivityPage` and `KnowledgeActivityEvent` define the shared contract:
stable UUID, occurred/observed timestamps, kind, canonical object/type/project,
optional task/agent/manifest/correlation IDs, retrieval channels and optional
explicit edge/target/predicate. No raw audit detail, source text, queries,
prompts, scratch work or model reasoning is returned.

Filtering precedes page limits: project scope, current access class and active
lifecycle. Ambient display is deliberately limited to public/internal evidence,
even when the operator can separately inspect restricted/protected objects.
Context task scope is checked independently. Relationship targets and provenance
must also be current and accessible; expired edges are suppressed.

Ordering is `(created_at, id)` with an opaque encoded keyset cursor, maximum 100
events per backend page and 50 per Mission Control request. Initial replay covers
five minutes; cursors can address up to seven days of retained audit history.
The migration adds `ix_evidence_activity_order` to keep bounded reads indexed.
There is no synthetic sequence claiming distributed commit order.

## UI Behavior and Limits

The existing motion controller polls one page every ten seconds only in visible
Command, Institution or Knowledge views. It bounds retained events and deduplicates
IDs. Every minute, after catching up, it rereads the recent window to catch bounded
late commits and refresh permission filtering. Longer-delayed transactions require
an explicit historical replay; this is not a guaranteed complete audit-stream UI.

Only new events observed during the browser session, no more than 30 seconds old,
may pulse. Replay remains labeled recorded history. Events animate only matching
visible graph identities. A new publication can refresh the existing graph query
at most once per 30 seconds, but never triggers a projection rebuild. An absent
node remains absent until projection publication; no frontend node is invented.
Only an explicit relationship event pulses that exact visible edge.

The activity list links to the canonical graph neighborhood. Failure clears cached
event metadata and shows unavailable. A browser may retain a previously authorized
display until its next refresh; this does not provide instantaneous revocation push.
Quiet/reduced-motion settings and hidden-tab suspension remain respected.

## Not Claimed

- Actual model consumption requires a separately bound dispatch/receipt event.
- Quarantine/ingestion stage progress remains the existing operations surface;
  only canonical publication enters this knowledge feed.
- Automatically inferred edges, private local-library searches and arbitrary
  external tools are not instrumented by this increment.
- Publication of a result is not independent approval or promotion eligibility.
- Historical context/retrieval events predating instrumentation are not fabricated.

## Rollout and Verification

Apply Alembic revision `e1b3c6f94d82` during an approved rollout; index creation may
need a maintenance window for a large audit table. Deploy API producers/projection
before Mission Control. No source rebuild, research resume or trading action is
needed. Mixed versions show activity unavailable, not invented events.

Tests cover safe metadata, current permission/lifecycle SQL predicates, cursor
bounds, pagination, correlation, transactional writes, task scope and restricted
relationships. Existing retrieval/context/graph/recovery regressions remain in
scope. Mission Control proxy tests and the synthetic browser check cover duplicate
delivery, historical no-motion and unavailable clearing. Live database migration
and real-producer receipts still require rollout verification.
