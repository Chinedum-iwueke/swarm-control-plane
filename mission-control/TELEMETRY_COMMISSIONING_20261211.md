# Telemetry Verification Receipt - 2026-12-11

**Status: implemented locally; staged real-record integration passed. Not deployed
or certified across the production Mac proxy/SSE connection.**

## Verified

- 100 focused backend tests passed across telemetry, knowledge activity, cognition,
  context, retrieval, graph, observability and fleet suites.
- Full Mission Control suite: 207 passed, one failed. The failing asset-budget
  test already failed before this increment. Baseline `app.js` was 363,308 bytes
  against 350,000; `index.html` 67,547 against 62,000; `styles.css` 126,074 against
  125,000. The test stops at `app.js`. Budgets were not raised. This increment
  adds its controller in a separate 8KB module but does not resolve legacy size.
- Browser fixtures passed: demo makes no live telemetry calls, duplicate suppression,
  exact-node motion, historical no-motion, provenance inspector, reset on 409,
  unavailable on 503, pause, desktop and 390px mobile layouts.
- Existing motion-state tests passed (18 assertions); graph-layout tests passed.
- A production-data **read-only** probe returned 25 real task events, 31 agent
  observations and zero leased/running task records in 0.933 seconds. These are
  bounded observations at probe time, not a claim that every registered agent
  is deployed or that scientific work completed.

## Real Record to Browser

Opt-in `scripts/check_telemetry_real_record.py` issued an authenticated one-result
lexical retrieval through the existing VM2 API. This generated its normal durable
retrieval audit record, not a synthetic institutional event. No model, backtest,
mandate, research resume, order or promotion was invoked.

- Canonical object: `ff40c101-2fd5-56fe-9c54-c73c132e0ecb`.
- Event: `knowledge:af8fcc6a-3179-4205-9313-148ae2b2fe37`.
- Occurred: `2026-12-11T21:54:07.854075+00:00`.
- Retrieval correlation: `af7e5b0f-526f-4dd8-a452-c415b1236914`.
- The existing graph API returned the genuine rooted neighborhood.
- The candidate projection ran against production records in a read-only
  transaction, with candidate modules loaded in an isolated process from `/tmp`.
  It did not replace modules in the running API process.
- The genuine projection response was forwarded into the preview browser using
  test interception. No event timestamps, IDs or graph nodes were fabricated.
- Exact visible canonical-node pulse and subsequent one-hour historical
  inspection of the same event ID passed. Replay projection took 0.709 seconds.
  Offscreen elements do not animate; the browser check scrolls the real graph
  into view before delivery and verifies the actual node's pulse.
- Screenshots are local verification output under `/tmp/telemetry-real-record/`;
  full evidence payloads and source excerpts are not committed here.

This verifies producer, durable record, candidate projection, frontend consumption,
graph identity and historical inspection. It **does not verify production delivery
through the new HTTP endpoints, Mac proxy or SSE reconnect path**; those require
rollout. Synthetic transport fault tests are separate from this real-record check.
The first attempt through the existing Mac retrieval proxy timed out after 30s;
direct authenticated VM2 retrieval succeeded. Do not mark that Mac path healthy
from the direct probe.

## Defects Found and Repaired

1. Optional retrieval/context/edge telemetry could fail the parent transaction.
   Supplemental inserts now use a savepoint; required parent writes still fail
   normally. No required canonical audit was weakened.
2. Activity and cognitive readers required a lifecycle row, silently excluding
   older active evidence. They now reuse the canonical inactive-state exclusion.
   Missing lifecycle row is active by the existing system contract; explicitly
   deleted, expired, retracted, superseded and consolidated objects stay excluded.
3. PostgreSQL planned the cursor's OR predicate as a scan of old audit history.
   EXPLAIN showed only an upper timestamp index condition. An explicit lower
   timestamp condition now permits an indexed range seek without changing cursor
   semantics. Canonical payloads are deferred from the activity query.
4. SSE slow-subscriber overflow could leave a connected stream permanently stale.
   It now closes the subscriber; reconnect/reset and bounded replay recover.
5. Overview replay IDs restarted at one. Epoch-based IDs and explicit future/empty
   replay reset handling avoid silently accepting an unrelated process cursor.
6. Observability GET evaluated SLOs and emitted notifications. It now reads stored
   state; fleet ingestion and explicit evaluation retain that responsibility.
7. Task references animated every outgoing graph edge. They no longer imply edge
   traversal; recorded edge events animate their exact identities only.

## Open Gates

- Deploy candidate backend/proxy/static assets with normal repository rollout and
  verify API/director image parity and the authenticated Mac connection.
- Repeat the real-event receipt through deployed transport, including disconnect,
  cursor recovery and worker/authority expiry observations.
- Resolve the existing static-asset budget failure without raising limits.
- Complete the source adapters and genuine producer gaps in
  [the coverage matrix](TELEMETRY_ARCHITECTURE.md) and MCUX-025 through MCUX-031.
- Commit ordering beyond the five-minute late-commit overlap is not guaranteed.
  Historical replay remains bounded to seven days; older authoritative records
  are not deleted by this projection.
