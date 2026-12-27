# Mission Control browser performance

## Reproduce

From the mission-control directory, install the development dependencies
and the matching Chromium build. The first three checks run offline after
installation.

```sh
npm ci
npx playwright-core install chromium
npm run test:views
npm run test:motion
npm run test:graph
.venv/bin/python -m pytest -q tests
```

To measure a live installation, connect to the trusted VM2 interface on
127.0.0.1 port 8792 and run `npm run measure:work`. Use an operator account
with existing conversations. The script opens three fresh browser contexts.
It permits GET and the read-only graph landscape request and blocks writes.
The graph test in `test:views` uses demo data and local resources only.

## Commissioning on 2026-12-26

Chromium on VM1, 1440 by 900, through SSH to the direct VM2 application.
The original shell stopped during startup because the shared inspector
was missing. Restore of that markup preceded all baseline measurements.
An Arm A release changed during testing. The dashboard shell, app script
and stylesheet hashes were unchanged before the optimization rollout.

| Median of three cold runs | Repaired baseline | Optimized |
|---|---:|---:|
| HTML and static encoded body bytes by thread readiness | 762,083 | 204,410 |
| First contentful paint | 376 ms | 384 ms |
| First thread row plus two animation frames | 3,653 ms | 1,565 ms |
| Switch to Command | 92 ms | 101 ms |
| Return to Chat & Work | 43 ms | 49 ms |
| Switch to Knowledge | 51 ms | 51 ms |
| Graph resources requested at startup | Yes | No |

Thread readiness ranged from 3,395 to 4,045 ms before and 1,091 to
1,960 ms after. Switch times cover a scripted click and two animation
frames. They exclude completion of later API requests. Asset bytes
exclude API bodies and transport overhead. These samples are useful
for diagnosing startup costs. Small timing differences can vary across
runs and machines. Safari performance was not measured.

The graph explorer, library reader and demo fixtures use dynamic imports.
The static HTML, JavaScript, CSS and SVG responses support gzip. Session
cookies and no-store behavior are preserved. API data, range requests
and event streams bypass compression. Both Mac entry points returned
compressed assets and a live uncompressed work.page event.

Keep the raw file limits in tests/test_accessibility_resilience.py.
Review browser transfer and interaction times alongside those limits
when moving code between files.
