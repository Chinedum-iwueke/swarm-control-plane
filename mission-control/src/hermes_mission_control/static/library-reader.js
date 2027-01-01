document.getElementById("library-browser").insertAdjacentHTML("afterend", `<article id="library-reader" class="library-reader" aria-labelledby="library-reader-title" hidden>
            <header class="library-reader-header">
              <button id="library-reader-back" class="text-button library-reader-back" type="button">← Library</button>
              <div><p id="library-reader-kicker" class="section-kicker">Source</p><h2 id="library-reader-title">Source title</h2><p id="library-reader-subtitle" class="library-reader-subtitle"></p></div>
              <div id="library-reader-status" class="library-reader-status" role="status" aria-live="polite"></div>
            </header>
            <div class="library-reader-tools">
              <form id="library-find-form" class="search-field"><span>⌕</span><input id="library-find" type="search" placeholder="Find in stored text" aria-label="Find in document"><button class="secondary" type="submit">Find</button></form>
              <div class="library-reading-mode" role="group" aria-label="Reading unit"><button class="secondary active" type="button" data-library-unit="line" aria-pressed="true">Lines</button><button class="secondary" type="button" data-library-unit="page" aria-pressed="false">Pages</button></div>
              <span id="library-find-status" class="library-find-status" aria-live="polite"></span>
            </div>
            <div class="library-reader-layout">
              <aside class="library-outline" aria-labelledby="library-outline-title"><h3 id="library-outline-title">Outline</h3><nav id="library-outline"></nav></aside>
              <div id="library-document" class="library-document" tabindex="-1" role="document" aria-label="Stored source text"></div>
              <aside id="library-provenance" class="library-provenance" aria-label="Source and extraction evidence"></aside>
            </div>
            <footer class="library-reader-footer"><button id="library-load-more" class="secondary" type="button">Load next range</button><button id="library-load-all" class="text-button" type="button">Load all available text</button><span id="library-range-status"></span></footer>
          </article>`);
document.getElementById("library-reader-back").addEventListener("click", closeLibraryReader);
document.getElementById("library-load-more").addEventListener("click", loadNextLibraryRange);
document.getElementById("library-load-all").addEventListener("click", () => loadAllLibraryRanges());
document.getElementById("library-find-form").addEventListener("submit", findInLibraryDocument);
document.querySelectorAll("[data-library-unit]").forEach((button) => {
  button.addEventListener("click", () => switchLibraryUnit(button.dataset.libraryUnit));
});
async function openLibrarySource(kind, id, { citation = null, updateUrl = true } = {}) {
  const data = state.libraryCatalog || {};
  const item = kind === "canonical"
    ? (data.canonical || []).find((source) => String(source.id) === String(id))
    : (data.private || []).find((source) => String(source.id) === String(id));
  state.libraryListScroll = document.getElementById("library-catalog").scrollTop;
  document.getElementById("library-browser").hidden = true;
  const reader = document.getElementById("library-reader");
  reader.hidden = false;
  document.getElementById("library-reader-title").textContent = item?.title || "Loading source…";
  document.getElementById("library-reader-status").innerHTML = '<span class="reader-loading">Loading authorized content…</span>';
  document.getElementById("library-document").innerHTML = '<p class="stage-empty">Resolving source lineage and first text range…</p>';
  if (updateUrl) updateLibrarySourceUrl(kind, id, citation);
  if (state.demo) {
    renderUnavailableDemoSource(item, kind, id);
    return;
  }
  state.libraryReader = { kind, id, item, unit: "line", ranges: [], outline: [], find: "", loading: false };
  try {
    await fetchLibraryRangeAt(1, { reset: true });
    renderLibraryReader();
    if (citation) await jumpToLibraryCitation(citation);
    document.getElementById("library-reader-title").focus?.();
  } catch (error) {
    document.getElementById("library-reader-status").innerHTML = '<span class="quality-label uncertain">Unavailable</span>';
    document.getElementById("library-document").innerHTML = empty(`Source content unavailable: ${error.message}`);
  }
}

function sourceContentUrl(reader, start) {
  const parameters = new URLSearchParams({ start: String(start), limit: String(reader.unit === "page" ? 5 : 200) });
  if (reader.kind === "canonical") parameters.set("unit", reader.unit);
  return `/api/knowledge/sources/${reader.kind}/${encodeURIComponent(reader.id)}/content?${parameters}`;
}

