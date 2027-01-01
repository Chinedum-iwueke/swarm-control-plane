# MC-ALIVE-011 · Follow and replay

Choose **Follow** on an Institution timeline row, **Follow task** in the task inspector or run monitor, **Follow agent** in an agent profile, or **Follow evidence** on a canonical atlas record. One collapsible panel stays above the workspace as you navigate in that tab. Follow links in the panel switch to another recorded identity.

[Desktop reconstruction](desktop.png) · [Mobile reconstruction](mobile.png). Both images use synthetic data.

## Operating the panel

- Live follows the latest recorded event. Stepping back pins the selection while fresh observations arrive. **Return to live** requests a fresh window and follows the latest event again.
- The shared timeline selector switches the institutional event feed and follow panel together. Choose one hour, one day or seven days. Each reader freezes its own upper bound on the first page. The follow panel shows its exact UTC range. Other workspace panels retain their own observation clocks.
- Scrub with the slider, step manually or play one event per second. This is a reading speed. Recorded timestamps show the actual elapsed time. Playback stops at the end and automatic playback is disabled for incomplete history. Use **Load more** after a batch. A gap or degraded source remains flagged until a clean reload.
- **Next journal** jumps to an eligible discovery or strategy review completion. Reconstruction shows up to five earlier records in the loaded selection with the same task and attempt. Timestamp order alone cannot establish causation. The journal checks the completion identity, author when supplied, attempt, recorded time and task type. The backend validates the receipt. Historical entries without original bindings are labeled. A completion can contain zero structured choices. Revision checks withhold changed evidence.
- **Stop following** clears the panel and restores live mode. Hiding the tab or pausing institutional updates clears the data. Resuming reads a new window. Historical readings expire after five minutes. Live readings expire after 30 seconds. Changes in access or a rejected cursor clear visible history.

## Coverage and limits

The read-only events endpoint binds the cursor to the caller's access scope, time window and exact entity UUID. Task follows include task lifecycle, task-linked knowledge and task approval events. Agent follows cover attributed task events and manifest-verified prepared context. Evidence follows use the primary canonical object of each audit record. Source authorization and lifecycle checks apply before publication.

Live reads use stream wake-ups, a five-second fallback and periodic five-minute overlap. A batch has up to 12 pages and a panel retains up to 2,000 events. Larger historical selections require a narrower window. Seven-day pagination can encounter a moving retention boundary. Activities outside retention and unrecorded decisions cannot be reconstructed.

## Verification and rollout

Run `npm run test:follow` and `node scripts/check-timeline.cjs` in Mission Control with Chromium configured. Run `bash mission-control/operations/test-disposable.sh` from the repository root for scoped pagination and access checks. This phase adds no database migration. Deploy the backend and Mission Control together, then verify the selected IDs, timestamps, journal receipts and return to live on VM2. Live commissioning remains pending.
