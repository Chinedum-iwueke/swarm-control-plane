import "./vendor/knowledge-layout.js";

document.getElementById("research-panel-explore").innerHTML = `<section class="operational-band graph-explorer-band" aria-labelledby="graph-title">
            <div class="band-heading graph-heading"><div><p class="section-kicker">Canonical relationships</p><h2 id="graph-title">Knowledge graph explorer</h2></div><div class="graph-view-toggle" role="group" aria-label="Graph view"><button class="secondary active" type="button" data-graph-view="visual" aria-pressed="true">Visual</button><button class="secondary" type="button" data-graph-view="list" aria-pressed="false">Relationships</button><button class="secondary" id="graph-presentation" type="button" aria-pressed="false">Present</button><button class="secondary" id="refresh-graph" type="button" title="Refresh graph data">↻ Refresh</button></div></div>
            <div id="graph-presentation-banner" class="graph-presentation-banner" hidden><strong>Evidence presentation</strong><span>Only the selected recorded neighborhood is framed.</span><span id="graph-presentation-demo" hidden>Synthetic demonstration. Not canonical evidence.</span><button id="graph-presentation-exit" class="secondary" type="button">Exit presentation</button></div>
            <div class="graph-scope-bar"><div class="graph-scope-toggle" role="group" aria-label="Graph extent"><button class="secondary active" type="button" data-graph-extent="global" aria-pressed="true">Global map</button><button class="secondary" type="button" data-graph-extent="local" aria-pressed="false">Local focus</button></div>
              <label>Evidence boundary<select id="graph-scope"><option value="canonical">Canonical corpus</option><option value="private">Private local notes</option></select></label>
              <p id="graph-boundary" class="graph-boundary">Canonical evidence only. Views are capped at 100 nodes and never mix access boundaries.</p>
            </div>
            <div id="graph-landscape-summary" class="graph-landscape-summary" aria-live="polite"></div><form id="graph-query-form" class="graph-query-form"><label>Project<select id="graph-project"><option value="">All projects</option><option value="systematic-research">Systematic research</option></select></label><label>As of<input id="graph-as-of" type="datetime-local"></label><label>Direction<select id="graph-direction"><option value="both">Both</option><option value="outgoing">Outgoing</option><option value="incoming">Incoming</option></select></label><label>Depth<select id="graph-depth"><option value="1">1 hop</option><option value="2" selected>2 hops</option><option value="3">3 hops</option></select></label>
              <label>Relationships<select id="graph-predicate"><option value="">All types</option><option value="supports">Supports</option><option value="contradicts">Contradicts</option><option value="derived_from">Derived from</option><option value="uses_method">Uses method</option><option value="uses_dataset">Uses dataset</option><option value="produced_result">Produced result</option><option value="reviews">Reviews</option><option value="decides_on">Decides on</option><option value="cites">Cites</option><option value="mentions">Mentions (private)</option></select></label><label>Evidence type<select id="graph-object-type"><option value="">All types</option><option value="source">Source</option><option value="edition">Edition</option><option value="research_candidate">Research candidate</option><option value="hypothesis">Hypothesis</option><option value="claim">Claim</option><option value="method">Method</option><option value="dataset">Dataset</option><option value="episode">Episode</option><option value="run">Run</option><option value="result">Result</option><option value="review">Review</option><option value="decision">Decision</option><option value="belief">Belief</option></select></label>
              <button id="graph-expand" class="secondary" type="submit" disabled>Explore selected</button></form>
            <div class="graph-find-row"><label class="search-field"><span>⌕</span><input id="graph-find" type="search" placeholder="Find a node by title"></label><span id="graph-find-count" class="muted"></span><div id="graph-find-results" class="graph-find-results" role="listbox" aria-label="Matching graph nodes"></div></div>
            <form id="graph-path-form" class="graph-path-form">
              <div><p class="section-kicker">Evidence path</p><span>Trace an explicit relation chain between two visible records.</span></div>
              <label>From<select id="graph-path-source" aria-label="Path source"><option value="">Select source</option></select></label>
              <label>To<select id="graph-path-target" aria-label="Path target"><option value="">Select target</option></select></label>
              <button class="secondary" type="submit">Find path</button>
              <button id="graph-clear-path" class="text-button" type="button" hidden>Clear path</button>
              <span id="graph-path-status" role="status" aria-live="polite"></span>
            </form>
            <div id="graph" class="graph-explorer" aria-live="polite"></div>
          </section>`;
const GRAPH_CANVAS_WIDTH = 1200;
const GRAPH_CANVAS_HEIGHT = 720;
const GRAPH_LABELED_NODE_TYPES = new Set(["claim", "hypothesis", "research_candidate", "method"]);
restoreGraphViewState();

const classic=document.querySelector(".graph-explorer-band");
const atlasHost=document.createElement("section");
atlasHost.className="knowledge-atlas";
classic.before(atlasHost);
const atlasButton=document.createElement("button");
atlasButton.className="secondary";
atlasButton.textContent="← Knowledge atlas";
classic.prepend(atlasButton);
let atlas, classicMode=false, generation=0;
function clearGraph() {
  generation++;
  state.graphEvidenceCache.clear();
  clearTimeout(state.graphSearchTimer);state.graphSearchHits=[];
  state.graphData=null;state.graphSelectedId=null;state.graphPath=[];state.graphFocusId=null;
  state.graphLayout.clear();state.graphLayoutSignature=null;
  for(const id of ["graph","graph-landscape-summary","graph-path-source","graph-path-target","graph-find-results","graph-path-status"]) {
    document.getElementById(id)?.replaceChildren();
  }
  document.getElementById("graph-find").value="";
}
atlasButton.onclick=()=>{
  if(document.body.classList.contains("graph-presentation"))toggleGraphPresentation(false);
  classicMode=false;
  clearGraph();
  void openWorkspace();
};
async function openClassic(rootId) {
  atlas?.dispose();atlas=null;
  clearGraph();
  classicMode=true;atlasHost.hidden=true;classic.hidden=false;
  if(rootId && !state.demo){
    state.graphScope=String(rootId).startsWith("private-")?"private":"canonical";
    state.graphObjectType="";state.graphPredicate="";
    document.getElementById("graph-object-type").value="";
    document.getElementById("graph-predicate").value="";
    syncGraphControls();
    return queryGraphRoot(rootId);
  }
  return loadGraph();
}
export async function openWorkspace(rootId,refresh=false) {
  if(rootId)return openClassic(rootId);
  if(classicMode) {
    if(!refresh && state.graphData)return renderGraph(state.graphData);
    return loadGraph();
  }
  classic.hidden=true;atlasHost.hidden=false;
  if(atlas)return refresh?atlas.refresh():atlas.ready;
  const id=++generation;
  atlasHost.textContent="Loading knowledge atlas…";
  try{
    const {mountAtlas}=await import("./knowledge-atlas.js");
    if(id!==generation)return;
    atlas=mountAtlas(atlasHost,openClassic);
    await atlas.ready;
  }catch{
    if(id===generation)await openClassic();
  }
}