async function fetchLibraryRangeAt(start, options = {}) {
  const reader = state.libraryReader;
  if (!reader || reader.loading) return null;
  reader.loading = true;
  try {
    const response = await request(sourceContentUrl(reader, start));
    if (options.reset) reader.ranges = [];
    reader.ranges.push(response);
    reader.outline = response.outline || reader.outline;
    reader.source = response;
    return response;
  } finally {
    reader.loading = false;
  }
}

async function loadNextLibraryRange() {
  const next = state.libraryReader?.ranges.at(-1)?.range?.next_start;
  if (!next) return;
  document.getElementById("library-load-more").disabled = true;
  try {
    await fetchLibraryRangeAt(next);
    renderLibraryReader();
  } finally {
    document.getElementById("library-load-more").disabled = false;
  }
}

async function loadAllLibraryRanges() {
  const reader = state.libraryReader;
  if (!reader) return;
  const button = document.getElementById("library-load-all");
  button.disabled = true;
  const seen = new Set(reader.ranges.map((range) => range.range.start));
  try {
    while (reader.ranges.at(-1)?.range?.next_start) {
      const next = reader.ranges.at(-1).range.next_start;
      if (seen.has(next)) throw new Error("Source pagination repeated a range boundary.");
      seen.add(next);
      button.textContent = `Loading from ${reader.unit === "page" ? "page" : "line"} ${next}…`;
      await fetchLibraryRangeAt(next);
    }
    renderLibraryReader();
  } finally {
    button.disabled = false;
    button.textContent = "Load all available text";
  }
}

function renderLibraryReader() {
  const reader = state.libraryReader;
  if (!reader?.source) return;
  const source = reader.source;
  document.getElementById("library-reader-title").textContent = source.title;
  document.getElementById("library-reader-kicker").textContent = source.source_kind === "canonical" ? "Canonical research source" : "Private local source";
  document.getElementById("library-reader-subtitle").textContent = `${source.source_metadata.project || source.source_metadata.origin || "Local index"} · version ${source.version} · ${shortHash(source.source_digest)}`;
  const quality = source.lineage.quality || "unknown";
  document.getElementById("library-reader-status").innerHTML = `<span class="quality-label ${escapeHtml(quality)}">${escapeHtml(humanize(quality))}</span><span>${source.source_kind === "canonical" ? "Extracted text" : "Native text"}</span>`;
  document.querySelectorAll("[data-library-unit]").forEach((button) => {
    const active = button.dataset.libraryUnit === reader.unit;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
    button.disabled = source.source_kind === "private" && button.dataset.libraryUnit === "page";
  });
  renderLibraryDocument();
  renderLibraryOutline();
  renderLibraryProvenance();
  const last = reader.ranges.at(-1)?.range;
  document.getElementById("library-load-more").hidden = !last?.next_start;
  document.getElementById("library-load-all").hidden = !last?.next_start;
  document.getElementById("library-range-status").textContent = last ? `${humanize(last.unit)} ${reader.ranges[0].range.start}–${last.end} of ${last.total}${last.truncated_by_size ? " · response size bounded" : ""}` : "";
}

function renderLibraryDocument() {
  const reader = state.libraryReader;
  const documentBody = document.getElementById("library-document");
  if (!reader?.ranges.length) return;
  if (reader.unit === "page") {
    documentBody.innerHTML = reader.ranges.map((range) => `<section class="source-page" id="source-P${range.range.start}" tabindex="-1"><header><strong>Extracted page range ${range.range.start}–${range.range.end}</strong><button class="text-button" type="button" data-copy-citation="${escapeHtml(range.citation)}">Copy citation</button></header><pre>${highlightLibraryText(range.content, reader.find)}</pre><p class="source-extraction-boundary">Extracted text. This is not an image of the original page.</p></section>`).join("");
  } else {
    const lines = [];
    reader.ranges.forEach((range) => range.content.split("\n").forEach((text, index) => lines.push({ number: range.range.start + index, text, citation: range.citation })));
    documentBody.innerHTML = `<div class="source-lines">${lines.map((line) => `<div class="source-line" id="source-L${line.number}" data-source-line="${line.number}"><a href="#source-L${line.number}" class="source-line-number" aria-label="Line ${line.number}" data-line-citation="L${line.number}">${line.number}</a><span>${highlightLibraryText(line.text, reader.find) || "&nbsp;"}</span></div>`).join("")}</div>`;
  }
  documentBody.querySelectorAll("[data-copy-citation]").forEach((button) => button.onclick = () => copyLibraryCitation(button.dataset.copyCitation));
  documentBody.querySelectorAll("[data-line-citation]").forEach((link) => link.onclick = (event) => {
    event.preventDefault();
    updateLibrarySourceUrl(reader.kind, reader.id, link.dataset.lineCitation);
    copyLibraryCitation(`${reader.source.citation.split("#")[0]}#${link.dataset.lineCitation}`);
  });
}

