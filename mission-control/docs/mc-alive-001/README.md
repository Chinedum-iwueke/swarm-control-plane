# MC-ALIVE-001 · Institutional activity and visual truth

**31 December 2026.** VM2 read-only baseline, local implementation and regression checks.
This packet defines which evidence can drive a visual claim. It grants no new
read scope, agent capability, research decision, order or promotion authority.

## What the operator can see

The [day receipt](day.json) covers 30 December 20:28:53 to 31 December
20:28:53 UTC. We followed the server cursor through 39 pages of the authorized
v1 projection. All four sources finished current. The first 12 pages would have
missed 669 of 1,075 records. The 39 pages contained no duplicate IDs, envelope
validation failures or reported retention gaps. Ten of 31 mapped kinds occurred.
A missing kind in this window establishes neither a broken producer nor successful
delivery. The API filters by project, access level and evidence lifecycle.

| Observed measure | Result | Interpretation |
| --- | ---: | --- |
| Task records | 106 | Includes 20 starts, 17 completions, 3 failures and 26 heartbeats. Counts do not identify matched attempts. |
| Knowledge records | 969 | 968 retrieved objects and one published research question. Retrieval events count returned hits, not independent queries. |
| Retrievals carrying task / agent / both | 13 / 0 / 0 | Leave unattributed reads anonymous. Never infer their owner from the current task assignment. |
| Retrievals matching the default landscape | 0 / 968 | 728 distinct retrieved objects, zero intersected the 100 selected nodes. |
| Correlation / causation IDs | 1,075 / 0 | The envelope can fall back to the object or task ID for correlation. No explicit cross-event causal chain was observed. |
| Edge IDs | 0 | Traversal coverage cannot be estimated from this window. |
| Task approval / health events | 0 / 0 | Both sources answered. These are task governance and alert-routing logs only. |

The [five-minute live receipt](live.json) ended at 20:28:51 UTC. Four current
sources returned zero events. The separate snapshot contained 35 agent records,
zero leased/running tasks and no truncation. This is an observed quiet window.
The agent count alone cannot establish work or fleet health.

The canonical projection was built at 17:34:20 UTC. Its 799,220 nodes and
1,394,227 edges yielded 100 nodes and 145 edges in the default view. Treating
edges as undirected for connectivity gives 35 components, 13 isolated nodes
and 20 nodes in the largest component. The audit compares exact IDs against
one selected landscape at read time. It does not reconstruct historical screen
contents, test every possible neighbourhood, measure pixels or establish that
the corpus lacks those objects. No private graph is read or joined.

## Source and coverage register

| Producer and evidence | Current consumer and safe claim | Limitation and owner |
| --- | --- | --- |
| TaskEvent, attempt number, explicit task and agent IDs | Institution activity shows a recorded lifecycle change. A task heartbeat is a liveness sample. | Task assignment alone cannot establish the operator at a later decision. MC-ALIVE-007 owns precise handoffs. |
| Task lease, execution observation and agent heartbeat | Verified working needs an enabled, connected agent, current inputs, a running observation, unexpired lease and fresh heartbeats. | Agent heartbeat history is sampled. Use observation time and separate task time. MC-ALIVE-007. |
| Evidence audit, retrieval, locked context, publication, relationship | Canonical graph may highlight the exact authorized object. A published relationship establishes creation only. | The default landscape can omit the object. The current renderer can pulse up to three incoming records per batch. MC-ALIVE-004–006 own scale, exact targeting and explicit traversal. |
| ApprovalEvent and AlertRoutingEvent | Show the recorded request or disposition, health change or routing action. | Acknowledgment has no recovery semantics. Mandate and campaign actions require their own authoritative receipts. MC-ALIVE-002–003. |
| Discovery contrast, observation use, rationale, review and retained lessons | Drill down to an authored decision, evidence and stated limitations when present. | No general journal in v1. MC-ALIVE-002 must persist the exact actor, attempt, decision, evidence revisions, alternatives, stated reason and next step. Keep unknowns explicit. |
| Workflow summary, campaign ledger and stage names | Stage matching is a navigation aid. Display related open and observed records. | A title may match multiple stages. Only a recorded transition bound to a campaign, attempt and endpoints can drive a handoff. MC-ALIVE-008. |
| Native receipt and current attempt, experiment projection | Terminal native evidence supports a reported backtest outcome. Measured counters need a valid denominator and unit. | Task success, scientific acceptance, shadow eligibility and promotion are distinct. MC-ALIVE-010. |
| Overview SSE, bounded HTTP replay, source cursors | SSE wakes readers. Each source reports current, catching up, unavailable or restricted. | Five-second browser polling and a 30-second graph refresh throttle do not prove two-second latency. MC-ALIVE-003 must measure publication to paint. |
| Chat work stream, operations, venue and fleet projections | Use their own scope, environment, clocks and provenance. | Separate feeds are outside these four replay sources. MC-ALIVE-003 and 009 own cross-view synchronization. |