document.getElementById("refresh-graph").addEventListener("click", loadGraph);
document.getElementById("graph-presentation").addEventListener("click", toggleGraphPresentation);
document.getElementById("graph-presentation-exit").addEventListener("click", () => toggleGraphPresentation(false));
document.getElementById("graph-find").addEventListener("input", scheduleGraphSearch);
document.querySelectorAll("[data-graph-view]").forEach((button) => {
  button.addEventListener("click", () => {
    state.graphView = button.dataset.graphView;
    document.querySelectorAll("[data-graph-view]").forEach((item) => {
      const active = item === button;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    if (state.graphData) renderGraph(state.graphData);
  });
});
document.getElementById("graph-query-form").addEventListener("submit", querySelectedGraphNode);
document.getElementById("graph-path-form").addEventListener("submit", queryGraphPath);
document.getElementById("graph-clear-path").addEventListener("click", clearGraphPath);
document.getElementById("graph-scope").addEventListener("change", (event) => {
  clearGraph();
  state.graphScope = event.target.value;
  state.graphSelectedId = null;
  state.graphPath = [];
  saveGraphViewState();
  loadGraph();
});
document.querySelectorAll("[data-graph-extent]").forEach((button) => {
  button.addEventListener("click", () => {
    state.graphExtent = button.dataset.graphExtent;
    document.querySelectorAll("[data-graph-extent]").forEach((item) => {
      const active = item === button;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    saveGraphViewState();
    if (state.graphExtent === "global") loadGraph();
    else if (state.graphSelectedId) queryGraphRoot(state.graphSelectedId);
  });
});
["graph-project", "graph-as-of", "graph-direction", "graph-depth", "graph-predicate", "graph-object-type"].forEach((id) => {
  document.getElementById(id).addEventListener("change", () => {
    saveGraphViewState();
    if (state.graphExtent === "global" && state.graphScope === "canonical") loadGraph();
    else if (id === "graph-object-type" && state.graphData) renderGraph(state.graphData);
  });
});
async function loadGraph() {
  const readId=++generation;
  try {
    if (state.demo) {
      renderGraph(state.dashboard?.graph || { nodes: [], edges: [], scope: "demonstration" });
      return;
    }
    state.graphExtent = "global";
    const graph = state.graphScope === "canonical"
      ? await request("/api/knowledge/graph/landscape", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(graphLandscapeFilters()),
      })
      : await request("/api/knowledge/graph?scope=private&limit=100");
    if(readId!==generation)return;
    renderGraph(graph);
    saveGraphViewState();
  } catch (error) {
    if(readId!==generation)return;
    document.getElementById("graph").innerHTML = empty(`Knowledge graph unavailable: ${error.message}`);
  }
}

function renderGraph(graph) {
  state.graphData = graph;
  renderResearchWorkspaceStatus();
  syncGraphControls();
  document.querySelectorAll("[data-graph-view]").forEach((item) => {
    const active = item.dataset.graphView === state.graphView;
    item.classList.toggle("active", active);
    item.setAttribute("aria-pressed", String(active));
  });
  const selectedType = document.getElementById("graph-object-type").value;
  const nodes = (graph.nodes || []).filter((node) => !selectedType || String(node.object_type || node.kind) === selectedType).slice(0, 100);
  const nodeMap = new Map(nodes.map((node) => [String(node.id), node]));
  const edges = (graph.edges || []).filter((edge) => nodeMap.has(String(edge.source)) && nodeMap.has(String(edge.target))).slice(0, 240);
  if (!nodes.length) {
    renderGraphLandscapeSummary(graph, [], []);
    document.getElementById("graph").innerHTML = empty("Build the canonical graph projection to explore research lineage.");
    return;
  }
  if (!nodeMap.has(String(state.graphSelectedId))) state.graphSelectedId = String(nodes[0].id);
  if (state.graphFocusId && !nodeMap.has(String(state.graphFocusId))) state.graphFocusId = null;
  const selected = nodeMap.get(String(state.graphSelectedId));
  const focus = graphFocusSets(edges, state.graphFocusId, state.graphFocusDepth);
  document.getElementById("graph-expand").disabled = !selected;
  const positions = graphPositions(nodes, edges);
  renderGraphLandscapeSummary(graph, nodes, edges);
  const visibleTypes = [...new Set(nodes.map((node) => String(node.object_type || node.kind || "evidence")))];
  const visual = `
    <div class="graph-canvas-shell">
      <div class="graph-canvas-toolbar" role="group" aria-label="Graph zoom controls">
        <button type="button" class="icon-button" data-graph-fullscreen aria-label="Expand knowledge graph" title="Expand knowledge graph">${window.missionIcon('Maximize')}</button>
        <button type="button" class="icon-button" data-graph-motion aria-label="Toggle graph presentation motion" title="Toggle graph presentation motion">${window.missionIcon('Play')}</button>
        <span class="graph-motion-label" hidden>Presentation motion · not live research</span>
        <button type="button" class="icon-button" data-graph-zoom="in" aria-label="Zoom in" title="Zoom in">+</button>
        <button type="button" class="icon-button" data-graph-zoom="out" aria-label="Zoom out" title="Zoom out">−</button>
        <button type="button" class="icon-button graph-fit" data-graph-zoom="fit" aria-label="Fit graph" title="Fit graph">Fit</button>
        <button type="button" class="icon-button graph-fit" data-graph-zoom="selection" aria-label="Fit selected evidence" title="Fit selected evidence">Selection</button>
      </div>
      <svg id="knowledge-graph-svg" class="knowledge-graph-svg" width="${GRAPH_CANVAS_WIDTH}" height="${GRAPH_CANVAS_HEIGHT}" viewBox="0 0 ${GRAPH_CANVAS_WIDTH} ${GRAPH_CANVAS_HEIGHT}" role="application" aria-labelledby="graph-svg-title graph-svg-desc" aria-label="Interactive evidence graph. Drag nodes to arrange, drag the background to pan, and scroll to zoom.">
        <title id="graph-svg-title">Canonical research relationship graph</title>
        <desc id="graph-svg-desc">${nodes.length} evidence nodes and ${edges.length} visible relationships. Use the Relationships view for a keyboard-first adjacency list.</desc>
        <defs><marker id="graph-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z"></path></marker></defs>
        <g id="graph-viewport" transform="translate(${state.graphTransform.x} ${state.graphTransform.y}) scale(${state.graphTransform.scale})">
          <g class="graph-links">${edges.map((edge) => graphEdgeSvg(edge, positions, graphEdgeInFocusedPath(edge), focus)).join("")}</g>
          <g class="graph-nodes">${nodes.map((node, index) => graphNodeSvg(node, positions.get(String(node.id)), index, String(node.id) === String(state.graphSelectedId), state.graphPath.includes(String(node.id)), focus)).join("")}</g>
        </g>
      </svg>
      <div class="graph-legend">${visibleTypes.slice(0, 9).map((type) => `<span><i class="legend-shape ${escapeHtml(type)}"></i>${escapeHtml(humanize(type))}</span>`).join("")}${edges.some((edge) => edge.predicate === "supports") ? '<span><i class="legend-line supports"></i>Supports</span>' : ""}${edges.some((edge) => edge.predicate === "contradicts") ? '<span><i class="legend-line contradicts"></i>Contradicts</span>' : ""}</div>
    </div>`;
  const relationships = `
    <div class="graph-adjacency" role="list" aria-label="Visible graph relationships">
      ${edges.length ? edges.map((edge) => graphRelationshipRow(edge, nodeMap, graphEdgeInFocusedPath(edge), focus)).join("") : empty("The selected bounded view contains no explicit relationships.")}
    </div>`;
  document.getElementById("graph").innerHTML = `
    <div class="projection-meta"><span>${escapeHtml(state.graphExtent === "global" ? "Knowledge landscape" : "Local focus")}</span><span>${escapeHtml(state.graphScope)} boundary</span><span>${escapeHtml(graph.projection_version || "local-knowledge-v1")}</span><span>${nodes.length.toLocaleString()} visible nodes</span><span>${edges.length.toLocaleString()} relationships</span><span class="mono">${escapeHtml(shortHash(graph.query_digest || graph.corpus_digest || ""))}</span>${graph.truncated ? `<span>${escapeHtml(graphTruncationLabel(graph))}</span>` : ""}<span>${graph.built_at || graph.generated_at ? `Published ${escapeHtml(relativeTime(graph.built_at || graph.generated_at))}` : "Projection time unavailable"}</span></div>
    <div class="graph-workspace">
      <div class="graph-primary">${state.graphView === "visual" ? visual : relationships}</div>
      ${graphSelectionPanel(selected, edges, nodeMap)}
    </div>`;
  bindGraphInteractions(nodeMap);
  window.InstitutionMotion?.graphControls();
  arrangeGraphLabels();
  populateGraphPathControls(nodes);
  renderGraphFindResults();
  saveGraphViewState();
  hydrateGraphSelection(selected);
}

function graphLandscapeFilters() {
  const project = document.getElementById("graph-project")?.value || null;
  const objectType = document.getElementById("graph-object-type")?.value || null;
  const predicate = document.getElementById("graph-predicate")?.value || null;
  const asOfValue = document.getElementById("graph-as-of")?.value || null;
  return {
    project,
    object_types: objectType ? [objectType] : [],
    predicates: predicate && predicate !== "mentions" ? [predicate] : [],
    as_of: asOfValue ? new Date(asOfValue).toISOString() : null,
    max_nodes: 100,
    max_edges: 240,
  };
}

function graphTruncationLabel(graph) {
  const reasons = graph.truncation_reasons || graph.truncation?.reasons || [];
  return reasons.length ? `Bounded: ${reasons.map(humanize).join(", ")}` : "Bounded at query limit";
}

function renderGraphLandscapeSummary(graph, visibleNodes, visibleEdges) {
  const element = document.getElementById("graph-landscape-summary");
  if (!element) return;
  if (state.graphExtent !== "global" || state.graphScope !== "canonical" || !graph.selection) {
    element.hidden = true;
    element.innerHTML = "";
    return;
  }
  const facets = graph.node_facets || [];
  const selectedType = document.getElementById("graph-object-type").value;
  const corpusNodes = Number(graph.corpus_node_count || visibleNodes.length);
  const corpusEdges = Number(graph.corpus_edge_count || visibleEdges.length);
  const corpusLabel = state.demo ? "Demonstration corpus" : "Institutional corpus";
  element.hidden = false;
  element.innerHTML = `
    <div class="landscape-measure"><span>${corpusLabel}</span><strong>${corpusNodes.toLocaleString()}</strong><small>${state.demo ? "synthetic objects" : "canonical objects"}</small></div>
    <div class="landscape-measure"><span>Recorded relations</span><strong>${corpusEdges.toLocaleString()}</strong><small>projected edges</small></div>
    <div class="landscape-measure"><span>Representative view</span><strong>${visibleNodes.length} / ${visibleEdges.length}</strong><small>nodes / relations</small></div>
    <div class="landscape-facets" role="group" aria-label="Filter landscape by evidence category">
      <button type="button" class="landscape-facet${selectedType ? "" : " active"}" data-landscape-type="" aria-pressed="${String(!selectedType)}"><span>All visible</span><strong>${(graph.nodes || []).length}</strong></button>
      ${facets.filter((facet) => (graph.nodes || []).some((node) => String(node.object_type || node.kind) === String(facet.value))).map((facet) => `<button type="button" class="landscape-facet${selectedType === facet.value ? " active" : ""}" data-landscape-type="${escapeHtml(facet.value)}" aria-pressed="${String(selectedType === facet.value)}"><span>${escapeHtml(humanize(facet.value))}</span><strong>${Number(facet.count).toLocaleString()}</strong></button>`).join("")}
    </div>
    <p class="landscape-disclosure">${state.demo ? "Synthetic demonstration view. No displayed object is canonical evidence." : `Representative sample, not corpus completeness. Selection is ${escapeHtml(humanize(graph.selection.strategy || "bounded"))}; filters and access policy are applied by the canonical evidence service.`}</p>`;
  element.querySelectorAll("[data-landscape-type]").forEach((button) => {
    button.addEventListener("click", () => {
      document.getElementById("graph-object-type").value = button.dataset.landscapeType;
      state.graphObjectType = button.dataset.landscapeType;
      saveGraphViewState();
      loadGraph();
    });
  });
}

function restoreGraphViewState() {
  try {
    const saved = JSON.parse(window.localStorage.getItem("hermes.graph-view.v1") || "{}");
    if (["canonical", "private"].includes(saved.scope)) state.graphScope = saved.scope;
    if (["global", "local"].includes(saved.extent)) state.graphExtent = saved.extent;
    if (["visual", "list"].includes(saved.view)) state.graphView = saved.view;
    if (["incoming", "outgoing", "both"].includes(saved.direction)) state.graphDirection = saved.direction;
    if ([1, 2, 3].includes(Number(saved.depth))) state.graphDepth = Number(saved.depth);
    state.graphPredicate = String(saved.predicate || "");
    state.graphObjectType = String(saved.objectType || "");
    state.graphSelectedId = saved.selectedId ? String(saved.selectedId) : null;
    state.graphProject = String(saved.project || "");
    state.graphAsOf = String(saved.asOf || "");
    if (saved.transform && [saved.transform.scale, saved.transform.x, saved.transform.y].every(Number.isFinite)) {
      state.graphTransform = saved.transform;
    }
  } catch (_) {
    window.localStorage.removeItem("hermes.graph-view.v1");
  }
}

function saveGraphViewState() {
  const payload = {
    scope: state.graphScope,
    extent: state.graphExtent,
    view: state.graphView,
    direction: document.getElementById("graph-direction")?.value || state.graphDirection || "both",
    depth: Number(document.getElementById("graph-depth")?.value || state.graphDepth || 2),
    predicate: document.getElementById("graph-predicate")?.value || "",
    objectType: document.getElementById("graph-object-type")?.value || "",
    project: document.getElementById("graph-project")?.value || "",
    asOf: document.getElementById("graph-as-of")?.value || "",
    selectedId: state.graphSelectedId,
    transform: state.graphTransform,
  };
  window.localStorage.setItem("hermes.graph-view.v1", JSON.stringify(payload));
}

function syncGraphControls() {
  document.getElementById("graph-scope").value = state.graphScope;
  if (state.graphDirection) document.getElementById("graph-direction").value = state.graphDirection;
  if (state.graphDepth) document.getElementById("graph-depth").value = String(state.graphDepth);
  if (state.graphPredicate != null) document.getElementById("graph-predicate").value = state.graphPredicate;
  if (state.graphObjectType != null) document.getElementById("graph-object-type").value = state.graphObjectType;
  if (state.graphProject != null) document.getElementById("graph-project").value = state.graphProject;
  if (state.graphAsOf != null) document.getElementById("graph-as-of").value = state.graphAsOf;
  const mentions = document.querySelector('#graph-predicate option[value="mentions"]');
  mentions.disabled = state.graphScope !== "private";
  if (state.graphScope !== "private" && document.getElementById("graph-predicate").value === "mentions") document.getElementById("graph-predicate").value = "";
  document.querySelectorAll("[data-graph-extent]").forEach((item) => {
    const active = item.dataset.graphExtent === state.graphExtent;
    item.classList.toggle("active", active);
    item.setAttribute("aria-pressed", String(active));
  });
  document.getElementById("graph-boundary").textContent = state.demo
    ? "Synthetic demonstration relationships only. No item in this map is canonical evidence."
    : state.graphScope === "canonical"
    ? "Canonical control-plane evidence only. Views are capped at 100 nodes and never mix access boundaries."
    : "Private Mac-local notes only. Opaque identities never cross into the canonical graph.";
}

function populateGraphPathControls(nodes) {
  const options = nodes.map((node) => `<option value="${escapeHtml(node.id)}">${escapeHtml(truncate(node.label || node.name || node.id, 64))}</option>`).join("");
  const source = document.getElementById("graph-path-source");
  const target = document.getElementById("graph-path-target");
  const priorSource = source.value || state.graphSelectedId || "";
  const priorTarget = target.value;
  source.innerHTML = `<option value="">Select source</option>${options}`;
  target.innerHTML = `<option value="">Select target</option>${options}`;
  if (nodes.some((node) => String(node.id) === String(priorSource))) source.value = priorSource;
  if (nodes.some((node) => String(node.id) === String(priorTarget))) target.value = priorTarget;
}

function graphEdgeInFocusedPath(edge) {
  if (state.graphPath.length < 2) return false;
  for (let index = 0; index < state.graphPath.length - 1; index += 1) {
    const left = state.graphPath[index];
    const right = state.graphPath[index + 1];
    if ((String(edge.source) === left && String(edge.target) === right) || (String(edge.source) === right && String(edge.target) === left)) return true;
  }
  return false;
}

function graphFocusSets(edges, focusId, maxDepth = 1) {
  const nodes = new Set(focusId ? [String(focusId)] : []);
  const expanded = new Set();
  const relations = new Set();
  if (!focusId) return { active: false, nodes, relations };
  let frontier = new Set([String(focusId)]);
  for (let depth = 0; depth < Math.max(1, Math.min(5, maxDepth)); depth += 1) {
    const next = new Set();
    edges.forEach((edge) => {
      const source = String(edge.source);
      const target = String(edge.target);
      if (!frontier.has(source) && !frontier.has(target)) return;
      nodes.add(source);
      nodes.add(target);
      next.add(source);
      next.add(target);
      relations.add(String(edge.id || `${edge.source}:${edge.target}:${edge.predicate}`));
    });
    frontier.forEach((id) => expanded.add(id));
    frontier = new Set([...next].filter((id) => !expanded.has(id)));
    if (!frontier.size) break;
  }
  return { active: true, nodes, relations, depth: maxDepth };
}

function clearGraphPath() {
  state.graphPath = [];
  document.getElementById("graph-path-status").textContent = "Path focus cleared.";
  document.getElementById("graph-clear-path").hidden = true;
  if (state.graphData) renderGraph(state.graphData);
}

async function queryGraphPath(event) {
  const readId=++generation;
  event.preventDefault();
  const source = document.getElementById("graph-path-source").value;
  const target = document.getElementById("graph-path-target").value;
  const status = document.getElementById("graph-path-status");
  if (!source || !target || source === target) {
    status.textContent = "Choose two different visible records.";
    return;
  }
  status.textContent = "Tracing explicit relations…";
  try {
    const predicate = document.getElementById("graph-predicate").value;
    const objectType = document.getElementById("graph-object-type").value;
    const graph = await request("/api/knowledge/graph/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scope: state.graphScope, root_ids: [source], target_id: target, mode: "paths",
        predicates: predicate ? [predicate] : [], object_types: objectType ? [objectType] : [],
        direction: document.getElementById("graph-direction").value,
        max_depth: Math.max(2, Number(document.getElementById("graph-depth").value)), max_nodes: 100, page_size: 100,
      }),
    });
    if(readId!==generation)return;
    state.graphExtent = "local";
    state.graphPath = (graph.paths?.[0] || []).map(String);
    state.graphSelectedId = source;
    state.graphTransform = { scale: 1, x: 0, y: 0 };
    renderGraph(graph);
    status.textContent = state.graphPath.length ? `Path found across ${state.graphPath.length - 1} relation${state.graphPath.length === 2 ? "" : "s"}.` : "No explicit path exists inside the selected direction, filters, depth, and access boundary.";
    document.getElementById("graph-clear-path").hidden = !state.graphPath.length;
  } catch (error) {
    if(readId!==generation)return;
    status.textContent = `Path query unavailable: ${error.message}`;
  }
}

