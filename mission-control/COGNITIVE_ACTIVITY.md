# Cognitive Activity and Institutional Learning

The Research workspace contains a segmented attention ring, configurable category
visibility, five time windows, a learning ledger and paginated record drill-downs.
Existing typography and page colors are retained; the ring uses violet/lavender
and a pink selection accent. Presentation rotates only categories with observed
records. It is explicitly operator-controlled, stops on interaction, and respects
global quiet/pause, reduced motion and background-tab suspension.

## Measurement Contract

`GET /api/knowledge/cognition` proxies the authenticated control-plane endpoint
`GET /v1/research/retrieval/cognition`. Count and drill-down use the same SQL
predicate. The response includes its observation timestamp and lower time bound.
Pagination retains that timestamp and rechecks current evidence permissions and
lifecycle; it is not an immutable historical database snapshot.

- **Center:** distinct mapped cognitive tasks. Current means running with a live
  lease and execution heartbeat no older than 180 seconds. Historical windows
  count tasks created, never tasks presumed active or successful. Mapping covers
  discovery intelligence/hypothesis/representation, method design, strategy review
  and research-memory sync. Method and representation design are additional
  configurable dimensions, so their live reasoning episodes are not omitted.
- **Task categories:** use explicit task types/stages, never guesses from titles.
- **Ingestion/recovery:** received jobs, not successful publications or active work.
- **Retrieval:** one evidence-return event per returned source, not queries or use.
- **Claims:** canonical claim publications, not extraction attempts.
- **Surveillance:** fetch receipts from registered public feeds, not just journals.
- **Learning:** accessible, currently active canonical sources, claims, methods,
  hypotheses, negative results and superseding beliefs published in the window.
- **Contradictions:** explicit, valid `contradicts` edges with accessible endpoints
  and provenance. No inference from text.
- **Prior knowledge:** explicit `derived_from` edges linking a newer research object
  to an older object. This is recorded derivation, not proof of model consumption.

Current uses a 15-minute window for event/publication measures, but an instantaneous
lease/heartbeat check for task measures. Each category displays its unit. Ring
segments are equal categorical selectors, not proportions of a combined score.
The learning ledger never uses the ring center as a learning score.

## Explicit Gaps

Experiment-analysis and contradiction-investigation activity are unavailable until
dedicated stage mappings exist. Completed experiments and findings awaiting review
are also explicitly unavailable: canonical runs/successful tasks do not prove native
terminal BT-009 completion, and absent reviews do not prove a review obligation.
These measures are not silently filled with zero or substituted proxies.

The remaining work is explicitly deferred in
[MCUX-025 through MCUX-030](INVESTOR_EXPERIENCE_TASKS.md#track-5-cognitive-observatory-follow-ups).
That backlog also covers the production 30-day recorded-derivation query exceeding
its read budget and the remaining cross-panel selection integration.

Category selection filters the panel's underlying record list. Task records open
the existing task inspector; evidence records open their canonical graph neighborhood.
It does not claim to filter every unrelated global panel. Historical activity is
not relabeled as live research. Unsupported measurements expose their reason.

Ambient evidence is restricted to public/internal authorized projects and active
lifecycle records. Raw task contracts, audit details, queries, prompts and payloads
are never returned. Counts therefore are not an unrestricted institutional census.

## Performance and Checks

Refresh occurs at most once a minute while the workspace is visible. Record pages
are capped at 25; presentation selection is every ten seconds. Responses from old
windows cannot replace current ones. Failure clears counts rather than claiming
zero activity. No calls are made in synthetic demo mode.

Reads use savepoints and statement timeouts (at most 1.5 seconds per statement)
within a four-second scheduling budget per response. A slow measurement becomes
explicitly unavailable, not zero; other measurements remain usable. Individual
drill-down retries receive their own bounded read budget. Actual wall time also
includes connection, transaction and transport overhead.

Migration `f2c4d7a05e93` builds a concurrent predicate/time/id relationship index.
A production read-only probe first exposed the missing index at approximately
1.4 million edges; do not run the new relationship counters without this migration.
If interrupted, inspect index validity before retrying the concurrent migration.
Migration `a3d5e8b16f04` also indexes task type, extracted stage and creation time:
production timing exposed roughly 1.3 seconds per stage count when PostgreSQL had
to deserialize large evidence-bearing contracts merely to read their stage.

Tests: `backend/tests/test_cognitive_activity.py`, Mission Control
`tests/test_knowledge_activity.py`, and `scripts/check_cognitive_activity.py`.
The browser test uses intercepted synthetic data only and stores desktop/mobile
screenshots outside the repository. It covers keyboard selection, record lookup,
window switching, reduced motion and unavailable states.
