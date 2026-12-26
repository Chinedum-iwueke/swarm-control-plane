# MC-LIVE-007 · Campaign and backtest inspection

## Operator workflow

Open Research and choose **Inspect live** on a campaign or backtest. From
a campaign-bound Chat & Work thread, open **Campaign controls** and select
**Inspect live**. Use the task menu to follow a particular UUID. Use
**Previous attempt** to examine a retry and **Follow latest attempt** to
return to current execution. **Inspect evidence** retains the task-level
backtest specification, reports and artifact references.

Campaign views follow an active task first, then the newest bound record.
Lists contain 25 records per page. The reader accepts an exact campaign UUID
or digest and rejects contradictory references. The worker comes from the
selected attempt's execution events and any current assignment. Conflicting
actors are disclosed. A previous retry never inherits today's lease,
worker, evaluation or receipt.

- The campaign heartbeat dates reconciliation. The task heartbeat and
  lease describe worker contact. Neither counts completed work.
- Measurements show up to two timestamped counter samples from the last
  32 heartbeats. No percentage is inferred from time or allocated capacity.
  Tool and model counters describe activity only.
- A native terminal receipt requires the native result shape and a matching
  digest in a completion event for the selected task and attempt. A separate
  scientific registration requires the campaign ID and attempt key. A
  completed run can fail gates. A missing result remains unverified.
- The latest 20 attempt events expose IDs, timestamps and types. No raw
  tool output, messages, credentials or event payloads are returned.
- The existing overview stream triggers fresh reads. A four-second timer
  covers silence. Background tabs pause. Reads time out after ten seconds.
  Expired, mismatched or failed reads hide the evidence until recovery.

## Release

The authenticated API reads a single repeatable-read, read-only PostgreSQL
snapshot with a two-second per-statement timeout. Two concurrent expression
indexes at revision d73eab670007 support exact lookups. No worker package,
execution scope or trading authority changes are needed.

For this release only, confirm the MC005 API, MC006 UI, a successful backup
and empty mc007 staging directories. From the repository root run

```sh
bash mission-control/vm2/stage-007.sh
ssh vm2 'bash ~/mc007/deploy-007.sh build'
ssh vm2 'bash ~/mc007/deploy-007.sh index'
```

Check both indexes are valid and probe the staged image against a known
campaign and retry before switching. If an interrupted concurrent build
left an invalid index, repair that index before proceeding. The cutover
checks for active leases and restores the prior images on startup failure.

```sh
ssh vm2 'bash ~/mc007/deploy-007.sh vm2'
bash mission-control/vm2/connect.sh vm2
```

Verify the browser at http://127.0.0.1:8792/?view=research. Then run
`ssh mac2 'bash ~/mc007/deploy-007.sh mac2'` and verify on port 8790.

## Rollback

Verify hashes still match the release. On Mac restore the contents of
~/mc007/backup into the installed hermes_mission_control package, move
static/live-inspection.js out of the package and kickstart the existing
launch agent. On VM2 restore the MC006 compose service. With no active
leases, retag invariance-swarm-api:mc005 as invariance-swarm-api:0.4.0
and recreate only api in the runtime compose project. The indexes may
remain in place. If a schema downgrade is needed, use the MC007 image
to run alembic downgrade c03b4471a2d3 during maintenance.

## Commissioning record · 2026-12-26 UTC

The first staged scan exceeded its statement budget. Both new indexes were
confirmed valid after the concurrent build. The first browser run also saw
intermittent HTTP 502 responses. Inspection now has its own two-reader pool.
The final Chromium check returned HTTP 200 throughout. It opened a campaign,
verified receipt, worker and science sections, moved to a historical retry
and observed automatic refresh with zero browser errors or job submissions.

Two native runs used task_completed_result_recovered. For those the reader
requires a matching receipt digest and bundle digest plus a recorded receipt
file SHA-256 in the recovery event. This checks stored references without
recomputing file hashes. The staged reader inspected 13 execution records,
matched nine native completions, isolated five earlier retries and checked
eight campaigns. The slowest entire read in that sample took 2.176 seconds.
There was no running backtest during commissioning. Running and stalled
states were exercised in tests. No mandate or worker authority changed.

Mac verified the exact recovered receipt and campaign through the uncached
endpoint. Anonymous control-plane access returned HTTP 401. VM2 API
4a48c5589498 and Mission Control 07b2630e4afc reported healthy with
unless-stopped, zero pending events and a dispatcher heartbeat age of
0.915 seconds. Backend tests passed 32. Mission Control passed 229 with
the pre-existing static size budget failure. app.js grew by 332 bytes
and the separately served inspector script is 8526 bytes.
