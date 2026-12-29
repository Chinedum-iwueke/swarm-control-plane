# MC-LIVE-008 operations

## Daily checks on VM1

Run `~/.local/bin/mc-monitor status`. Inspect the owner, producer and exact
deadline before acknowledging with `~/.local/bin/mc-monitor ack ID`.
Acknowledgement stops escalation. A clear observation resolves the incident.
Use `journalctl --user -u mc-monitor.service` and the local inbox under
`~/.local/state/mission-control/inbox`. Delivery means a local file was
written and read back. It does not establish that the owner saw it.
Use `~/.local/bin/mc-monitor test` to exercise local delivery.

VM1 runs the user timer with lingering enabled. It checks VM2 readiness,
fetches a sanitized snapshot through SSH and retains deadlines in
`watch.sqlite` during disconnection. Keep VM1 powered and its private
route, SSH access and clock healthy. No Telegram delivery is configured.
Reserve the founder intake bot for intake. External delivery needs a
separate approved alert credential and an independent delivery test.

Maintain `mission-control/operations/inventory.json` when changing services.
VPS1 coverage uses fleet observations only. Review missing producers,
attestation drift, revocation, rotation overlap and each separate credential,
workload identity and grant deadline. The first observation inside a missed
window raises the most urgent applicable warning. Windows are 30, 14, 7
and 1 day, then expiry. Unacknowledged incidents escalate locally after
one hour. A credential with no expiry can still lose authority.

## VM2 recovery

Inspect `/var/lib/mc-watch/snapshot.json`, `recovery.json` in that directory,
and `journalctl -u mc-watch.service`. Create `/var/lib/mc-watch/hold` before
maintenance and remove it only after checking dependencies and intent.
The watchdog requires healthy Postgres and Redis, a recent database clock,
a running container with unless-stopped policy, at least 60 seconds of
failure and a second check of the same container. The dashboard must be
unhealthy with healthy API and fresh dispatcher. API recovery requires zero
leases and unhealthy API or a dispatcher heartbeat older than 60 seconds.
Each target has a ten-minute cooldown and two restarts per rolling hour.
Inspect persistent failures before manual intervention. Stopped containers,
workers, databases and paused research are outside the restart policy.

## Owner-approved workload renewal on VM2

1. Run `sudo /opt/mc-watch/renew plan SLUG`. Compare subject, machine,
   owner, audience, exact scopes, charter, signed package, grants and
   deadlines with the deployment. Investigate every blocker. A credential
   rotation or grant decision must be handled separately. VM1 and VM2 fleet
   observer replacements must have exactly `fleet:write` scope.
2. Obtain a recorded decision from the accountable owner for the exact plan.
   A privileged operator verifies the owner and reference. The host trusts
   this operator to authenticate the decision. Store an ordinary root-owned
   mode 0600 file at `/etc/mc-renew/SLUG.json` with these fields, replacing
   the empty plan with the full unchanged JSON object from step 1.

   ```json
   {
     "plan": {},
     "approved_by": "<exact owner>",
     "approved_at": "<ISO 8601 UTC timestamp with offset>",
     "decision": "approve",
     "reference": "<owner decision record>"
   }
   ```

3. Within one hour run `sudo /opt/mc-watch/renew apply SLUG`. A changed
   plan requires a fresh decision. The window opens 30 days before expiry.
   Replacement lasts at most 90 days and requires coverage from the
   credential and grants. No mandate or credential is renewed here.
4. Inspect the audit trail and `journalctl -u mc-renew.service`. The
   timer reconciles pending applications only. Confirmation requires
   fresh credential use and a real producer signal within 180 seconds.
   On timeout the service attempts to restore the valid predecessor.
   Treat a failed marker, overdue pending file or changed binding as an
   incident. Check authority, audit records and live signals before
   clearing a failed marker. If restoration is unsafe, keep renewal on
   hold and escalate to the owner for a new decision.

Create `/var/lib/mc-renew/hold` to block new applications. Keep reconciliation
running until no pending applications remain. Never bypass a revocation.

## Installation and rollback

From VM1 with existing private SSH access, Docker, backend test environment,
local postgres:16-alpine image and designated VM2 operator access, run

```bash
cd mission-control/operations
bash test-disposable.sh
tar cf - collector.py observations.sql renewal.py renew mc-watch.{service,timer} mc-renew.{service,timer} install-vm2.sh install-renewal.sh |
  ssh vm2 'umask 077; mkdir -p ~/mc008 && cd ~/mc008 && tar xf - && bash install-vm2.sh && bash install-renewal.sh'
bash install-vm1.sh
```

To roll back, hold recovery and new applications first. Disable VM2
`sudo systemctl disable --now mc-watch.timer` and, after reconciliation,
`sudo systemctl disable --now mc-renew.timer`. Disable VM1 monitoring last
with `systemctl --user disable --now mc-monitor.timer`. Preserve state and
audit evidence. Disabling timers does not reverse approved bindings.

## Commissioning on 2026-12-26 UTC

- Eleven tests passed including disposable PostgreSQL renewal scenarios.
  Production preview exposed a credential deadline before identity expiry.
  No live renewal was applied.
- A controlled dashboard restart recovered in 21.7 seconds. API stayed up,
  cursor remained at 532 and pending count was zero. VM1 incident 17 cleared.
  Separately, incident 18 recorded cursor 532 against head 548 at 03:13:27
  and cleared on the next observation at 03:13:59. Review recurrence.
- An isolated simulation of VM2 loss retained cached expiry alerts, tested
  deduplication and one-hour escalation, then cleared the outage on recovery.
  VM2 itself stayed online.
- Review VM1 `~/.local/state/mission-control/soak.json` during the run from
  December 26 03:05:15 to December 29 03:05:15 UTC. The first subsequent
  run writes `soak-final.json` and a local reminder. Inspect sample gaps,
  dispatch latency, replay continuity, unhealthy samples and open incidents.
  The report alone does not establish acceptance. Record any remaining
  live disconnect evidence and owner delivery limitations before sign-off.


## Fleet recovery and dashboard clocks, December 28, 2026

The operator released both observer holds for telemetry only. The governance
service bound the existing VM1 and VM2 probe credentials to new identities
with only `fleet:write` through March 28, 2027 at 23:19 UTC. Both machines
published new observations. The watchdog cleared the expiry and silence
incidents. Renewal still requires an owner decision. No worker or venue
authority changed.

On Command, Dashboard updated measures time since the projection was generated.
The browser ages that clock independently of network requests. A failed refresh
or a projection older than its 45-second limit remains visible. Select the
top-bar connection indicator to inspect individual source clocks, overdue
producer names and timestamps. The API's aggregate freshness remains conservative
for existing clients. Historical demo receipts never verify a live venue.

The VM1 coding service failed attestation. The installed 1.0.6 manifest differs
from the registered 1.0.5. The manifest from local commit 403f28e matches the
registered digest when checked against the local workflow files. This is a
diagnostic result only. The method designer and VM2 infrastructure worker units
were disabled. Preserve job execution state until the operator authorizes a
worker release. Never report a replacement heartbeat on their behalf.
