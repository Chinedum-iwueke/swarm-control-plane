# MC-ALIVE-008 · Campaign trace

Open **Home → Open live workflow → Research loop**. By default the selector chooses the first running campaign in the dashboard list, falling back to the first available record. The choice stays pinned while browsing. **Trace loop** on a campaign or **Trace campaign loop** in live inspection opens a specific campaign directly.

![Synthetic campaign trace](synthetic-desktop.png)

[Mobile preview](synthetic-mobile.png)

## Reading the trace

The line follows campaign event sequence. Arrows indicate record order. Select a step and open **Event evidence** for the event ID, digest and predecessor. Retention also shows the research attempt and recorded outcome. A retained negative or failed outcome remains visible. The task track below is separately ordered by event ID and opens the bound campaign and task in live inspection. Positive attempt numbers pin that attempt. Pre-attempt rows open the task's latest inspection.

The latest page contains up to eight campaign events and twelve task events excluding heartbeats. **Earlier** and **Earlier tasks** page each log independently. Browsing history suspends following. **Latest** returns to the head of both logs. The workflow diagram below uses text matches for navigation only.

## Data and limits

The orchestrator-only reader verifies the requested UUID and campaign digest in a repeatable, read-only transaction with a two-second statement timeout. It checks event digests and immediate sequence continuity within the page, including the preceding link. It does not revalidate the entire history on each request. Unknown types appear as neutral records. Task references must agree with the requested campaign. The response excludes event payloads, worker contracts and free-form messages.

Only a fresh, contiguous extension of the previously observed page can animate. Timeline pause, history, hidden tabs, reduced motion, stale reconciliation and discontinuities suppress motion. No motion indicates execution authority. Shared change notifications wake the visible trace with a four-second fallback. Latest observations expire after 15 seconds. The view does not submit campaign commands.

## Local verification

- Backend pytest passed 149 tests across test_campaign_loop.py, test_alpha_campaign.py, test_live_inspection.py and test_mission_control_telemetry.py.
- Mission Control pytest passed 227 tests. The disposable PostgreSQL suite passed 17 checks including campaign paging, stage binding, tampering and conflicting task references.
- From mission-control with ARM_A_CHROMIUM set, run npm run test:loop, npm run test:views, node scripts/check-activity-truth.cjs and node scripts/check-timeline.cjs. Chromium checks passed for selection changes, exact attempt inspection, animation, history, stale reads, pause and resume, mobile layout and shared timeline behavior.

Synthetic previews only. VM2 deployment, live coverage and Safari verification remain pending.