function renderLibraryOutline() {
  const outline = document.getElementById("library-outline");
  const items = state.libraryReader?.outline || [];
  outline.innerHTML = items.length ? items.map((item) => `<button type="button" style="--outline-indent:${Math.max(0, Number(item.level || 1) - 1) * 8}px" data-outline-unit="${escapeHtml(item.unit)}" data-outline-position="${Number(item.position)}"><span>${escapeHtml(item.label)}</span><small>${escapeHtml(item.unit)} ${Number(item.position)}</small></button>`).join("") : '<p class="muted">No structural outline was extracted.</p>';
  outline.querySelectorAll("[data-outline-position]").forEach((button) => button.onclick = () => jumpToLibraryPosition(button.dataset.outlineUnit, Number(button.dataset.outlinePosition)));
}

function renderLibraryProvenance() {
  const source = state.libraryReader.source;
  const lineage = source.lineage || {};
  const assets = source.original_assets || [];
  const pageAsset = assets.map((asset) => ({ ...asset, safeUrl: authorizedLibraryAssetUrl(asset) })).find((asset) => asset.safeUrl);
  document.getElementById("library-provenance").innerHTML = `<section><p class="section-kicker">Source record</p><dl><dt>Access</dt><dd>${escapeHtml(source.access_class || "unknown")}</dd><dt>Version</dt><dd>${escapeHtml(source.version)}</dd><dt>Source digest</dt><dd class="mono">${escapeHtml(source.source_digest)}</dd><dt>Text digest</dt><dd class="mono">${escapeHtml(source.content_digest)}</dd></dl></section><section><p class="section-kicker">Extraction</p><dl><dt>Parser</dt><dd>${escapeHtml((lineage.parsers || [lineage.parser]).filter(Boolean).join(", ") || "Not recorded")}</dd><dt>Quality</dt><dd>${escapeHtml(humanize(lineage.quality || "unknown"))}</dd><dt>Confidence</dt><dd>${lineage.minimum_confidence == null ? "Not recorded" : `${Math.round(lineage.minimum_confidence * 100)}–${Math.round(lineage.maximum_confidence * 100)}%`}</dd></dl>${(lineage.uncertainties || []).map((item) => `<p class="source-uncertainty">${escapeHtml(humanize(item))}</p>`).join("")}</section><section><p class="section-kicker">Original asset</p>${pageAsset ? `<figure class="source-page-asset"><img src="${escapeHtml(pageAsset.safeUrl)}" alt="Authorized original source page" loading="lazy"><figcaption>Authorized original page asset. Compare it with the extracted text in the reading pane.</figcaption></figure>` : '<p class="source-asset-unavailable"><strong>Original page unavailable</strong><span>The reading pane shows stored or extracted text only. It is not a facsimile of the source.</span></p>'}</section>${source.source_kind === "canonical" ? '<button id="library-explore-source" class="secondary" type="button">Explore source relationships</button>' : '<p class="local-only-boundary">Local-only content remains on this Mission Control host.</p>'}`;
  const explore = document.getElementById("library-explore-source");
  if (explore) explore.onclick = async () => {
    const id = state.libraryReader.id;
    closeLibraryReader();
    setResearchMode("explore");
    await queryGraphRoot(id);
  };
}

function authorizedLibraryAssetUrl(asset) {
  if (asset?.availability !== "authorized_page_asset" || !asset.url) return null;
  try {
    const url = new URL(asset.url, window.location.origin);
    if (url.origin !== window.location.origin || !url.pathname.startsWith("/api/knowledge/assets/")) return null;
    return `${url.pathname}${url.search}`;
  } catch (_) {
    return null;
  }
}

async function switchLibraryUnit(unit) {
  const reader = state.libraryReader;
  if (!reader || reader.unit === unit || (reader.kind === "private" && unit === "page")) return;
  reader.unit = unit;
  reader.find = "";
  document.getElementById("library-find").value = "";
  document.getElementById("library-document").innerHTML = '<p class="stage-empty">Loading range…</p>';
  await fetchLibraryRangeAt(1, { reset: true });
  renderLibraryReader();
}

