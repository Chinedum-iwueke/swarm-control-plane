# MC-ALIVE-004 · Atlas renderer decision

**Use WebGL 2 for the atlas, with a separate Canvas 2D label and selection layer and a keyboard-accessible HTML inspector.** Cache the topology in Canvas 2D when WebGL is unavailable. Retain the existing SVG explorer for small evidence neighborhoods and as a recovery option. This phase adds an offline lab. It leaves the deployed explorer and its access limits intact.

## Evidence from the target Mac

On 31 December 2026 the lab ran in isolated Chrome 159 windows on the MacBookPro16,3 with 8 GB RAM, macOS 15.8.1 and Intel Iris Plus Graphics 645. Chrome reported ANGLE Metal. The graph measured 1,080 × 600 CSS pixels at device pixel ratio 2.

| Visible nodes | Edges | SVG | Canvas redraw | WebGL 2 | Cached Canvas | WebGL 2 repeat |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | 1,000 | 17.6 | 50.2 | 17.4 | 17.6 | 17.6 |
| 2,000 | 4,000 | 17.6 | 183.8 | 17.5 | 17.5 | 17.7 |
| 10,000 | 20,000 | 50.6 | 499.5 | 17.6 | 17.6 | 17.5 |
| 25,000 | 50,000 | 116.7 | 1,450.8 | 17.5 | 17.4 | 17.6 |

Values are p95 animation frame intervals in milliseconds. Lower is better. See the [full measurements](measurements.md), [first run](mac-chrome.json) and [fallback comparison and WebGL repeat](mac-repeat.json).

At 25,000 nodes both WebGL runs had a 16.7 ms median and zero intervals over 20 ms. The first run measured 36.8 ms keyboard and 36.7 ms pointer p95 through the second animation frame. Those input tests exercise selection on a stationary graph. The cached fallback matched camera performance within measurement variation. It has to regenerate the bitmap when topology or resolution changes. WebGL keeps geometry addressable for event highlights and future partial updates. The camera test alone cannot quantify the cost of those future updates.

At the largest size SVG used 75,004 descendant elements even with labels drawn separately. WebGL used two. The raw XY and edge arrays occupy 600,000 bytes at this size, excluding the spatial index, framebuffers, browser and driver allocations. Browser process-tree RSS was 601 MiB and 479 MiB at the two WebGL samples. The browser reuses processes across cases and RSS counts shared pages multiple times. The heap and RSS samples in the scorecard are end observations, neither peaks nor isolated renderer costs.

## Benchmark boundaries

- All four engines receive the same seeded, 24-cluster synthetic scene. Every node remains in frame during a small continuous pan and zoom. Each node contributes two links. A fixed position is retained as the fixture grows. Occlusion in dense areas is possible. Colors and layout convey no real institutional state.
- Each case uses ten warm-up frames, then 60 timed frames. The SVG baseline uses retained lines and circles under one transform. It is substantially simpler than the production SVG. Direct Canvas redraws paths each frame. Cached Canvas redraws a prerendered image. WebGL uses indexed lines and point sprites. The renderer strategies differ in antialiasing and compositing.
- Frame intervals are browser animation timestamps. First frame measures initialization through two animation callbacks after fixture creation. Browser callbacks cannot confirm physical display time or GPU completion. A median near the refresh interval does not establish a sustained production 60 FPS guarantee.
- Each case checks all eight keyboard actions, eight synthetic pointer picks and selected-label retention. The shared overlay held 32 labels in every measured frame. It tests candidate rectangles against accepted labels, prioritizes selection and checks the final layout for collisions. It does not guarantee that every mark is unobscured.
- A separate local Chromium test uses browser keyboard and mouse input at 25,000 nodes, reads the accessibility tree, checks coordinate stability, verifies visible GPU marks and simulates WebGL context loss. This is functional coverage. VoiceOver, Safari, sustained thermal load, real data, live event bursts and broad zoom changes remain to be commissioned.

## Architecture for MC-ALIVE-005 and 006

1. **Keep the existing query boundary.** The production [SVG explorer](../../src/hermes_mission_control/static/graph-explorer.js) currently slices 100 nodes and 240 edges. Its layout signature includes the entire visible set and its labels read DOM geometry. Keep the small explorer available. Add a separately authorized, bounded atlas projection for communities and requested neighborhoods. Report scope, revision, visible totals, truncation and omitted counts. Never combine canonical and private indexes or infer a missing edge.
2. **Keep stable identities across levels.** Key coordinates and selections by scope, dataset revision and object identity. Maintain a stable mapping to dense render slots. Compute community anchors and neighborhood layout in a worker. Transfer typed buffers. Use a generation number to discard old replies after scope or revision changes. Pin existing positions while adding neighbors. Cancel superseded requests and clear prior scope data before drawing the next one.
3. **Render changes on demand.** Keep GPU positions and edge indices resident. A camera change updates uniforms. A selection or timeline highlight updates the overlay. Coalesce changes into one frame and stop when idle or hidden. Keep the palette consistent with Mission Control. Encode type and state with text and shape as well as color. Under reduced motion use immediate changes.
4. **Keep navigation independent of graphics.** Use a spatial index for picking. Give the selected record first label priority, then focused paths, then cluster names. Offer search, keyboard traversal, explicit relationship choices, a virtualized text list, an accessible current selection and provenance links. Preserve focus and selection across renderer changes. The lab's numeric lookup is a fixture control only.
5. **Use the shared timeline.** Resolve MC-ALIVE-003 event identities against the authorized scene. Keep unmatched references inspectable without manufacturing traversal. Fetch a permitted neighborhood on explicit navigation. A review or publication can highlight its own recorded subject. A retrieval alone does not establish a causal path. Scope changes, gaps and historical replay must follow MC-ALIVE-001.
6. **Degrade explicitly.** If initialization fails or a context is lost, preserve camera, selection and HTML controls. Use the cached fallback for a static scale band. Invalidate on topology change and rebuild away from the interaction path. Keep search and the text list usable during regeneration. Under persistent pressure show aggregates and disclose counts. Recheck the performance budget on live data before raising production limits.

## Reproduce

From the mission-control directory on the Mac, with Chrome installed and Python 3.9 or newer, run the following. Keep the isolated window visible. The direct Canvas case at 25,000 nodes can take several minutes. The harness serves only the lab assets over loopback and closes its temporary browser profile after the run.

```sh
python3 frontend/atlas/run.py --engines svg canvas2d webgl2 > /tmp/atlas-main.json
python3 frontend/atlas/run.py --engines cached webgl2 > /tmp/atlas-repeat.json
python3 frontend/atlas/report.py /tmp/atlas-main.json /tmp/atlas-repeat.json
npm run test:atlas
npm run test:graph
```

The Chromium checks require playwright-core and its Chromium executable or ARM_A_CHROMIUM. For interactive inspection, run `python3 -m http.server 8034 --bind 127.0.0.1 --directory frontend/atlas` and open [the 25,000-node lab](http://127.0.0.1:8034/?engine=auto&size=25000). No live API or production credential is involved.