function openGraphEdgeInspector(edge, nodeMap) {
  const source = nodeMap.get(String(edge.source));
  const target = nodeMap.get(String(edge.target));
  const provenance = edge.provenance_object_id || edge.provenance_id;
  const semantics = graphRelationSemantics(edge.predicate || edge.relation);
  openInspector("Relationship evidence", humanize(edge.predicate || edge.relation || "related"), `<section class="detail-section"><h3>Directed recorded relation</h3><p class="edge-statement"><strong>${escapeHtml(source?.label || source?.name || edge.source)}</strong><span>${escapeHtml(humanize(edge.predicate || edge.relation || "related"))} →</span><strong>${escapeHtml(target?.label || target?.name || edge.target)}</strong></p><p class="relation-semantics ${escapeHtml(edge.predicate || edge.relation || "related")}">${escapeHtml(semantics)}</p><dl class="detail-grid"><dt>Boundary</dt><dd>${escapeHtml(state.graphScope)}</dd><dt>Access</dt><dd>${statusBadge(edge.access_class || "private")}</dd><dt>Valid from</dt><dd>${escapeHtml(edge.valid_from || "Unbounded")}</dd><dt>Valid until</dt><dd>${escapeHtml(edge.valid_until || "Current")}</dd><dt>Record digest</dt><dd class="mono">${escapeHtml(edge.record_digest || "Unavailable")}</dd><dt>Provenance</dt><dd class="mono">${escapeHtml(provenance || "Unavailable")}</dd></dl></section>${provenance && state.graphScope === "canonical" ? `<div class="inspector-actions"><button class="secondary" id="replay-edge-provenance" type="button">Replay exact citation</button><button class="secondary" id="inspect-edge-provenance" type="button">Inspect provenance record</button></div><div id="edge-provenance-result" class="edge-provenance-result"><span class="muted">Loading provenance excerpt…</span></div>` : '<p class="local-only-boundary">Private relationship evidence remains local to this Mission Control host.</p>'}`);
  if (provenance && state.graphScope === "canonical") hydrateEdgeProvenance(provenance);
  const replay = document.getElementById("replay-edge-provenance");
  if (replay) replay.onclick = async () => {
    replay.disabled = true;
    try {
      const result = await request(`/api/research/copilot/citations/${encodeURIComponent(provenance)}`);
      document.getElementById("edge-provenance-result").innerHTML = `<pre class="citation-replay">${escapeHtml(JSON.stringify(result, null, 2))}</pre>`;
    } catch (error) {
      document.getElementById("edge-provenance-result").innerHTML = empty(error.message);
    } finally {
      replay.disabled = false;
    }
  };
  const inspect = document.getElementById("inspect-edge-provenance");
  if (inspect) inspect.onclick = async () => {
    const detail = await graphEvidenceDetail(provenance);
    openGraphEvidenceRecord(detail);
  };
}

