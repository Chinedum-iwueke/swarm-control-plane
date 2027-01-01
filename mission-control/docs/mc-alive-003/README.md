# MC-ALIVE-003 · Shared institutional timeline

## What to open

**Activity** shows the three most recent visible changes. **Agents** shows the task subset. Both exclude sampled task heartbeats and include a **Full timeline** link to **Institution**. The full panel shows the latest 100 records from the 200 retained in this tab. The task ticker uses the same recorded task events. Operation state and agent presence still come from their respective current observations.

Select **Journal** beside a discovery or strategy review completion to check the specific archived attempt. A completion can have zero decisions. An open journal accepts matching arrivals, keeps expanded evidence in place and opens the newest arrival when nothing else is expanded. Its active feed is bounded to 30 additional cards. Refresh the journal for its paginated archive.

Pause and history apply to the shared timeline in this tab. A historical window does not move the dashboard's current state, issue new journal updates or drive event pulses. Return to Live for a new bounded read. There is no automatic action, approval, launch or inferred handoff.

## Delivery and recovery

1. Existing overview SSE notifications wake the single authorized telemetry reader. The SSE sequence and the opaque, scope-bound telemetry cursor are independent. A wake carries no decision content. The browser coalesces wakes for 60 ms and queues a follow-up during an in-flight read. A visible live tab checks about once a second in the absence of notifications. Snapshot observation runs separately.
2. The server projects only authorized records. Eligible completions carry the journal source type. The source event ID is the exact completion ID, preserved as a decimal string. No result payload is fetched for the timeline. A single bounded lookup adds outbox enqueue times for matching authorized source and event ID pairs.
3. In Live, consecutive pages drain automatically with a break after each eight pages. A stalled cursor is an error. The reader revisits a five-minute overlap about once per minute for late commits. Deduplication uses source plus event ID. The replay set shrinks from 10,000 to 5,000 with a new motion boundary. Recorded time orders events and cannot establish causality.
4. On reset, the reader discards the invalid cursor and surfaces a gap while rebuilding. Transient failures clear displayed telemetry, retry with backoff and revisit the overlap when available. Stale requests are ignored after pause, visibility changes, resets and window switches. A missing publication timestamp never becomes a zero-latency sample.
5. Replay is bounded. Commits arriving outside the overlap can require explicit historical inspection within the seven-day retention period. The gap label after a reset is intentional. A successful refresh cannot recover history beyond retention.

## Latency check

Run from the repository root with local dependencies, Chromium and the local postgres:16-alpine image.

```sh
MC_TIMELINE_BROWSER=1 bash mission-control/operations/test-disposable.sh
node mission-control/scripts/check-timeline.cjs
node mission-control/scripts/check-activity-truth.cjs
node mission-control/scripts/check-decision-journal.cjs
node mission-control/scripts/check-lazy-views.cjs
```

The PostgreSQL run publishes eight synthetic task completions through the real outbox trigger. Chromium polls the actual authorized telemetry projection over a local test bridge. This exercises fallback delivery independently of SSE. The separate browser test injects wake bursts, duplicate pages, a replay reset, historical activity and new arrivals while a journal entry is open.

The panel reports nearest-rank p95 of up to 100 eligible recent samples against 2,000 ms. Start is the recorded outbox insertion time inside the transaction. End is the second animation frame after the row is rendered and intersects the viewport. This approximates a visible paint opportunity. It includes remaining transaction time, excludes journal detail expansion and depends on synchronized host clocks. Hidden, historical, duplicate, backlog, missing-clock and off-screen rows do not qualify. No event IDs or measurements leave the browser.

Local results do not establish production latency. Roll out the compatible backend fields before Mission Control, then check the visible-frame distribution on VM2 from the target Mac under representative load.

### Local verification on 2026-12-31

The final isolated run recorded 1,188, 600, 515, 351, 94, 487, 78 and 297 ms in publication order. All eight samples met the target. Median was 419 ms and nearest-rank p95 was 1,188 ms. This small sample verifies the local path only. The run also passed 14 operations tests. Separate suites passed 225 Mission Control tests, 27 backend tests and four Chromium checks.
