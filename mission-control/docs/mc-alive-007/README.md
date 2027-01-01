# MC-ALIVE-007 · Agent workspaces

Open Agents and select an agent, or choose an agent in Institution. The Now tab separates lease evidence, discovery handoffs and attributed activity. Select either agent to follow a transfer, either task to inspect its lifecycle, or Source journal to check the exact producing completion. The Journal tab browses the selected agent's completion history.

![Synthetic Chromium workspace](synthetic-workspace.png)

## Execution evidence

- The shared telemetry snapshot supplies the agent, task, attempt, worker heartbeat, execution heartbeat and lease deadline. The dashboard provides display names and titles.
- A running label requires live task telemetry and a current snapshot within 30 seconds, an enabled agent with a heartbeat within 90 seconds, a running task with an execution heartbeat within 180 seconds, and an unexpired lease. The browser reevaluates expiry at those boundaries. A valid lease before start is displayed separately.
- A conflicting assignment, a newer attempt or a terminal record invalidates the previous observation. Activity alone cannot establish execution. The normal 15-second snapshot interval shortens to two seconds after observed task changes. Hidden tabs, history, paused updates, gaps and unavailable observations withhold current execution.
- The activity list uses the shared 200-event window. Heartbeats inform the clocks. The list omits repetitive heartbeat rows. A truncated snapshot cannot prove absence of work.

## What counts as a handoff

The discovery director records both task IDs and the source attempt when advancing an investigation, sending a research brief to hypothesis generation or sending candidates to representation selection. The backend checks the director event digest, stages, project, mandate, cycle and chronological order. It requires a unique matching completion and the specific destination lease. A lease establishes receipt of the assignment. It cannot prove that a recipient has started or used an input.

A prior investigation record with both task IDs but no attempt can resolve only with one matching completion. Records without explicit endpoints remain unlinked. Parent and child task relationships stay in Task lineage. Private payloads and unverified decision text are excluded. Existing journal permissions and completion checks apply.

## Local verification

- Backend pytest on tests/test_mission_control_telemetry.py and tests/test_alpha_discovery.py passed 199 tests.
- From mission-control, bash operations/test-disposable.sh passed 16 checks on migrated disposable PostgreSQL, including ambiguous completion and cross-project exclusion.
- Mission Control pytest passed 226 tests. With ARM_A_CHROMIUM set, run npm run test:agents, npm run test:motion, npm run test:views and the scripts check-decision-journal.cjs, check-activity-truth.cjs and check-timeline.cjs using Node. Checks cover expiry, stale heartbeats, terminal updates, journal binding, late responses, mobile layout and loss of access.

The preview uses synthetic records. Deployment and live commissioning remain pending. Deploy the backend and frontend together for handoff coverage. No schema migration or historical backfill is required.
