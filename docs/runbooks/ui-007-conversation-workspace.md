# UI-007 Conversation Workspace Runbook

## Purpose

Verify the founder can follow one canonical job from conversation through governed
execution and evidence without confusing discussion with permission.

## Deployment

1. Deploy the control-plane API revision and recreate the healthy API container. No
   database migration is required for UI-007.
2. Reinstall Mission Control from the same source revision and restart its LaunchAgent.
3. Confirm `GET /v1/conversations/{id}/workspace` appears in the live OpenAPI document.

## Live acceptance

1. Start a named Telegram thread and add one follow-up turn.
2. Open Chat & Work in Mission Control and select the same short thread ID.
3. Confirm both turns retain their original channel provenance.
4. Continue the thread from Mission Control and review the compiled specification.
5. Open the linked proposal from the work timeline and use the existing governed
   review flow. Do not approve a proposal that still requires clarification.
6. After materialization and execution, verify task events appear chronologically and
   each registered artifact opens with its digest and source commit.
7. Finish the thread, confirm the composer is disabled, resume it and confirm a new
   turn can be accepted.

Retain the conversation ID, proposal digest, task number, artifact digest and API/Mac
source revisions as the production validation receipt.

## Rollback

Reinstall the preceding Mission Control revision and roll the API image back to the
preceding healthy revision. The canonical conversations, proposals, tasks, approvals
and artifacts remain intact because UI-007 adds a read model and user interface only.

## Thread and repository context

Chat & Work creates a thread on the first send. Enter sends, Shift+Enter adds a
line, and switching threads retains drafts in the open tab. Open Work for the
specification, task history and evidence. Replies and progress use polling.
A follow-up can supersede queued intake. Existing review gates still apply.

Deploy the API before the planner to accept direct answers up to 3,600
characters. Executable proposals retain the 1,000-character summary limit.
Each new turn includes up to 20 ordered messages, recent and referenced
task metadata, enabled agents and heartbeat timestamps, and research evidence.
These are snapshots taken at intake.

The planner reads an optional SQLite FTS5 index. From the worker directory,
build it from reviewed source subdirectories on the same host as the planner.
For example, with sibling checkouts in the standard layout, run

```sh
.venv/bin/python -m swarm_worker.planner.repository_context .cache/founder-sources.db \
  ../backend/app src ../mission-control/src ../telegram-gateway/src \
  ../../bulletproof_bt/src ../../invariance_research/src \
  ../../invariance-research-bible/plans ../../invariance-research-bible/architecture
```

Only select trees cleared for the planner's model. Sensitive-line filtering
is a precaution and cannot certify a tree as secret-free. The builder reads
committed HEAD, ignores symlinks and working changes, and atomically replaces
the private index. Rebuild after source releases. Set SWARM_PLANNER_SOURCE_INDEX
to override the default path relative to the planner working directory.
An absent or unreadable index leaves repository evidence unavailable.
The planner searches up to four recent turns and supplies at most eight
excerpts with paths, starting lines and commit IDs. Check the revision against
deployment records before drawing conclusions about a running machine.

## Campaign handoff

Open Threads → Find a campaign. Search the exact campaign UUID or key, or
filter by phase and status. Confirm the UUID before selecting. The picker
includes running campaigns, those awaiting activation and those needing
attention. Selection opens an existing thread or prepares a draft. The first
send binds the UUID and digest. Subsequent turns refresh the campaign state.
A digest conflict requires reselecting the campaign.

Use Campaign controls to inspect tasks and holds and confirm a dispatch change.
Autonomous dispatches within existing authority. Assisted adds blocker alerts.
Guided waits for release of each plan. Direct waits for release of each
attempt. Existing leases finish. A conversation cannot release a task by
itself. No dispatch change grants mandate, promotion or trading authority.

For a new idea, start a new thread and request hypothesis intake. Review the
proposal, select the applicable mandate and monitor the resulting work.
Research challenge, engineering and Bulletproof execution still depend on
their own approvals and available workers.

## Persistent planner

Use worker/systemd/chat-work-planner.conf as a founder-planner service
drop-in and install chat-work-planner.env under /etc/invariance-swarm.
Check the pinned Codex executable, protected discovery runtime, model
environment and source index before starting. Enable the founder planner
at boot. Monitor planner and capacity executor heartbeats and renew the
existing scoped identities and credentials before expiry.

## Mandates in Chat & Work

Choose Threads → Research mandates, send `/mandates` in the composer or
open Review and approve mandates from a hypothesis proposal. The command
opens a local dialog without sending a planner turn. Select a pending
mandate or prepare one from a canonical template. Preparation copies the
scope and budget and starts the seven or thirty day validity period.

Review the exact digest, dates, scope, budget and no-capital boundary.
Provide a rationale and acknowledge the review before choosing Approve
and activate. The control plane activates the reviewed mandate in that
same action. A canonical approval supersedes all other pending and active
canonical mandates. Thematic mandates retain their own lifecycle.
Close the manager to return to the original proposal. Materializing a
task requires a separate decision.