Implementation sources include [telemetry projection](../../../backend/app/services/mission_control_telemetry.py),
[authorized knowledge activity](../../../backend/app/services/knowledge_activity.py),
[discovery contracts](../../../backend/app/contracts/discovery_reasoning.py),
[visual rules](../../src/hermes_mission_control/static/institution-state.js)
and [browser replay](../../src/hermes_mission_control/static/telemetry.js).

## Visual truth contract v1

1. **Execution.** A dashboard observation and agent heartbeat must be at most
   90 seconds old. Task observation and execution heartbeat must be at most
   180 seconds old and the lease must expire in the future. Future timestamps,
   missing proof, disconnection and stale inputs suppress verified work.
   A queued, blocked, waiting, cancelled or merely leased task cannot count as running.
2. **Events.** Match the allowed source and kind, stable source ID, recorded
   fact class and matching provenance. Require the task or object binding,
   edge and target for relationship creation, and a receipt digest for a native
   outcome. The server validates the underlying receipt and attempt. The browser
   checks the binding only. Never make a decision from an animation.
3. **Motion.** Only an unseen live event occurring after the observation boundary
   is eligible. Its own source must be current. Occurrence, event observation and
   page observation must be within 30 seconds. A gap suppresses motion. Historical
   replay, late records, duplicate delivery and synthetic records provide no live
   motion. Pause, quiet mode, hidden tabs and reduced motion suppress animation.
   Presentation rotation must stay explicitly labeled and separate from research.
4. **Observation.** Zero current events is an empty observation. Preserve unknown,
   stale, restricted, degraded, reset and disconnected states. Unrelated degraded
   sources must not erase verified healthy evidence. Clear sensitive detail on
   reset or lost authorization. A successful poll can supply current evidence
   while the SSE connection is down. Label that transport as polling fallback.
5. **Meaning.** Timestamps order a display. A correlation ID groups records.
   Neither establishes causation. Keep references, retrieval, relationship creation
   and traversal distinct. Never join private and canonical records, manufacture
   agent explanations, animate estimated progress or label a terminal record retained
   without a retention receipt.

## Repeat the audit

Run from the Mission Control directory with Node 22+ and authorized VM2 socket
access. A local Unix socket forward keeps credentials out of the audit.
The landscape POST is a bounded read. No graph rebuild, search, decision,
heartbeat or synthetic work is issued.

```bash
directory=$(mktemp -d)
ssh -NT -o ExitOnForwardFailure=yes \
  -L "$directory/mission.sock:/srv/invariance/swarm/control-plane-runtime/data/mission-control/mission.sock" vm2 &
forward=$!
trap 'kill "$forward" 2>/dev/null || true' EXIT
for i in {1..30}; do
  if test -S "$directory/mission.sock"; then break; fi
  sleep 0.5
done
node scripts/audit-activity.mjs "$directory/mission.sock" live 50
node scripts/audit-activity.mjs "$directory/mission.sock" 1d 50
```

Exit 2 means incomplete coverage or an invalid event. Check `problems`, source
states and snapshot truncation before interpreting totals. Graph matches are
null when the landscape is unavailable. A page cap is a sample. Coverage of
upstream writes requires separate producer reconciliation. The first VM2 run
hit its 12-page limit and was replaced by the complete 39-page run above.

## Regression checks

From Mission Control, run the following with local browser dependencies present.

```bash
node frontend/activity-truth.test.mjs
npm run test:motion
npm run test:graph
node scripts/check-activity-truth.cjs
npm run test:views
PYTHONPATH=src .venv/bin/python -m pytest -q tests
```

The backend unit suite is `backend/tests/test_mission_control_telemetry.py`.
Use an isolated test configuration. The browser harness uses synthetic responses
and suppresses external requests. It covers source lag, duplicates, paused
requests, history, reset, disconnection and misleading stage matches. The live
audit was read-only. It did not commission production animations, mobile Safari,
end-to-end event completeness or a publication-to-screen latency target.
