// The completion event is the source. Never resolve authors from a current lease.
const esc = escapeHtml;
const field = (name, value) => `<dt>${name}</dt><dd>${value ? esc(value) : '<span class="muted">Not recorded</span>'}</dd>`;
const button = (name, action) => `<button type="button" class="secondary" data-journal="${action}">${name}</button>`;

function evidence(ref) {
  const bound = ref.status === "bound" && ref.object_id;
  return `<div class="journal-reference">
    <strong>${esc(humanize(ref.status))}</strong>
    <code>${esc(ref.object_id)}</code><code>${esc(ref.content_digest)}</code>
    ${bound ? button("Inspect revision", "inspect") : ""}
    <div role="status"></div></div>`;
}

async function inspect(control, ref) {
  const target = control.nextElementSibling;
  target.textContent = "Checking revision…";
  control.disabled = true;
  try {
    const {record} = await request(`/api/knowledge/evidence/${encodeURIComponent(ref.object_id)}`);
    if (record.object_id !== ref.object_id || record.content_digest !== ref.content_digest) {
      target.textContent = "Revision mismatch. Excerpt withheld.";
      return;
    }
    const data = record.payload || {};
    const excerpt = [data.excerpt, data.normalized_content, data.proposition, data.summary, data.title]
      .find(text => typeof text === "string" && text.trim());
    target.textContent = excerpt ? excerpt.slice(0, 900) + (excerpt.length > 900 ? "…" : "") : "Revision matched. No excerpt recorded.";
  } catch {
    target.textContent = "Revision unavailable.";
  } finally {
    control.disabled = false;
  }
}

function entry(item, index) {
  return `<details class="journal-entry" ${index ? "" : "open"}>
    <summary>${esc(item.decision)}</summary>
    <dl>${field("Stated rationale", item.rationale)}
    ${field("Alternatives", item.alternatives.join(" · "))}
    ${field("Limitations / blockers", item.limitations)}
    ${field("Next action or recovery condition", item.next_action)}
    ${field("Fields, checks or reported observations", item.checks.join(" · "))}
    <dt>Evidence</dt><dd>${item.evidence.map(evidence).join("") || '<strong class="journal-gap">No evidence binding</strong>'}</dd>
    ${field("Source", item.id)}</dl>
    ${item.partial ? '<p>Some fields were omitted.</p>' : ""}
    </details>`;
}

export async function expand(root, row) {
  root.textContent = "Checking completion record…";
  try {
    const record = await request(`/api/decision-journal/${encodeURIComponent(row.event_id)}`);
    if ((row.replay && (Date.parse(record.recorded_at)!==Date.parse(row.recorded_at) ||
          record.task_type!==row.task_type || !["historical","recorded"].includes(record.status) ||
          (record.status==="recorded"&&!/^[a-f0-9]{64}$/.test(record.receipt)))) ||
        (row.receipt && row.receipt !== record.receipt) || record.status === "unverified" || record.event_id !== row.event_id ||
        record.task_id !== row.task_id || record.attempt !== row.attempt ||
        (row.agent_id && record.agent_id !== row.agent_id) || (record.task_type && record.task_type !== row.task_type)) {
      root.textContent = "Completion binding could not be verified. Decisions withheld.";
      return;
    }
    root.innerHTML = `<p class="section-kicker">${record.entries.length}${record.truncated ? "+" : ""} recorded choices</p>
      <details><summary>Source and receipt</summary><dl>${field("Recorded agent", record.agent_id)}
      ${field("Task", record.task_id)}${field("Completion event", record.event_id)}
      ${field("Receipt", record.receipt)}</dl></details>
      ${record.status === "historical" ? '<p>Historical result. Original input revisions unverified.</p>' : ""}
      ${record.partial_index ? "<p>Partial citation index.</p>" : ""}
      ${record.entries.map(entry).join("") || "<p>No structured decision recorded for this completion.</p>"}
      ${record.truncated ? "<p>Showing the first 128 decisions.</p>" : ""}
      ${button("Open current task", "task")}`;
    if(row.replay)root.querySelector('[data-journal="task"]').remove();
    else root.querySelector('[data-journal="task"]').onclick = () => openTask(row.task_id);
    const refs = record.entries.flatMap(item => item.evidence).filter(ref => ref.status === "bound" && ref.object_id);
    root.querySelectorAll('[data-journal="inspect"]').forEach((control, i) => {
      control.onclick = () => inspect(control, refs[i]);
    });
  } catch {
    root.innerHTML = button("Retry loading decisions", "retry");
    root.querySelector("button").onclick = () => expand(root, row);
  }
}

