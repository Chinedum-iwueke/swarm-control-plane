# MC-ALIVE-005 · Knowledge atlas

Open **Knowledge → Explore**. Select an evidence-type community, search by title, or browse the directory. Select a record to display its immediate neighborhood, incoming and outgoing relationships, and the matching evidence excerpt. **Inspect provenance** opens the record that substantiates a relationship. **Back** returns to the previous selection. **Atlas** returns to the overview. **Path explorer** opens the existing bounded SVG workspace for explicit multi-hop queries.

Drag to pan and use the zoom buttons or Ctrl/Command + wheel. Focus the map and use arrows, Home, End and Enter to select. The text directory provides a separate path to the same records. Reduced-motion users skip the transition. WebGL 2 draws the topology, with cached Canvas fallback. A worker computes deterministic placement. Positions are stable within each scale and the tab retains community anchors across refreshes in the same scope.

### Browser previews

These illustrations use synthetic responses and contain no institutional evidence.

[Overview with twelve evidence types](synthetic-overview.png) · [Claim with its decision and supporting result](synthetic-record.png)

### Reading the map

Communities are groups by recorded evidence type. Proximity inside a community is a layout choice. It has no similarity, causal or temporal meaning. Aggregate curves summarize authorized recorded relationships across types. Only the individual neighborhood identifies specific endpoints. A claim or decision appears when it is a projected evidence object. The atlas does not synthesize graph objects from journal text.

Canonical reads use the orchestrator-protected graph endpoint through Mission Control. Counts and edges include only authorized records. Both endpoints and the provenance object must pass scope checks. Validity intervals apply to the edge counts. Source epoch and corpus digest guard the read. A stale or missing projection requires the existing governed projection process. The atlas performs no automatic rebuild.

Private notes use the local store on the Mission Control host. Searches, opaque IDs and source content stay separate from control-plane reads. Switching scopes cancels outstanding work, drops the previous scene, resets navigation and clears the search. Revision mismatches withhold excerpts. Canonical record reads check object ID and content digest. Private source reads check the local source identifier and source digest.

### Bounds and verification

- The overview samples up to 2,000 records across types and summarizes up to 1,000 directed type and predicate combinations. Totals count authorized records even when the sample is smaller. Filtered reads page 500 at a time under a pinned revision. The directory shows ten at once. Neighborhood queries use depth one and a 100-record traversal budget. The existing graph endpoint can also include edge provenance records.
- The PostgreSQL query uses indexed joins for authorized endpoints and provenance. Each statement has a 3.5-second timeout. A local disposable 25,000-record fixture returned the overview in 0.864 seconds, including 24,999 authorized records and 24,998 eligible edges in the counts. A source epoch change blocked further reads. This is a query measurement on synthetic data. Production latency remains unmeasured.
- Local checks cover authorization, pagination, private isolation, late responses, revision changes, layout stability, keyboard and pointer navigation, GPU context loss, narrow screens and compatibility with the previous path explorer.
- Build the pinned asset with `npm run build:atlas` in mission-control. Run `npm run test:atlas`, `npm run test:views`, the Mission Control pytest suite and `bash operations/test-disposable.sh` there. Run the backend knowledge atlas and knowledge graph pytest suites in backend.
- Deploy the compatible backend before the interface. Verify the canonical projection on VM2 and private data on the actual serving host. Live traversal, retrieval activity and formation animations belong to MC-ALIVE-006.