function graphRelationSemantics(predicate) {
  if (predicate === "supports") return "The source record contains evidence recorded in favor of the target proposition. This is not proof or endorsement.";
  if (predicate === "contradicts") return "The source record contains evidence recorded against the target proposition. The conflict remains preserved for review.";
  return `Direction is source → target. ${humanize(predicate || "related")} is an explicitly registered canonical edge.`;
}

async function graphEvidenceDetail(objectId) {
  const readId=generation;
  const id = String(objectId);
  let detail = state.graphEvidenceCache.get(id);
  if (!detail) {
    detail = await request(`/api/knowledge/evidence/${encodeURIComponent(id)}`);
    if(readId!==generation||state.graphScope!=="canonical")throw Error("Evidence scope changed");
    state.graphEvidenceCache.set(id, detail);
  }
  return detail;
}

function graphEvidenceExcerpt(detail) {
  const payload = detail?.record?.payload || {};
  return payload.excerpt || payload.normalized_content || payload.proposition || payload.research_question || payload.summary || payload.title || payload.name || payload.decision || "No bounded excerpt is recorded on this provenance object.";
}

async function hydrateEdgeProvenance(provenance) {
  const target = document.getElementById("edge-provenance-result");
  if (!target) return;
  try {
    const detail = await graphEvidenceDetail(provenance);
    if (!document.getElementById("edge-provenance-result")) return;
    target.innerHTML = `<p class="section-kicker">Recorded provenance excerpt</p><p class="replay-excerpt">${escapeHtml(truncate(graphEvidenceExcerpt(detail), 900))}</p><span class="mono">${escapeHtml(detail.record?.content_digest || "Digest unavailable")}</span>`;
  } catch (error) {
    target.innerHTML = `<span class="muted">Provenance unavailable: ${escapeHtml(error.message)}</span>`;
  }
}

function openGraphEvidenceRecord(detail) {
  const record = detail?.record || {};
  openInspector("Canonical provenance", record.object_type ? humanize(record.object_type) : "Evidence record", `<section class="detail-section"><h3>Recorded excerpt</h3><p class="replay-excerpt">${escapeHtml(truncate(graphEvidenceExcerpt(detail), 1600))}</p></section><dl class="detail-grid"><dt>Object</dt><dd class="mono">${escapeHtml(record.id || "Unavailable")}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(record.content_digest || "Unavailable")}</dd><dt>Authority</dt><dd>${escapeHtml(record.authority_class || "Unavailable")}</dd><dt>Project</dt><dd>${escapeHtml(record.project || "Unavailable")}</dd></dl>`);
}