async function jumpToLibraryPosition(unit, position) {
  const reader = state.libraryReader;
  if (!reader) return;
  if (reader.unit !== unit) {
    reader.unit = unit;
    await fetchLibraryRangeAt(position, { reset: true });
    renderLibraryReader();
  } else if (!document.getElementById(`source-${unit === "page" ? "P" : "L"}${position}`)) {
    await fetchLibraryRangeAt(position, { reset: true });
    renderLibraryReader();
  }
  const marker = unit === "page" ? "P" : "L";
  document.getElementById(`source-${marker}${position}`)?.scrollIntoView({ behavior: workspaceScrollBehavior(), block: "start" });
  updateLibrarySourceUrl(reader.kind, reader.id, `${marker}${position}`);
}

async function jumpToLibraryCitation(citation) {
  const match = /^([LP])(\d+)$/.exec(citation || "");
  if (match) await jumpToLibraryPosition(match[1] === "P" ? "page" : "line", Number(match[2]));
}

async function findInLibraryDocument(event) {
  event.preventDefault();
  const query = document.getElementById("library-find").value.trim();
  if (!state.libraryReader || !query) return;
  if (state.libraryReader.unit !== "line") await switchLibraryUnit("line");
  if (state.libraryReader.ranges[0]?.range?.start !== 1) {
    await fetchLibraryRangeAt(1, { reset: true });
  }
  state.libraryReader.find = query;
  await loadAllLibraryRanges();
  renderLibraryDocument();
  const matches = [...document.querySelectorAll(".source-line")].filter((line) => line.textContent.toLowerCase().includes(query.toLowerCase()));
  document.getElementById("library-find-status").textContent = `${matches.length} match${matches.length === 1 ? "" : "es"}`;
  matches[0]?.scrollIntoView({ behavior: workspaceScrollBehavior(), block: "center" });
}

function highlightLibraryText(value, query) {
  if (!query) return escapeHtml(value);
  const lower = String(value).toLowerCase();
  const needle = query.toLowerCase();
  let cursor = 0;
  let output = "";
  while (needle && lower.indexOf(needle, cursor) !== -1) {
    const index = lower.indexOf(needle, cursor);
    output += escapeHtml(String(value).slice(cursor, index));
    output += `<mark>${escapeHtml(String(value).slice(index, index + needle.length))}</mark>`;
    cursor = index + needle.length;
  }
  return output + escapeHtml(String(value).slice(cursor));
}

async function copyLibraryCitation(citation) {
  try {
    await navigator.clipboard.writeText(citation);
    toast("Citation copied.");
  } catch (_) {
    toast(citation);
  }
}

function updateLibrarySourceUrl(kind, id, citation = null) {
  const url = new URL(window.location.href);
  url.searchParams.set("view", "knowledge");
  url.searchParams.set("workspace", "library");
  url.searchParams.set("sourceKind", kind);
  url.searchParams.set("source", id);
  if (citation) url.searchParams.set("cite", citation);
  else url.searchParams.delete("cite");
  window.history.replaceState({}, "", url);
}

function closeLibraryReader() {
  const selectedId = state.libraryReader?.id;
  state.libraryReader = null;
  document.getElementById("library-reader").hidden = true;
  document.getElementById("library-browser").hidden = false;
  const url = new URL(window.location.href);
  ["sourceKind", "source", "cite"].forEach((key) => url.searchParams.delete(key));
  window.history.replaceState({}, "", url);
  window.requestAnimationFrame(() => {
    const catalog = document.getElementById("library-catalog");
    catalog.scrollTop = state.libraryListScroll;
    catalog.querySelector(`[data-library-id="${CSS.escape(String(selectedId || ""))}"]`)?.focus();
  });
}

function renderUnavailableDemoSource(item, kind, id) {
  state.libraryReader = { kind, id, item, unit: "line", ranges: [], outline: [], find: "" };
  document.getElementById("library-reader-title").textContent = item?.title || "Demonstration source";
  document.getElementById("library-reader-status").innerHTML = '<span class="quality-label uncertain">Demonstration only</span>';
  document.getElementById("library-document").innerHTML = empty("Synthetic catalog entries have no source text and cannot be presented as evidence.");
  document.getElementById("library-outline").innerHTML = '<p class="muted">No canonical outline.</p>';
  document.getElementById("library-provenance").innerHTML = '<p class="source-asset-unavailable"><strong>Evidence unavailable</strong><span>Leave demonstration mode to read authorized source content.</span></p>';
  document.getElementById("library-load-more").hidden = true;
  document.getElementById("library-load-all").hidden = true;
}


export { openLibrarySource };
