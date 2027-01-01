# MC-ALIVE-006 · Evidence activity

Knowledge → Explore → Canonical evidence shows the knowledge entries in the shared timeline's retained 200 records. Use the activity filter and arrows to browse. Select a card to inspect exact revisions, audit identifiers and any verified context recipient. Open either endpoint's neighborhood to explore the recorded relationship. An event outside the current projection can still be inspected directly. If the evidence read fails or its ID or digest differs, the text is withheld.

![Synthetic reverse path in Chromium](synthetic-activity.png)

## What the marks mean

- Blue rings contract on records returned by search. Assignment alone cannot identify the reader.
- Amber rings identify prepared context. Preparation does not establish consumption.
- Green rings and stationary lines identify publication. The atlas stays pinned while browsing. Refresh to check whether the graph projection has incorporated the change.
- A red point follows a recorded query hop. The direction of travel can oppose the stored predicate. The inspector displays both orders.

The canonical graph query endpoint audits the first complete returned path for current path requests, up to five hops. A missing or ambiguous edge suppresses the path. Historical queries, neighborhood expansion, graph search channels and proximity do not generate traversal events. Each hop binds the canonical edge, both revisions, direction, step and a shared path identifier. Activity reads recheck visibility, validity, lifecycle and provenance. Individual hops may be withheld. Audit insert failures are logged through the existing supplemental savepoint.

The atlas uses the existing telemetry reader. Only newly observed eligible events animate on the current canonical map. At most twelve marks run concurrently for 1.55 seconds. Aggregate bridges never carry a traversal. History, stale pages, gaps, catch-up, paused updates, quiet mode and reduced motion suppress animation. Private notes and demonstration mode omit the feed.

## Verification

- From backend, run pytest on test_knowledge_atlas.py, test_knowledge_graph.py, test_knowledge_activity.py and test_mission_control_telemetry.py in tests. All 48 passed.
- From mission-control, run pytest on tests, then bash operations/test-disposable.sh. All 226 Mission Control tests and 15 isolated PostgreSQL checks passed. The 25,000-record fixture exercised a reverse path through the graph query, audit write and telemetry projection and verified the graph stayed fresh.
- Run npm run test:atlas, node frontend/activity-truth.test.mjs and the scripts check-activity-truth.cjs, check-timeline.cjs, check-lazy-views.cjs and check-decision-journal.cjs under scripts with ARM_A_CHROMIUM set. Browser data and the preview are synthetic.

Local verification only. Production deployment, live attribution coverage and Safari verification remain pending.