function graphPositions(nodes, edges) {
  const ids = nodes.map((node) => String(node.id));
  const signature = `${state.graphData?.corpus_digest || "local"}::${ids.join("|")}::${edges.map((edge) => `${edge.source}>${edge.target}:${edge.predicate || edge.relation}`).join("|")}`;
  if (signature === state.graphLayoutSignature && state.graphLayout.size) return state.graphLayout;
  if (!window.InvarianceGraphLayout) throw new Error("Pinned graph layout runtime is unavailable.");
  const positions = window.InvarianceGraphLayout.layout(nodes, edges, signature);
  state.graphLayoutSignature = signature;
  state.graphLayout = positions;
  return positions;
}

function graphNodeSvg(node, position, index, selected, inPath = false, focus = { active: false, nodes: new Set() }) {
  const type = String(node.object_type || node.kind || "evidence");
  const label = String(node.label || node.name || node.id);
  const shape = type === "claim" || type === "dataset" ? `<rect x="-10" y="-10" width="20" height="20" rx="2"></rect>` : type === "result" || type === "decision" ? `<path d="M 0 -12 L 12 0 L 0 12 L -12 0 Z"></path>` : `<circle r="10"></circle>`;
  const dimmed = focus.active && !focus.nodes.has(String(node.id));
  const showLabel = GRAPH_LABELED_NODE_TYPES.has(type) || index < 10 || selected || inPath || (focus.active && !dimmed);
  const labelLines = graphNodeLabelLines(label);
  const labelSvg = `<g class="graph-node-caption" data-label-priority="${selected ? 3 : inPath ? 2 : showLabel ? 1 : 0}"><line class="graph-caption-tether" x1="11" y1="0" x2="17" y2="0"></line><text class="graph-node-label" text-anchor="start" x="20" y="${labelLines.length > 1 ? -3 : 4}">${labelLines.map((line, lineIndex) => `<tspan x="20" dy="${lineIndex === 0 ? 0 : 14}">${escapeHtml(line)}</tspan>`).join("")}</text></g>`;
  return `<g class="graph-node-svg type-${escapeHtml(type)}${selected ? " selected" : ""}${inPath ? " path-focus" : ""}${dimmed ? " dimmed" : ""}" transform="translate(${position.x} ${position.y})" data-graph-node="${escapeHtml(node.id)}" tabindex="0" role="button" aria-pressed="${selected}" aria-label="${escapeHtml(label)}, ${escapeHtml(type)}${inPath ? ", on focused path" : ""}${dimmed ? ", outside evidence focus" : ""}"><title>${escapeHtml(label)} · ${escapeHtml(humanize(type))}</title>${shape}${labelSvg}</g>`;
}

function arrangeGraphLabels() {
  const nodes = [...document.querySelectorAll(".graph-node-svg")];
  if (!nodes.length) return;
  const overlaps = (a, b) => a.left < b.right + 4 && a.right + 4 > b.left && a.top < b.bottom + 4 && a.bottom + 4 > b.top;
  const shapes = nodes.map((node) => node.querySelector(":scope > circle, :scope > rect, :scope > path").getBoundingClientRect());
  const labels = nodes.map((node, index) => {
    if (!node.dataset.labelOrder) node.dataset.labelOrder = String(index + 1);
    const caption = node.querySelector(".graph-node-caption");
    caption.classList.remove("label-occluded");
    return { node, caption, index, priority: Number(caption.dataset.labelPriority), bounds: caption.querySelector("text").getBoundingClientRect() };
  }).sort((a, b) => b.priority - a.priority || a.index - b.index);
  const occupied = [];
  for (const label of labels) {
    const collides = () => occupied.some((bounds) => overlaps(label.bounds, bounds)) || shapes.some((bounds, index) => index !== label.index && overlaps(label.bounds, bounds));
    let collision = collides();
    if (collision && label.priority !== 3) {
      const text = label.caption.querySelector("text");
      const left = text.getAttribute("x") !== "-20";
      text.setAttribute("x", left ? "-20" : "20");
      text.style.textAnchor = left ? "end" : "start";
      text.querySelectorAll("tspan").forEach((span) => span.setAttribute("x", left ? "-20" : "20"));
      label.caption.querySelector("line").setAttribute("x1", left ? "-11" : "11");
      label.caption.querySelector("line").setAttribute("x2", left ? "-17" : "17");
      label.bounds = text.getBoundingClientRect();
      collision = collides();
    }
    const visible = label.priority === 3 || (label.priority > 0 && !label.node.classList.contains("dimmed") && !collision);
    label.caption.classList.toggle("label-occluded", !visible);
    if (visible) occupied.push(label.bounds);
    // Keep the inspected title above neighboring nodes without changing layout.
    const raise = () => {
      const focused = document.activeElement === label.node;
      if (label.node.parentNode.lastElementChild !== label.node) {
        label.node.parentNode.appendChild(label.node);
        if (focused) label.node.focus({ preventScroll: true });
      }
    };
    label.node.onpointerenter = label.node.onfocus = raise;
  }
}

function graphNodeLabelLines(label) {
  const words = String(label).trim().split(/\s+/);
  const lines = [];
  for (const word of words) {
    const candidate = lines.length ? `${lines.at(-1)} ${word}` : word;
    if (candidate.length <= 30 && lines.length) lines[lines.length - 1] = candidate;
    else if (lines.length < 2) lines.push(truncate(word, 30));
    else break;
  }
  if (!lines.length) return [truncate(String(label), 30)];
  const represented = lines.join(" ");
  if (represented.length < String(label).trim().length) lines[lines.length - 1] = `${truncate(lines.at(-1), 27)}…`;
  return lines;
}

function graphEdgeSvg(edge, positions, inPath = false, focus = { active: false, relations: new Set() }) {
  const source = positions.get(String(edge.source));
  const target = positions.get(String(edge.target));
  const id = String(edge.id || `${edge.source}:${edge.target}:${edge.predicate}`);
  const focused = focus.active && focus.relations.has(id);
  const label = humanize(edge.predicate || edge.relation || "related");
  return `<g class="graph-edge-group${focus.active && !focused ? " dimmed" : ""}${focused || inPath ? " label-visible" : ""}"><line class="graph-link predicate-${escapeHtml(edge.predicate || edge.relation || "related")}${inPath ? " path-focus" : ""}${focused ? " evidence-focus" : ""}" data-graph-edge="${escapeHtml(id)}" data-edge-source="${escapeHtml(edge.source)}" data-edge-target="${escapeHtml(edge.target)}" x1="${source.x}" y1="${source.y}" x2="${target.x}" y2="${target.y}" marker-end="url(#graph-arrow)" tabindex="0" role="button" aria-label="Inspect directed ${escapeHtml(label)} relationship"><title>${escapeHtml(label)} · source to target</title></line>${!focus.active || focused ? `<text class="graph-edge-label" data-edge-label-source="${escapeHtml(edge.source)}" data-edge-label-target="${escapeHtml(edge.target)}" x="${(source.x + target.x) / 2}" y="${(source.y + target.y) / 2 - 5}">${escapeHtml(label)} →</text>` : ""}</g>`;
}

function graphRelationshipRow(edge, nodeMap, inPath = false, focus = { active: false, relations: new Set() }) {
  const source = nodeMap.get(String(edge.source));
  const target = nodeMap.get(String(edge.target));
  const id = String(edge.id || `${edge.source}:${edge.target}:${edge.predicate}`);
  return `<div class="graph-relationship${inPath ? " path-focus" : ""}${focus.active && !focus.relations.has(id) ? " dimmed" : ""}" role="listitem"><button type="button" data-graph-node="${escapeHtml(source.id)}">${escapeHtml(source.label || source.name)}</button><button class="relationship-predicate ${escapeHtml(edge.predicate || edge.relation)}" type="button" data-graph-edge="${escapeHtml(id)}" aria-label="Inspect ${escapeHtml(humanize(edge.predicate || edge.relation))} relationship">${escapeHtml(humanize(edge.predicate || edge.relation))}</button><button type="button" data-graph-node="${escapeHtml(target.id)}">${escapeHtml(target.label || target.name)}</button></div>`;
}

