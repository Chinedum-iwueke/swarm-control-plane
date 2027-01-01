# MC-ALIVE-012 · Mac commissioning, 2027-01-01

The release candidate was tested against control-plane main 06a4278. Home
offers Follow on each campaign task. Switching workspaces pauses playback
and folds the panel. The back control retraces up to eight followed entities
in the shared window. It reloads authorized records and keeps only identifiers
in memory. Stop, access changes, read failures and cursor resets clear the
trail. The back control does not restore an old event index. Reduced motion
uses instant scrolling across navigation, Chat & Work and library search.

## Mac browser runs

Run `python3 scripts/commission-mac.py` from mission-control on macOS.
Keep each browser foregrounded. The benchmark uses an ephemeral loopback
port, the production static assets and synthetic data. No VM credentials
or browser automation privileges are needed. Pass Safari or "Google Chrome"
to repeat one browser. A missing or hidden sample fails the check.

The production WebGL 2 overview rendered 2,000 synthetic records, 10
communities and 32 bridges at 960 CSS pixels wide and 2× pixel density.
The probe requested a redraw every frame, moving the highlight every 12
frames. After warmup it timed 300 animation frame intervals. The target
is 60 FPS rounded to the nearest integer. These measurements describe
browser frame cadence under this load, without a guarantee of GPU delivery
on every frame or under arbitrary live traffic.

| Browser on macOS 15.8.1 | FPS | p95 interval | Intervals over 25 ms | Tasks / Agents / Institution / Home (ms) | Reconnect (ms) |
|---|---:|---:|---:|---|---:|
| Safari | 59.59 | 18 ms | 1 | 83 / 41 / 50 / 229 | 1,274 |
| Chrome | 60.00 | 17.5 ms | 0 | 21 / 35 / 34 / 32 | 1,282 |

Navigation timings span the click through two animation callbacks with
the destination active. All four views fit the document width. The server
closed its synthetic SSE channel after event 41. Both browsers showed
polling, retried with cursor 41, ignored the duplicate 41, delivered 42
once and returned to connected. Timings include the intentional initial
250 ms hold and client retry delay. The table shows the final combined run.
Earlier attempts timed out in Safari and Chrome. After increasing the
loopback request queue and starting checks at DOM readiness with explicit
foreground checks, both browsers passed together.

## Live VM2 boundary

A separate read-only probe over the Mac link on port 8792 received HTTP
200 in 561 ms. The first snapshot was 8.972 seconds old when received.
A cursor reconnect took 559 ms to response headers and yielded a snapshot
59 ms old. Both reported replay available. Ages compare server generation
time with Mac receipt time and depend on clock alignment. They do not
measure producer-to-screen latency. No jobs or approval actions were used.
The VM2 link served the previous release during this test.

## Regression coverage

238 Mission Control tests passed, including static delivery budgets.
Chromium passed the follow, timeline, campaign-home, agent-workspace,
campaign-loop, knowledge-atlas, run-monitor, lazy-views, decision-journal
and activity-truth scripts. The follow regression emulated reduced motion,
switched workspaces, retraced a task and verified trail removal on access
loss. OS accessibility preferences were left unchanged.
