# MC-LIVE-006 · Chat & Work activity

## Operation

Open Chat & Work and select a thread. Live means the selected thread has
caught up to its latest successful activity read. The dashboard can still
report stale producers. Catching up, reconnecting, polling and paused states
describe the thread subscription separately.

The same-origin session and founder conversation list gate the event stream.
The browser reads GET /api/conversations/{id}/work-events/stream. The shared
VM2 replay cursor wakes readers. Each requests canonical pages for exactly
one conversation. The relay rechecks within four seconds without a wake-up
and scans from the beginning every 30 seconds to catch late commits and
changes to old rows. Pages contain up to 250 records. A bounded recent
record cache suppresses repeats. Cursor resume supports Last-Event-ID and
the after parameter. The client merges by durable event ID, replaces
changed records and ignores callbacks from abandoned subscriptions.

Labels and status come from structured event metadata. The stream and its
HTTP catch-up path exclude raw messages, proposal summaries, tool payloads,
approval reasons and artifact locations. Open linked evidence through the
existing workspace. Resume never submits or retries a job. The browser stops
its stream when hidden or outside Work. The VM2 dispatcher continues.

## Release and recovery

This upgrade requires the exact MC-LIVE-005 installation on VM2 and Mac.
Use new, empty staging paths. The scripts refuse an existing release.
From the repository root run

```sh
bash mission-control/vm2/stage-006.sh
ssh vm2 'bash ~/mc006/deploy-006.sh vm2'
bash mission-control/vm2/connect.sh vm2
```

Verify two existing threads and reconnect at http://127.0.0.1:8792/?view=work.
Then run `ssh mac2 'bash ~/mc006/deploy-006.sh mac2'` and verify the companion
at http://127.0.0.1:8790/?view=work. The Mac installation preserves its
environment and library. No database migration or API restart is needed.

For rollback first confirm the deployed checksums still match mc006/release.
On the Mac restore the backed-up files and restart the companion.

```sh
cd "$HOME/Library/Application Support/Hermes Mission Control/venv/lib/python3.9/site-packages/hermes_mission_control"
shasum -a 256 -c "$HOME/mc006/release" &&
  cp -Rp "$HOME/mc006/backup/." . &&
  mv work_stream.py "$HOME/mc006/disabled.py" &&
  launchctl kickstart -k "gui/$(id -u)/com.invariance.hermes-mission-control"
```

On VM2 restore the pinned previous container and verify its health.

```sh
docker compose -p swarm-mission-control -f ~/mc005/compose.yaml up -d --no-build --wait mission
```

## Commissioning on 2026-12-26 UTC

VM2 image 9c0160611931 passed health checks. Both installations passed the
six-file manifest. Chromium saw 14 and 27 events on two existing threads.
A simulated stream error reconnected with 27 unique events on the second
thread, no page errors and no job submission. The existing knowledge graph
query uses POST. The check passed with all POSTs blocked. Mac resumed from
14 events with zero duplicates. Artifact delivery, late inserts and mutable
rows were exercised with fixtures. No synthetic production job was submitted.

Mission Control had 228 passing tests and one existing static asset budget
failure. app.js grew from 381143 to 384217 bytes against a 350000 byte cap.

## Expiry investigation

Workload enforcement was active. Seven enabled identities had been issued
on 2026-08-27 for 90 days by the PLAT-002 bootstrap. They expired on
2026-11-25 even though their lifecycle status remained active and the
matching capability grants ran into August 2027. The seven bound credentials
had no credential expiry. Credential rotation alone would leave an expired
identity in place. The overview's expiring_credentials metric counts
credential deadlines only.

- Security checks in backend/app/core/security.py reject expired or revoked
  credentials with HTTP 401. Workload validation in
  backend/app/services/workload_identity.py denies expired identities with
  HTTP 403, including heartbeats, lease requests and fleet publications.
  A valid identity still requires an enabled subject, the correct machine,
  charter, active package deployment, unexpired grants and endpoint scope.
- Three previously enabled services had last used their credentials on
  the expiry date. The operator authorized original bounded job scopes.
  The governance service issued and bound replacement identities through
  2027-03-26 for vm1-research-runner, vm1-research-memory-steward and
  vm2-deployment-architect. The charter, package, owner, audience and scopes
  were preserved. All three resumed heartbeats. No task or mandate deadline
  was extended. See task-authority-expiry.md for the independent execution fence.
- The operator chose to keep vm1-fleet-observer and vm2-fleet-observer
  expired. Their running probes cannot publish. The VM1 operational memory
  steward and VM2 infrastructure operator were already inactive before
  expiry. No replacement authority was issued for either.
- The VM1 engineering worker instances failed package attestation with HTTP
  409. Local manifest 1.0.6 differs from active deployment 1.0.5. Resolve
  through the signed package release process. Do not override attestation.
- The sole execution receipt was a Bybit demo replay observed on 2026-09-13.
  The UI ages it independently of its stored current status. Only a new
  Bulletproof publication can supply newer execution evidence. See
  exec-011-venue-telemetry.md. No live venue or trading access was enabled.

Track identity, credential and capability deadlines separately in
MC-LIVE-008. Keep delayed producers visible until new observations arrive.