function graphSelectionPanel(node, edges, nodeMap) {
  const related = edges.filter((edge) => String(edge.source) === String(node.id) || String(edge.target) === String(node.id));
  const recordClass = state.demo ? "Synthetic demonstration" : state.graphScope === "canonical" ? "Canonical evidence object" : "Private local projection";
  const supporting = related.filter((edge) => edge.predicate === "supports").length;
  const opposing = related.filter((edge) => edge.predicate === "contradicts").length;
  return `<aside class="graph-selection" aria-label="Selected graph node">
    <p class="section-kicker">Selected evidence</p><h3>${escapeHtml(node.label || node.name)}</h3>
    <dl class="detail-grid"><dt>Record</dt><dd>${escapeHtml(recordClass)}</dd><dt>Type</dt><dd>${escapeHtml(node.object_type || node.kind)}</dd><dt>Project</dt><dd>${escapeHtml(node.project || "Local knowledge")}</dd><dt>Access</dt><dd>${statusBadge(state.demo ? "demo" : node.access_class || "private")}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(shortHash(node.content_digest || "Unavailable"))}</dd><dt>Visible links</dt><dd>${related.length.toLocaleString()}</dd><dt>Evidence</dt><dd>${supporting} supporting / ${opposing} opposing</dd></dl>
    <div class="graph-selection-actions"><button class="secondary" type="button" data-graph-focus="${escapeHtml(node.id)}" aria-pressed="${String(String(state.graphFocusId) === String(node.id))}">${String(state.graphFocusId) === String(node.id) ? "Clear focus" : "Focus evidence"}</button>${String(state.graphFocusId) === String(node.id) ? `<button class="secondary" type="button" data-graph-focus-expand="${escapeHtml(node.id)}" ${state.graphFocusDepth >= 5 ? "disabled" : ""}>Expand focus · ${state.graphFocusDepth} hop${state.graphFocusDepth === 1 ? "" : "s"}</button>` : ""}<button class="secondary" type="button" data-graph-replay="${escapeHtml(node.id)}">${(node.object_type || node.kind) === "episode" ? "Replay episode" : "Replay evidence"}</button><button class="text-button" type="button" data-graph-neighbors="${escapeHtml(node.id)}">Query wider neighborhood</button></div>
    <div class="graph-guided-navigation" role="group" aria-label="Guided neighborhood navigation"><button type="button" class="text-button" data-graph-guide="previous">← Previous</button><span>${related.length} recorded adjacent relation${related.length === 1 ? "" : "s"}</span><button type="button" class="text-button" data-graph-guide="next">Next →</button></div>
    <div id="graph-selection-hydration" class="graph-selection-hydration"><span class="muted">Loading canonical record…</span></div>
    <div class="selection-neighbors">${related.slice(0, 6).map((edge) => { const other = nodeMap.get(String(edge.source) === String(node.id) ? String(edge.target) : String(edge.source)); return `<button type="button" data-graph-node="${escapeHtml(other.id)}"><span>${escapeHtml(humanize(edge.predicate || edge.relation))}</span>${escapeHtml(other.label || other.name)}</button>`; }).join("") || `<span class="muted">No visible neighbors.</span>`}</div>
  </aside>`;
}

async function hydrateGraphSelection(node) {
  const target = document.getElementById("graph-selection-hydration");
  if (!target || !node || state.demo || state.graphScope !== "canonical") {
    if (target) target.innerHTML = "";
    return;
  }
  const id = String(node.id);
  try {
    let detail = state.graphEvidenceCache.get(id);
    if (!detail) {
      detail = await graphEvidenceDetail(id);
    }
    if (String(state.graphSelectedId) !== id || !document.getElementById("graph-selection-hydration")) return;
    const payload = detail.record?.payload || {};
    const ancestors = detail.lineage?.ancestors?.length || 0;
    const descendants = detail.lineage?.descendants?.length || 0;
    const summary = payload.research_question || payload.proposition || payload.name || payload.decision || payload.title || payload.summary;
    target.innerHTML = `<div class="hydrated-record"><p class="section-kicker">Canonical record</p>${summary ? `<p>${escapeHtml(summary)}</p>` : ""}<dl class="detail-grid"><dt>Authority</dt><dd>${escapeHtml(detail.record?.authority_class || "Unavailable")}</dd><dt>Version</dt><dd>${escapeHtml(detail.record?.content_version || "Unavailable")}</dd><dt>Lineage</dt><dd>${ancestors} ancestors / ${descendants} descendants</dd><dt>Created</dt><dd>${escapeHtml(detail.record?.created_at ? relativeTime(detail.record.created_at) : "Unavailable")}</dd></dl></div>`;
  } catch (error) {
    if (String(state.graphSelectedId) === id) target.innerHTML = `<span class="muted">Canonical detail unavailable: ${escapeHtml(error.message)}</span>`;
  }
}

