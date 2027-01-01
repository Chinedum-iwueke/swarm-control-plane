# MC-ALIVE-010 · Run monitor

In **Research**, use **Inspect live** in the Backtest queue or Experiment ledger. Campaign inspection opens the same monitor for a selected execution task. Previous and next attempt controls pin an exact retry. Follow latest resumes tracking the current attempt.

[Native run](live.png) · [Terminal validation](terminal.png) · [Experiment on mobile](mobile.png)

All previews use synthetic data.

## Reading the chart

The points are worker observations in sample order. Horizontal spacing represents successive readings. Hover over a point for its time and value. The vertical scale runs from zero to the highest observed value, with a minimum upper bound of one. A counter decrease, clock reversal or step-total change breaks the trace. Only an adjacent, fresh increase on a current stream can animate. Reduced motion disables the effect.

- Native workers count nonempty primary-grid performance files under a newly created attempt output directory. The count excludes determinism reruns. No file contents leave the worker. The chart reports file presence only. A variant can still fail postprocessing.
- Experiments show completed steps and the worker's reported total. Validation and hypothesis evaluation can report different totals. A short run may finish between heartbeats.
- The inspector considers the last 32 heartbeats of the selected attempt and suppresses counters when worker identity conflicts. Elapsed time and machine allocation never supply progress. A healthy lease with no measurements leaves progress unknown.
- Task completion, native outcome, individual gates and shadow review are separate. A native receipt requires an exact attempt and matching completion digest. Experiment metrics require a matching completion summary and evidence digest. A rejected finding can accompany a successfully executed task. Previous failures retain their own event history. This view grants no promotion or trading authority.

The inspector wakes on institutional changes, with a four-second polling fallback. Live readings expire after 15 seconds or earlier if execution evidence expires. Pausing the shared timeline, selecting history or hiding the tab clears the live reading.

## Commissioning

Run `npm run test:runs` from Mission Control with Chromium configured. Run `bash mission-control/operations/test-disposable.sh` from the repository root for the PostgreSQL checks. Release the backend, Mission Control assets and alpha workers. This phase adds no schema migration. Existing workers may have no native file counters. Check a real execution against its attempt directory, heartbeat events and terminal receipt before signing off on live coverage. VM2 and worker rollout remain pending.