export function mount(root, agentId) {
  root.innerHTML = `<p>Discovery and strategy review completions, newest first. Recorded choices carry no approval authority. A bound citation identifies a supplied revision. It does not prove a read or scientific support.</p>
    ${button("Refresh", "refresh")}<small class="journal-clock"></small><div class="journal-pages"></div>`;
  const pages = root.lastElementChild;
  root.querySelector("button").onclick = () => mount(root, agentId);
  const ids = new Set();
  function createCard(row) {
    ids.add(row.event_id);
    const agent = state.dashboard?.agents?.find(a => a.id === row.agent_id);
    const card = document.createElement("details");
    card.innerHTML = `<summary><small>${esc(formatDate(row.recorded_at))} · Attempt ${esc(row.attempt)}</small>
      <strong>${esc(row.task_title)}</strong>
      <small>${esc(agent ? agentDisplayName(agent) : row.agent_id || "Unattributed")} · ${esc(humanize(row.task_type))}</small></summary><div></div>`;
    card.ontoggle = () => {
      if (!card.open) return;
      card.ontoggle = null;
      expand(card.lastElementChild, row);
    };
    card.dataset.completion = row.event_id;
    return card;
  }
  // Scope updates to the mounted panel. Preserve expanded evidence and paging.
  const updates = document.createElement("div");
  pages.append(updates);
  pages.addEventListener("timeline", ({detail}) => {
    root.querySelector(".journal-clock").textContent = detail.status;
    let newest;
    for (const row of detail.completions) {
      if ((agentId && row.agent_id !== agentId) || ids.has(row.event_id)) continue;
      newest=createCard(row);
      updates.prepend(newest);
      if (updates.childElementCount > 30) {
        const old=[...updates.children].reverse().find(card=>!card.open);
        if (old) {
          ids.delete(old.dataset.completion);
          old.remove();
        }
      }
    }
    if (newest?.isConnected && !pages.querySelector("details[open]")) newest.open=true;
    if (updates.childElementCount) {
      const empty = pages.querySelector("[data-empty]");
      if (empty) empty.remove();
    }
  });
  async function page(before) {
    const footer = document.createElement("div");
    footer.setAttribute("role", "status");
    footer.textContent = "Loading completions…";
    pages.append(footer);
    const params = new URLSearchParams();
    if (agentId) params.set("agent_id", agentId);
    if (before) params.set("before", before);
    try {
      const data = await request(`/api/decision-journal?${params}`);
      if (agentId && data.items.some(row => row.agent_id !== agentId)) throw Error();
      footer.textContent = data.items.length || (!before && ids.size) ? "" : "No matching completions recorded.";
      if (!before && !data.items.length) footer.dataset.empty = "true";
      for (const row of data.items) {
        if (ids.has(row.event_id)) continue;
        const card = createCard(row);
        footer.before(card);
        if (!before && row === data.items[0] && !updates.childElementCount) card.open = true;
      }
      if (data.before) {
        footer.innerHTML = button("Older completions", "older");
        footer.querySelector("button").onclick = () => { footer.remove(); page(data.before); };
      }
    } catch {
      footer.innerHTML = button("Retry loading journal", "retry");
      footer.querySelector("button").onclick = () => { footer.remove(); page(before); };
    }
  }
  page();
}