function bindGraphInteractions(nodeMap) {
  const root = document.getElementById("graph");
  root.onclick = (event) => {
    const zoom = event.target.closest("[data-graph-zoom]");
    if (zoom) {
      if (zoom.dataset.graphZoom === "fit") state.graphTransform = { scale: 1, x: 0, y: 0 };
      else if (zoom.dataset.graphZoom === "selection") fitGraphSelection();
      else state.graphTransform.scale = Math.max(.45, Math.min(2.8, state.graphTransform.scale * (zoom.dataset.graphZoom === "in" ? 1.2 : .8)));
      return renderGraph(state.graphData);
    }
    const focus = event.target.closest("[data-graph-focus]");
    if (focus) {
      const clearing = String(state.graphFocusId) === String(focus.dataset.graphFocus);
      state.graphFocusId = clearing ? null : focus.dataset.graphFocus;
      state.graphFocusDepth = 1;
      return renderGraph(state.graphData);
    }
    const focusExpand = event.target.closest("[data-graph-focus-expand]");
    if (focusExpand) {
      state.graphFocusDepth = Math.min(5, state.graphFocusDepth + 1);
      return renderGraph(state.graphData);
    }
    const guide = event.target.closest("[data-graph-guide]");
    if (guide) return navigateGraphNeighborhood(guide.dataset.graphGuide, nodeMap);
    const replay = event.target.closest("[data-graph-replay]");
    if (replay) return replayGraphEvidence(nodeMap.get(replay.dataset.graphReplay));
    const neighbors = event.target.closest("[data-graph-neighbors]");
    if (neighbors) return queryGraphRoot(neighbors.dataset.graphNeighbors);
    const edgeElement = event.target.closest("[data-graph-edge]");
    if (edgeElement) {
      const edge = (state.graphData?.edges || []).find((item) => String(item.id || `${item.source}:${item.target}:${item.predicate}`) === String(edgeElement.dataset.graphEdge));
      if (edge) return openGraphEdgeInspector(edge, nodeMap);
    }
    if (state.graphDragging) return;
    const element = event.target.closest("[data-graph-node]");
    if (!element) return;
    const node = nodeMap.get(String(element.dataset.graphNode));
    if (!node) return;
    state.graphSelectedId = String(node.id);
    addResearchContext({ id: node.id, label: node.label || node.name, type: node.object_type || node.kind, digest: node.content_digest });
    renderGraph(state.graphData);
  };
  root.onkeydown = (event) => {
    const edgeElement = event.target.closest("[data-graph-edge]");
    if (edgeElement && ["Enter", " "].includes(event.key)) {
      event.preventDefault();
      edgeElement.click();
      return;
    }
    const element = event.target.closest("[data-graph-node]");
    if (!element) return;
    if (["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"].includes(event.key)) {
      event.preventDefault();
      const nodes = [...root.querySelectorAll("[data-graph-node]")].sort((a, b) => Number(a.dataset.labelOrder || 0) - Number(b.dataset.labelOrder || 0));
      const index = nodes.indexOf(element);
      const step = ["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : -1;
      nodes[(index + step + nodes.length) % nodes.length]?.focus();
      return;
    }
    if (!["Enter", " "].includes(event.key)) return;
    event.preventDefault();
    const node = nodeMap.get(String(element.dataset.graphNode));
    if (!node) return;
    state.graphSelectedId = String(node.id);
    addResearchContext({ id: node.id, label: node.label || node.name, type: node.object_type || node.kind, digest: node.content_digest });
    renderGraph(state.graphData);
  };

  const svg = document.getElementById("knowledge-graph-svg");
  if (!svg) return;
  let gesture = null;
  const graphPoint = (event) => {
    const bounds = svg.getBoundingClientRect();
    const screenX = (event.clientX - bounds.left) / bounds.width * GRAPH_CANVAS_WIDTH;
    const screenY = (event.clientY - bounds.top) / bounds.height * GRAPH_CANVAS_HEIGHT;
    return { x: (screenX - state.graphTransform.x) / state.graphTransform.scale, y: (screenY - state.graphTransform.y) / state.graphTransform.scale, screenX, screenY };
  };
  svg.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const node = event.target.closest(".graph-node-svg");
    gesture = { kind: node ? "node" : "pan", id: node?.dataset.graphNode, x: event.clientX, y: event.clientY, start: graphPoint(event), moved: false };
    svg.setPointerCapture(event.pointerId);
  });
  svg.addEventListener("pointermove", (event) => {
    if (!gesture) return;
    const dx = event.clientX - gesture.x;
    const dy = event.clientY - gesture.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) gesture.moved = true;
    if (!gesture.moved) return;
    if (gesture.kind === "node") {
      const point = graphPoint(event);
      state.graphLayout.set(String(gesture.id), { x: point.x, y: point.y });
      updateGraphSvgPositions();
    } else {
      const bounds = svg.getBoundingClientRect();
      state.graphTransform.x += dx / bounds.width * GRAPH_CANVAS_WIDTH;
      state.graphTransform.y += dy / bounds.height * GRAPH_CANVAS_HEIGHT;
      gesture.x = event.clientX;
      gesture.y = event.clientY;
      document.getElementById("graph-viewport").setAttribute("transform", `translate(${state.graphTransform.x} ${state.graphTransform.y}) scale(${state.graphTransform.scale})`);
      saveGraphViewState();
    }
  });
  svg.addEventListener("pointerup", (event) => {
    if (!gesture) return;
    if (gesture.moved) {
      state.graphDragging = true;
      renderGraph(state.graphData);
      window.setTimeout(() => { state.graphDragging = false; }, 0);
    }
    gesture = null;
    if (svg.hasPointerCapture(event.pointerId)) svg.releasePointerCapture(event.pointerId);
  });
  svg.addEventListener("pointercancel", () => { gesture = null; });
  svg.addEventListener("wheel", (event) => {
    event.preventDefault();
    const point = graphPoint(event);
    const oldScale = state.graphTransform.scale;
    const newScale = Math.max(.45, Math.min(2.8, oldScale * (event.deltaY < 0 ? 1.12 : .89)));
    state.graphTransform.x = point.screenX - point.x * newScale;
    state.graphTransform.y = point.screenY - point.y * newScale;
    state.graphTransform.scale = newScale;
    document.getElementById("graph-viewport").setAttribute("transform", `translate(${state.graphTransform.x} ${state.graphTransform.y}) scale(${newScale})`);
    saveGraphViewState();
  }, { passive: false });
}

function navigateGraphNeighborhood(direction, nodeMap) {
  const edges = state.graphData?.edges || [];
  const related = edges.filter((edge) => String(edge.source) === String(state.graphSelectedId) || String(edge.target) === String(state.graphSelectedId));
  if (!related.length) return;
  const edge = direction === "previous" ? related.at(-1) : related[0];
  const otherId = String(edge.source) === String(state.graphSelectedId) ? String(edge.target) : String(edge.source);
  if (!nodeMap.has(otherId)) return;
  state.graphSelectedId = otherId;
  renderGraph(state.graphData);
  fitGraphSelection();
}

function fitGraphSelection() {
  const position = state.graphLayout.get(String(state.graphSelectedId));
  if (!position) return;
  state.graphTransform = { scale: 1.55, x: GRAPH_CANVAS_WIDTH / 2 - position.x * 1.55, y: GRAPH_CANVAS_HEIGHT / 2 - position.y * 1.55 };
  saveGraphViewState();
}

function toggleGraphPresentation(force) {
  state.graphPresentation = typeof force === "boolean" ? force : !state.graphPresentation;
  if (state.graphPresentation && !state.graphFocusId) {
    state.graphFocusId = state.graphSelectedId;
    state.graphFocusDepth = 1;
  }
  document.body.classList.toggle("graph-presentation", state.graphPresentation);
  document.getElementById("graph-presentation").setAttribute("aria-pressed", String(state.graphPresentation));
  document.getElementById("graph-presentation").textContent = state.graphPresentation ? "Exit" : "Present";
  document.getElementById("graph-presentation-banner").hidden = !state.graphPresentation;
  document.getElementById("graph-presentation-demo").hidden = !(state.graphPresentation && state.demo);
  if (state.graphPresentation) {
    fitGraphSelection();
  }
  if (state.graphData) renderGraph(state.graphData);
}

function updateGraphSvgPositions() {
  document.querySelectorAll(".graph-node-svg[data-graph-node]").forEach((element) => {
    const position = state.graphLayout.get(String(element.dataset.graphNode));
    if (position) element.setAttribute("transform", `translate(${position.x} ${position.y})`);
  });
  document.querySelectorAll(".graph-link[data-edge-source]").forEach((element) => {
    const source = state.graphLayout.get(String(element.dataset.edgeSource));
    const target = state.graphLayout.get(String(element.dataset.edgeTarget));
    if (!source || !target) return;
    element.setAttribute("x1", source.x);
    element.setAttribute("y1", source.y);
    element.setAttribute("x2", target.x);
    element.setAttribute("y2", target.y);
  });
  document.querySelectorAll(".graph-edge-label[data-edge-label-source]").forEach((element) => {
    const source = state.graphLayout.get(String(element.dataset.edgeLabelSource));
    const target = state.graphLayout.get(String(element.dataset.edgeLabelTarget));
    if (!source || !target) return;
    element.setAttribute("x", (source.x + target.x) / 2);
    element.setAttribute("y", (source.y + target.y) / 2 - 5);
  });
  arrangeGraphLabels();
}

function scheduleGraphSearch() {
  window.clearTimeout(state.graphSearchTimer);
  renderGraphFindResults();
  const query = document.getElementById("graph-find").value.trim();
  if (query.length < 2 || state.demo || state.graphScope !== "canonical") {
    state.graphSearchHits = [];
    return;
  }
  const readId=generation;
  state.graphSearchTimer = window.setTimeout(async () => {
    try {
      const project = document.getElementById("graph-project")?.value || "";
      const parameters = new URLSearchParams({ q: query, limit: "8" });
      if (project) parameters.set("project", project);
      const response = await request(`/api/knowledge/hybrid-search?${parameters}`);
      if (readId!==generation || document.getElementById("graph-find").value.trim() !== query) return;
      state.graphSearchHits = response.hits || [];
      renderGraphFindResults();
    } catch (error) {
      document.getElementById("graph-find-count").textContent = `Search unavailable: ${error.message}`;
    }
  }, 220);
}

