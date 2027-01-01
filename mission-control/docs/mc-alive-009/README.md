# MC-ALIVE-009 · Unified Home

Use **Home focus** to choose a campaign, or **Focus Home** from Research or the campaign loop. The tab remembers the exact campaign revision. **Whole institution** restores the global founder queue. Fleet and governance information remain institution-wide.

![Home with synthetic campaign data](synthetic-home.png)

Select a task to narrow the map, decisions and evidence. The campaign founder queue keeps all loaded campaign requests in view. Open a person to inspect their workspace, a decision to verify its receipt and read the journal, or an evidence record to check its revision. Prepared context indicates availability to a worker. Only a bound journal reference counts as a citation. Reviewing a request requires a fresh approval and plan check before the existing decision flow can proceed.

## Scope and freshness

The orchestrator reads a single read-only, repeatable-read snapshot via the no-store Mission Control proxy. The request binds a UUID and digest. Task contracts, review subjects, approval policies and explicit originating discovery-cycle links supply campaign membership. Conflicts are excluded. Names and symbols never establish membership.

The work list covers up to 100 tasks, with pending approvals prioritized. Partial indicates a limited task window. The map previews four tasks, five people and five evidence objects. Decision previews use the first choice from each verified journal among eight recent eligible completions. Evidence covers up to 12 context manifests, 128 references and 48 relations, subject to revision, visibility, lifecycle and provenance checks. Use the full workspaces for deeper investigation.

Institution events trigger a new read with a five-second fallback. Observations expire after 15 seconds. Switching campaigns cancels outstanding reads. Hidden tabs and paused or historical timelines clear the live view until resumed. A running label requires a current lease, recent execution evidence and an enabled worker with a recent heartbeat. A unique matching completion or failure event can credit a past worker after assignment clears.

## Verification and rollout

Run `bash mission-control/operations/test-disposable.sh` from the repository root against disposable PostgreSQL. In Mission Control run `npm run test:home` with the configured Chromium executable. The browser fixture checks scope changes, pause and resume, narrow screens, evidence revision drift, late responses and approval review without writes.

Before production use, apply backend migration `a509dc010001` for the two concurrent task indexes, release the backend and Mission Control together and verify VM2 against a known campaign. Compare the task IDs, journal receipts and pending plans with their source workspaces. Check that stale observations disappear on disconnect and the view recovers on reconnect. Production commissioning remains pending.