function renderGraphFindResults() {
  const input = document.getElementById("graph-find");
  const results = document.getElementById("graph-find-results");
  if (!input || !results) return;
  const query = input.value.trim().toLowerCase();
  const nodes = state.graphData?.nodes || [];
  const local = query ? nodes.filter((node) => `${node.label || node.name || ""} ${node.object_type || node.kind || ""}`.toLowerCase().includes(query)).slice(0, 8) : [];
  const localIds = new Set(local.map((node) => String(node.id)));
  const remote = query ? state.graphSearchHits.filter((hit) => !localIds.has(String(hit.object_id))).slice(0, Math.max(0, 8 - local.length)) : [];
  document.getElementById("graph-find-count").textContent = query ? `${local.length + remote.length} match${local.length + remote.length === 1 ? "" : "es"} · visible + corpus` : "";
  results.innerHTML = local.map((node) => `<button class="graph-find-result" type="button" role="option" data-graph-find-id="${escapeHtml(node.id)}"><strong>${escapeHtml(node.label || node.name)}</strong><span>${escapeHtml(humanize(node.object_type || node.kind || "evidence"))} · visible</span></button>`).join("") + remote.map((hit) => `<button class="graph-find-result" type="button" role="option" data-graph-search-id="${escapeHtml(hit.object_id)}"><strong>${escapeHtml(truncate(hit.text || hit.object_id, 72))}</strong><span>${escapeHtml(humanize(hit.scientific_type || "evidence"))} · corpus</span></button>`).join("");
  results.querySelectorAll("[data-graph-find-id]").forEach((button) => {
    button.onclick = () => {
      const node = nodes.find((item) => String(item.id) === String(button.dataset.graphFindId));
      if (!node) return;
      state.graphSelectedId = String(node.id);
      addResearchContext({ id: node.id, label: node.label || node.name, type: node.object_type || node.kind, digest: node.content_digest });
      renderGraph(state.graphData);
      results.innerHTML = "";
    };
  });
  results.querySelectorAll("[data-graph-search-id]").forEach((button) => {
    button.onclick = () => queryGraphRoot(button.dataset.graphSearchId);
  });
}

async function replayGraphEvidence(node) {
  if (state.graphScope === "private") {
    openInspector("Private graph evidence", node.label || node.name, `<section class="detail-section"><h3>Local evidence identity</h3><dl class="detail-grid"><dt>Type</dt><dd>${escapeHtml(node.object_type || node.kind || "private evidence")}</dd><dt>Access</dt><dd>${statusBadge("private")}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(node.content_digest || "Unavailable")}</dd></dl></section><p class="local-only-boundary">Private graph content remains on this Mission Control host. Open the matching source from the Library to inspect its stored text.</p>`);
    return;
  }
  if ((node.object_type || node.kind) === "episode") {
    return replayGraphEpisode(node);
  }
  openInspector("Canonical graph evidence", node.label || node.name, `<div id="graph-replay-result" class="empty-state">Replaying canonical evidence…</div>`);
  try {
    const replay = await request(`/api/research/copilot/citations/${encodeURIComponent(node.id)}`);
    document.getElementById("graph-replay-result").innerHTML = `<pre class="citation-replay">${escapeHtml(JSON.stringify(replay, null, 2))}</pre>`;
  } catch (error) {
    document.getElementById("graph-replay-result").innerHTML = empty(error.message);
  }
}

async function replayGraphEpisode(node) {
  openInspector("Episode replay", node.label || node.name, `<div id="graph-replay-result" class="empty-state">Joining explicit episode records…</div>`);
  try {
    const replay = await request(`/api/knowledge/episodes/${encodeURIComponent(node.id)}/replay`);
    const task = replay.task;
    const manifests = replay.context_manifests || [];
    const events = replay.task_events || [];
    const receipts = replay.receipts || [];
    document.getElementById("graph-replay-result").innerHTML = `<div class="episode-replay">
      <p class="episode-replay-policy">Recorded events only. No inferred causal narrative.</p>
      <section><p class="section-kicker">Episode and task</p><dl class="detail-grid"><dt>Episode</dt><dd class="mono">${escapeHtml(replay.episode_id)}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(replay.episode_digest)}</dd><dt>Task</dt><dd>${task ? escapeHtml(`${task.task_number} · ${task.title}`) : "No explicit task identifier"}</dd><dt>Status</dt><dd>${task ? statusBadge(taskDisplayStatus(task)) : "Not applicable"}</dd><dt>Boundary</dt><dd>${replay.bounded ? `Bounded: ${escapeHtml(replay.truncation_reasons.join(", "))}` : "Complete within projection limits"}</dd></dl></section>
      <section><p class="section-kicker">Context manifests</p>${manifests.length ? manifests.map((item) => `<article class="episode-record"><strong>Attempt ${item.attempt_number} · ${escapeHtml(item.purpose)}</strong><span>${item.item_count} items · ${escapeHtml(item.status)}</span><code>${escapeHtml(item.manifest_digest)}</code></article>`).join("") : '<p class="muted">No explicit context manifest is recorded.</p>'}</section>
      <section><p class="section-kicker">Task events</p><ol class="episode-timeline">${events.map((item) => `<li><time>${escapeHtml(formatDate(item.created_at))}</time><strong>${escapeHtml(humanize(item.event_type))}</strong><span>${escapeHtml(item.message)}</span><small>Attempt ${item.attempt_number}</small></li>`).join("") || '<li class="muted">No task events recorded.</li>'}</ol></section>
      <section><p class="section-kicker">Receipt navigation</p>${receipts.length ? receipts.map((item) => `<article class="episode-receipt"><div><strong>${item.registered ? "Registered receipt" : "Recorded reference"}</strong><span>${escapeHtml(item.source)}</span></div><code>${escapeHtml(item.receipt_digest || item.receipt_id || item.receipt_path || "Reference unavailable")}</code>${item.receipt_id ? `<button class="secondary" type="button" data-receipt-id="${escapeHtml(item.receipt_id)}">Open receipt</button>` : ""}</article>`).join("") : '<p class="muted">No explicit receipt references were recorded.</p>'}</section>
    </div>`;
    document.querySelectorAll("[data-receipt-id]").forEach((button) => {
      button.onclick = async () => {
        button.disabled = true;
        try {
          const receipt = await request(`/api/knowledge/receipts/${encodeURIComponent(button.dataset.receiptId)}`);
          openInspector("Quantitative receipt", receipt.milestone || button.dataset.receiptId, `<dl class="detail-grid"><dt>Receipt</dt><dd class="mono">${escapeHtml(receipt.id)}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(receipt.receipt_digest)}</dd><dt>Producer</dt><dd>${escapeHtml(receipt.producer)}</dd><dt>Commit</dt><dd class="mono">${escapeHtml(receipt.source_commit)}</dd><dt>Dataset</dt><dd class="mono">${escapeHtml(receipt.dataset_digest)}</dd></dl><pre class="citation-replay">${escapeHtml(JSON.stringify(receipt.receipt, null, 2))}</pre>`);
        } catch (error) {
          toast(error.message);
        } finally {
          button.disabled = false;
        }
      };
    });
  } catch (error) {
    document.getElementById("graph-replay-result").innerHTML = empty(error.message);
  }
}

async function querySelectedGraphNode(event) {
  event.preventDefault();
  if (!state.graphSelectedId) return;
  await queryGraphRoot(state.graphSelectedId);
}

async function queryGraphRoot(rootId) {
  const readId=++generation;
  const button = document.getElementById("graph-expand");
  button.disabled = true;
  document.getElementById("graph").classList.add("loading");
  try {
    const predicate = document.getElementById("graph-predicate").value;
    const objectType = document.getElementById("graph-object-type").value;
    const graph = await request("/api/knowledge/graph/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scope: state.graphScope, root_ids: [rootId], mode: "neighborhood", predicates: predicate ? [predicate] : [], object_types: objectType ? [objectType] : [],
        direction: document.getElementById("graph-direction").value,
        max_depth: Number(document.getElementById("graph-depth").value), max_nodes: 100, page_size: 100,
      }),
    });
    if(readId!==generation)return;
    state.graphExtent = "local";
    state.graphPath = [];
    state.graphSelectedId = rootId;
    state.graphTransform = { scale: 1, x: 0, y: 0 };
    renderGraph(graph);
  } catch (error) {
    if(readId!==generation)return;
    toast(error.message);
  } finally {
    document.getElementById("graph").classList.remove("loading");
    button.disabled = !state.graphSelectedId;
  }
}


export { loadGraph, queryGraphRoot, renderGraph };
