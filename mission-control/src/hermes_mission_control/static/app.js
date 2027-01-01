const allowedViews = new Set(["command", "swarm", "autonomy", "work", "activity", "workflows", "missions", "tasks", "proposals", "approvals", "agents", "infrastructure", "execution", "research", "knowledge", "notes", "evidence"]);
const requestedView = new URLSearchParams(window.location.search).get("view");
const allowedResearchModes = new Set(["ask", "explore", "library"]);
const requestedResearchMode = new URLSearchParams(window.location.search).get("workspace");
const requestedApproval = new URLSearchParams(window.location.search).get("approval");
const requestedLibrarySource = new URLSearchParams(window.location.search).get("source");
const requestedLibraryKind = new URLSearchParams(window.location.search).get("sourceKind");
const requestedLibraryCitation = new URLSearchParams(window.location.search).get("cite");
const state = {
  dashboard: null,
  activeView: allowedViews.has(requestedView) ? requestedView : "command",
  missionFilter: "",
  demo: new URLSearchParams(window.location.search).get("demo") === "1",
  copilotConversationId: null,
  copilotTurns: [],
  graphData: null,
  graphSelectedId: null,
  graphView: window.matchMedia("(max-width: 680px)").matches ? "list" : "visual",
  graphExtent: "global",
  graphScope: "canonical",
  graphPath: [],
  graphFocusId: null,
  graphFocusDepth: 1,
  graphPresentation: false,
  graphSelectedEdgeId: null,
  graphTransform: { scale: 1, x: 0, y: 0 },
  researchMode: allowedResearchModes.has(requestedResearchMode) ? requestedResearchMode : "ask",
  researchContext: [],
  conversations: [],
  activeConversationId: null,
  conversationWorkspace: null,
  conversationWorkspaceLoading: false,
  conversationFilter: "open",
  conversationSearch: "",
  conversationWorkEvents: [],
  conversationEventIds: new Set(),
  conversationEventCursor: null,
  conversationEventTimer: null,
  conversationPendingUpdates: 0,
  approvalView: "actionable",
  requestedApprovalOpened: false,
  executionEnvironment: "all",
  backtestPage: null,
  backtestOffset: 0,
  backtestLoading: false,
  dashboardLoading: false,
  dashboardFetchedAt: null,
  dashboardRefreshError: null,
  libraryCatalog: null,
  libraryOffset: 0,
  libraryLimit: 30,
  libraryReader: null,
  libraryListScroll: 0,
  libraryDeepLinkOpened: false,
  graphLayoutSignature: null,
  graphLayout: new Map(),
  graphSearchHits: [],
  graphSearchTimer: null,
  graphEvidenceCache: new Map(),
  graphDragging: false,
  overviewEventSource: null,
  overviewEventCursor: null,
  overviewReconnectAttempts: 0,
  overviewReconnectTimer: null,
  overviewPollingFallback: true,
  overviewRefreshQueued: false,
  workflows: null,
  workflowLoading: false,
  selectedWorkflowId: null,
  selectedAutonomyStage: "discover",
  agentDetail: null,
  agentDetailTab: "overview",
  agentDetailLoading: false,
  backtestDetail: null,
  venueEvents: null,
  venueEventsLoading: false,
  venueEventsError: null,
  venueEventsRequestId: 0,
};
// ES modules initialize once, including their controls and event listeners.
async function openLibrarySource(...args) {
  try {
    const reader = await import("./library-reader.js");
    return await reader.openLibrarySource(...args);
  } catch (error) {
    toast("Reader unavailable: " + error.message);
  }
}

let graphRequest = 0;
async function showGraph(rootId, refresh = false) {
  const requestId = ++graphRequest;
  try {
    const graph = await import("./graph-explorer.js");
    if (requestId !== graphRequest || state.researchMode !== "explore") return;
    await graph.openWorkspace(rootId, refresh);
  } catch (error) {
    toast("Graph unavailable: " + error.message);
  }
}

function loadGraph() {
  if (state.activeView === "knowledge" && state.researchMode === "explore") return showGraph(null, true);
  state.graphData = null;
}

function queryGraphRoot(id) {
  return showGraph(id);
}

const intentHeaders = {
  "Content-Type": "application/json",
  "X-Hermes-Intent": "founder-action",
};

const activeStatuses = new Set(["queued", "leased", "running", "pending_approval"]);
const terminalStatuses = new Set(["succeeded", "failed", "released", "cancelled"]);

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => navigate(button.dataset.view));
});
document.querySelectorAll("[data-navigate]").forEach((button) => {
  button.addEventListener("click", () => navigate(button.dataset.navigate));
});
document.querySelectorAll("[data-new-request]").forEach((button) => {
  button.addEventListener("click", () => {
    navigate("work");
    createConversation();
  });
});
document.getElementById("refresh").addEventListener("click", loadDashboard);
document.getElementById("refresh-activity").addEventListener("click", loadDashboard);
document.getElementById("refresh-workflows").addEventListener("click", () => loadWorkflows({ refresh: true }));
document.getElementById("refresh-autonomy").addEventListener("click", async () => {
  await Promise.all([loadDashboard({ silent: true }), loadWorkflows({ refresh: true, silent: true })]);
  renderAutonomy();
});
const journalButton = document.createElement("button");
journalButton.type = "button";
journalButton.className = "secondary";
journalButton.textContent = "Decision journal";
journalButton.onclick = () => {
  openInspector("Agents", "Decision journal", '<section class="decision-journal"></section>');
  mountDecisionJournal(document.querySelector("#inspector-body .decision-journal"));
};
document.querySelector("#agents .section-heading").append(journalButton);

async function mountDecisionJournal(root, agentId) {
  if (state.demo) {
    root.textContent = "Decision records are unavailable in demonstration mode.";
    return;
  }
  try {
    const {mount} = await import("./decision-journal.js");
    if (root.isConnected) mount(root, agentId);
  } catch {
    root.textContent = "Decision journal unavailable. Reopen to retry.";
  }
}

document.getElementById("agent-filter").addEventListener("input", renderAgents);
let libraryFilterTimer = null;
document.getElementById("library-filter").addEventListener("input", () => {
  window.clearTimeout(libraryFilterTimer);
  libraryFilterTimer = window.setTimeout(() => {
    state.libraryOffset = 0;
    loadLibraryCatalog();
  }, 180);
});
document.getElementById("library-kind").addEventListener("change", () => {
  state.libraryOffset = 0;
  loadLibraryCatalog();
});
document.getElementById("refresh-library").addEventListener("click", loadLibraryCatalog);
document.getElementById("execution-environments").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-execution-environment]");
  if (!button) return;
  state.executionEnvironment = button.dataset.executionEnvironment;
  document.querySelectorAll("[data-execution-environment]").forEach((item) => {
    const active = item === button;
    item.classList.toggle("active", active);
    item.setAttribute("aria-pressed", String(active));
  });
  loadVenueEvents();
});
document.getElementById("task-filter").addEventListener("input", renderTasks);
document.getElementById("status-filter").addEventListener("change", renderTasks);
document.getElementById("project-filter").addEventListener("change", renderTasks);
document.getElementById("artifact-filter").addEventListener("input", renderArtifacts);
document.getElementById("artifact-type-filter").addEventListener("change", renderArtifacts);
document.getElementById("mobile-menu").addEventListener("click", () => {
  document.getElementById("primary-nav").classList.toggle("open");
});
document.getElementById("close-inspector").addEventListener("click", closeInspector);
document.getElementById("inspector-backdrop").addEventListener("click", closeInspector);
document.getElementById("command-search").addEventListener("click", openGlobalSearch);
document.getElementById("exit-demo").addEventListener("click", () => {
  window.location.href = window.location.pathname;
});
document.getElementById("mission-segments").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.missionFilter = button.dataset.filter;
  document.querySelectorAll("#mission-segments button").forEach((item) => item.classList.toggle("active", item === button));
  renderMissions();
});
document.querySelectorAll("[data-research-mode]").forEach((button) => {
  button.addEventListener("click", () => setResearchMode(button.dataset.researchMode));
  button.addEventListener("keydown", (event) => navigateResearchTabs(event, button));
});
document.getElementById("clear-research-context").addEventListener("click", () => {
  state.researchContext = [];
  renderResearchContext();
});
document.getElementById("new-conversation").addEventListener("click", createConversation);
document.getElementById("refresh-conversations").addEventListener("click", loadConversations);
document.getElementById("conversation-form").addEventListener("submit", continueConversation);
document.getElementById("conversation-filter").addEventListener("input", (event) => {
  state.conversationSearch = event.target.value.trim().toLowerCase();
  renderConversations();
});
document.querySelectorAll("[data-conversation-filter]").forEach((button) => button.addEventListener("click", () => {
  state.conversationFilter = button.dataset.conversationFilter;
  document.querySelectorAll("[data-conversation-filter]").forEach((item) => item.setAttribute("aria-selected", String(item === button)));
  renderConversations();
}));
document.getElementById("conversation-new-events").addEventListener("click", () => {
  state.conversationPendingUpdates = 0;
  showWork(true);
  renderConversationWork({ revealLatest: true });
});
document.querySelectorAll("[data-approval-view]").forEach((button) => button.addEventListener("click", () => {
  state.approvalView = button.dataset.approvalView;
  document.querySelectorAll("[data-approval-view]").forEach((item) => item.setAttribute("aria-selected", String(item === button)));
  renderApprovals();
}));

document.querySelectorAll("[data-close-dialog]").forEach((button) => {
  button.addEventListener("click", () => button.closest("dialog")?.close());
});
document.querySelectorAll("[data-conversation-action]").forEach((button) => {
  button.addEventListener("click", () => transitionConversation(button.dataset.conversationAction));
});

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    openGlobalSearch();
  }
  if (event.key === "Escape") closeInspector();
});

document.getElementById("decision-form").addEventListener("submit", async (event) => {
  if (event.submitter?.value === "cancel") return;
  event.preventDefault();
  if (state.demo) return toast("Decisions are disabled in demonstration mode.");
  const form = new FormData(event.target);
  const action = form.get("action");
  const reason = String(form.get("reason") || "").trim();
  const acknowledgement = event.target.elements.digest_acknowledged;
  if (reason.length < 10) {
    showDecisionError("Enter a decision reason of at least 10 characters.");
    event.target.elements.reason.focus();
    return;
  }
  if (action === "approve" && !acknowledgement.checked) {
    showDecisionError("Confirm that you reviewed the exact digest, scope, prerequisites, and bounded effect.");
    acknowledgement.focus();
    return;
  }
  const button = document.getElementById("decision-submit");
  const idleLabel = button.textContent;
  showDecisionError("");
  button.disabled = true;
  button.textContent = action === "approve" ? "Approving…" : "Rejecting…";
  button.setAttribute("aria-busy", "true");
  try {
    await mutate(
      `/api/approvals/${form.get("approval_id")}/${action}`,
      { reason, expires_in_seconds: 900, expected_review_digest: form.get("review_digest") },
      `Approval ${action === "approve" ? "approved" : "rejected"}.`,
    );
    document.getElementById("decision-dialog").close();
    await loadDashboard();
  } catch (error) {
    showDecisionError(error.message || "The approval decision could not be recorded.");
  } finally {
    button.disabled = false;
    button.textContent = idleLabel;
    button.setAttribute("aria-busy", "false");
  }
});

document.getElementById("proposal-form").addEventListener("submit", async (event) => {
  if (event.submitter?.value === "cancel") return;
  event.preventDefault();
  if (state.demo) return toast("Decisions are disabled in demonstration mode.");
  const form = new FormData(event.target);
  const action = form.get("action");
  const payload = { reason: form.get("reason") };
  const mandatePanel = document.getElementById("proposal-mandate-panel");
  if (action === "materialize" && !mandatePanel.hidden) {
    const mandate = alphaMandates().find((item) => item.id === form.get("mandate_id") && item.status === "active" && currentMandate(item));
    if (!mandate) {
      setMandateFeedback("proposal-mandate-feedback", "Select or activate a bounded research mandate before materialization.", "error");
      return;
    }
    payload.mandate_id = mandate.id;
    payload.mandate_digest = mandate.mandate_digest;
  }
  const button = document.getElementById("proposal-submit");
  const idleLabel = button.textContent;
  button.disabled = true;
  button.textContent = action === "materialize" ? "Materializing…" : "Rejecting…";
  try {
    await mutate(
      `/api/proposals/${form.get("proposal_id")}/${action}`,
      payload,
      action === "materialize" ? "Governed task created." : "Proposal rejected.",
    );
    document.getElementById("proposal-dialog").close();
    await loadDashboard();
  } catch (error) {
    if (!mandatePanel.hidden) {
      setMandateFeedback("proposal-mandate-feedback", error.message || "Materialization could not be completed.", "error");
    } else {
      toast(error.message || "The proposal decision could not be recorded.");
    }
  } finally {
    button.disabled = false;
    button.textContent = idleLabel;
  }
});

document.getElementById("alpha-mandate-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.demo) return toast("Mandate preparation is disabled in demonstration mode.");
  const form = new FormData(event.target);
  await prepareAlphaMandate({
    sourceId: form.get("source_mandate_id"),
    cadence: form.get("cadence"),
    objective: form.get("objective"),
    feedbackId: "alpha-mandate-workbench-feedback",
  });
});

document.getElementById("proposal-prepare-mandate").addEventListener("click", async () => {
  if (state.demo) return toast("Mandate preparation is disabled in demonstration mode.");
  const form = document.getElementById("proposal-form");
  const prepared = await prepareAlphaMandate({
    sourceId: form.elements.mandate_source_id.value,
    cadence: form.elements.mandate_cadence.value,
    objective: form.elements.mandate_objective.value,
    feedbackId: "proposal-mandate-feedback",
  });
  if (prepared) renderProposalMandatePanel(prepared.id);
});

document.getElementById("mandate-approval-form").addEventListener("submit", async (event) => {
  if (event.submitter?.value === "cancel") return;
  event.preventDefault();
  if (state.demo) return toast("Mandate activation is disabled in demonstration mode.");
  const form = new FormData(event.target);
  const error = document.getElementById("mandate-approval-error");
  if (form.get("digest_acknowledged") !== "yes") {
    error.textContent = "Review and acknowledge the exact mandate boundary before activation.";
    error.hidden = false;
    return;
  }
  const reason = String(form.get("reason") || "").trim();
  if (reason.length < 10) {
    error.textContent = "A substantive activation rationale is required.";
    error.hidden = false;
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  button.textContent = "Activating…";
  try {
    const activated = await mutate(`/api/research/alpha-discovery/mandates/${form.get("mandate_id")}/approve`, {
      expected_mandate_digest: form.get("mandate_digest"),
      reason,
    }, "No-capital research mandate activated.");
    document.getElementById("mandate-dialog").close();
    if (mandateManager.open) {
      // Approval supersedes other canonical entries. Show the server-confirmed result.
      mandateRows = mandateRows.filter(item => item.id !== activated.id);
      if (alphaMandateKind(activated) !== "thematic") {
        for (const item of mandateRows) {
          if (alphaMandateKind(item) !== "thematic" && ["active", "awaiting_approval"].includes(item.status)) {
            item.status = "superseded";
          }
        }
      }
      mandateRows.unshift(activated);
      renderChatMandates();
      setMandateFeedback("chat-mandate-feedback", "Approved and active. Task materialization remains separate.", "success");
    }
    if (state.dashboard?.alpha_discovery && alphaMandateKind(activated) !== "thematic") {
      state.dashboard.alpha_discovery.mandates = [activated, ...alphaMandates().filter(item =>
        item.id !== activated.id && (alphaMandateKind(item) === "thematic" || !["active", "awaiting_approval"].includes(item.status)))];
    }
    void loadDashboard({silent:true});
    if (document.getElementById("proposal-dialog").open && !document.getElementById("proposal-mandate-panel").hidden) {
      renderProposalMandatePanel(form.get("mandate_id"));
    }
  } catch (requestError) {
    error.textContent = requestError.message || "The mandate could not be activated.";
    error.hidden = false;
  } finally {
    button.disabled = false;
    button.textContent = "Approve and activate";
  }
});

document.getElementById("ingest-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.demo) return toast("Indexing is disabled in demonstration mode.");
  const path = document.getElementById("ingest-path").value;
  await mutate("/api/knowledge/ingest", { path, confidentiality: "private" }, "Document indexed locally.");
  await loadGraph();
});

document.getElementById("research-upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.demo) return toast("Uploads are disabled in demonstration mode.");
  const response = await fetch("/api/research/sources/upload", {
    method: "POST",
    headers: { "X-Hermes-Intent": "founder-action" },
    body: new FormData(event.target),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: "Upload failed." }));
    return toast(typeof body.detail === "string" ? body.detail : "Upload failed.");
  }
  const result = await response.json();
  toast(`${result.document_key} registered with ${result.passages} cited passages.`);
  event.target.reset();
});

document.getElementById("sync-research-inbox").addEventListener("click", async () => {
  if (state.demo) return toast("Inbox sync is disabled in demonstration mode.");
  const button = document.getElementById("sync-research-inbox");
  button.disabled = true;
  try {
    const response = await fetch("/api/research/inbox/sync", {
      method: "POST",
      headers: { "X-Hermes-Intent": "founder-action" },
    });
    const report = await response.json();
    if (!response.ok) return toast(report.detail || "Inbox sync failed.");
    const counts = report.counts;
    document.getElementById("inbox-sync-status").textContent = `${report.inbox} · ${counts.added} added · ${counts.unchanged} unchanged · ${counts.rejected + counts.failed} need attention`;
    toast(`Research inbox synced: ${counts.added} added, ${counts.unchanged} unchanged.`);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("sync-research-memory").addEventListener("click", async () => {
  if (state.demo) return toast("Memory sync is disabled in demonstration mode.");
  const button = document.getElementById("sync-research-memory");
  button.disabled = true;
  try {
    const response = await fetch("/api/research/memory-sync/proposals", {
      method: "POST",
      headers: { "X-Hermes-Intent": "founder-action" },
    });
    const proposal = await response.json();
    if (!response.ok) return toast(proposal.detail || "Memory sync proposal failed.");
    toast("Memory sync proposal is ready for founder review.");
    await loadDashboard();
    navigate("proposals");
    openProposal(proposal.id);
  } finally {
    button.disabled = false;
  }
});

document.getElementById("search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = document.getElementById("search-query").value;
  if (state.demo) return renderDemoSearch(query);
  const data = await request(`/api/knowledge/search?q=${encodeURIComponent(query)}`);
  renderSearchResults(data.results);
});

document.getElementById("copilot-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.demo) return toast("Research Copilot is unavailable in demonstration mode.");
  const question = document.getElementById("copilot-question").value.trim();
  const project = document.getElementById("copilot-project").value || null;
  const button = document.getElementById("copilot-submit");
  button.disabled = true;
  setCopilotState("Retrieving evidence", true);
  appendCopilotQuestion(question);
  try {
    const answer = await request("/api/research/copilot/questions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        project,
        conversation_id: state.copilotConversationId,
      }),
    });
    state.copilotConversationId = answer.conversation_id;
    state.copilotTurns.push(answer);
    renderCopilotAnswer(answer);
    document.getElementById("copilot-question").value = "";
    setCopilotState(answer.confidence === "insufficient_evidence" ? "Evidence insufficient" : "Answer grounded", false);
  } catch (error) {
    appendCopilotFailure(error.message);
    setCopilotState("Answer unavailable", false);
  } finally {
    button.disabled = false;
    document.getElementById("copilot-question").focus();
  }
});

document.getElementById("global-search-input").addEventListener("input", renderGlobalSearch);

function workspaceScrollBehavior() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
}

function navigate(view, { resetScroll = true } = {}) {
  if (!allowedViews.has(view)) return;
  if (view !== "work") stopWorkStream();
  if(view!=="command")window.stopCampaignHome?.();
  if(view!=="autonomy")window.stopCampaignLoop?.();
  if(state.activeView!==view)document.dispatchEvent(new Event("institution.workspace-change"));
  state.activeView = view;
  document.querySelectorAll(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
  document.querySelectorAll(".view").forEach((item) => item.classList.toggle("active", item.id === view));
  document.getElementById("primary-nav").classList.remove("open");
  const url = new URL(window.location.href);
  if (view === "command") url.searchParams.delete("view");
  else url.searchParams.set("view", view);
  window.history.replaceState({}, "", url);
  renderActiveView();
  if (view === "approvals") void refreshResearchInbox();
  else researchInbox = null;
  if (resetScroll) window.scrollTo({ top: 0, behavior: workspaceScrollBehavior() });
  if (view === "work" && !state.demo) loadConversations();
  if (["workflows", "autonomy", "command"].includes(view) && state.dashboard) void loadWorkflows({ silent: true });
  if (view === "execution" && !state.venueEvents) loadVenueEvents();
}

const composer = document.getElementById("conversation-message");
const threadPanel = document.getElementById("thread-panel");
const workPanel = document.getElementById("work-panel");
const compactChat = window.matchMedia("(max-width: 1000px)");
const drafts = new Map();
const sending = new Set();
const sendErrors = new Map();
let listVersion = 0;
let composingNew = false;
let selectedCampaign = null;

function threadCampaign() {
  if (!state.activeConversationId) return selectedCampaign;
  const item = state.conversations.find(c => c.id === state.activeConversationId);
  return item?.messages?.[0]?.detail?.campaign;
}

function draftKey() {
  return state.activeConversationId || (selectedCampaign ? "campaign-" + selectedCampaign.id : null);
}
let transcriptKey;
let transcriptVersion;
let streamVersion = 0;

function showThreads(open) {
  threadPanel.hidden = !open;
  document.getElementById("toggle-threads").setAttribute("aria-expanded", String(open));
}

function showWork(open) {
  workPanel.hidden = !open;
  if (open) {
    state.conversationPendingUpdates = 0;
    renderConversationWork();
  }
  document.getElementById("toggle-work").setAttribute("aria-expanded", String(open));
  if (open && compactChat.matches) showThreads(false);
}

function resizeComposer() {
  composer.style.height = "auto";
  composer.style.height = composer.scrollHeight + 4 + "px";
}

showThreads(!compactChat.matches);
compactChat.addEventListener("change", () => showThreads(!compactChat.matches));
document.getElementById("toggle-threads").onclick = () => showThreads(threadPanel.hidden);
document.getElementById("toggle-work").onclick = () => showWork(workPanel.hidden);
document.querySelectorAll(".thread-starters button").forEach((button) => {
  button.onclick = () => {
    composer.value = button.textContent;
    composer.dispatchEvent(new Event("input"));
    composer.focus();
  };
});
composer.oninput = () => {
  if (!state.activeConversationId) composingNew = true;
  drafts.set(draftKey(), composer.value);
  resizeComposer();
};
composer.onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!event.repeat) composer.form.requestSubmit();
  }
};

function selectThread(id, campaign = null) {
  selectedCampaign = campaign;
  composingNew = !id;
  state.activeConversationId = id;
  if (id) window.localStorage.setItem("hermes.activeConversationId", id);
  state.conversationWorkspace = null;
  document.getElementById("conversation-new-events").hidden = true;
  state.conversationWorkspaceLoading = false;
  resetConversationEventStream();
  showWork(false);
  if (compactChat.matches) showThreads(false);
  renderConversations();
  if (id) loadConversationWorkspace();
  composer.focus();
}

function renderTranscript(item) {
  const log = document.getElementById("conversation-messages");
  const messages = item?.messages || [];
  const changed = transcriptKey !== draftKey();
  if (changed) {
    transcriptKey = draftKey();
    composer.value = drafts.get(transcriptKey) || "";
    resizeComposer();
  }
  const version = JSON.stringify([messages, item?.status]);
  if (!changed && transcriptVersion === version) return;
  transcriptVersion = version;
  const follow = changed || log.scrollHeight - log.clientHeight - log.scrollTop < 60;
  log.hidden = !item;
  document.getElementById("conversation-empty").hidden = Boolean(item);
  log.innerHTML = messages.map((message) => {
    const founder = message.role === "founder";
    const text = escapeHtml(message.content);
    const body = founder ? text : text.replace(/`([^`\n]+)`|\*\*([^*\n]+)\*\*/g,
      (_, code, bold) => code ? `<code>${code}</code>` : `<strong>${bold}</strong>`);
    return `<article class="conversation-message ${founder ? "founder" : "hermes"}">
      <div><strong>${founder ? "You" : "Hermes"}</strong><span>${escapeHtml(message.channel)} · ${formatDate(message.created_at)}</span></div>
      <p>${body}</p></article>`;
  }).join("");
  if (item && messages.at(-1)?.role === "founder" && ["planning", "collecting"].includes(item.status)) {
    log.insertAdjacentHTML("beforeend", `<small class="thread-waiting">${item.status === "planning" ? "Hermes is working…" : "Waiting for the planner…"}</small>`);
  }
  if (follow) log.scrollTop = log.scrollHeight;
}

function renderSendState(canWrite) {
  const key = draftKey();
  const pending = sending.has(key);
  const submit = composer.form.querySelector("button[type=submit]");
  composer.disabled = !canWrite || state.demo;
  composer.readOnly = pending;
  submit.disabled = composer.disabled || pending;
  submit.textContent = pending ? "Sending…" : "Send";
  const feedback = document.getElementById("thread-feedback");
  feedback.hidden = !sendErrors.has(key);
  feedback.textContent = sendErrors.get(key) || "";
}

async function loadConversations() {
  if (state.demo) return;
  const version = ++listVersion;
  try {
    const pending = initialThreads;
    initialThreads = null;
    const items = (pending && await pending) || await request("/api/conversations");
    if (version !== listVersion) return;
    state.conversations = items;
    if (!composingNew && !items.some((item) => item.id === state.activeConversationId)) {
      const retained = window.localStorage.getItem("hermes.activeConversationId");
      const current = items.find((item) => item.id === retained) || items[0];
      if (current || state.activeConversationId) return selectThread(current?.id || null);
    }
    renderConversations();
    if (state.activeConversationId && !state.conversationWorkspaceLoading) await loadConversationWorkspace();
  } catch (error) {
    toast(error.message);
  }
}

function renderConversations() {
  const list = document.getElementById("conversation-list");
  const openStates = new Set(["collecting", "planning", "needs_clarification", "ready_for_review", "attention_required"]);
  const filtered = state.conversations.filter((item) => {
    const archived = item.status === "archived";
    const stateMatch = state.conversationFilter === "all" || (state.conversationFilter === "archived" ? archived : !archived);
    const text = `${item.title} ${item.short_id} ${item.project || ""} ${item.working_summary || ""}`.toLowerCase();
    return stateMatch && (!state.conversationSearch || text.includes(state.conversationSearch));
  });
  list.innerHTML = filtered.length ? filtered.map((item) => `
    <button class="conversation-list-item ${item.id === state.activeConversationId ? "active" : ""}" data-conversation-id="${item.id}">
      <span>${escapeHtml(item.short_id)} · ${escapeHtml(humanize(item.status))}</span>
      <strong>${escapeHtml(item.title)}</strong>
      <small>${escapeHtml(item.project || "Unclassified")} · revision ${item.revision}</small>
    </button>`).join("") : empty("No conversation threads yet.");
  document.querySelectorAll("[data-conversation-id]").forEach((button) => button.addEventListener("click", () => {
    selectThread(button.dataset.conversationId);
  }));
  const item = state.conversations.find((value) => value.id === state.activeConversationId);
  document.querySelector(".conversation-actions").hidden = !item;
  const ref = threadCampaign();
  const controls = document.getElementById("thread-controls");
  controls.hidden = !ref;
  controls.textContent = ref ? `Campaign controls · ${ref.campaign_key || ref.id}  ›` : "";
  controls.title = ref?.id || "";
  document.querySelector("#conversation-empty h2").textContent = ref ? "Continue this campaign" : "What should we work on?";
  document.querySelector("#conversation-empty p").textContent = ref
    ? "Ask about this campaign or open Campaign controls to set its operating mode."
    : "Ask about the system or propose a change for review.";
  document.querySelector(".thread-starters button").textContent = ref
    ? "What is the current stage, what is blocked and what should I do next?"
    : "Which recent tasks need attention?";
  renderTranscript(item);
  renderSendState(!item || openStates.has(item.status));
  if (!item) {
    document.getElementById("thread-review").hidden = true;
    document.getElementById("conversation-title").textContent = "New thread";
    document.getElementById("conversation-thread-id").textContent = "";
    document.getElementById("conversation-state").textContent = "";
    document.getElementById("conversation-new-events").hidden = true;
    return;
  }
  document.getElementById("conversation-thread-id").textContent = `${item.short_id} · revision ${item.revision}`;
  document.getElementById("conversation-title").textContent = item.title;
  document.getElementById("conversation-state").textContent = `${humanize(item.status)} · ${item.project || "unclassified"}`;
  const spec = item.current_specification || {};
  const unresolved = spec.unresolved_fields || [];
  const defaults = spec.resolved_defaults || [];
  document.getElementById("conversation-specification").innerHTML = `
    <div><p class="section-kicker">Live specification</p><h3>${escapeHtml(spec.summary || "Collecting requirements")}</h3></div>
    <dl><dt>State</dt><dd>${escapeHtml(humanize(item.status))}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(item.specification_digest || "Not compiled")}</dd></dl>
    ${unresolved.length ? `<section><strong>Still needed</strong>${bulletList(unresolved, "")}</section>` : ""}
    ${defaults.length ? `<section><strong>Resolved defaults</strong>${bulletList(defaults.map((value) => `${value.field}: ${value.value} — ${value.basis}`), "")}</section>` : ""}`;
  renderConversationWork();
  const canWrite = ["collecting", "planning", "needs_clarification", "ready_for_review", "attention_required"].includes(item.status);
  document.querySelectorAll("[data-conversation-action]").forEach((button) => {
    const resumes = button.dataset.conversationAction === "resume";
    button.hidden = resumes ? !["finished", "stopped"].includes(item.status) : !canWrite;
  });
}

async function loadConversationWorkspace() {
  const conversationId = state.activeConversationId;
  if (state.demo || !conversationId) {
    state.conversationWorkspace = null;
    renderConversationWork();
    return;
  }
  const initial = !state.conversationWorkspace;
  const version = streamVersion;
  state.conversationWorkspaceLoading = true;
  renderConversationWork();
  try {
    const workspace = await request(`/api/conversations/${conversationId}/workspace`);
    if (state.activeConversationId !== conversationId || version !== streamVersion) return;
    state.conversationWorkspace = workspace;
    loadConversationWorkEvents({ reset: initial });
  } catch (error) {
    if (state.activeConversationId === conversationId) toast(error.message);
  } finally {
    if (state.activeConversationId === conversationId && version === streamVersion) {
      state.conversationWorkspaceLoading = false;
      renderConversationWork();
    }
  }
}

function resetConversationEventStream() {
  streamVersion++;
  stopWorkStream();
  window.clearTimeout(state.conversationEventTimer);
  state.conversationWorkEvents = [];
  state.conversationEventIds = new Set();
  state.conversationEventCursor = null;
  state.conversationPendingUpdates = 0;
}

let workSource = null;
let workWatchdog;
let workGeneration = 0;

function workStatus(text) {
  const label = document.getElementById("conversation-live-status");
  if (label.textContent !== text) label.textContent = text;
}

function stopWorkStream() {
  workGeneration++;
  workSource?.close();
  workSource = null;
  window.clearTimeout(workWatchdog);
  window.clearTimeout(state.conversationEventTimer);
  workStatus("");
}

function applyWorkPage(page, reset) {
  if (page.conversation_id !== state.activeConversationId ||
      page.events.some(item => item.conversation_id !== page.conversation_id)) throw Error("Thread mismatch");
  state.conversationEventCursor = page.next_cursor || state.conversationEventCursor;
  if (!page.events.length) return;
  const unseen = page.events.filter(item => !state.conversationEventIds.has(item.id));
  const rows = new Map(state.conversationWorkEvents.map(item => [item.id, item]));
  if (!unseen.length && page.events.every(item => JSON.stringify(item) === JSON.stringify(rows.get(item.id)))) return;
  page.events.forEach(item => rows.set(item.id, item));
  state.conversationWorkEvents = [...rows.values()].sort((a,b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at));
  state.conversationEventIds = new Set(rows.keys());
  if (!reset && unseen.length && workPanel.hidden) state.conversationPendingUpdates += unseen.length;
  renderConversationWork();
  if (!reset && !page.has_more) loadConversations();
}

function loadConversationWorkEvents({ reset = false } = {}) {
  const conversationId = state.activeConversationId;
  if (state.demo || !conversationId || state.activeView !== "work" || document.hidden || workSource) return;
  const generation = ++workGeneration;
  const current = () => generation === workGeneration && conversationId === state.activeConversationId;
  const base = `/api/conversations/${conversationId}`;
  const query = new URLSearchParams({ limit: "250" });
  if (state.conversationEventCursor) query.set("after", state.conversationEventCursor);
  workStatus("Connecting…");
  const source = new EventSource(`${base}/work-events/stream?${query}`);
  workSource = source;
  const recover = async () => {
    if (!current() || workSource !== source) return;
    source.close();
    window.clearTimeout(workWatchdog);
    workStatus("Reconnecting…");
    try {
      // Refresh the same-origin session after a service restart. Reads only.
      await fetch("/", {cache:"no-store"});
      if (!current()) return;
      if (state.conversationEventCursor) query.set("after", state.conversationEventCursor);
      const page = await request(`${base}/work-events?${query}`);
      if (!current()) return;
      applyWorkPage(page, reset);
      workStatus("Polling · reconnecting");
    } catch {
      if (current()) workStatus("Updates paused · retrying");
    }
    if (current()) state.conversationEventTimer = window.setTimeout(() => {
      workSource = null;
      loadConversationWorkEvents({reset: reset && !state.conversationEventCursor});
    }, 2500);
  };
  function arm() {
    window.clearTimeout(workWatchdog);
    workWatchdog = window.setTimeout(recover, 15000);
  }
  arm();
  source.addEventListener("work.page", event => {
    if (!current() || source.readyState === EventSource.CLOSED) return;
    try {
      const page = JSON.parse(event.data);
      applyWorkPage(page, reset);
      if (!page.has_more) reset = false;
      workStatus(page.has_more ? "Catching up…" : "Live");
      arm();
    } catch { recover(); }
  });
  source.addEventListener("work.paused", recover);
  source.onerror = recover;
}

function venueStatus(item, now = Date.now()) {
  const age = now - Date.parse(item.observed_at);
  if (!Number.isFinite(age) || age < 0) return "unknown";
  if (age >= 300000 || item.projection?.stale) return "stale";
  return item.status;
}

function renderConversationWork({ revealLatest = false } = {}) {
  const review = document.getElementById("thread-review");
  const current = state.conversations.find((item) => item.id === state.activeConversationId);
  const proposal = state.conversationWorkspace?.proposals?.find((entry) =>
    current?.status === "ready_for_review" && current.revision === entry.conversation_revision &&
    entry.status === "proposed" && entry.proposal?.recommended_action === "create_task");
  review.hidden = !proposal;
  review.onclick = proposal ? () => openConversationProposal(proposal.id) : null;
  const progress = document.getElementById("conversation-progress");
  const evidence = document.getElementById("conversation-evidence");
  if (!progress || !evidence) return;
  if (state.conversationWorkspaceLoading && !state.conversationWorkspace) {
    progress.innerHTML = '<div class="conversation-work-empty">Loading canonical work state…</div>';
    evidence.innerHTML = '<div class="conversation-work-empty">Loading evidence…</div>';
    return;
  }
  const workspace = state.conversationWorkspace;
  if (!workspace || workspace.conversation?.id !== state.activeConversationId) {
    progress.innerHTML = '<div class="conversation-work-empty">No linked execution yet.</div>';
    evidence.innerHTML = '<div class="conversation-work-empty">Evidence appears after governed execution.</div>';
    document.getElementById("conversation-progress-count").textContent = "0";
    document.getElementById("conversation-evidence-count").textContent = "0";
    return;
  }
  const items = state.conversationWorkEvents.length ? state.conversationWorkEvents.map((event) => ({
    kind: ["proposal", "artifact"].includes(event.source_type) ? event.source_type : event.task_id ? "task" : "event",
    entityId: ["proposal", "artifact"].includes(event.source_type) ? event.source_id : event.task_id,
    label: event.label,
    detail: event.detail,
    state: event.state,
    category: event.category,
    createdAt: event.occurred_at,
  })) : conversationTimeline(workspace);
  document.getElementById("conversation-progress-count").textContent = String(items.length);
  document.getElementById("conversation-evidence-count").textContent = String((workspace.artifacts || []).length);
  progress.innerHTML = items.length ? items.map((item) => `
    <button class="conversation-progress-item" type="button" data-event-category="${escapeHtml(item.category || "planning")}" ${item.entityId ? `data-work-${item.kind}="${escapeHtml(item.entityId)}"` : ""}>
      <span class="timeline-marker ${escapeHtml(item.state)}" aria-hidden="true"></span>
      <span><strong>${escapeHtml(item.label)}</strong><small>${escapeHtml(item.detail)} · ${formatDate(item.createdAt)}</small></span>
    </button>`).join("") : '<div class="conversation-work-empty">No linked execution yet.</div>';
  const updateButton = document.getElementById("conversation-new-events");
  const latest = items.findLast((item) => item.label !== "Telegram delivery") || items.at(-1);
  updateButton.hidden = !latest;
  updateButton.textContent = latest ? `Work · ${latest.label} · ${humanize(latest.state || latest.category || "update")}${state.conversationPendingUpdates ? " · " + state.conversationPendingUpdates + " new" : ""}  ›` : "";
  if (revealLatest) progress.lastElementChild?.scrollIntoView({ block: "nearest", behavior: workspaceScrollBehavior() });
  evidence.innerHTML = (workspace.artifacts || []).length ? workspace.artifacts.map((artifact) => `
    <button class="conversation-evidence-item" type="button" data-work-artifact="${escapeHtml(artifact.id)}">
      <span><strong>${escapeHtml(artifact.name)}</strong><small>${escapeHtml(humanize(artifact.artifact_type))} · ${formatBytes(artifact.size_bytes)}</small></span>
      <span class="evidence-verification">${escapeHtml(artifact.verification_status || "registered")}</span>
    </button>`).join("") : '<div class="conversation-work-empty">Evidence appears after governed execution.</div>';
  document.querySelectorAll("[data-work-task]").forEach((button) => {
    button.onclick = () => openConversationTask(button.dataset.workTask);
  });
  document.querySelectorAll("[data-work-proposal]").forEach((button) => {
    button.onclick = () => openConversationProposal(button.dataset.workProposal);
  });
  document.querySelectorAll("[data-work-artifact]").forEach((button) => {
    button.onclick = () => openConversationArtifact(button.dataset.workArtifact);
  });
}

function conversationTimeline(workspace) {
  const items = [];
  (workspace.events || []).forEach((event) => items.push({
    kind: "event",
    label: humanize(event.event_type),
    detail: `Conversation revision ${event.revision}`,
    state: event.resulting_status,
    createdAt: event.created_at,
  }));
  (workspace.proposals || []).forEach((proposal) => items.push({
    kind: "proposal",
    entityId: proposal.id,
    label: "Planner proposal",
    detail: `${humanize(proposal.status)} · ${shortHash(proposal.proposal_digest)}`,
    state: proposal.status,
    createdAt: proposal.created_at,
  }));
  (workspace.tasks || []).forEach((detail) => {
    const task = detail.task;
    items.push({ kind: "task", entityId: task.id, label: task.task_number, detail: humanize(task.status), state: task.status, createdAt: task.created_at });
    (detail.events || []).forEach((event) => items.push({
      kind: "task",
      entityId: task.id,
      label: humanize(event.event_type),
      detail: task.task_number,
      state: task.status,
      createdAt: event.created_at,
    }));
  });
  (workspace.approvals || []).forEach((approval) => items.push({
    kind: "task",
    entityId: approval.task_id,
    label: `Approval ${humanize(approval.status)}`,
    detail: `Risk ${approval.risk_level} · ${shortHash(approval.plan_digest)}`,
    state: approval.status,
    createdAt: approval.updated_at,
  }));
  return items.sort((left, right) => new Date(left.createdAt) - new Date(right.createdAt));
}

function openConversationTask(id) {
  const detail = (state.conversationWorkspace?.tasks || []).find((item) => String(item.task.id) === String(id));
  if (!detail) return;
  const task = detail.task;
  const artifacts = (state.conversationWorkspace.artifacts || []).filter((item) => item.task_id === task.id);
  openInspector("Thread task", task.title, `
    <section class="detail-section"><h3>Lifecycle</h3><dl class="detail-grid">
      <dt>Status</dt><dd>${statusBadge(taskDisplayStatus(task))}</dd><dt>Task number</dt><dd class="mono">${escapeHtml(task.task_number)}</dd>
      <dt>Type</dt><dd>${escapeHtml(humanize(task.task_type))}</dd><dt>Attempt</dt><dd>${task.attempt_count} of ${task.max_attempts}</dd>
      <dt>Conversation revision</dt><dd>${task.conversation_revision ?? "Not bound"}</dd><dt>Artifacts</dt><dd>${artifacts.length}</dd>
    </dl></section>
    <section class="detail-section"><h3>Objective</h3><p>${escapeHtml(task.objective)}</p></section>
    <section class="detail-section"><h3>Execution events</h3>${(detail.events || []).length ? `<ol class="detail-list">${detail.events.map((event) => `<li><strong>${escapeHtml(humanize(event.event_type))}</strong><br><span class="muted">${escapeHtml(event.message)} · ${formatDate(event.created_at)}</span></li>`).join("")}</ol>` : '<p class="muted">No execution events yet.</p>'}</section>
    <section class="detail-section"><h3>Structured result</h3><pre class="json-view">${escapeHtml(JSON.stringify(task.result || task.failure || {}, null, 2))}</pre></section>`);
}

function openConversationProposal(id) {
  const proposal = (state.conversationWorkspace?.proposals || []).find((item) => String(item.id) === String(id));
  if (!proposal) return;
  const reviewAction = proposal.status === "proposed" && proposal.proposal.recommended_action === "create_task"
    ? '<div class="detail-actions"><button class="command" id="review-thread-proposal">Open proposal review</button></div>'
    : "";
  openInspector("Thread proposal", proposal.proposal.summary, `
    <section class="detail-section"><h3>Review state</h3><dl class="detail-grid"><dt>Status</dt><dd>${statusBadge(proposal.status)}</dd><dt>Revision</dt><dd>${proposal.conversation_revision}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(proposal.proposal_digest)}</dd></dl></section>
    <section class="detail-section"><h3>Interpretation</h3><p>${escapeHtml(proposal.proposal.interpretation)}</p></section>
    <section class="detail-section"><h3>Safety constraints</h3>${bulletList(proposal.proposal.safety_constraints, "No additional constraints recorded.")}</section>${reviewAction}`);
  document.getElementById("review-thread-proposal")?.addEventListener("click", () => {
    closeInspector();
    navigate("proposals");
    const dashboardProposal = (state.dashboard?.proposals || []).find((item) => String(item.id) === String(id));
    if (dashboardProposal) openProposal(id);
  });
}

function openConversationArtifact(id) {
  const artifact = (state.conversationWorkspace?.artifacts || []).find((item) => String(item.id) === String(id));
  if (!artifact) return;
  openInspector("Thread evidence", artifact.name, `
    <section class="detail-section"><h3>Verification</h3><dl class="detail-grid"><dt>Status</dt><dd>${statusBadge(artifact.verification_status)}</dd><dt>Type</dt><dd>${escapeHtml(humanize(artifact.artifact_type))}</dd><dt>Attempt</dt><dd>${artifact.attempt_number}</dd><dt>Workflow</dt><dd>${escapeHtml(artifact.workflow)} ${escapeHtml(artifact.workflow_version)}</dd></dl></section>
    <section class="detail-section"><h3>Digest-bound provenance</h3><dl class="detail-grid"><dt>SHA-256</dt><dd class="mono">${escapeHtml(artifact.sha256)}</dd><dt>Source commit</dt><dd class="mono">${escapeHtml(artifact.source_commit)}</dd><dt>Location</dt><dd class="mono">${escapeHtml(artifact.location)}</dd></dl></section>`);
}

function createConversation() {
  if (state.demo) return toast("Actions are disabled in demonstration mode.");
  selectThread(null);
}

async function continueConversation(event) {
  event.preventDefault();
  const id = state.activeConversationId;
  const key = draftKey();
  const campaign = selectedCampaign ? {id: selectedCampaign.id, campaign_digest: selectedCampaign.campaign_digest} : undefined;
  const message = composer.value.trim();
  if (!message || state.demo || composer.disabled || sending.has(key)) return;
  if (message.toLowerCase() === "/mandates") {
    composer.value = "";
    composer.dispatchEvent(new Event("input"));
    return openChatMandates();
  }
  sending.add(key);
  sendErrors.delete(key);
  renderSendState(true);
  const title = Array.from(message.replace(/\s+/g, " ")).slice(0, 80).join("");
  try {
    const result = await request(id ? `/api/conversations/${id}/turns` : "/api/conversations", {
      method: "POST", headers: intentHeaders,
      body: JSON.stringify(id ? { message } : { message, campaign, title: Array.from(title).length >= 3 ? title : "New thread" }),
    });
    listVersion++;
    const thread = result.conversation;
    state.conversations = [thread, ...state.conversations.filter((other) => other.id !== thread.id)];
    drafts.delete(key);
    if (draftKey() === key) {
      composer.value = "";
      resizeComposer();
      if (!id) {
        document.getElementById("conversation-filter").value = "";
        state.conversationSearch = "";
        document.querySelector('[data-conversation-filter="open"]').click();
        selectThread(thread.id);
      }
      renderConversations();
      const log = document.getElementById("conversation-messages");
      log.scrollTop = log.scrollHeight;
      composer.focus();
    }
  } catch (error) {
    sendErrors.set(key, `Could not confirm delivery. Check the thread before resending. ${error.message}`);
  } finally {
    sending.delete(key);
    renderConversations();
  }
}

async function transitionConversation(action) {
  if (state.demo || !state.activeConversationId) return;
  await mutate(`/api/conversations/${state.activeConversationId}/transitions`, { action, reason: `Founder requested ${action} in Mission Control.` }, `Thread ${action} recorded.`);
  await loadConversations();
}

function setResearchMode(mode, { focus = false } = {}) {
  if (!allowedResearchModes.has(mode)) return;
  state.researchMode = mode;
  document.querySelectorAll("[data-research-mode]").forEach((button) => {
    const active = button.dataset.researchMode === mode;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    if (active && focus) button.focus();
  });
  document.querySelectorAll("[data-research-panel]").forEach((panel) => {
    const active = panel.dataset.researchPanel === mode;
    panel.hidden = !active;
    panel.classList.toggle("active", active);
  });
  const url = new URL(window.location.href);
  if (mode === "ask") url.searchParams.delete("workspace");
  else url.searchParams.set("workspace", mode);
  window.history.replaceState({}, "", url);
  if (mode === "explore") void showGraph();
  if (mode === "library" && !state.libraryCatalog) loadLibraryCatalog();
}

function navigateResearchTabs(event, current) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const tabs = [...document.querySelectorAll("[data-research-mode]")];
  let index = tabs.indexOf(current);
  if (event.key === "Home") index = 0;
  else if (event.key === "End") index = tabs.length - 1;
  else index = (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
  setResearchMode(tabs[index].dataset.researchMode, { focus: true });
}

function applyDashboardPatch(previous, response) {
  if (!response.patch_base) return response;
  if (response.patch_base !== previous?.projection_version) throw new Error("Dashboard revision changed");
  const {patch_base, row_edits, ...fields} = response;
  const next = {...previous, ...fields};
  for (const [key, edit] of Object.entries(row_edits || {})) {
    const index = new Map(previous[key].map(row => [row.id, row]));
    for (const row of edit.updates) index.set(row.id, row);
    next[key] = edit.order.map(id => {
      if (!index.has(id)) throw new Error("Dashboard row missing");
      return index.get(id);
    });
  }
  return next;
}

async function loadDashboard({ silent = false, incremental = false } = {}) {
  if (state.dashboardLoading) return;
  state.dashboardLoading = true;
  if (!silent) setLoading(true);
  try {
    if (!state.demo && !state.dashboard) {
      document.getElementById("health").textContent = "Contacting control plane · freshness not yet verified";
      document.getElementById("health-dot").classList.remove("ok");
    }
    const base = incremental && state.dashboard?.projection_version;
    const response = state.demo ? (await import("./demo.js")).demoDashboard() : await request(base
      ? "/api/dashboard?since=" + encodeURIComponent(base)
      : (state.dashboard ? "/api/dashboard?refresh=true" : "/api/dashboard"), {cache:"no-store"});
    try {
      state.dashboard = applyDashboardPatch(state.dashboard, response);
    } catch {
      state.dashboard = await request("/api/dashboard?refresh=true", {cache:"no-store"});
    }
    state.dashboardFetchedAt = Date.now();
    state.dashboardRefreshError = null;
    window.InstitutionMotion?.observe(state.dashboard);
    if (state.demo) (await import("./demo.js")).loadDemoConversation();
    renderConnectionStatus();
    document.getElementById("demo-banner").hidden = !state.demo;
    if (!silent) navigate(state.activeView, { resetScroll: false });
    else renderActiveView({ background: true });
    if (requestedApproval && !state.requestedApprovalOpened) renderApprovals();
    if (silent && ["command", "workflows", "autonomy"].includes(state.activeView) && (!incremental || state.activeView === "workflows")) {
      void loadWorkflows({ silent: true });
    }
    if (!state.demo) startOverviewEvents();
  } catch (error) {
    document.getElementById("health").textContent = "Control plane unavailable";
    window.InstitutionMotion?.disconnect();
    document.getElementById("health-dot").classList.remove("ok");
    state.dashboardRefreshError = error.message || "Dashboard unavailable";
    if (silent && state.dashboard) {
      renderSnapshotAge();
    } else {
      renderUnavailable();
      toast(`${error.message} Add ?demo=1 to inspect the prototype safely.`);
    }
  } finally {
    state.dashboardLoading = false;
    if (!silent) setLoading(false);
    renderSnapshotAge();
    if (state.overviewRefreshQueued && !state.demo && document.visibilityState === "visible") {
      state.overviewRefreshQueued = false;
      queueOverviewRefresh();
    }
  }
}

function startOverviewEvents() {
  if (state.demo || document.visibilityState !== "visible" || state.overviewEventSource) return;
  const query = state.overviewEventCursor ? `?cursor=${encodeURIComponent(state.overviewEventCursor)}` : "";
  const source = new EventSource(`/api/overview/events${query}`);
  state.overviewEventSource = source;
  source.onopen = () => {
    if (state.overviewEventSource !== source) return;
    document.dispatchEvent(new CustomEvent('institution.transport', {detail:'connected'}));
    state.overviewReconnectAttempts = 0;
    state.overviewPollingFallback = false;
    renderConnectionStatus();
    renderSnapshotAge();
  };
  source.addEventListener("overview.changed", event => {
    if (state.overviewEventSource !== source) return;
    state.replayUnavailable = JSON.parse(event.data).replay_available === false;
    document.dispatchEvent(new CustomEvent("institution.transport", {detail:state.replayUnavailable ? "disconnected" : "connected"}));
    queueOverviewRefresh(event);
  });
  source.addEventListener("overview.unavailable", () => {
    if (state.overviewEventSource !== source) return;
    state.replayUnavailable = true;
    renderConnectionStatus();
    renderSnapshotAge();
    document.dispatchEvent(new CustomEvent("institution.transport", {detail:"disconnected"}));
  });
  source.addEventListener("overview.cursor_expired", () => {
    if (state.overviewEventSource !== source) return;
    document.dispatchEvent(new CustomEvent('institution.transport', {detail:'reset'}));
    state.overviewEventCursor = null;
    state.replayUnavailable = true;
    queueOverviewRefresh();
  });
  source.onerror = () => {
    if (state.overviewEventSource !== source) return;
    source.close();
    state.overviewEventSource = null;
    state.overviewPollingFallback = true;
    renderConnectionStatus();
    renderSnapshotAge();
    document.dispatchEvent(new CustomEvent('institution.transport', {detail:'disconnected'}));
    scheduleOverviewReconnect();
  };
}

function queueOverviewRefresh(event) {
  const eventId = event?.lastEventId;
  if (eventId) {
    if (!/^\d+$/.test(eventId) || BigInt(eventId) <= BigInt(state.overviewEventCursor || 0)) return;
    state.overviewEventCursor = eventId;
    document.dispatchEvent(new CustomEvent('institution.changed'));
  }
  if (state.overviewRefreshQueued) return;
  if (state.dashboardLoading) {
    state.overviewRefreshQueued = true;
    return;
  }
  state.overviewRefreshQueued = true;
  window.setTimeout(async () => {
    state.overviewRefreshQueued = false;
    if (!state.demo && document.visibilityState === "visible") await loadDashboard({ silent: true, incremental: true });
  }, 120);
}

function scheduleOverviewReconnect() {
  if (state.demo || document.visibilityState !== "visible" || state.overviewReconnectTimer) return;
  const delay = Math.min(30_000, 1_000 * (2 ** Math.min(state.overviewReconnectAttempts++, 5)));
  state.overviewReconnectTimer = window.setTimeout(() => {
    state.overviewReconnectTimer = null;
    startOverviewEvents();
  }, delay);
}

function stopOverviewEvents() {
  if (state.overviewEventSource) state.overviewEventSource.close();
  state.overviewEventSource = null;
  if (state.overviewReconnectTimer) window.clearTimeout(state.overviewReconnectTimer);
  state.overviewReconnectTimer = null;
}

// Keep global badges current without building every hidden table on each event.
function renderActiveView({ background = false } = {}) {
  const data = state.dashboard;
  if (!data) return;
  const view = state.activeView;
  if(view==="swarm")refreshAgentWorkspaces();
  const active = data.operation_summary?.active_total ?? (data.operations || []).filter(
    item => ["queued", "waiting_approval", "running", "blocked", "stalled"].includes(item.state)
  ).length;
  document.getElementById("activity-count").textContent = active;
  document.getElementById("activity-active-count").textContent = `${active} active`;
  document.getElementById("activity-status").classList.toggle("has-work", active > 0);
  document.getElementById("approval-count").textContent = (data.approvals || []).filter(item => item.status === "pending").length + founderReviews(data).filter(r => r.status !== "expired").length;
  document.getElementById("proposal-count").textContent = (data.proposals || []).filter(item => item.status === "proposed").length;
  document.getElementById("note-count").textContent = (data.operational_notes || []).filter(item => item.status !== "resolved").length;
  renderSnapshotAge();
  if (background && !["command", "autonomy", "activity", "workflows", "approvals"].includes(view)) return;
  const renderers = {
    command: renderCommand, autonomy: renderAutonomy, activity: renderActivity,
    workflows: renderWorkflows, missions: renderMissions, tasks: renderTasks,
    proposals: renderProposals, approvals: renderApprovals, agents: renderAgents,
    infrastructure: renderInfrastructure, execution: renderExecution,
    research: renderResearch, notes: renderNotes, evidence: renderArtifacts,
  };
  renderers[view]?.();
  if (view === "knowledge") {
    renderResearch({ knowledgeOnly: true });
    renderResearchWorkspaceStatus();
    renderResearchContext();
    setResearchMode(state.researchMode);
  }
}

function renderActivity() {
  const operations = state.dashboard?.operations || [];
  const summary = state.dashboard?.operation_summary || { counts: {}, active_total: 0 };
  const activeStates = new Set(["queued", "waiting_approval", "running", "blocked", "stalled"]);
  const active = operations.filter((item) => activeStates.has(item.state));
  const recent = operations.filter((item) => !activeStates.has(item.state)).slice(0, 50);
  document.getElementById("activity-live-label").textContent = `${active.length} ${active.length === 1 ? "operation" : "operations"}`;
  document.getElementById("activity-summary").innerHTML = [
    metric(active.filter((item) => item.state === "running").length, "Running", "Fresh execution heartbeats"),
    metric(active.filter((item) => item.state === "waiting_approval").length, "Waiting approval", "Founder decision required"),
    metric(active.filter((item) => item.state === "stalled").length, "Stalled", "Heartbeat outside SLO"),
    metric((summary.counts || {}).failed || 0, "Failed retained", "Exact failure evidence preserved"),
  ].join("");
  document.getElementById("activity-live").innerHTML = active.length
    ? active.map(operationRow).join("")
    : empty("No active, waiting, blocked, or stalled operations.");
  document.getElementById("activity-recent").innerHTML = recent.length
    ? recent.map(operationRow).join("")
    : empty("No terminal operation receipts yet.");
  document.querySelectorAll("#activity [data-operation-id]").forEach((row) => {
    row.onclick = () => openOperation(row.dataset.operationId);
  });
}

function operationRow(operation) {
  const determinate = operation.progress_mode === "determinate" && operation.progress_total;
  const percentage = determinate ? Math.min(100, Math.round((operation.progress_current / operation.progress_total) * 100)) : null;
  const progress = determinate
    ? `<div class="operation-progress"><div class="operation-progress-track"><span style="width:${percentage}%"></span></div><span>${operation.progress_current}/${operation.progress_total} ${escapeHtml(operation.progress_unit || "")}</span></div>`
    : operation.state === "running" ? '<div class="operation-progress indeterminate"><div class="operation-progress-track"><span></span></div><span>Progress not measurable</span></div>' : "";
  const error = operation.error_summary ? `<p class="operation-error" role="alert">${escapeHtml(operation.error_summary)}</p>` : "";
  return `<article class="operation-row" data-operation-id="${operation.id}">
    <div class="operation-main">
      <div class="operation-heading"><strong>${escapeHtml(operation.title)}</strong>${statusBadge(operation.state)}</div>
      <div class="entity-meta"><span>${escapeHtml(humanize(operation.phase))}</span><span>${escapeHtml(operation.machine || "machine pending")}</span><span>${escapeHtml(operation.owner_type)}${operation.owner_id ? ` · ${escapeHtml(operation.owner_id)}` : ""}</span><span>Heartbeat ${relativeTime(operation.heartbeat_at)}</span></div>
      ${progress}${error}
    </div>
    <div class="operation-side"><span class="mono">${escapeHtml(operation.kind)}</span><small>${relativeTime(operation.updated_at)}</small></div>
  </article>`;
}

function renderNotes() {
  const notes = state.dashboard?.operational_notes || [];
  document.getElementById("note-list").innerHTML = notes.length ? notes.map((note) => `
    <article class="proposal-row" data-note-id="${note.id}">
      <div class="proposal-main">
        <div class="proposal-eyebrow">${escapeHtml(humanize(note.urgency))} · ${escapeHtml(note.proposed_owner)}</div>
        <h2>${escapeHtml(note.subject)}</h2>
        <p>${escapeHtml(note.finding)}</p>
        <div class="entity-meta"><span class="mono">${escapeHtml(note.note_key)}</span><span>${(note.affected_systems || []).map(escapeHtml).join(", ")}</span><span>${relativeTime(note.updated_at)}</span></div>
      </div>
      <div class="proposal-side">${statusBadge(note.status)}<span class="row-open">›</span></div>
    </article>`).join("") : empty("No operational notes recorded.");
  document.querySelectorAll("[data-note-id]").forEach((element) => {
    element.onclick = () => openNote(element.dataset.noteId);
  });
}

function openNote(id) {
  const note = (state.dashboard?.operational_notes || []).find((item) => String(item.id) === String(id));
  if (!note) return;
  const actions = note.status === "resolved"
    ? '<button class="secondary" data-note-action="reopen">Reopen</button>'
    : '<button class="secondary" data-note-action="assign">Assign</button><button class="secondary" data-note-action="defer">Defer</button><button class="secondary" data-note-proposal>Plan remediation</button><button class="command" data-note-action="resolve">Resolve with evidence</button>';
  openInspector("Operational note", note.subject, `
    <dl><dt>Status</dt><dd>${escapeHtml(humanize(note.status))}</dd><dt>Urgency</dt><dd>${escapeHtml(humanize(note.urgency))}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(note.record_digest)}</dd><dt>Owner</dt><dd>${escapeHtml(note.assigned_to || note.proposed_owner)}</dd></dl>
    <section class="detail-section"><h3>Finding</h3><p>${escapeHtml(note.finding)}</p></section>
    <section class="detail-section"><h3>Evidence</h3>${bulletList(note.evidence, "No evidence recorded.")}</section>
    <section class="detail-actions">${actions}</section>`);
  document.querySelectorAll("[data-note-action]").forEach((button) => {
    button.onclick = () => transitionNote(note, button.dataset.noteAction);
  });
  const proposalButton = document.querySelector("[data-note-proposal]");
  if (proposalButton) proposalButton.onclick = () => requestNoteProposal(note);
}

async function requestNoteProposal(note) {
  if (state.demo) return toast("Actions are disabled in demonstration mode.");
  const objective = window.prompt("What bounded outcome should the planner propose?");
  if (!objective || objective.trim().length < 10) return toast("An objective of at least 10 characters is required.");
  await mutate(`/api/operational-notes/${note.id}/proposal-request`, { objective: objective.trim() }, "Planning request queued for founder review.");
  closeInspector();
  await loadDashboard();
}

async function transitionNote(note, action) {
  if (state.demo) return toast("Actions are disabled in demonstration mode.");
  const reason = window.prompt(`Reason to ${action} this note:`);
  if (!reason || reason.trim().length < 10) return toast("A reason of at least 10 characters is required.");
  const payload = { action, reason: reason.trim(), evidence: [] };
  if (action === "assign") payload.assigned_to = note.proposed_owner;
  if (action === "defer") {
    const until = window.prompt("Defer until (ISO date/time):");
    if (!until) return;
    payload.deferred_until = new Date(until).toISOString();
  }
  if (action === "resolve") {
    const evidence = window.prompt("Resolution evidence reference:");
    if (!evidence) return toast("Resolution evidence is required.");
    payload.evidence = [evidence.trim()];
  }
  await mutate(`/api/operational-notes/${note.id}/transitions`, payload, `Note ${action} recorded.`);
  closeInspector();
  await loadDashboard();
}

function renderCommandFlow(data) {
  document.getElementById("active-execution").innerHTML = renderWorkflowFlow(state.workflows, data);
  document.querySelectorAll("#command [data-operation-id]").forEach((button) => {
    button.onclick = () => openOperation(button.dataset.operationId);
  });
  document.querySelectorAll("#command [data-workflow-id]").forEach((button) => {
    button.onclick = () => openWorkflow(button.dataset.workflowId);
  });
}

let homeTarget;
document.addEventListener("click",event=>{
  const button=event.target.closest("[data-focus-campaign]");
  if(!button||state.demo)return;
  homeTarget={id:button.dataset.focusCampaign,campaign_digest:button.dataset.digest};
  closeInspector();
  navigate("command");
});

function renderCommand() {
  if(!state.demo&&state.activeView==="command"){
    import("./campaign-home.js").then(module=>{
      if(state.activeView!=="command"||state.demo)return;
      module.mount(state.dashboard.alpha_campaigns||[],homeTarget);
      homeTarget=null;
    }).catch(()=>toast("Campaign overview unavailable."));
  }
  const data = state.dashboard;
  const tasks = data.tasks || [];
  const agents = data.agents || [];
  const approvals = data.approvals || [];
  const pendingApprovals = approvals.filter((item) => item.status === "pending");
  const pendingProposals = (data.proposals || []).filter((item) => item.status === "proposed");
  const active = tasks.filter((item) => activeStatuses.has(item.status));
  const failed = tasks.filter((item) => item.status === "failed");
  const machines = machineInventory(data);
  const online = machines.filter((item) => item.presence === "online");
  const succeeded = tasks.filter((item) => item.status === "succeeded");

  document.getElementById("metrics").innerHTML = [
    metric(active.length, "Active tasks", `${tasks.length} total recorded`),
    metric(pendingApprovals.length + pendingProposals.length, "Pending decisions", (pendingApprovals.length + pendingProposals.length) ? "Founder action required" : "Queue clear"),
    metric(`${online.length}/${machines.length}`, "Online machines", "Fused probe and worker evidence"),
    metric(succeeded.length, "Verified outcomes", `${failed.length} failed preserved`),
  ].join("");

  document.getElementById("machine-strip").innerHTML = machineCells(machines);
  document.getElementById("mission-pulse").innerHTML = missionPulse(tasks);
  renderCommandFlow(data);
  document.getElementById("fleet-summary").innerHTML = fleetRows(machines);
  renderVenueSummary(data.execution_telemetry);
  document.getElementById("recent-proof").innerHTML = proofRows(tasks, data.artifacts || []);
  renderAttention();
  renderControls();
  renderCodexAuth();
}

async function loadWorkflows({ refresh = false, silent = false } = {}) {
  if (state.workflowLoading) return;
  state.workflowLoading = true;
  try {
    state.workflows = state.demo ? (await import("./demo.js")).demoWorkflowProjection() : await request(`/api/workflows${refresh ? "?refresh=true" : ""}`);
    const items = state.workflows?.items || [];
    if (!items.some((item) => item.instance_id === state.selectedWorkflowId)) {
      state.selectedWorkflowId = items[0]?.instance_id || null;
    }
    if (!silent || state.activeView === "workflows") renderWorkflows();
    if (state.activeView === "command" && state.dashboard) renderCommandFlow(state.dashboard);
    if (state.activeView === "autonomy") renderAutonomy();
  } catch (error) {
    if (!silent) toast(error.message);
  } finally {
    state.workflowLoading = false;
  }
}

function renderWorkflows() {
  const projection = state.workflows;
  const items = projection?.items || [];
  const running = items.filter((item) => item.state === "running");
  const attention = items.filter((item) => ["blocked", "stalled", "waiting_approval"].includes(item.state));
  const terminal = items.filter((item) => ["succeeded", "failed", "cancelled"].includes(item.state));
  document.getElementById("workflow-summary").innerHTML = [
    metric(running.length, "Running leaves", "Observed leaf work only"),
    metric(attention.length, "Needs attention", "Blocker, stale heartbeat, or approval"),
    metric(items.filter((item) => item.native_backtest?.state === "running").length, "Native backtests", "Live execute-stage leaves"),
    metric(terminal.length, "Terminal instances", "Outcome retained with evidence"),
  ].join("");
  document.getElementById("workflow-count").textContent = items.length;
  document.getElementById("workflow-list").innerHTML = items.length ? items.map((item) => workflowListItem(item)).join("") : empty("No workflow instances have been projected yet.");
  document.querySelectorAll("[data-workflow-id]").forEach((button) => {
    button.onclick = () => openWorkflow(button.dataset.workflowId);
  });
  const selected = items.find((item) => item.instance_id === state.selectedWorkflowId);
  document.getElementById("workflow-detail").innerHTML = selected ? workflowDetail(selected) : empty("Select a workflow instance to inspect its stage, owner, blocker, and evidence.");
}

function openWorkflow(instanceId) {
  state.selectedWorkflowId = instanceId;
  if (state.activeView !== "workflows") navigate("workflows");
  renderWorkflows();
}

function workflowListItem(item) {
  const selected = item.instance_id === state.selectedWorkflowId;
  const leaf = item.current_leaf;
  const detail = leaf ? `${humanize(leaf.phase || leaf.state)} · ${relativeTime(leaf.heartbeat_at)}` : nextWorkflowAction(item);
  return `<button class="workflow-list-item ${selected ? "active" : ""}" data-workflow-id="${escapeHtml(item.instance_id)}" aria-pressed="${selected}">
    <span class="workflow-list-top"><span class="workflow-kind">${escapeHtml(humanize(item.workflow?.name))}</span>${statusBadge(item.state)}</span>
    <strong>${escapeHtml(item.title)}</strong>
    <span>${escapeHtml(item.machine || "Machine unreported")} · ${escapeHtml(detail)}</span>
  </button>`;
}

function workflowDetail(item) {
  const leaf = item.current_leaf;
  const stages = item.stages || [];
  const blockers = item.blockers || [];
  const sourceEvents = item.source_event_ids || [];
  return `<header class="workflow-detail-heading">
      <div><p class="section-kicker">${escapeHtml(humanize(item.instance_kind))}</p><h2>${escapeHtml(item.title)}</h2><p>${escapeHtml(item.workflow?.name || "Unknown workflow")}${item.workflow?.version ? ` · v${escapeHtml(item.workflow.version)}` : ""}</p></div>
      ${statusBadge(item.state)}
    </header>
    <section class="workflow-stage-map" aria-label="Workflow stage map">
      ${stages.map((stage, index) => `<div class="workflow-stage ${stage.state === "running" ? "active" : ""} ${stage.state === "not_running" ? "inactive" : ""}"><span>${index + 1}</span><strong>${escapeHtml(humanize(stage.name))}</strong><small>${escapeHtml(humanize(stage.state))}</small></div>`).join('<i aria-hidden="true"></i>')}
    </section>
    <dl class="workflow-facts">
      <dt>Current leaf</dt><dd>${leaf ? `${escapeHtml(humanize(leaf.kind))} · ${escapeHtml(leaf.id)}` : "No live leaf run"}</dd>
      <dt>Owner</dt><dd>${escapeHtml(item.owner?.id || item.owner?.type || "Unreported")}</dd>
      <dt>Machine</dt><dd>${escapeHtml(item.machine || "Unreported")}</dd>
      <dt>Heartbeat</dt><dd>${leaf?.heartbeat_at ? `${escapeHtml(relativeTime(leaf.heartbeat_at))} · ${escapeHtml(formatDate(leaf.heartbeat_at))}` : "No live heartbeat"}</dd>
      <dt>Next action</dt><dd>${escapeHtml(nextWorkflowAction(item))}</dd>
      <dt>Native backtest</dt><dd>${item.native_backtest ? escapeHtml(humanize(item.native_backtest.state)) : "Not applicable"}</dd>
      <dt>Terminal outcome</dt><dd>${item.terminal_outcome ? escapeHtml(humanize(item.terminal_outcome)) : "Not terminal"}</dd>
    </dl>
    <section class="workflow-evidence"><div><p class="section-kicker">Evidence</p><h3>Bound to source records</h3></div>
      <p>Entry ${escapeHtml(shortHash(item.entry_evidence?.digest))} · Exit ${escapeHtml(shortHash(item.exit_evidence?.digest))}</p>
      <p>${sourceEvents.length ? `${sourceEvents.length} source event ${sourceEvents.length === 1 ? "ID" : "IDs"} recorded` : "No source event IDs supplied by the canonical record"}</p>
    </section>
    ${blockers.length ? `<section class="workflow-blockers"><p class="section-kicker">Blockers</p>${blockers.map((blocker) => `<p>${escapeHtml(blocker)}</p>`).join("")}</section>` : ""}`;
}

function nextWorkflowAction(item) {
  if (item.state === "waiting_approval") return "Founder approval required";
  if (item.state === "blocked") return "Resolve the recorded blocker";
  if (item.state === "stalled") return "Inspect heartbeat and recover safely";
  if (item.state === "queued") return "Await governed lease";
  if (item.state === "running") return "Await current execution evidence";
  if (["succeeded", "failed", "cancelled"].includes(item.state)) return "Inspect terminal evidence";
  return "Await canonical state";
}

function renderWorkflowFlow(projection, data) {
  const items = projection?.items || [];
  if (!items.length) return renderLiveFlow(data);
  const stages = [
    { label: "Queued", states: ["queued"] },
    { label: "In progress", states: ["running"] },
    { label: "Waiting", states: ["waiting_approval", "blocked"] },
    { label: "Needs attention", states: ["stalled"] },
    { label: "Terminal", states: ["succeeded", "failed", "cancelled"] },
  ];
  return `<div class="live-flow-scroll"><div class="live-flow-map" aria-label="Workflow stages">${stages.map((stage) => {
    const matches = items.filter((item) => stage.states.includes(item.state));
    return `<section class="live-flow-stage ${stage.states.includes("running") ? "stage-running" : ""}"><div class="live-flow-stage-heading"><h3>${escapeHtml(stage.label)}</h3><span>${matches.length}</span></div>${matches.length ? matches.slice(0, 4).map((item) => `<button class="live-flow-node" data-workflow-id="${escapeHtml(item.instance_id)}"><span class="live-node-top"><span class="live-node-phase">${escapeHtml(humanize(item.workflow?.name))}</span>${statusBadge(item.state)}</span><strong class="live-node-label">${escapeHtml(item.title)}</strong><span class="live-node-meta">${escapeHtml(item.machine || "Machine unreported")} · ${escapeHtml(item.current_leaf?.phase || nextWorkflowAction(item))}</span></button>`).join("") : '<p class="stage-empty">No instances</p>'}</section>`;
  }).join('<span class="flow-connector" aria-hidden="true"></span>')}</div></div>`;
}

function renderCodexAuth() {
  const container = document.getElementById("codex-auth-recovery");
  const recoveries = state.dashboard?.codex_auth_recoveries || [];
  const problems = recoveries.filter(item => item.state !== "healthy").length;
  const auth = document.getElementById("auth-state");
  auth.textContent = problems ? `${problems} need sign-in` : recoveries.length ? "Healthy" : "Unknown";
  auth.classList.toggle("attention-text", problems > 0);
  if (!recoveries.length) {
    container.innerHTML = empty("The shared Codex runtime has not reported yet.");
    return;
  }
  container.innerHTML = recoveries.map((item) => {
    const needsLogin = item.state !== "healthy";
    const code = item.device_code
      ? `<p class="mono">${escapeHtml(item.device_code)}</p><p class="muted">Expires ${formatDate(item.code_expires_at)}</p>`
      : "";
    return `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(humanize(item.runtime_key))}</strong><div class="entity-meta"><span>Attempt ${item.generation}</span><span>Probe ${relativeTime(item.last_probe_at)}</span></div>${code}<p>${escapeHtml(item.failure_summary || "Real Codex probe passed.")}</p></div><div class="entity-side">${statusBadge(item.state)}${needsLogin ? `<button class="secondary compact" data-codex-auth-retry="${item.id}">New code</button>` : ""}${item.verification_uri ? `<a class="button-link" href="${escapeHtml(item.verification_uri)}" target="_blank" rel="noreferrer">Sign in</a>` : ""}</div></article>`;
  }).join("");
  container.querySelectorAll("[data-codex-auth-retry]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (state.demo) return toast("Actions are disabled in demonstration mode.");
      await mutate(
        `/api/codex-auth/recoveries/${button.dataset.codexAuthRetry}/retry`,
        { reason: "Founder requested a replacement Codex device code in Mission Control." },
        "Replacement Codex device code requested."
      );
      await loadDashboard();
    });
  });
}

function metric(value, label, context) {
  return `<div class="metric"><strong>${escapeHtml(value)}</strong><span>${escapeHtml(label)}</span><small>${escapeHtml(context)}</small></div>`;
}

function machineCells(machines) {
  return machines.map((machine) => {
    return `<div class="machine-cell">
      <span class="machine-symbol">${machine.symbol}</span>
      <div><strong>${escapeHtml(machine.label)} · ${escapeHtml(machine.role)}</strong><small><span>${machine.registeredAgents} registered · ${machine.onlineAgents} active</span><span>Telemetry ${escapeHtml(machine.telemetryStatus)}${machine.observerExpired ? " · observer identity expired" : ""}</span></small></div>
      ${statusBadge(machine.presence)}
    </div>`;
  }).join("");
}

function machineProfile(machine) {
  const value = String(machine || "").toLowerCase();
  if (value.includes("vm1")) return { order: 10, label: "VM1", role: "Engineering", symbol: "V1" };
  if (value.includes("vm2")) return { order: 20, label: "VM2", role: "Control plane", symbol: "V2" };
  if (value.includes("vps1")) return { order: 30, label: "VPS1", role: "Execution", symbol: "X1" };
  if (value.includes("mac")) return { order: 50, label: "Mac", role: "Founder control", symbol: "MC" };
  return { order: 45, label: humanize(machine), role: "Fleet host", symbol: String(machine || "??").slice(0, 2).toUpperCase() };
}

function machineInventory(data) {
  const inventory = new Map();
  const identities = data.workload_identities?.identities || [];
  (data.fleet_health?.machines || []).forEach((machine) => {
    const observers = identities.filter(item => item.machine === machine.machine && item.status === "active" && item.scopes?.includes("fleet:write"));
    const expired = observers.length && observers.every(item => Date.parse(item.expires_at) <= Date.now());
    inventory.set(machine.machine, {
      observerExpired: expired,
      ...machineProfile(machine.machine),
      key: machine.machine,
      presence: machine.presence || "offline",
      health: machine.status || "unknown",
      telemetryStatus: machine.telemetry_status || "unknown",
      lastObservedAt: machine.last_observed_at,
      registeredAgents: machine.registered_agents || 0,
      onlineAgents: machine.online_agents || 0,
      agentCountsAuthoritative: machine.registered_agents != null,
      incidents: machine.incidents || [],
    });
  });
  (data.agents || []).filter((agent) => agent.is_enabled !== false).forEach((agent) => {
    const hasFleetRecord = inventory.has(agent.machine);
    const current = inventory.get(agent.machine) || {
      ...machineProfile(agent.machine), key: agent.machine, presence: "offline", health: "unknown",
      telemetryStatus: "missing", lastObservedAt: null, registeredAgents: 0, onlineAgents: 0, incidents: [],
    };
    if (!hasFleetRecord || !current.agentCountsAuthoritative) current.registeredAgents = (data.agents || []).filter((item) => item.machine === agent.machine).length;
    if (agentStatus(agent) === "online") {
      current.presence = "online";
      if (!hasFleetRecord || !current.agentCountsAuthoritative) current.onlineAgents += 1;
    } else if (current.presence === "offline" && agentStatus(agent) === "degraded") {
      current.presence = "degraded";
    }
    inventory.set(agent.machine, current);
  });
  const local = data.mission_control;
  if (local?.machine) {
    inventory.set(local.machine, {
      ...machineProfile(local.machine), key: local.machine, label: local.display_name || "Mac",
      role: local.role || "Founder control", presence: local.presence || "online", health: "healthy",
      telemetryStatus: "local", lastObservedAt: local.observed_at, registeredAgents: 1, onlineAgents: 1, incidents: [],
    });
  }
  return [...inventory.values()].sort((left, right) => left.order - right.order || left.label.localeCompare(right.label));
}

function missionPulse(tasks) {
  const groups = groupMissions(tasks).slice(0, 4);
  if (!groups.length) return empty("No mission-linked execution yet.");
  return groups.map((mission) => {
    const progress = mission.total ? Math.round((mission.completed / mission.total) * 100) : 0;
    return `<button class="entity-row" data-mission="${escapeHtml(mission.key)}">
      <div class="entity-primary">
        <strong>${escapeHtml(mission.title)}</strong>
        <div class="entity-meta"><span>${mission.completed}/${mission.total} terminal</span><span>${mission.active} active</span><span>${mission.failed} failed</span></div>
        <div class="progress-track"><span style="width:${progress}%"></span></div>
      </div>
      <div class="entity-side">${statusBadge(mission.failed ? "failed" : mission.active ? "running" : "succeeded")}</div>
    </button>`;
  }).join("");
}

function executionColumns(tasks) {
  const columns = [
    ["Queued", ["queued", "pending_approval"]],
    ["Leased", ["leased"]],
    ["Running", ["running"]],
    ["Terminal", ["succeeded", "failed", "released"]],
  ];
  return columns.map(([label, statuses]) => {
    const items = tasks.filter((task) => statuses.includes(task.status)).slice(0, 3);
    return `<div class="flow-column"><h3>${label}<span class="flow-count">${tasks.filter((task) => statuses.includes(task.status)).length}</span></h3>
      ${items.map((task) => `<button class="flow-item" data-task-id="${task.id}"><strong>${escapeHtml(task.title)}</strong><span>${escapeHtml(task.task_number)}</span></button>`).join("") || '<div class="empty-state">None</div>'}
    </div>`;
  }).join("");
}

function renderLiveFlow(data) {
  const activeStates = new Set(["queued", "waiting_approval", "running", "blocked", "stalled"]);
  const operations = data.operations || [];
  const tasks = data.tasks || [];
  const operationStages = [
    { label: "Queued", states: ["queued"] },
    { label: "In progress", states: ["running"] },
    { label: "Waiting", states: ["waiting_approval", "blocked"] },
    { label: "Needs attention", states: ["stalled"] },
  ];
  if (operations.length) {
    const columns = operationStages.map((stage) => {
      const items = operations.filter((item) => stage.states.includes(item.state));
      return `<section class="live-flow-stage ${stage.states.includes("running") ? "stage-running" : ""}">
        <div class="live-flow-stage-heading"><h3>${escapeHtml(stage.label)}</h3><span>${items.length}</span></div>
        ${items.length ? items.slice(0, 4).map((item) => liveOperationNode(item, data.agents || [])).join("") : '<p class="stage-empty">No processes</p>'}
      </section>`;
    });
    const finished = operations.filter((item) => !activeStates.has(item.state)).slice(0, 3);
    columns.push(`<section class="live-flow-stage stage-terminal"><div class="live-flow-stage-heading"><h3>Recently finished</h3><span>${finished.length}</span></div>${finished.map((item) => liveOperationNode(item, data.agents || [])).join("") || '<p class="stage-empty">No recent receipts</p>'}</section>`);
    return `<div class="live-flow-scroll"><div class="live-flow-map" aria-label="Current operation stages">${columns.join('<span class="flow-connector" aria-hidden="true"></span>')}</div></div>`;
  }
  const stages = [
    { label: "Queued", states: ["queued", "pending_approval"] },
    { label: "Leased", states: ["leased"] },
    { label: "Running", states: ["running"] },
    { label: "Complete", states: ["succeeded", "failed", "released"] },
  ];
  return `<div class="live-flow-scroll"><div class="live-flow-map task-flow-map">${stages.map((stage) => {
    const items = tasks.filter((task) => stage.states.includes(task.status)).slice(0, 3);
    return `<section class="live-flow-stage"><div class="live-flow-stage-heading"><h3>${escapeHtml(stage.label)}</h3><span>${tasks.filter((task) => stage.states.includes(task.status)).length}</span></div>${items.map((task) => `<button class="live-flow-node" data-task-id="${task.id}"><span class="live-node-label">${escapeHtml(task.title)}</span><span class="live-node-meta">${escapeHtml(task.task_number)} · ${escapeHtml(humanize(task.status))}</span></button>`).join("") || '<p class="stage-empty">No tasks</p>'}</section>`;
  }).join('<span class="flow-connector" aria-hidden="true"></span>')}</div></div>`;
}

function liveOperationNode(operation, agents) {
  const agent = agents.find((item) => String(item.id) === String(operation.owner_id) || item.slug === operation.owner_id);
  const determinate = operation.progress_mode === "determinate" && Number(operation.progress_total) > 0;
  const progress = determinate ? Math.max(0, Math.min(100, Math.round(operation.progress_current / operation.progress_total * 100))) : null;
  return `<button class="live-flow-node" type="button" data-operation-id="${escapeHtml(operation.id)}">
    <span class="live-node-top"><span class="live-node-phase">${escapeHtml(humanize(operation.phase || operation.kind))}</span>${statusBadge(operation.state)}</span>
    <strong class="live-node-label">${escapeHtml(operation.title)}</strong>
    <span class="live-node-meta">${escapeHtml(operation.machine || "Machine unreported")} · ${escapeHtml(agent?.display_name || operation.owner_id || operation.owner_type || "Service")}</span>
    ${progress !== null ? `<span class="live-node-progress"><span style="width:${progress}%"></span></span><span class="live-node-meta">${progress}% · ${operation.progress_current}/${operation.progress_total} ${escapeHtml(operation.progress_unit || "")}</span>` : ""}
    <span class="live-node-meta">Heartbeat ${relativeTime(operation.heartbeat_at)}</span>
  </button>`;
}

function fleetRows(machines) {
  if (!machines.length) return empty("No registered machines.");
  return machines.map((machine) => `<article class="entity-row">
    <div class="entity-primary"><strong>${escapeHtml(machine.label)} · ${escapeHtml(machine.role)}</strong><div class="entity-meta"><span class="mono">${escapeHtml(machine.key)}</span><span>${machine.registeredAgents} registered agents</span><span>${machine.incidents.length} active incidents</span><span>Last evidence ${relativeTime(machine.lastObservedAt)}</span></div></div>
    <div class="entity-side">${statusBadge(machine.presence)}${machine.telemetryStatus === "stale" ? statusBadge(machine.observerExpired ? "observer identity expired" : "telemetry stale") : ""}</div>
  </article>`).join("");
}

function renderCommandVenues(telemetry = {}) {
  const venues = telemetry.venues || [];
  const episodes = venues.reduce((total, item) => total + Number(item.projection?.trade_episodes?.length || 0), 0);
  const incidents = venues.reduce((total, item) => total + Number(item.projection?.incidents?.length || 0), 0);
  document.getElementById("command-venue-summary").innerHTML = [
    metric(venues.length, "Venue accounts", "Canonical replay only"),
    metric(venues.filter((item) => venueStatus(item) === "current").length, "Current", "Digest-bound projections"),
    metric(episodes, "Trade episodes", "Backtest-compatible replay"),
    metric(incidents, "Incidents", "Reconciliation and integrity"),
  ].join("");
  document.getElementById("command-venues").innerHTML = venues.length ? venues.slice(0, 4).map((item) => `<article class="entity-row">
    <div class="entity-primary"><strong>${escapeHtml(item.venue)} · ${escapeHtml(item.environment)}</strong><div class="entity-meta"><span>${escapeHtml(item.account_pseudonym)}</span><span>${item.projection?.event_count || 0} events</span><span>Observed ${relativeTime(item.observed_at)}</span><span class="mono">${shortHash(item.projection_digest)}</span></div></div>
    <div class="entity-side">${statusBadge(venueStatus(item))}</div>
  </article>`).join("") : empty("No canonical venue replay has been published.");
}

function proofRows(tasks, artifacts) {
  const terminal = tasks.filter((task) => terminalStatuses.has(task.status)).slice(0, 5);
  if (!terminal.length) return empty("No terminal outcomes.");
  return terminal.map((task) => {
    const count = artifacts.filter((artifact) => artifact.task_id === task.id).length;
    return `<button class="entity-row" data-task-id="${task.id}">
      <div class="entity-primary"><strong>${escapeHtml(task.title)}</strong><div class="entity-meta"><span>${count} artifacts</span><span>${relativeTime(task.updated_at)}</span></div></div>
      <div class="entity-side">${statusBadge(taskDisplayStatus(task))}</div>
    </button>`;
  }).join("");
}

// Keep a live refresh anchored to the expanded record, even when new items arrive.
function renderRail(id, rows, emptyMessage) {
  const list = document.getElementById(id);
  const size = 4;
  const openKey = list.querySelector("details[open]")?.dataset.key;
  const index = rows.findIndex(row => row.key === openKey);
  const last = Math.max(0, Math.ceil(rows.length / size) - 1);
  const page = Math.min(last, index < 0 ? Number(list.dataset.page || 0) : Math.floor(index / size));
  const start = page * size;
  const visible = rows.slice(start, start + size);
  const active = document.activeElement;
  const focusKey = list.contains(active) && active.closest("details")?.dataset.key;
  const pagerFocus = list.contains(active) && active.dataset.step;
  list.dataset.page = page;
  list.innerHTML = visible.map(row => `
    <details name="${id}" data-key="${escapeHtml(row.key)}" class="${row.severity}" ${row.key === openKey ? "open" : ""}>
      <summary><span><strong>${escapeHtml(row.title)}</strong><small>${escapeHtml(row.detail)}</small></span></summary>
      ${row.action ? `<button type="button" class="secondary compact">${row.action}</button>` : ""}
      ${row.description ? `<p>${escapeHtml(row.description)}</p>` : ""}
    </details>`).join("") || empty(emptyMessage);
  list.querySelectorAll("details").forEach((element, i) => {
    const button = element.querySelector("button");
    if (button) button.onclick = visible[i].onAction;
    if (element.dataset.key === focusKey) {
      (active.tagName === "BUTTON" ? button : element.querySelector("summary"))?.focus({preventScroll:true});
    }
  });
  if (!last) return;
  list.insertAdjacentHTML("beforeend", `<div class="rail-pages">
    <button type="button" class="secondary compact" data-step="-1" ${page ? "" : "disabled"}>Previous</button>
    <span aria-live="polite">${start + 1}–${start + visible.length} of ${rows.length}</span>
    <button type="button" class="secondary compact" data-step="1" ${page === last ? "disabled" : ""}>Next</button>
  </div>`);
  list.querySelectorAll("[data-step]").forEach(button => {
    button.onclick = () => {
      list.querySelector("details[open]")?.removeAttribute("open");
      list.dataset.page = page + Number(button.dataset.step);
      renderRail(id, rows, emptyMessage);
      list.querySelector("summary").focus();
    };
    if (pagerFocus === button.dataset.step) button.focus({preventScroll:true});
  });
}

function renderAttention() {
  const data = state.dashboard;
  const items = [];
  (data.proposals || []).filter((item) => item.status === "proposed").forEach((proposal) => {
    items.push({ severity: "pending", title: proposal.proposal.summary, detail: `${humanize(proposal.proposal.recommended_action)} · proposal`, proposal });
  });
  (data.approvals || []).filter((item) => item.status === "pending").forEach((approval) => {
    items.push({ severity: "pending", title: `${approval.scope?.project || "Project"} approval`, detail: `Risk ${approval.risk_level} · ${approval.scope?.task_type || "operation"}`, approval });
  });
  (data.tasks || []).filter((task) => task.status === "failed").slice(0, 3).forEach((task) => {
    items.push({ severity: "critical", title: task.title, detail: `Failed · ${relativeTime(task.updated_at)}`, task });
  });
  machineInventory(data).filter((machine) => machine.presence === "offline").slice(0, 2).forEach((machine) => {
    items.push({ severity: "critical", title: `${machine.label} offline`, detail: machine.key, machine });
  });
  (data.tasks || []).filter((task) => task.status === "queued").slice(0, 2).forEach((task) => {
    items.push({ severity: "info", title: task.title, detail: `Queued · ${relativeTime(task.updated_at)}`, task });
  });
  document.getElementById("attention-count").textContent = items.length;
  const rows = items.map(item => {
    const {proposal, approval, task, machine} = item;
    if (proposal) return {...item, key: `proposal:${proposal.id}`, action: "Review proposal", onAction: () => openProposal(proposal.id)};
    if (approval) return {...item, key: `approval:${approval.id}`, action: "View approvals", onAction: () => navigate("approvals")};
    if (task) return {...item, key: `task:${task.id}`, action: "Inspect task", onAction: () => openTask(task.id)};
    return {...item, key: `machine:${machine.key}`, action: "View infrastructure", onAction: () => navigate("infrastructure")};
  });
  renderRail("attention-list", rows, "Nothing requires founder action.");
}

function renderProposals() {
  if (!state.dashboard) return;
  const proposals = state.dashboard.proposals || [];
  document.getElementById("proposal-list").innerHTML = proposals.length ? proposals.map((item) => {
    const proposal = item.proposal;
    const task = proposal.proposed_task;
    const questions = proposal.clarification_questions || [];
    return `<article class="proposal-row" data-proposal-id="${item.id}">
      <div class="proposal-main">
        <div class="proposal-eyebrow">${escapeHtml(humanize(proposal.recommended_action))} · ${escapeHtml(proposal.target_role || "Unassigned role")}</div>
        <h2>${escapeHtml(proposal.summary)}</h2>
        <p>${escapeHtml(proposal.interpretation)}</p>
        ${!task && questions.length ? `<div class="proposal-clarification"><strong>Clarification required</strong>${bulletList(questions, "")}</div>` : ""}
        <div class="entity-meta"><span>${task ? escapeHtml(task.project) : "No task drafted"}</span><span>${task ? escapeHtml(humanize(task.task_type)) : "Clarification required"}</span><span>${relativeTime(item.created_at)}</span></div>
      </div>
      <div class="proposal-side">${task ? `<span class="risk ${task.risk_level >= 3 ? "high" : ""}">Risk ${task.risk_level}</span>` : ""}${statusBadge(item.status)}<span class="row-open">›</span></div>
    </article>`;
  }).join("") : empty("No founder proposals recorded.");
  document.querySelectorAll("[data-proposal-id]").forEach((element) => {
    element.onclick = () => openProposal(element.dataset.proposalId);
  });
}

function renderControls() {
  const scopes = state.dashboard.control_scopes || [];
  const autonomyScope = scopes.find((scope) => scope.scope_type === "workflow" && scope.scope_key === "autonomous-research");
  const paused = Boolean(autonomyScope?.is_paused);
  const heroContext = paused
    ? "Drain paused: no new work starts; active work may finish."
    : "Admission allows new research. See verified working agents for current execution.";
  document.getElementById("autonomy-hero-title").textContent = paused ? "Research admission is paused" : "Research admission open";
  document.getElementById("autonomy-hero-context").textContent = heroContext;
  document.getElementById("autonomy-hero").classList.toggle("is-paused", paused);
  document.getElementById("autonomy-hero-control").innerHTML = autonomyControlButton(paused);
  bindAutonomyControl(document.getElementById("autonomy-hero-control"));

  const pausedCount = scopes.filter(scope => scope.is_paused).length;
  const count = document.getElementById("scope-count");
  count.textContent = pausedCount ? `${pausedCount} of ${scopes.length} paused` : `${scopes.length} scopes`;
  count.classList.toggle("attention-text", pausedCount > 0);
  const rows = [...scopes].sort((a, b) => Number(b.is_paused) - Number(a.is_paused)).map(scope => ({
    key: JSON.stringify([scope.scope_type, scope.scope_key]),
    severity: scope.is_paused ? "pending" : "normal",
    title: scope.scope_key,
    detail: `${scope.is_paused ? "Paused" : "Active"} · ${scope.scope_type}`,
    description: scope.reason || (scope.is_paused ? "No reason recorded" : "No restriction"),
  }));
  renderRail("controls", rows, "No granular control scopes are registered.");
}

function autonomyControlButton(paused) {
  return `${statusBadge(paused ? "paused" : "active")}<button class="${paused ? "secondary" : "danger"} compact" type="button" data-autonomy-control="${paused ? "resume" : "pause"}">${paused ? "Resume" : "Pause"}</button>`;
}

function bindAutonomyControl(container) {
  container?.querySelector("[data-autonomy-control]")?.addEventListener("click", async (event) => {
    if (state.demo) return toast("Actions are disabled in demonstration mode.");
    const action = event.currentTarget.dataset.autonomyControl;
    const explanation = action === "pause"
      ? "Pause new autonomous work after allowing active work to finish."
      : "Resume governed autonomous research admission.";
    const reason = window.prompt(`${explanation}\n\nReason:`);
    if (!reason || reason.trim().length < 10) return toast("A reason of at least 10 characters is required.");
    await mutate(
      `/api/control/${action}`,
      { scope_type: "workflow", scope_key: "autonomous-research", reason: reason.trim() },
      action === "pause" ? "Autonomous research is draining." : "Autonomous research resumed."
    );
    await loadDashboard();
  });
}

const autonomyStageDefinitions = [
  { id: "discover", step: "01", label: "Discover", detail: "Literature, prior failures, market observations, and portfolio gaps become predictive questions.", match: /discover|question|mandate|senior.research|research.intelligence|hypothesis.intake/i, agents: /director|senior.research|discovery|intelligence/i },
  { id: "synthesize", step: "02", label: "Synthesize", detail: "The senior researcher challenges novelty, predictive meaning, and falsifiability before compute is spent.", match: /synthes|senior.research|predictive|falsif|research.brief/i, agents: /senior.research|research.intelligence|director/i },
  { id: "represent", step: "03", label: "Represent", detail: "Point-in-time data availability, universe, transformation, timeframe, and eligibility are selected.", match: /represent|dataset|data.feasib|resampl|universe|availability|scientific.assurance/i, agents: /data|represent|scientific|research/i },
  { id: "specify", step: "04", label: "Specify", detail: "A falsifiable hypothesis becomes a typed strategy intent and bounded native implementation.", match: /strateg|engineer|specif|compile|scaffold|implement/i, agents: /engineer|coder|strategy/i },
  { id: "review", step: "05", label: "Challenge", detail: "Independent evaluators test causal timing, leakage, implementation semantics, and reproducibility.", match: /review|causal|leakage|evaluator|qualif/i, agents: /review|causal|evaluator|critic/i },
  { id: "execute", step: "06", label: "Test", detail: "Bulletproof runs bounded variants, walk-forward evaluation, costs, and selection-bias checks.", match: /backtest|bulletproof|execut|trial|walk.forward|cost.stress/i, agents: /executor|capacity|bulletproof|worker/i },
  { id: "retain", step: "07", label: "Retain", detail: "Positive, negative, invalid, and failed outcomes receive immutable BT-009 evidence and enter memory.", match: /bt.?009|retain|memory|terminal|publish|outcome/i, agents: /memory|publisher|director|executor/i },
  { id: "admit", step: "08", label: "Promote", detail: "Only candidates that survive every preregistered gate may enter prospective shadow monitoring.", match: /shadow|admission|promot|candidate|risk.?004/i, agents: /risk|shadow|admission|monitor/i },
];

let requestedLoop;
document.addEventListener("click",event=>{
  const link=event.target.closest("[data-open-loop]");
  if(!link||state.demo)return;
  requestedLoop={id:link.dataset.openLoop,campaign_digest:link.dataset.digest};
  closeInspector();
  navigate("autonomy");
});

function renderAutonomy() {
  if (!state.dashboard) return;
  const workflows = state.workflows?.items || [];
  const scopes = state.dashboard.control_scopes || [];
  const paused = Boolean(scopes.find((scope) => scope.scope_type === "workflow" && scope.scope_key === "autonomous-research")?.is_paused);
  const activeStates = new Set(["queued", "running", "waiting_approval", "blocked", "stalled"]);
  const active = workflows.filter((item) => activeStates.has(item.state));
  const native = workflows.filter((item) => item.native_backtest?.state === "running");
  const terminal = workflows.filter((item) => ["succeeded", "failed", "cancelled"].includes(item.state));
  const alpha = state.dashboard.alpha_discovery || {};
  const cycles = alpha.cycles || state.dashboard.research_cycles || [];
  const campaigns = state.dashboard.alpha_campaigns || [];
  if(state.activeView==="autonomy"&&!state.demo){
    import("./campaign-loop.js").then(({mount})=>{
      if(state.activeView!=="autonomy"||state.demo)return;
      mount(state.dashboard.alpha_campaigns||[],requestedLoop);
      requestedLoop=null;
    }).catch(()=>{
      const loop=document.getElementById("campaign-loop");
      loop.hidden=false;loop.textContent="Campaign trace unavailable";
    });
  }

  document.getElementById("autonomy-state-title").textContent = paused ? "Admission paused; active work is draining" : "Research workflow overview";
  document.getElementById("autonomy-state-context").textContent = paused
    ? "No new autonomous work may start. Existing leases retain their bounded authority until completion."
    : "Live records move through discovery, representation, engineering, independent challenge, testing, retention, and admission.";
  document.getElementById("autonomy-page-control").innerHTML = autonomyControlButton(paused);
  bindAutonomyControl(document.getElementById("autonomy-page-control"));
  document.getElementById("autonomy-snapshot-age").textContent = document.getElementById("snapshot-age")?.textContent || "Live state";
  document.getElementById("autonomy-metrics").innerHTML = [
    autonomyMetric(active.length, "open workflow records"),
    autonomyMetric(cycles.filter((item) => !["completed", "failed", "cancelled"].includes(item.status)).length, "open questions"),
    autonomyMetric(native.length, "backtests reported running"),
    autonomyMetric(terminal.length, "terminal workflow records"),
  ].join("");

  const stageModels = autonomyStageDefinitions.map((definition) => autonomyStageModel(definition, workflows, cycles, campaigns));
  const canvas = document.getElementById("autonomy-canvas");
  const focusedStage = document.activeElement.dataset.autonomyStage;
  const offset = canvas.scrollLeft;
  canvas.innerHTML = `<div class="autonomy-flow">${stageModels.map((stage, index) => `${autonomyStageNode(stage)}${index < stageModels.length - 1 ? autonomyConnector() : ""}`).join("")}</div>`;
  canvas.scrollLeft = offset;
  const buttons = [...canvas.querySelectorAll("[data-autonomy-stage]")];
  for (const button of buttons) {
    if (button.dataset.autonomyStage === focusedStage) button.focus({preventScroll: true});
    button.onclick = () => {
      state.selectedAutonomyStage = button.dataset.autonomyStage;
      for (const stage of buttons) {
        stage.classList.toggle("selected", stage === button);
        stage.setAttribute("aria-pressed", String(stage === button));
      }
      button.scrollIntoView({block: "nearest", inline: "nearest"});
      renderAutonomyInspector(stageModels);
    };
  }
  if (!canvas.parentElement.querySelector(".autonomy-feedback")) {
    canvas.insertAdjacentHTML("afterend", `<div class="autonomy-feedback" aria-label="Research feedback"><span aria-hidden="true">↶</span><strong>Learning loop</strong><small>Check the campaign trace for recorded outcomes and rework.</small></div>`);
    bindStageScrolling(canvas);
  }
  renderAutonomyInspector(stageModels);
  renderAutonomyAgents();
}

function autonomyMetric(value, label) {
  return `<div><strong>${escapeHtml(value)}</strong><span>${escapeHtml(label)}</span></div>`;
}

function autonomyStageModel(definition, workflows, cycles, campaigns) {
  const matches = workflows.filter((item) => definition.match.test(autonomyWorkflowText(item)));
  // A workflow can mention several stages. Text matches support navigation
  // only. A directional signal requires an explicit stage transition.
  const open = matches.filter(item => ["queued", "running", "waiting_approval", "blocked", "stalled"].includes(item.state));
  let observedCount = matches.length;
  if (definition.id === "discover") observedCount += cycles.length;
  if (definition.id === "execute") observedCount += campaigns.filter((item) => Number(item.trial_count || 0) > 0).length;
  const stateName = open.some(item => ["stalled", "blocked"].includes(item.state))
    ? "attention" : observedCount ? "observed" : "idle";
  return { ...definition, matches, open, observedCount, state: stateName };
}

function autonomyWorkflowText(item) {
  return [item.title, item.instance_kind, item.workflow?.name, item.current_leaf?.kind, item.current_leaf?.phase, item.next_action, ...(item.stages || []).map((stage) => stage.name)].filter(Boolean).join(" ");
}

function autonomyStageNode(stage) {
  const selected = stage.id === state.selectedAutonomyStage;
  return `<button class="autonomy-stage stage-${stage.state} ${selected ? "selected" : ""}" type="button" data-autonomy-stage="${stage.id}" aria-pressed="${selected}">
    <span class="autonomy-stage-number">${stage.step}</span>
    <span class="autonomy-stage-state"><i aria-hidden="true"></i>${escapeHtml(humanize(stage.state))}</span>
    <strong>${escapeHtml(stage.label)}</strong>
    <small>${escapeHtml(stage.detail)}</small>
    <span class="autonomy-stage-count">${stage.open.length ? `${stage.open.length} open` : `${stage.observedCount} observed`}</span>
  </button>`;
}

function autonomyConnector() {
  return '<span class="autonomy-connector" aria-hidden="true"></span>';
}

function bindStageScrolling(canvas) {
  const controls = document.getElementById("stage-scroll");
  const [left, right] = controls.querySelectorAll("button");
  function update() {
    const end = canvas.scrollWidth - canvas.clientWidth;
    controls.hidden = end <= 1;
    left.disabled = canvas.scrollLeft <= 1;
    right.disabled = canvas.scrollLeft >= end - 1;
  }
  for (const button of [left, right]) {
    button.onclick = () => {
      const distance = Math.max(120, canvas.clientWidth - 140);
      canvas.scrollBy({left: button === left ? -distance : distance});
    };
  }
  canvas.addEventListener("scroll", update);
  new ResizeObserver(update).observe(canvas);
  update();
}

function renderAutonomyInspector(stageModels) {
  const stage = stageModels.find((item) => item.id === state.selectedAutonomyStage) || stageModels[0];
  const agents = autonomyAgentsFor(stage);
  const records = stage.matches.slice(0, 5);
  const container = document.getElementById("autonomy-inspector");
  container.tabIndex = -1;
  container.innerHTML = `<div class="autonomy-inspector-heading"><span>${escapeHtml(stage.step)}</span><div><p class="section-kicker">Selected stage</p><h2>${escapeHtml(stage.label)}</h2></div>${statusBadge(stage.state)}</div>
    <p class="autonomy-inspector-detail">${escapeHtml(stage.detail)}</p>
    <section><h3>Observed work</h3>${records.length ? records.map((item) => `<button class="autonomy-record" type="button" data-workflow-id="${escapeHtml(item.instance_id)}"><span>${escapeHtml(item.title)}</span><small>${escapeHtml(humanize(item.current_leaf?.phase) || nextWorkflowAction(item))}</small>${statusBadge(item.state)}</button>`).join("") : '<p class="muted">No canonical workflow record is currently bound to this stage.</p>'}</section>
    <section><h3>Agents in range</h3>${agents.length ? agents.slice(0, 4).map((agent) => `<button class="autonomy-agent-row" type="button" data-agent-id="${escapeHtml(agent.id)}">${agentBot(agent, "small")}<span><strong>${escapeHtml(agent.display_name || agent.slug)}</strong><small>${escapeHtml(agent.role || agent.hermes_profile || "Governed specialist")}</small></span>${statusBadge(agentStatus(agent))}</button>`).join("") : '<p class="muted">No registered agent role currently matches this stage.</p>'}</section>`;
  container.querySelectorAll("[data-workflow-id]").forEach((button) => { button.onclick = () => openWorkflow(button.dataset.workflowId); });
  container.querySelectorAll("[data-agent-id]").forEach((button) => { button.onclick = () => openAgent(button.dataset.agentId); });
}

function autonomyAgentsFor(stage) {
  return (state.dashboard.agents || []).filter((agent) => stage.agents.test([agent.slug, agent.display_name, agent.role, agent.hermes_profile, ...(agent.capabilities || [])].filter(Boolean).join(" ")));
}

function renderAutonomyAgents() {
  const seen = new Set();
  const agents = autonomyStageDefinitions.flatMap((stage) => autonomyAgentsFor(stage)).filter((agent) => {
    if (seen.has(agent.id)) return false;
    seen.add(agent.id);
    return true;
  });
  document.getElementById("autonomy-agents").innerHTML = agents.length ? agents.slice(0, 10).map((agent) => `<button class="autonomy-agent-chip" type="button" data-agent-id="${escapeHtml(agent.id)}">${agentBot(agent, "medium")}<span><strong>${escapeHtml(agent.display_name || agent.slug)}</strong><small>${escapeHtml(agent.machine || "Machine unreported")}</small></span>${statusBadge(agentStatus(agent))}</button>`).join("") : empty("No research-loop agent bindings are visible in the current snapshot.");
  document.querySelectorAll("#autonomy-agents [data-agent-id]").forEach((button) => { button.onclick = () => openAgent(button.dataset.agentId); });
}

function renderMissions() {
  if (!state.dashboard) return;
  const taskGroups = new Map(groupMissions(state.dashboard.tasks || []).map((item) => [item.key, item]));
  let missions = (state.dashboard.missions || []).map((mission) => ({
    ...mission,
    ...(taskGroups.get(mission.id) || { total: 0, completed: 0, active: 0, failed: 0 }),
    key: mission.id,
    title: mission.objective,
  }));
  if (state.missionFilter === "active") missions = missions.filter((item) => ["active", "recovering"].includes(item.supervision_status || item.status));
  if (state.missionFilter === "completed") missions = missions.filter((item) => item.status === "succeeded");
  if (state.missionFilter === "attention") missions = missions.filter((item) => item.supervision_status === "attention_required" || item.status === "blocked");
  document.getElementById("mission-list").innerHTML = missions.length ? missions.map((mission) => {
    const progress = mission.total ? Math.round((mission.completed / mission.total) * 100) : 0;
    const supervisor = mission.supervision_enabled ? mission.supervision_status : "manual";
    return `<div class="mission-row" data-mission="${escapeHtml(mission.key)}">
      <div><h3>${escapeHtml(mission.title)}</h3><div class="entity-meta"><span class="mono">${escapeHtml(mission.milestone_id || mission.key)}</span><span>${mission.total} tasks</span><span>Supervisor: ${escapeHtml(humanize(supervisor))}</span><span>${mission.recovery_count || 0} recoveries</span></div><div class="progress-track"><span style="width:${progress}%"></span></div></div>
      <div><strong>${progress}%</strong><div class="entity-meta"><span>${mission.completed} terminal</span></div></div>
      <div class="entity-meta"><span>${mission.active} active</span><span>${mission.failed} failed</span></div>
      ${mission.supervision_status === "pending_approval" ? `<button class="command" data-mission-approve="${mission.id}">Approve plan</button>` : statusBadge(supervisor === "attention_required" ? "failed" : supervisor)}
    </div>`;
  }).join("") : empty("No missions match this view.");
  document.querySelectorAll("[data-mission-approve]").forEach((button) => {
    button.onclick = () => {
      const mission = missions.find(m => String(m.id) === button.dataset.missionApprove);
      if (mission?.supervision_enabled && mission.manifest && mission.manifest_digest) reviewMission(mission);
      else toast("Mission plan unavailable. Refresh before review.");
    };
  });
}

function groupMissions(tasks) {
  const groups = new Map();
  tasks.forEach((task) => {
    const key = task.mission_id || task.project || "unassigned";
    if (!groups.has(key)) groups.set(key, { key, title: missionTitle(task), tasks: [], total: 0, completed: 0, active: 0, failed: 0 });
    const group = groups.get(key);
    group.tasks.push(task);
    group.total += 1;
    group.completed += terminalStatuses.has(task.status) ? 1 : 0;
    group.active += activeStatuses.has(task.status) ? 1 : 0;
    group.failed += task.status === "failed" ? 1 : 0;
  });
  return [...groups.values()].sort((a, b) => (b.active + b.failed) - (a.active + a.failed) || b.total - a.total);
}

function missionTitle(task) {
  if (task.mission_id && task.objective) return task.objective;
  return task.project === "swarm-control-plane" ? "Hermes platform delivery" : task.project.replaceAll("_", " ");
}

function renderTasks() {
  if (!state.dashboard) return;
  const allTasks = state.dashboard.tasks || [];
  populateSelect("status-filter", [...new Set(allTasks.map((task) => task.status))].sort(), "All statuses");
  populateSelect("project-filter", [...new Set(allTasks.map((task) => task.project))].sort(), "All projects");
  const text = document.getElementById("task-filter").value.toLowerCase();
  const status = document.getElementById("status-filter").value;
  const project = document.getElementById("project-filter").value;
  const tasks = allTasks.filter((task) =>
    (!status || task.status === status) &&
    (!project || task.project === project) &&
    (!text || `${task.title} ${task.task_number} ${task.project} ${task.task_type}`.toLowerCase().includes(text))
  );
  document.getElementById("task-table").innerHTML = tasks.length ? tasks.map((task) => `
    <tr data-task-id="${task.id}">
      <td><strong>${escapeHtml(task.title)}</strong><span class="mono">${escapeHtml(task.task_number)}</span></td>
      <td>${escapeHtml(task.project)}</td>
      <td>${escapeHtml(humanize(task.task_type))}</td>
      <td>${statusBadge(taskDisplayStatus(task))}</td>
      <td><span class="risk ${task.risk_level >= 3 ? "high" : ""}">${task.risk_level}</span></td>
      <td>${formatDate(task.updated_at)}</td>
      <td class="row-open">›</td>
    </tr>`).join("") : `<tr><td colspan="7">${empty("No tasks match these filters.")}</td></tr>`;
  bindEntityButtons();
}

let researchInbox = null;
let inboxRequest = 0;
let inboxPending = false;
let inboxError = false;
let approvalKind = "";

async function refreshResearchInbox() {
  if (state.demo || state.activeView !== "approvals" || !state.dashboard) return;
  const sequence = ++inboxRequest;
  inboxPending = true;
  inboxError = false;
  renderApprovals();
  try {
    const result = await request("/api/approvals/research", {cache:"no-store"});
    if (sequence === inboxRequest) researchInbox = result;
  } catch {
    if (sequence === inboxRequest) inboxError = true;
  } finally {
    if (sequence === inboxRequest) {
      inboxPending = false;
      if (state.activeView === "approvals") renderApprovals();
    }
  }
}

function founderReviews(data) {
  const rows = [];
  const add = (kind, item, title, note, review, status = "actionable") =>
    rows.push({kind, id:item.id, title, note, review, status});
  const digest = value => /^[a-f0-9]{64}$/.test(value);
  const verified = !state.demo && state.activeView === "approvals" && researchInbox && !inboxError;
  const mandates = verified ? researchInbox.mandates : data.alpha_discovery?.mandates || [];
  for (const m of mandates.filter(m => m.status === "awaiting_approval")) {
    const expired = Date.parse(m.valid_until) <= Date.now();
    const ready = currentMandate(m) && digest(m.mandate_digest) && m.specification && !m.specification.summary_only && m.budget;
    add("Mandate", m, m.objective, expired ? "Validity window ended" : ready ?
      `${m.mandate_key} · Approve and activate research only` : "Check the validity window and complete mandate contract.",
      ready ? () => openMandateApproval(m) : null, expired ? "expired" : ready ? "actionable" : "blocked");
  }
  const campaigns = verified ? researchInbox.campaigns : (data.alpha_campaigns || []).filter(c => c.status === "awaiting_activation");
  for (const c of campaigns) {
    const blocker = !verified ? "Activation contract unverified" : c.blocker || (!digest(c.campaign_digest) && "Missing campaign digest");
    add("Campaign", c, c.objective, `${c.campaign_key} · ${blocker || "Activate bounded research"}`,
      verified ? () => reviewCampaign(c) : null, blocker ? "blocked" : "actionable");
  }
  for (const m of data.missions || []) {
    if (m.supervision_status !== "pending_approval") continue;
    const ready = m.supervision_enabled && m.manifest && digest(m.manifest_digest);
    add("Mission", m, m.objective, ready ? "Approve supervised execution of the reviewed plan" : "Supervision or plan unavailable",
      ready ? () => reviewMission(m) : null, ready ? "actionable" : "blocked");
  }
  for (const c of data.research_cycles || []) {
    if (c.status !== "awaiting_brief" || c.digest?.approval) continue;
    const ready = digest(c.question_digest);
    add("Question", c, c.question, ready ? "Daily brief preparation only" : "Missing question digest",
      ready ? () => reviewQuestion(c) : null, ready ? "actionable" : "blocked");
  }
  for (const p of data.proposals || []) {
    if (p.status !== "proposed") continue;
    add("Proposal", p, p.proposal.summary, p.proposal.proposed_task ?
      "Review task creation or reject · Execution approval is separate" : "Needs clarification · Review or reject",
      () => openProposal(p.id));
  }
  for (const e of data.authority?.exceptions || []) {
    if (e.status === "pending") add("Governance", e, e.decision_type || "Authority exception",
      "Requires an independent governance decision.", null, "blocked");
  }
  return rows;
}

function reviewContract(title, objective, effect, body, actions) {
  const dialog = document.createElement("dialog");
  dialog.className = "modal decision-modal";
  dialog.setAttribute("aria-label", title);
  dialog.innerHTML = `<form><div class="dialog-heading"><h2>${escapeHtml(title)}</h2>
    <button class="icon-button" type="button" aria-label="Close">×</button></div>
    <div class="decision-summary"><strong>${escapeHtml(objective)}</strong><p>${escapeHtml(effect)}</p>
    <details><summary>Review scope and evidence</summary><pre>${escapeHtml(JSON.stringify(body,null,2))}</pre></details></div>
    ${actions.length ? `<label>Decision rationale<textarea required minlength="10" maxlength="1000"></textarea></label>
    <label class="decision-acknowledgement"><input type="checkbox" required>I reviewed the scope and understand the effect of my decision.</label>
    <p role="alert" class="decision-error" hidden></p><div class="dialog-actions">${actions.map(([label],i) =>
      `<button type="submit" value="${i}" class="${i || actions.length === 1 ? "command" : "secondary danger"}">${label}</button>`).join("")}</div>` : ""}</form>`;
  document.body.append(dialog);
  dialog.onclose = () => dialog.remove();
  dialog.querySelector(".icon-button").onclick = () => dialog.close();
  dialog.querySelector("form").onsubmit = async event => {
    event.preventDefault();
    const submit = event.submitter;
    if (!submit || submit.disabled || state.demo) return;
    const buttons = dialog.querySelectorAll("[type=submit]");
    const reason = dialog.querySelector("textarea").value.trim();
    const error = dialog.querySelector("[role=alert]");
    try {
      if (reason.length < 10) throw Error("Provide at least 10 characters of rationale.");
      buttons.forEach(b => b.disabled = true);
      await actions[Number(submit.value)][1](reason);
      dialog.close();
      await loadDashboard();
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
      buttons.forEach(b => b.disabled = false);
    }
  };
  dialog.showModal();
}

async function reviewCampaign(c, valid=()=>true) {
  const url = "/api/approvals/campaigns/" + encodeURIComponent(c.id);
  const full = await request(url,{cache:"no-store"});
  if(!valid())return;
  if (full.id !== c.id || full.campaign_digest !== c.campaign_digest) throw Error("Campaign changed. Refresh before review.");
  const blocker = full.blocker || c.blocker;
  reviewContract("Campaign activation", full.objective, blocker ||
    "Starts the research campaign and may queue work. No capital, orders or live trading.",
    full, blocker ? [] : [["Activate campaign", reason => mutate(url+"/activate", {
      expected_campaign_digest:full.campaign_digest, acknowledge_no_capital:true, reason
    }, "Campaign activated.")]]);
}

function reviewMission(m) {
  reviewContract("Mission plan", m.objective, "Starts supervision of this immutable plan.",
    {id:m.id, digest:m.manifest_digest, plan:m.manifest},
    [["Approve plan", reason => mutate(`/api/missions/${encodeURIComponent(m.id)}/approve`, {reason}, "Mission approved.")]]);
}

function reviewQuestion(c) {
  const decide = decision => rationale => mutate(`/api/research/cycles/${encodeURIComponent(c.id)}/decision`,
    {expected_question_digest:c.question_digest, decision, rationale}, "Question decision recorded.");
  reviewContract("Research question", c.question, "Approval authorizes brief preparation only.",
    {date:c.cycle_date, digest:c.question_digest, selection:c.digest?.selection},
    [["Reject", decide("rejected")], ["Approve brief", decide("approved")]]);
}

function renderApprovals() {
  if (!state.dashboard) return;
  const center = state.dashboard.approval_center || { counts: {}, items: [] };
  const allItems = center.items || [];
  const classifyApproval = (item) => {
    const status = item.approval.status;
    if (status === "expired") return "expired";
    if (["approved", "rejected", "consumed", "revoked"].includes(status)) return "decided";
    if (!item.current || (item.changed_fields || []).length) return "superseded";
    return item.actionable ? "actionable" : "blocked";
  };
  const reviews = founderReviews(state.dashboard);
  const matches = kind => !approvalKind || kind === approvalKind;
  const visible = reviews.filter(row => matches(row.kind));
  const campaignsByTask = new Map((state.dashboard.alpha_campaigns || [])
    .filter(c => c.execution?.task_id).map(c => [c.execution.task_id,c]));
  const taskCampaign = entry => campaignsByTask.get(entry.task?.id || entry.approval.task_id);
  const tasks = matches("Task") ? allItems : approvalKind === "Campaign" ? allItems.filter(taskCampaign) : [];
  const total = tab => visible.filter(row => tab === "all" || row.status === tab).length +
    tasks.filter(item => tab === "all" || classifyApproval(item) === tab).length;
  const items = tasks.filter(item => state.approvalView === "all" || classifyApproval(item) === state.approvalView);
  const others = visible.filter(row => state.approvalView === "all" || row.status === state.approvalView);
  document.getElementById("approval-count").textContent = (center.counts?.pending ?? allItems.filter(i => i.approval.status === "pending").length)
    + reviews.filter(row => row.status !== "expired").length;
  document.querySelectorAll("[data-approval-view]").forEach(button => {
    const tab = button.dataset.approvalView;
    button.textContent = humanize(tab) + " · " + total(tab);
    button.setAttribute("aria-selected", String(state.approvalView === tab));
  });
  document.getElementById("approval-summary").innerHTML = [
    metric(total("actionable"), "Review now", "Each decision has its own scope"),
    metric(total("blocked"), "Blocked", "Prerequisite or authority required"),
    metric(center.counts?.decided || 0, "Task decisions", "Recent receipts shown in Decided"),
  ].join("");
  const list = document.getElementById("approval-list");
  const warning = inboxError ? "Research requests unavailable. Refresh before deciding." :
    inboxPending ? "Checking research requests…" : researchInbox?.limited ? "Campaign results capped at 200." : "";
  const kinds = ["Task", "Mandate", "Campaign", "Mission", "Question", "Proposal", "Governance"];
  const filters = `<label>Decision type <select id="approval-kind"><option value="">All types</option>${kinds.map(kind =>
    `<option ${approvalKind === kind ? "selected" : ""} value="${kind}">${kind} (${kind === "Task" ? allItems.length : reviews.filter(r=>r.kind===kind).length + (kind === "Campaign" ? allItems.filter(taskCampaign).length : 0)})</option>`).join("")}</select></label>
    <p class="muted" role="status">${warning || "Pending founder reviews and recent task receipts. Independent reviews stay with their assigned reviewers."}</p>`;
  const cards = others.map((row, index) => `<article class="approval approval-${row.status === "actionable" ? "ready" : row.status}">
    <div><div class="approval-scope">${row.kind} · ${escapeHtml(row.id)}</div><h2>${escapeHtml(row.title)}</h2>
    <p class="approval-objective">${escapeHtml(row.note)}</p></div><div class="approval-actions">
    ${row.review ? `<button class="secondary" data-founder-review="${index}">Review ${row.kind.toLowerCase()}</button>` : statusBadge(row.status)}</div></article>`).join("");
  const taskCards = items.map((item) => {
    const approval = item.approval;
    const campaign = taskCampaign(item);
    const task = item.task || {};
    const canResend = task.approval_required && ["pending_approval", "queued"].includes(task.status) && ["pending", "expired"].includes(approval.status);
    const readiness = approval.status !== "pending" ? approval.status : item.actionable ? "ready" : "blocked";
    const blockers = (item.blocked_by || []).map((entry) => `${humanize(entry.kind)}: ${entry.reference} (${humanize(entry.status)})`);
    return `
    <article class="approval approval-${escapeHtml(readiness)}">
      <div>
        <div class="approval-scope">${campaign ? "Campaign task · " + escapeHtml(campaign.campaign_key) + " · " : ""}${escapeHtml(task.task_number || approval.id)} · review ${shortHash(item.review_digest)}</div>
        <h2>${escapeHtml(task.title || `${approval.scope?.project || "Unknown project"} approval`)}</h2>
        <p class="approval-objective">${escapeHtml(task.objective || "No objective recorded.")}</p>
        <div class="entity-meta"><span>Risk ${approval.risk_level}</span><span title="${escapeHtml(approval.plan_digest)}">Plan ${shortHash(approval.plan_digest)}</span><span>${item.prerequisites?.length || 0} prerequisites</span><span>Requested ${relativeTime(approval.created_at)}</span></div>
        ${blockers.length ? `<div class="approval-blockers"><strong>Not ready</strong>${bulletList(blockers, "")}</div>` : ""}
        <div class="approval-state">${statusBadge(approval.status)}<span class="readiness readiness-${escapeHtml(readiness)}">${escapeHtml(humanize(readiness))}</span></div>
      </div>
      <div class="approval-actions"><a class="secondary button-link" href="?view=approvals&amp;approval=${encodeURIComponent(approval.id)}">Review link</a>${canResend ? `<button class="secondary" data-resend-approval="${task.id}">${approval.status === "expired" ? "Reissue review" : "Resend to Telegram"}</button>` : ""}${approval.status === "pending" ? `<button class="secondary danger" data-decision="reject" data-id="${approval.id}">Reject</button><button class="command" data-decision="approve" data-id="${approval.id}" ${item.actionable ? "" : "disabled"}>Review & approve</button>` : `<button class="secondary" data-decision="review" data-id="${approval.id}">View receipt</button>`}</div>
    </article>`;
  }).join("");
  const markup = filters + (taskCards + cards || empty("No matching decisions in this view."));
  const focus = list.contains(document.activeElement) && document.activeElement.id === "approval-kind";
  if (list.lastMarkup !== markup) {
    list.innerHTML = markup;
    list.lastMarkup = markup;
  }
  const select = document.getElementById("approval-kind");
  if (focus) select.focus({preventScroll:true});
  select.onchange = () => {
    approvalKind = select.value;
    state.approvalView = "all";
    renderApprovals();
  };
  list.querySelectorAll("[data-founder-review]").forEach(button => {
    button.onclick = async () => {
      button.disabled = true;
      try { await others[button.dataset.founderReview].review(); }
      catch (error) { toast(error.message); }
      finally { button.disabled = false; }
    };
  });
  document.querySelectorAll("[data-decision]").forEach((button) => {
    button.onclick = () => openDecision(button.dataset.id, button.dataset.decision);
  });
  document.querySelectorAll("[data-resend-approval]").forEach((button) => {
    button.onclick = async () => {
      button.disabled = true;
      try {
        await mutate(
          `/api/tasks/${button.dataset.resendApproval}/resend-approval`,
          { reason: "Founder requested a fresh approval review link from Mission Control." },
          "A fresh Telegram approval link was queued.",
        );
        await loadDashboard();
      } finally {
        button.disabled = false;
      }
    };
  });
  if (requestedApproval && !state.requestedApprovalOpened) {
    const requested = allItems.find((item) => String(item.approval.id) === requestedApproval);
    state.requestedApprovalOpened = true;
    if (requested) openDecision(requestedApproval, "review");
    else toast("That approval review is unavailable or no longer retained.");
  }
  const authority = state.dashboard.authority || {};
  const policy = authority.policy;
  const activeDelegations = (authority.delegations || []).filter((item) => item.status === "active");
  const activeExceptions = (authority.exceptions || []).filter((item) => item.status === "approved");
  document.getElementById("authority-policy").innerHTML = policy ? `
    <div class="policy-row"><strong>Version</strong><span>${escapeHtml(policy.version)}</span>${statusBadge(policy.status)}</div>
    <div class="policy-row"><strong>Digest</strong><span class="mono" title="${escapeHtml(policy.manifest_digest)}">${escapeHtml(shortHash(policy.manifest_digest))}</span><span>${policy.manifest?.decisions?.length || 0} rights</span></div>
    <div class="policy-row"><strong>Delegations</strong><span>${activeDelegations.length} active</span></div>
    <div class="policy-row"><strong>Exceptions</strong><span>${activeExceptions.length} approved</span></div>
  ` : empty("No active authority policy. Consequential decisions fail closed.");
}

let reviewRequest = 0;
async function openDecision(id, action, bound=null) {
  const sequence = ++reviewRequest;
  let item = (state.dashboard.approval_center?.items || []).find((entry) => String(entry.approval.id) === id);
  if(bound&&!state.demo){
    const detail=await request("/api/approvals/"+encodeURIComponent(id),{cache:"no-store"});
    if(sequence!==reviewRequest||!bound.valid())return;
    if(detail.approval?.id!==id||detail.approval.task_id!==bound.task_id||
       detail.task?.id!==bound.task_id||detail.approval.plan_digest!==bound.plan_digest||
       detail.approval.status!=="pending"||!detail.task.input_contract||detail.task.summary_only||
       !/^[a-f0-9]{64}$/.test(detail.review_digest))return toast("Approval changed. Refresh before reviewing.");
    if(!detail.current||!detail.actionable||detail.task.plan_digest!==bound.plan_digest)action="review";
    item=detail;
  }
  if (!item) return;
  if (!state.demo && item.task?.summary_only) {
    try {
      const detail = await request(`/api/approvals/${encodeURIComponent(id)}`);
      if (sequence !== reviewRequest || state.demo) return;
      if (detail.approval?.id !== id || detail.review_digest !== item.review_digest ||
          !detail.task?.input_contract || detail.task.summary_only) {
        return toast("Approval changed or incomplete. Refresh before reviewing.");
      }
      item = detail;
    } catch (error) {
      return toast(error.message || "Full approval record unavailable.");
    }
  }
  const approval = item.approval;
  const task = item.task || {};
  const form = document.getElementById("decision-form");
  form.reset();
  showDecisionError("");
  form.elements.approval_id.value = id;
  form.elements.action.value = action;
  form.elements.review_digest.value = item.review_digest;
  const readOnly = action === "review";
  document.getElementById("decision-title").textContent = readOnly ? "Approval receipt" : action === "approve" ? "Authorize bounded task" : "Reject task";
  document.getElementById("decision-submit").textContent = action === "approve" ? "Approve for 15 minutes" : "Reject request";
  document.getElementById("decision-submit").className = action === "approve" ? "command" : "secondary danger";
  document.getElementById("decision-submit").hidden = readOnly;
  form.elements.reason.closest("label").hidden = readOnly;
  form.elements.reason.required = !readOnly;
  const acknowledgement = document.getElementById("decision-acknowledgement");
  acknowledgement.hidden = action !== "approve";
  acknowledgement.querySelector("input").required = action === "approve";
  const prerequisites = (item.prerequisites || []).map((entry) => `${entry.task_number} · ${entry.title} · ${humanize(entry.status)}`);
  document.getElementById("decision-summary").innerHTML = `
    <div class="decision-verdict ${item.actionable ? "decision-ready" : "decision-blocked"}"><strong>${item.actionable ? "Current and executable" : approval.status === "pending" ? "Not actionable" : humanize(approval.status)}</strong><span>${item.actionable ? "One bounded lease may be authorized." : "No execution authority is available from this record."}</span></div>
    <dl>
    <dt>Task</dt><dd>${escapeHtml(task.task_number || approval.task_id)} · ${escapeHtml(task.title || "Untitled")}</dd>
    <dt>Project</dt><dd>${escapeHtml(task.project || approval.scope?.project || "Unknown")}</dd>
    <dt>Operation</dt><dd>${escapeHtml(humanize(task.task_type || approval.scope?.task_type || "operation"))}</dd>
    <dt>Risk</dt><dd>${approval.risk_level}</dd>
    <dt>Scope</dt><dd class="mono">${escapeHtml(JSON.stringify(approval.scope || {}))}</dd>
    <dt>Plan digest</dt><dd class="mono">${escapeHtml(approval.plan_digest)}</dd>
    <dt>Review digest</dt><dd class="mono">${escapeHtml(item.review_digest)}</dd>
    <dt>Authority policy</dt><dd class="mono">${escapeHtml(item.authority_policy?.manifest_digest || "Unavailable")}</dd>
    <dt>Allowed machines</dt><dd>${escapeHtml((task.allowed_machines || []).join(", ") || "None declared")}</dd>
    <dt>Required capabilities</dt><dd>${escapeHtml((task.required_capabilities || []).join(", ") || "None declared")}</dd>
    <dt>Expected outputs</dt><dd>${escapeHtml((task.expected_outputs || []).join(", ") || "None declared")}</dd>
    <dt>Expiry</dt><dd>${action === "approve" ? "15 minutes after approval; consumed by one task lease" : approval.expires_at ? formatDate(approval.expires_at) : "Not issued"}</dd>
  </dl>
  <section class="decision-contract"><h3>Objective</h3><p>${escapeHtml(task.objective || "No objective recorded.")}</p><h3>Acceptance criteria</h3>${bulletList(task.acceptance_criteria || [], "None recorded.")}<h3>Prerequisites</h3>${bulletList(prerequisites, "No task prerequisites.")}<h3>Bounded effect</h3><p>${escapeHtml(item.claim_boundary)}</p></section>`;
  document.getElementById("decision-dialog").showModal();
}

function agentDisplayName(agent) {
  let name = agent.display_name || agent.slug || "Agent";
  const prefix = /^["']?(?:(?:vm|vps|exec|mac)\s*\d+|(?:m|alpha|ri|disc|ops|risk|shadow)\s*-?\d+)\b["']?[\s·:–—-]*/i;
  while (prefix.test(name)) name = name.replace(prefix, "");
  return name.trim() || agent.display_name || agent.slug;
}

function agentIsRetired(agent) {
  return agent.is_enabled === false || ["revoked", "retired", "disabled"].includes(agent.status);
}

function refreshAgentWorkspaces() {
  import("./agent-workspace.js").then(module=>module.render()).catch(()=>{
    const panel=document.querySelector(".agent-workspace");
    if(panel)panel.textContent="Activity unavailable";
  });
}

function renderAgents() {
  if (!state.dashboard) return;
  const filter = document.getElementById("agent-filter").value.trim().toLowerCase();
  const allAgents = state.dashboard.agents || [];
  const agents = allAgents.filter((agent) => {
    const deployment = activeDeployment(agent.id);
    const manifest = deployment?.package?.manifest;
    const haystack = [agent.display_name, agent.slug, agent.machine, agent.role, agent.hermes_profile, ...(agent.capabilities || []), ...(manifest?.task_types || [])].join(" ").toLowerCase();
    return !filter || haystack.includes(filter);
  });
  document.getElementById("agent-count").textContent = `${agents.length} of ${allAgents.length} agents`;
  const renderCard = (agent) => {
    const deployment = activeDeployment(agent.id);
    const charter = (state.dashboard.agent_charters || []).find((item) => String(item.agent_id) === String(agent.id) && item.status === "active");
    const grants = (state.dashboard.agent_capability_grants || []).filter((item) => String(item.agent_id) === String(agent.id) && item.status === "active" && Date.parse(item.expires_at) > Date.now());
    const identities = (state.dashboard.workload_identities?.identities || []).filter(item => String(item.agent_id) === String(agent.id) && item.status === "active");
    const workloadIdentity = identities.findLast(item => Date.parse(item.valid_from) <= Date.now() && Date.parse(item.expires_at) > Date.now());
    const manifest = deployment?.package?.manifest;
    const assigned = (state.dashboard.tasks || []).filter((task) => String(task.assigned_agent_id || "") === String(agent.id)).sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at));
    const currentTask = assigned.find((task) => ["leased", "running"].includes(task.status));
    const latestTask = currentTask || assigned[0];
    return `
    <button class="agent-card" type="button" data-agent-id="${agent.id}">
      <span class="agent-card-top">${agentBot(agent, "large")}<span class="agent-presence">${statusBadge(agentIsRetired(agent) ? "retired" : agentStatus(agent))}</span></span>
      <span class="agent-name">${escapeHtml(agentDisplayName(agent))}</span>
      <span class="agent-machine">${escapeHtml(agent.machine)} · heartbeat ${relativeTime(agent.last_heartbeat_at)}</span>
      <span class="agent-role">${escapeHtml(manifest?.role || agent.role || agent.hermes_profile || "Worker")}</span>
      <span class="agent-assignment"><span>${latestTask ? "Last reported assignment" : "Execution unverified"}</span><strong>${escapeHtml(latestTask?.title || (agentIsRetired(agent) ? "Retained audit record" : "View profile for task history"))}</strong></span>
      <span class="agent-card-footer"><span>${(agent.capabilities || []).length} capabilities</span><span>Risk ceiling ${manifest?.risk_ceiling ?? agent.risk_ceiling ?? "–"}</span><span>${grants.length} active grants · ${workloadIdentity ? `${workloadIdentity.scopes.length} scopes` : identities.length ? "identity expired or unverified" : "no workload identity"}</span><span>${deployment ? `Package ${escapeHtml(deployment.package.version)}` : "No active package"} · ${charter ? `Charter ${escapeHtml(charter.version)}` : "No active charter"}</span></span>
    </button>`;
  };
  const active = agents.filter((agent) => !agentIsRetired(agent));
  const retired = agents.filter(agentIsRetired);
  document.getElementById("active-agent-count").textContent = active.length;
  document.getElementById("retired-agent-count").textContent = retired.length;
  document.getElementById("agent-matrix").innerHTML = active.map(renderCard).join("") || empty("No active agents match.");
  document.getElementById("retired-agent-matrix").innerHTML = retired.map(renderCard).join("") || empty("No retired agents match.");
  bindEntityButtons();
  refreshAgentWorkspaces();
}

function renderInfrastructure() {
  if (!state.dashboard) return;
  const tasks = (state.dashboard.tasks || []).filter((task) => task.task_type?.startsWith("infrastructure"));
  const latest = tasks[0];
  const labels = [
    ["API", latest?.status === "failed" ? "failed" : "healthy"],
    ["PostgreSQL", "healthy"],
    ["Redis", "healthy"],
    ["Backup evidence", tasks.some((task) => task.status === "succeeded") ? "verified" : "pending"],
  ];
  document.getElementById("infra-strip").innerHTML = labels.map(([label, value], index) => `
    <div class="machine-cell"><span class="machine-symbol">${["AP", "PG", "RD", "BK"][index]}</span><div><strong>${label}</strong><small>VM2 production</small></div>${statusBadge(value === "healthy" || value === "verified" ? "success" : value)}</div>
  `).join("");
  const machines = state.dashboard.fleet_health?.machines || [];
  document.getElementById("fleet-health").innerHTML = machines.length ? machines.map((machine) => {
    const metrics = machine.metrics || {};
    const activeIncidents = machine.incidents || [];
    const backup = metrics.control_plane_backup_verified == null
      ? ""
      : `<span>Backup ${metrics.control_plane_backup_verified && !metrics.control_plane_backup_failed ? "verified" : "attention"} · ${formatDuration(metrics.control_plane_backup_age_seconds)} old</span>`;
    return `<article class="entity-row">
      <div class="entity-primary">
        <strong>${escapeHtml(machine.machine)}</strong>
        <div class="entity-meta"><span>CPU ${formatPercent(metrics.cpu_utilization_percent)}</span><span>Memory available ${formatPercent(metrics.memory_available_percent)}</span><span>Disk ${formatPercent(metrics.disk_used_percent)}</span><span>${activeIncidents.length} active incidents</span></div>
        <div class="entity-meta"><span>Last sample ${relativeTime(machine.last_observed_at)}</span><span>PSI CPU ${formatPercent(metrics.cpu_pressure_avg10)}</span><span>PSI I/O ${formatPercent(metrics.io_pressure_avg10)}</span>${backup}</div>
      </div>
      <div class="entity-side">${statusBadge(machine.status === "healthy" ? "success" : machine.status)}</div>
    </article>`;
  }).join("") : empty("No fleet observations received yet.");
  const observability = state.dashboard.observability || { summary: {}, services: [], alerts: [] };
  const sloStates = observability.services || [];
  const routedAlerts = observability.alerts || [];
  const sloSummary = observability.summary || {};
  document.getElementById("slo-freshness").textContent = observability.generated_at
    ? `Evaluated ${relativeTime(observability.generated_at)}`
    : "No current evaluation";
  document.getElementById("slo-summary").innerHTML = [
    metric(sloSummary.healthy || 0, "Healthy", "Current evidence meets objective"),
    metric(sloSummary.breached || 0, "Breached", "Sustained breach routes once"),
    metric(sloSummary.missing || 0, "Missing", "Required telemetry absent"),
    metric(sloSummary.unknown || 0, "Unknown", "No measurement; never assumed healthy"),
  ].join("");
  document.getElementById("service-slos").innerHTML = sloStates.length ? sloStates.map((item) => `
    <article class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(item.service_key)} · ${escapeHtml(humanize(item.indicator))}</strong>
        <div class="entity-meta"><span>Owner ${escapeHtml(item.owner)}</span><span>Evaluated ${relativeTime(item.evaluated_at)}</span><span>${item.consecutive_breaches || 0} consecutive breaches</span></div>
      </div><div class="entity-side">${statusBadge(item.status === "healthy" ? "success" : item.status)}</div>
    </article>`).join("") : empty("No catalog-bound SLO states exist yet.");
  document.getElementById("routed-alerts").innerHTML = routedAlerts.length ? routedAlerts.map((alert) => `
    <article class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(alert.summary)}</strong>
        <div class="entity-meta"><span>${escapeHtml(alert.severity)}</span><span>Owner ${escapeHtml(alert.owner)}</span><span>Route ${escapeHtml(alert.route)}</span><span>Updated ${relativeTime(alert.updated_at)}</span></div>
      </div><div class="entity-side">${statusBadge(alert.state)}${alert.state === "firing" ? `<button class="text-button" data-slo-alert="${alert.id}" data-alert-action="acknowledge">Acknowledge</button><button class="text-button" data-slo-alert="${alert.id}" data-alert-action="silence">Silence</button>` : ""}${alert.state === "silenced" ? `<button class="text-button" data-slo-alert="${alert.id}" data-alert-action="unsilence">Unsilence</button>` : ""}</div>
    </article>`).join("") : empty("No active routed service alerts.");
  document.querySelectorAll("[data-slo-alert]").forEach((button) => {
    button.onclick = () => transitionServiceAlert(button.dataset.sloAlert, button.dataset.alertAction);
  });
  document.getElementById("infra-tasks").innerHTML = tasks.length ? tasks.map((task) => taskEntityRow(task)).join("") : empty("No infrastructure tasks recorded.");
  bindEntityButtons();
}

function executionRows(items, columns, emptyMessage) {
  if (!items.length) return empty(emptyMessage);
  return `<table><thead><tr>${columns.map((column) => `<th>${escapeHtml(column.label)}</th>`).join("")}</tr></thead><tbody>${items.map((item) => `<tr>${columns.map((column) => `<td class="${column.mono ? "mono" : ""}">${escapeHtml(column.value(item) ?? "–")}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

async function loadVenueEvents() {
  const requestId = ++state.venueEventsRequestId;
  const environment = state.executionEnvironment;
  state.venueEventsLoading = true;
  state.venueEventsError = null;
  renderExecutionEventHistory();
  try {
    if (state.demo) {
      state.venueEvents = (await import("./demo.js")).demoVenueEventHistory();
    } else {
      const query = environment === "all" ? "" : `?environment=${encodeURIComponent(environment)}`;
      state.venueEvents = await request(`/api/execution/events${query}`);
    }
  } catch (error) {
    if (requestId !== state.venueEventsRequestId) return;
    state.venueEvents = null;
    state.venueEventsError = error.message;
  } finally {
    if (requestId !== state.venueEventsRequestId) return;
    state.venueEventsLoading = false;
    renderExecution();
  }
}

function executionEnvironmentMessage(events) {
  const environments = [...new Set(events.map((item) => item.environment))];
  if (state.executionEnvironment === "demo") return ["Demo evidence only", "Venue-confirmed demo activity. No live capital or order authority is implied."];
  if (state.executionEnvironment === "live") return ["Live-environment published evidence", "This is an immutable replay, not a live stream or proof of a currently open position."];
  if (state.executionEnvironment === "shadow") return ["Shadow evidence only", "Prospective simulated decisions; no venue order authority."];
  if (environments.length > 1) return ["Mixed environment replay", "Every event retains an explicit shadow, demo, or live label. Environments are never merged."];
  return ["Published replay", "Immutable event evidence; publication freshness is shown separately from venue environment."];
}

function eventLatency(event) {
  const exchange = new Date(event.exchange_time).getTime();
  const observed = new Date(event.observed_time).getTime();
  if (!Number.isFinite(exchange) || !Number.isFinite(observed)) return "Not measured";
  return `${Math.max(0, observed - exchange).toLocaleString()} ms`;
}

function eventPrimaryId(event) {
  return event.execution_id || event.venue_order_id || event.client_order_id || event.correlation_id || event.event_id;
}

function validatedExchangeUrl(event) {
  const candidate = event.payload?.exchange_url;
  if (!candidate || event.environment === "shadow") return null;
  try {
    const url = new URL(candidate);
    const allowed = {
      bybit: { demo: new Set(["testnet.bybit.com"]), live: new Set(["www.bybit.com", "bybit.com"]) },
      binance: { demo: new Set(["testnet.binancefuture.com"]), live: new Set(["www.binance.com", "binance.com"]) },
    };
    return url.protocol === "https:" && allowed[event.venue]?.[event.environment]?.has(url.hostname) ? url.href : null;
  } catch (_) {
    return null;
  }
}

function safeExecutionPayload(value) {
  const forbidden = new Set(["api_key", "apikey", "secret", "token", "password", "private_key", "signature", "raw_payload"]);
  if (Array.isArray(value)) return value.map(safeExecutionPayload);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).filter(([key]) => {
    const normalized = key.toLowerCase().replaceAll("-", "_");
    return !forbidden.has(normalized) && !normalized.includes("credential");
  }).map(([key, nested]) => [key, safeExecutionPayload(nested)]));
}

function venueEventRow(event) {
  const label = humanize(event.event_type);
  const primaryId = eventPrimaryId(event);
  const eventKey = event.evidence?.event_digest || event.event_id;
  return `<button class="venue-event" type="button" data-venue-event="${escapeHtml(eventKey)}">
    <span class="venue-event-marker event-${escapeHtml(event.event_type)}" aria-hidden="true"></span>
    <span class="venue-event-time mono">${escapeHtml(new Date(event.observed_time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }))}</span>
    <span class="venue-event-main"><strong>${escapeHtml(label)}</strong><small>${escapeHtml(event.instrument_id)} · ${escapeHtml(primaryId)}</small></span>
    <span class="venue-event-meta"><span class="environment-label environment-${escapeHtml(event.environment)}">${escapeHtml(event.environment)}</span><small>${escapeHtml(eventLatency(event))}</small></span>
  </button>`;
}

function renderExecutionEventHistory() {
  const count = document.getElementById("execution-event-count");
  const status = document.getElementById("execution-event-status");
  const timeline = document.getElementById("execution-timeline");
  if (!count || !status || !timeline) return;
  if (state.venueEventsLoading) {
    count.textContent = "Loading event evidence";
    status.innerHTML = '<div class="timeline-state"><strong>Reconstructing immutable replay</strong><span>Verifying event and receipt identities…</span></div>';
    timeline.innerHTML = '<div class="timeline-skeleton" aria-hidden="true"><span></span><span></span><span></span></div>';
    return;
  }
  if (state.venueEventsError) {
    count.textContent = "Unavailable";
    status.innerHTML = `<div class="timeline-state attention" role="alert"><strong>Event history unavailable</strong><span>${escapeHtml(state.venueEventsError)}</span><button class="secondary" type="button" id="retry-venue-events">Retry</button></div>`;
    timeline.innerHTML = "";
    document.getElementById("retry-venue-events").onclick = loadVenueEvents;
    return;
  }
  if (!state.venueEvents) {
    count.textContent = "Not loaded";
    status.innerHTML = '<div class="timeline-state"><strong>Event projection not requested</strong><span>Open Execution to load exact venue evidence.</span></div>';
    timeline.innerHTML = "";
    return;
  }
  const events = state.venueEvents.events || [];
  const coverage = state.venueEvents.replay_coverage || [];
  const legacy = coverage.filter((item) => item.coverage === "legacy_summary_only").length;
  const newest = events.reduce((latest, item) => !latest || new Date(item.observed_time) > new Date(latest) ? item.observed_time : latest, null);
  const [heading, detail] = executionEnvironmentMessage(events);
  count.textContent = `${events.length} ${events.length === 1 ? "event" : "events"}`;
  status.innerHTML = `<div class="timeline-state"><div><strong>${escapeHtml(heading)}</strong><span>${escapeHtml(detail)}</span></div><div class="timeline-facts">${newest ? `<span>Newest event ${relativeTime(newest)}</span>` : ""}<span>${coverage.length} source ${coverage.length === 1 ? "replay" : "replays"}</span><span>${state.venueEvents.counts?.duplicates_suppressed || 0} duplicates suppressed</span>${legacy ? `<span class="attention-text">${legacy} legacy summary-only</span>` : ""}</div></div>`;
  timeline.innerHTML = events.length ? events.map(venueEventRow).join("") : empty(legacy ? "The selected immutable replay predates event-envelope retention. Aggregate venue state remains available above; no synthetic timeline was created." : "No canonical events were published for this environment.");
  timeline.querySelectorAll("[data-venue-event]").forEach((button) => {
    button.onclick = () => openVenueEvent(button.dataset.venueEvent);
  });
}

function openVenueEvent(eventKey) {
  const events = state.venueEvents?.events || [];
  const event = events.find((item) => (item.evidence?.event_digest || item.event_id) === eventKey);
  if (!event) return;
  const identifiers = [event.correlation_id, event.client_order_id, event.venue_order_id, event.execution_id].filter(Boolean);
  const related = events.filter((candidate) => {
    const sameSource = candidate.venue === event.venue
      && candidate.environment === event.environment
      && candidate.account_pseudonym === event.account_pseudonym;
    const differentEvent = (candidate.evidence?.event_digest || candidate.event_id) !== eventKey;
    return sameSource && differentEvent && identifiers.some((id) => [candidate.correlation_id, candidate.client_order_id, candidate.venue_order_id, candidate.execution_id].includes(id));
  });
  const exchangeUrl = validatedExchangeUrl(event);
  const evidence = event.evidence || {};
  const identifierRows = [
    ["Correlation", event.correlation_id], ["Client order", event.client_order_id], ["Venue order", event.venue_order_id], ["Execution", event.execution_id],
  ].filter(([, value]) => value).map(([label, value]) => `<div class="copy-identity"><span>${escapeHtml(label)}</span><code>${escapeHtml(value)}</code><button class="text-button" type="button" data-copy-value="${escapeHtml(value)}">Copy</button></div>`).join("");
  openInspector("Venue event replay", humanize(event.event_type), `
    <section class="venue-event-hero"><div><span class="environment-label environment-${escapeHtml(event.environment)}">${escapeHtml(event.environment)}</span><span class="published-replay-label">Published replay</span></div><strong>${escapeHtml(event.venue)} · ${escapeHtml(event.account_pseudonym)}</strong><p>${escapeHtml(event.instrument_id)} · sequence ${event.sequence}</p></section>
    <section class="detail-section"><h3>Identity</h3>${identifierRows || '<p class="muted">No order correlation identifiers were published for this event.</p>'}${exchangeUrl ? `<a class="button-link secondary" href="${escapeHtml(exchangeUrl)}" target="_blank" rel="noopener noreferrer">Open validated ${escapeHtml(event.environment)} venue</a>` : '<p class="evidence-note">No validated environment-specific exchange link was published. Use the copyable IDs above.</p>'}</section>
    <section class="detail-section"><h3>Clocks and stream</h3><dl class="detail-grid"><dt>Exchange time</dt><dd>${formatDate(event.exchange_time)}</dd><dt>Observed time</dt><dd>${formatDate(event.observed_time)}</dd><dt>Observed latency</dt><dd>${escapeHtml(eventLatency(event))}</dd><dt>Stream</dt><dd>${escapeHtml(event.stream)}</dd><dt>Cursor</dt><dd class="mono">${escapeHtml(event.cursor)}</dd><dt>Correction of</dt><dd class="mono">${escapeHtml(event.correction_of || "None")}</dd></dl></section>
    <section class="detail-section"><h3>Related lifecycle</h3>${related.map((item) => `<button class="inspector-reference" type="button" data-related-event="${escapeHtml(item.evidence?.event_digest || item.event_id)}"><span><strong>${escapeHtml(humanize(item.event_type))}</strong><small>${formatDate(item.observed_time)} · ${escapeHtml(eventPrimaryId(item))}</small></span><span aria-hidden="true">›</span></button>`).join("") || '<p class="muted">No other event shares the published identifiers.</p>'}</section>
    <section class="detail-section"><h3>Sanitized canonical payload</h3><pre class="event-payload">${escapeHtml(JSON.stringify(safeExecutionPayload(event.payload || {}), null, 2))}</pre></section>
    <section class="detail-section"><h3>Immutable source evidence</h3><dl class="detail-grid"><dt>Receipt</dt><dd class="mono">${escapeHtml(evidence.receipt_digest)}</dd><dt>Projection</dt><dd class="mono">${escapeHtml(evidence.projection_digest)}</dd><dt>Event</dt><dd class="mono">${escapeHtml(evidence.event_digest)}</dd><dt>Raw reference</dt><dd class="mono">${escapeHtml(evidence.raw_reference_digest)}</dd><dt>Receipt path</dt><dd class="mono">${escapeHtml(evidence.receipt_path)}</dd><dt>Replay path</dt><dd class="mono">${escapeHtml(evidence.replay_path)}</dd></dl></section>`);
  document.querySelectorAll("#inspector-body [data-copy-value]").forEach((button) => { button.onclick = () => copyExecutionIdentity(button.dataset.copyValue); });
  document.querySelectorAll("#inspector-body [data-related-event]").forEach((button) => { button.onclick = () => openVenueEvent(button.dataset.relatedEvent); });
}

async function copyExecutionIdentity(value) {
  try {
    await navigator.clipboard.writeText(value);
    toast("Identifier copied.");
  } catch (_) {
    toast("Clipboard unavailable. Select the visible identifier to copy it.");
  }
}

function renderExecution() {
  if (!state.dashboard) return;
  const telemetry = state.dashboard.execution_telemetry || { venues: [], counts: {}, claim_boundary: "No canonical venue replay has been published." };
  const venues = (telemetry.venues || []).filter((item) => state.executionEnvironment === "all" || item.environment === state.executionEnvironment);
  const projections = venues.map((item) => ({ replay: item, view: item.projection || {} }));
  const orders = projections.flatMap(({ replay, view }) => (view.orders || []).map((item) => ({ ...item, environment: replay.environment, venue: replay.venue })));
  const fills = projections.flatMap(({ replay, view }) => (view.fills || []).map((item) => ({ ...item, environment: replay.environment, venue: replay.venue })));
  const positions = projections.flatMap(({ replay, view }) => (view.positions || []).map((item) => ({ ...item, environment: replay.environment, venue: replay.venue })));
  const cash = projections.flatMap(({ replay, view }) => (view.cash || []).map((item) => ({ ...item, environment: replay.environment, venue: replay.venue })));
  const episodes = projections.flatMap(({ replay, view }) => (view.trade_episodes || []).map((item) => ({ ...item, environment: replay.environment, venue: replay.venue })));
  const incidents = projections.flatMap(({ replay, view }) => (view.incidents || []).map((item) => ({ ...item, environment: replay.environment, venue: replay.venue })));
  const degraded = venues.filter((item) => item.status === "degraded").length;
  const stale = venues.filter((item) => venueStatus(item) === "stale").length;
  document.getElementById("execution-overview-status").innerHTML = `<strong>${venues.length ? `${venues.length} canonical venue ${venues.length === 1 ? "replay" : "replays"}` : "Awaiting canonical telemetry"}</strong><span>${escapeHtml(telemetry.claim_boundary || "")}</span>`;
  document.getElementById("execution-summary").innerHTML = [
    metric(venues.length, "Venue accounts", "Pseudonymous, environment-bound"),
    metric(orders.length, "Orders", `${fills.length} canonical fills`),
    metric(positions.length, "Positions", `${episodes.length} completed episodes`),
    metric(degraded + stale, "Need attention", `${degraded} degraded · ${stale} stale`),
  ].join("");
  document.getElementById("execution-freshness").textContent = stale ? `${stale} stale · historical evidence only` : telemetry.generated_at ? `Read ${relativeTime(telemetry.generated_at)}` : "No publication";
  document.getElementById("execution-venues").innerHTML = venues.length ? venues.map((item) => {
    const view = item.projection || {};
    const breaks = (view.sequence_gaps || []).length + (view.reconciliation_discrepancies || []).length;
    return `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(item.venue)} · ${escapeHtml(item.account_pseudonym)}</strong><div class="entity-meta"><span class="environment-label environment-${escapeHtml(item.environment)}">${escapeHtml(item.environment)}</span><span>${view.event_count || 0} events</span><span>${view.duplicate_event_count || 0} duplicates suppressed</span><span>Fees ${escapeHtml(view.fees || "0")}</span><span>Funding ${escapeHtml(view.funding || "0")}</span><span>${breaks} reconciliation breaks</span><span>Observed ${relativeTime(item.observed_at)}</span></div></div><div class="entity-side">${statusBadge(venueStatus(item))}</div></article>`;
  }).join("") : empty("No replay has been published for this environment.");
  const exposure = [...positions, ...cash.map((item) => ({ ...item, instrument_id: item.asset, quantity: item.balance, entry_price: "cash" }))];
  document.getElementById("execution-positions").innerHTML = executionRows(exposure, [
    { label: "Environment", value: (item) => item.environment }, { label: "Venue", value: (item) => item.venue },
    { label: "Instrument / asset", value: (item) => item.instrument_id }, { label: "Quantity / balance", value: (item) => item.quantity, mono: true },
    { label: "Entry", value: (item) => item.entry_price, mono: true },
  ], "No canonical positions or cash balances.");
  const lifecycle = [...orders.map((item) => ({ ...item, record_type: "order" })), ...fills.map((item) => ({ ...item, record_type: "fill", client_order_id: item.execution_id, status: item.price }))];
  document.getElementById("execution-orders").innerHTML = executionRows(lifecycle, [
    { label: "Type", value: (item) => item.record_type }, { label: "Environment", value: (item) => item.environment },
    { label: "Venue", value: (item) => item.venue }, { label: "ID", value: (item) => item.client_order_id, mono: true },
    { label: "Side", value: (item) => item.side }, { label: "Quantity", value: (item) => item.quantity, mono: true },
    { label: "Status / price", value: (item) => item.status, mono: true },
  ], "No canonical orders or fills.");
  document.getElementById("execution-episodes").innerHTML = executionRows(episodes, [
    { label: "Environment", value: (item) => item.environment }, { label: "Venue", value: (item) => item.venue },
    { label: "Instrument", value: (item) => item.instrument_id }, { label: "Side", value: (item) => item.side },
    { label: "Quantity", value: (item) => item.quantity, mono: true }, { label: "Entry", value: (item) => item.entry_price, mono: true },
    { label: "Exit", value: (item) => item.exit_price, mono: true }, { label: "Gross PnL", value: (item) => item.gross_pnl, mono: true },
    { label: "Closed", value: (item) => item.closed_at },
  ], "No completed trade episodes.");
  const provenance = projections.map(({ replay, view }) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(replay.venue)} ${escapeHtml(replay.environment)} replay</strong><div class="entity-meta"><span>Receipt <code>${shortHash(replay.receipt_digest)}</code></span><span>Projection <code>${shortHash(replay.projection_digest)}</code></span><span>Event head <code>${shortHash(view.event_head_digest)}</code></span><span>${(view.sequence_gaps || []).length} gaps</span><span>${(view.reconciliation_discrepancies || []).length} discrepancies</span></div></div>${statusBadge(replay.status)}</article>`);
  const incidentRows = incidents.map((item) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(item.kind || "Venue incident")}</strong><div class="entity-meta"><span>${escapeHtml(item.venue)}</span><span>${escapeHtml(item.environment)}</span><span>${escapeHtml(item.summary || item.reason || "Canonical incident recorded")}</span></div></div>${statusBadge("critical")}</article>`);
  document.getElementById("execution-provenance").innerHTML = [...incidentRows, ...provenance].join("") || empty("No incidents or replay receipts published.");
  renderExecutionEventHistory();
}

async function transitionServiceAlert(alertId, action) {
  if (state.demo) return toast("Actions are disabled in demonstration mode.");
  const reason = window.prompt(`Reason to ${action} this service alert:`);
  if (!reason || reason.trim().length < 10) return toast("A reason of at least 10 characters is required.");
  const payload = { action, reason: reason.trim() };
  if (action === "silence") payload.silence_seconds = 3600;
  await mutate(`/api/observability/alerts/${alertId}`, payload, `Service alert ${action} recorded.`);
  await loadDashboard();
}

function formatPercent(value) {
  return Number.isFinite(Number(value)) ? `${Number(value).toFixed(1)}%` : "–";
}

async function decideResearchCycle(button) {
  const decision = button.dataset.researchCycleDecision;
  const rationale = decision === "approved"
    ? "Founder approved this question for brief preparation only."
    : window.prompt("Why should this daily research question be rejected?");
  if (!rationale) return;
  button.disabled = true;
  try {
    await mutate(`/api/research/cycles/${button.dataset.cycleId}/decision`, {
      expected_question_digest: button.dataset.cycleDigest,
      decision,
      rationale,
    }, `Daily research question ${decision}.`);
    await loadDashboard();
  } catch (error) {
    toast(error.message);
    button.disabled = false;
  }
}

function formatDuration(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value)) return "unknown age";
  if (value < 3600) return `${Math.max(1, Math.round(value / 60))}m`;
  if (value < 86400) return `${Math.round(value / 3600)}h`;
  return `${(value / 86400).toFixed(1)}d`;
}

async function loadBacktests() {
  if (state.backtestLoading) { state.backtestReload = true; return; }
  state.backtestLoading = true;
  document.getElementById("backtest-previous").disabled = true;
  document.getElementById("backtest-next").disabled = true;
  const view = document.getElementById("backtest-view").value;
  const tier = document.getElementById("backtest-tier").value;
  try {
    const page = await request(`/api/research/backtests?category=${view}&tier=${tier}&offset=${state.backtestOffset}`);
    if (view === document.getElementById("backtest-view").value && tier === document.getElementById("backtest-tier").value && page.offset === state.backtestOffset) {
      state.backtestPage = page;
      renderBacktests();
    }
  } catch (error) {
    document.getElementById("backtest-count").textContent = "Unavailable";
    document.getElementById("backtest-coverage").textContent = `Backtest queue unavailable: ${error.message}`;
  } finally {
    state.backtestLoading = false;
    if (state.backtestReload) { state.backtestReload = false; loadBacktests(); }
  }
}

function renderBacktests() {
  const page = state.backtestPage || state.dashboard?.backtest_activity || { unavailable: true };
  const utilization = state.dashboard?.research_utilization || { items: [], unavailable: true };
  const capacity = utilization.items || [];
  const workerBudget = capacity.reduce((sum, item) => sum + Number(item.worker_budget || 0), 0);
  const activeWorkers = capacity.reduce((sum, item) => sum + Number(item.active_workers || 0), 0);
  const pendingWork = capacity.reduce((sum, item) => sum + Number(item.queue_counts?.PENDING || 0), 0);
  const lockedWork = capacity.reduce((sum, item) => sum + Number(item.queue_counts?.LOCKED || 0), 0);
  document.getElementById("research-utilization-summary").innerHTML = [
    [activeWorkers, `active workers / ${workerBudget} budget`],
    [lockedWork, "running jobs"],
    [pendingWork, "queued jobs"],
    [capacity.filter((item) => item.fresh).length, `current machines / ${capacity.length}`],
  ].map(([value, label]) => `<div class="machine-cell"><div><strong>${escapeHtml(String(value))}</strong><small>${escapeHtml(label)}</small></div></div>`).join("");
  document.getElementById("research-utilization-items").innerHTML = capacity.length ? capacity.map((item) => {
    const governed = item.work_kind_counts?.governed_alpha_assignment || {};
    const screens = item.work_kind_counts?.disc010_signal_screen || {};
    const jobs = (item.allocations || []).map((job) => `${humanize(job.item_type)} · ${job.workers} workers`).join(" · ");
    return `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(item.machine)} · ${escapeHtml(humanize(item.state))}</strong><div class="entity-meta"><span>${item.active_workers} / ${item.worker_budget} workers</span><span>${governed.LOCKED || 0} governed running</span><span>${screens.LOCKED || 0} surveillance running</span><span>${item.queue_counts?.PENDING || 0} queued</span><span>${item.fresh ? "Current" : `Stale ${formatDuration(item.age_seconds)}`}</span><span class="mono">${shortHash(item.record_digest)}</span></div>${jobs ? `<p>${escapeHtml(jobs)}</p>` : ""}</div>${statusBadge(item.fresh && !["eligible_queue_empty", "resource_blocked"].includes(item.state) ? "healthy" : "warning")}</article>`;
  }).join("") : empty(utilization.unavailable ? "Native capacity telemetry is unavailable." : "No native capacity snapshot has been published.");
  document.getElementById("research-utilization-boundary").textContent = utilization.claim_boundary || "";
  const items = page.items || [];
  const container = document.getElementById("backtest-items");
  const completed = page.counts?.completed_backtests || 0;
  document.getElementById("backtest-count").textContent = page.unavailable ? "Unavailable" : `${completed} completed · ${page.total || 0} execution records`;
  const content = items.length ? items.map(backtestCard).join("") : empty(page.unavailable ? "Backtest queue unavailable." : "No backtests in this view.");
  const signature = JSON.stringify(items);
  if (container.dataset.signature !== signature) {
    container.innerHTML = content;
    container.dataset.signature = signature;
    container.querySelectorAll("[data-backtest-open]").forEach((button) => { button.onclick = () => openBacktest(button.dataset.backtestOpen); });
  }
  document.getElementById("backtest-coverage").textContent = page.unavailable ? "" : `${page.offset || 0}-${(page.offset || 0) + items.length} of ${page.total || 0} · Updated ${relativeTime(page.generated_at)}`;
  document.getElementById("backtest-previous").disabled = !state.backtestOffset;
  document.getElementById("backtest-next").disabled = !page.has_more;
}

function backtestCard(item) {
  const completed = item.execution_evidence === "native_terminal_receipt" && item.terminal_receipt?.present;
  const terminalWithoutReceipt = item.category === "finished" && !completed;
  const gates = Object.values(item.gate_states || {});
  const passed = gates.filter((value) => value === "passed").length;
  const failed = gates.filter((value) => value === "failed").length;
  const notRun = gates.filter((value) => value === "not_run").length;
  const classification = completed ? "Completed backtest" : terminalWithoutReceipt ? "Terminal task · receipt missing" : `${humanize(item.category)} execution`;
  const instruments = item.scientific_contract?.dataset?.instruments || [item.instrument].filter(Boolean);
  return `<article class="backtest-card ${completed ? "receipt-complete" : terminalWithoutReceipt ? "receipt-missing" : ""}" data-backtest-id="${escapeHtml(item.task_id)}">
    <header class="backtest-card-heading"><div><span class="backtest-classification">${escapeHtml(classification)}</span><h3>${escapeHtml(item.question)}</h3></div>${statusBadge(completed ? item.outcome || "completed" : taskDisplayStatus(item))}</header>
    <div class="backtest-card-facts"><span>${escapeHtml(item.tier || "Tier unrecorded")}</span><span>${escapeHtml(instruments.join(", ") || "Universe unrecorded")}</span><span>${escapeHtml(item.scientific_contract?.representation?.research_timeframe || "Timeframe unrecorded")}</span><span>${formatDate(item.window_start)} – ${formatDate(item.window_end)}</span></div>
    <div class="backtest-gate-summary" aria-label="Gate summary"><span class="gate-pass">${passed} passed</span><span class="gate-fail">${failed} failed</span><span class="gate-unrun">${notRun} not run</span></div>
    ${terminalWithoutReceipt ? '<p class="backtest-boundary">This terminal task is retained for diagnosis and is not counted as a completed backtest.</p>' : ""}
    ${item.failed_gates?.length ? `<p class="operation-error">${item.failed_gates.map((gate) => escapeHtml(humanize(gate))).join(" · ")}</p>` : ""}
    <footer><span class="mono">${completed ? `Receipt ${shortHash(item.terminal_receipt.digest)}` : `Task ${escapeHtml(item.task_number)}`}</span><button class="secondary" type="button" data-live-task="${escapeHtml(item.task_id)}">Inspect live</button><button class="secondary" type="button" data-backtest-open="${escapeHtml(item.task_id)}">Inspect evidence</button></footer>
  </article>`;
}

function openBacktest(id) {
  const item = (state.backtestPage?.items || state.dashboard?.backtest_activity?.items || []).find((candidate) => String(candidate.task_id) === String(id));
  if (!item) return;
  state.backtestDetail = item;
  const contract = item.scientific_contract || {};
  const dataset = contract.dataset || {};
  const representation = contract.representation || {};
  const strategy = contract.strategy || {};
  const search = contract.search || {};
  const execution = contract.execution || {};
  const evaluation = contract.evaluation || {};
  const receipt = item.terminal_receipt || {};
  openInspector(receipt.present ? "Completed native backtest" : "Execution record", item.question, `
    <section class="detail-section backtest-truth-banner ${receipt.present ? "complete" : "missing"}"><h3>Scientific status</h3><p><strong>${receipt.present ? escapeHtml(humanize(item.outcome || item.disposition || "terminal outcome")) : "No native terminal BT-009 receipt"}</strong></p><p>${receipt.present ? "This record counts as a completed backtest. It does not imply shadow admission or capital authority." : "This task remains visible for diagnosis but does not count as a completed backtest."}</p></section>
    <section class="detail-section"><h3>Hypothesis and specification</h3><dl class="detail-grid"><dt>Task</dt><dd><button class="text-button" type="button" data-task-id="${escapeHtml(item.task_id)}">${escapeHtml(item.task_number)}</button></dd><dt>Hypothesis</dt><dd>${escapeHtml(contract.hypothesis?.id || "Not recorded")}</dd><dt>Hypothesis digest</dt><dd class="mono">${escapeHtml(contract.hypothesis?.digest || "Not recorded")}</dd><dt>Question digest</dt><dd class="mono">${escapeHtml(contract.hypothesis?.question_digest || "Not recorded")}</dd><dt>Tier</dt><dd>${escapeHtml(item.tier || "Not recorded")}</dd><dt>Execution class</dt><dd>${escapeHtml(humanize(item.execution_class || "qualification"))}</dd></dl></section>
    <section class="detail-section"><h3>Dataset, universe and representation</h3><dl class="detail-grid"><dt>Dataset</dt><dd>${escapeHtml(dataset.key || "Not recorded")}</dd><dt>Dataset digest</dt><dd class="mono">${escapeHtml(dataset.digest || "Not recorded")}</dd><dt>Venue</dt><dd>${escapeHtml(dataset.venue || "Not recorded")}</dd><dt>Universe</dt><dd>${escapeHtml((dataset.instruments || []).join(", ") || "Not recorded")}</dd><dt>Source bars</dt><dd>${escapeHtml(representation.source_timeframe || "Not recorded")}</dd><dt>Research bars</dt><dd>${escapeHtml(representation.research_timeframe || "Not recorded")}</dd><dt>Resampling</dt><dd>${escapeHtml(humanize(representation.resampling_policy || "not recorded"))}</dd><dt>Window</dt><dd>${formatDate(representation.window_start)} – ${formatDate(representation.window_end)}</dd><dt>Representation receipt</dt><dd class="mono">${escapeHtml(representation.contract_digest || "Not recorded")}</dd></dl></section>
    <section class="detail-section"><h3>Strategy, search and execution</h3><dl class="detail-grid"><dt>Source commit</dt><dd class="mono">${escapeHtml(strategy.source_commit || "Not recorded")}</dd><dt>Code digest</dt><dd class="mono">${escapeHtml(strategy.code_digest || "Not recorded")}</dd><dt>Variant budget</dt><dd>${search.maximum_variants ?? "Not recorded"}</dd><dt>Variants run</dt><dd>${search.declared_variants ?? item.trial_count ?? "Not recorded"}</dd><dt>Selected variant</dt><dd>${search.selected_variant_index ?? "Not selected"}</dd><dt>Selection basis</dt><dd>${escapeHtml(humanize(search.selection_basis || "not recorded"))}</dd><dt>Trial</dt><dd class="mono">${escapeHtml(execution.trial_id || "Not recorded")}</dd><dt>Workers</dt><dd>${execution.worker_allocation ?? "Not recorded"}</dd><dt>Run interval</dt><dd>${formatDate(execution.started_at)} – ${formatDate(execution.ended_at)}</dd></dl></section>
    <section class="detail-section"><h3>Evaluation gates</h3><div class="backtest-gate-grid">${Object.entries(item.gate_states || {}).map(([gate, value]) => `<div><span>${escapeHtml(humanize(gate))}</span>${statusBadge(value)}</div>`).join("")}</div>${item.failed_gates?.length ? `<p class="operation-error">${item.failed_gates.map((gate) => escapeHtml(humanize(gate))).join(" · ")}</p>` : ""}<dl class="detail-grid compact"><dt>OOS trades</dt><dd>${evaluation.metrics?.oos_trades ?? "Not recorded"}</dd><dt>OOS mean net R</dt><dd>${evaluation.metrics?.oos_mean_net_r ?? "Not recorded"}</dd><dt>Double-cost OOS</dt><dd>${evaluation.metrics?.double_cost_oos_mean_net_r ?? "Not recorded"}</dd><dt>Splits</dt><dd>${evaluation.splits ? escapeHtml(JSON.stringify(evaluation.splits)) : "Not recorded"}</dd><dt>Costs</dt><dd>${evaluation.costs ? escapeHtml(JSON.stringify(evaluation.costs)) : "Not recorded"}</dd><dt>Leakage review</dt><dd>${statusBadge(evaluation.leakage_review || "not_run")}</dd><dt>Selection-bias receipt</dt><dd class="mono">${escapeHtml(evaluation.selection_bias_audit_digest || "Not recorded")}</dd></dl></section>
    <section class="detail-section"><h3>Terminal receipt</h3><dl class="detail-grid"><dt>Present</dt><dd>${yesNo(receipt.present)}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(receipt.digest || "Not recorded")}</dd><dt>Schema</dt><dd>${escapeHtml(receipt.schema_version || "Not recorded")}</dd><dt>Bundle</dt><dd class="mono">${escapeHtml(receipt.bundle_digest || "Not recorded")}</dd><dt>Promotion</dt><dd>${escapeHtml(humanize(item.promotion || "not established"))}</dd></dl></section>
    <section class="detail-section"><h3>Exact reports and artifacts</h3>${(item.artifacts || []).map((artifact) => `<button class="inspector-reference" type="button" data-artifact-id="${escapeHtml(artifact.id)}"><span><strong>${escapeHtml(artifact.name)}</strong><small>${escapeHtml(humanize(artifact.artifact_type))} · ${escapeHtml(artifact.verification_status || "registered")}</small></span><span aria-hidden="true">›</span></button>`).join("") || '<p class="muted">No canonical artifacts are registered for this task.</p>'}</section>
  `);
  document.querySelectorAll("#inspector-body [data-task-id]").forEach((button) => { button.onclick = () => openTask(button.dataset.taskId); });
  document.querySelectorAll("#inspector-body [data-artifact-id]").forEach((button) => { button.onclick = () => openArtifact(button.dataset.artifactId); });
}

for (const id of ["backtest-view", "backtest-tier"]) {
  document.getElementById(id).addEventListener("change", () => { state.backtestOffset = 0; loadBacktests(); });
}
document.getElementById("backtest-previous").addEventListener("click", () => { state.backtestOffset = Math.max(0, state.backtestOffset - 50); loadBacktests(); });
document.getElementById("backtest-next").addEventListener("click", () => { state.backtestOffset += 50; loadBacktests(); });

const mandateManager = document.getElementById("chat-mandate-dialog");
const mandateForm = document.getElementById("chat-mandate-form");
let mandateRows = [];
let mandateRead = 0;

function currentMandate(item) {
  return Date.parse(item.valid_from) <= Date.now() && Date.now() < Date.parse(item.valid_until);
}

function renderChatMandates() {
  const rows = mandateRows.filter(currentMandate);
  const active = rows.filter(item => item.status === "active");
  const pending = rows.filter(item => item.status === "awaiting_approval");
  const list = document.getElementById("chat-mandate-list");
  list.innerHTML = (active.length ? "" : "<p>No active mandate.</p>") +
    [...active, ...pending].map(item => `<article>
      <strong>${escapeHtml(item.mandate_key)}</strong>
      <p>${escapeHtml(item.objective)}</p>
      <p class="muted">${humanize(item.status)} · Until ${formatDate(item.valid_until)} · ${shortHash(item.mandate_digest)}</p>
      ${item.status === "awaiting_approval" ? '<button type="button" class="secondary">Review for approval</button>' : ""}
    </article>`).join("");
  list.querySelectorAll("button").forEach((button, i) => {
    button.onclick = () => openMandateApproval(pending[i]);
  });
  const templates = canonicalMandateTemplates(mandateRows);
  const source = mandateForm.elements.source_mandate_id;
  source.innerHTML = templates.map(mandateOption).join("");
  mandateForm.querySelector("fieldset").disabled = !templates.length;
  source.onchange = () => {
    mandateForm.elements.objective.value = templates.find(item => item.id === source.value)?.objective || "";
  };
  source.onchange();
  setMandateFeedback("chat-mandate-feedback", templates.length ? "" : "No canonical template available.");
}

async function openChatMandates() {
  if (state.demo) return toast("Mandates are unavailable in demonstration mode.");
  const read = ++mandateRead;
  mandateRows = [];
  mandateForm.reset();
  mandateForm.querySelector("fieldset").disabled = true;
  document.getElementById("chat-mandate-list").textContent = "Loading mandates…";
  setMandateFeedback("chat-mandate-feedback", "");
  mandateManager.showModal();
  try {
    const rows = await request("/api/research/alpha-discovery/mandates", {cache:"no-store"});
    if (read !== mandateRead || !mandateManager.open) return;
    mandateRows = rows;
    renderChatMandates();
  } catch (error) {
    if (read === mandateRead) document.getElementById("chat-mandate-list").textContent = error.message;
  }
}

document.getElementById("chat-mandates").onclick = openChatMandates;
document.getElementById("proposal-manage-mandates").onclick = openChatMandates;
document.getElementById("close-chat-mandates").onclick = () => mandateManager.close();
mandateForm.onsubmit = async event => {
  event.preventDefault();
  if (state.demo || mandateForm.getAttribute("aria-busy") === "true") return;
  const data = new FormData(mandateForm);
  mandateForm.setAttribute("aria-busy", "true");
  mandateForm.querySelector("fieldset").disabled = true;
  try {
    await prepareAlphaMandate({
      sourceId: data.get("source_mandate_id"), cadence: data.get("cadence"),
      objective: data.get("objective"), feedbackId: "chat-mandate-feedback",
      rows: mandateRows,
    });
  } finally {
    mandateForm.removeAttribute("aria-busy");
    mandateForm.querySelector("fieldset").disabled = !canonicalMandateTemplates(mandateRows).length;
  }
};

function alphaMandates() {
  return state.dashboard?.alpha_discovery?.mandates || [];
}

function alphaMandateKind(mandate) {
  return mandate?.specification?.mandate_kind || "canonical_weekly";
}

function canonicalMandateTemplates(rows = alphaMandates()) {
  const rank = { active: 0, awaiting_approval: 1, superseded: 2, expired: 3 };
  return rows
    .filter((item) => ["canonical_weekly", "canonical_monthly"].includes(alphaMandateKind(item)))
    .sort((left, right) => (rank[left.status] ?? 9) - (rank[right.status] ?? 9) || new Date(right.created_at) - new Date(left.created_at));
}

function mandateOption(mandate) {
  const cadence = alphaMandateKind(mandate) === "canonical_monthly" ? "Monthly" : "Weekly";
  return `<option value="${escapeHtml(mandate.id)}">${escapeHtml(cadence)} · ${escapeHtml(mandate.mandate_key)} · ${shortHash(mandate.mandate_digest)}</option>`;
}

function setMandateFeedback(id, message, tone = "") {
  const element = document.getElementById(id);
  if (!element) return;
  element.textContent = message || "";
  element.className = `mandate-feedback${tone ? ` is-${tone}` : ""}`;
}

function renderMandateWorkbench() {
  const mandates = alphaMandates();
  const active = mandates.filter((item) => item.status === "active" && currentMandate(item) && ["canonical_weekly", "canonical_monthly"].includes(alphaMandateKind(item)));
  const templates = canonicalMandateTemplates();
  const select = document.querySelector("#alpha-mandate-form [name='source_mandate_id']");
  const objective = document.querySelector("#alpha-mandate-form [name='objective']");
  const submit = document.querySelector("#alpha-mandate-form button[type='submit']");
  select.innerHTML = templates.length ? templates.map(mandateOption).join("") : '<option value="">No canonical template available</option>';
  select.disabled = !templates.length;
  submit.disabled = !templates.length;
  if (!objective.value && templates[0]?.objective) objective.value = templates[0].objective;
  document.getElementById("alpha-mandate-workbench-state").textContent = active.length ? `${active.length} active` : "Authority required";
  document.getElementById("alpha-mandate-workbench-copy").textContent = active.length
    ? `${active.map((item) => `${alphaMandateKind(item) === "canonical_monthly" ? "Monthly" : "Weekly"} authority ${shortHash(item.mandate_digest)}`).join(" · ")} is available for materialization and execution.`
    : "Discovery can retain ideas, but materialization and execution pause until an exact bounded mandate is activated.";
}

async function prepareAlphaMandate({ sourceId, cadence, objective, feedbackId, rows = alphaMandates() }) {
  const source = rows.find((item) => item.id === sourceId);
  const normalizedObjective = String(objective || "").trim();
  if (!source) {
    setMandateFeedback(feedbackId, "Choose a canonical mandate template first.", "error");
    return null;
  }
  if (normalizedObjective.length < 20) {
    setMandateFeedback(feedbackId, "The research objective must contain at least 20 characters.", "error");
    return null;
  }
  setMandateFeedback(feedbackId, `Preparing a bounded ${cadence} mandate from ${shortHash(source.mandate_digest)}…`);
  try {
    const prepared = await mutate("/api/research/alpha-discovery/mandates/renew", {
      source_mandate_id: source.id,
      expected_source_mandate_digest: source.mandate_digest,
      cadence,
      objective: normalizedObjective,
    }, `${humanize(cadence)} mandate prepared for exact-digest review.`);
    if (feedbackId === "chat-mandate-feedback") {
      if (!mandateManager.open || rows !== mandateRows) return prepared;
      mandateRows.unshift(prepared);
      renderChatMandates();
    } else {
      await loadDashboard();
    }
    setMandateFeedback(feedbackId, `${prepared.mandate_key} is prepared. Review and activate its exact digest before use.`, "success");
    openMandateApproval(prepared);
    return prepared;
  } catch (error) {
    setMandateFeedback(feedbackId, error.message || "The mandate could not be prepared.", "error");
    return null;
  }
}

function openMandateApproval(mandate) {
  if (!mandate || mandate.status !== "awaiting_approval") return;
  const form = document.getElementById("mandate-approval-form");
  form.reset();
  form.elements.mandate_id.value = mandate.id;
  form.elements.mandate_digest.value = mandate.mandate_digest;
  document.getElementById("mandate-approval-error").hidden = true;
  const canonical = alphaMandateKind(mandate) !== "thematic";
  const cadence = canonical ? humanize(alphaMandateKind(mandate)) : "Thematic";
  document.getElementById("mandate-approval-summary").innerHTML = `<p><strong>${escapeHtml(mandate.objective)}</strong></p><dl><dt>Mandate</dt><dd>${escapeHtml(mandate.mandate_key)}</dd><dt>Cadence</dt><dd>${escapeHtml(cadence)}</dd><dt>Valid from</dt><dd>${formatDate(mandate.valid_from)}</dd><dt>Valid until</dt><dd>${formatDate(mandate.valid_until)}</dd><dt>Authority</dt><dd>No capital, orders, shadow admission, code changes, or self-evaluation</dd><dt>Exact digest</dt><dd class="mono">${escapeHtml(mandate.mandate_digest)}</dd></dl>
    ${canonical ? "<p>Approval immediately activates this mandate and supersedes all other active or pending weekly and monthly mandates.</p>" : ""}
    <details><summary>Review scope and budget</summary><pre>${escapeHtml(JSON.stringify({specification: mandate.specification, budget: mandate.budget}, null, 2))}</pre></details>`;
  document.getElementById("mandate-dialog").showModal();
}

function renderProposalMandatePanel(preferredMandateId = null) {
  const form = document.getElementById("proposal-form");
  const active = alphaMandates().filter((item) => item.status === "active" && currentMandate(item) && ["canonical_weekly", "canonical_monthly"].includes(alphaMandateKind(item)));
  const awaiting = alphaMandates().filter((item) => item.status === "awaiting_approval" && currentMandate(item) && ["canonical_weekly", "canonical_monthly"].includes(alphaMandateKind(item)));
  const templates = canonicalMandateTemplates();
  const activeSelect = form.elements.mandate_id;
  activeSelect.innerHTML = active.length ? active.map(mandateOption).join("") : '<option value="">No active mandate</option>';
  activeSelect.disabled = !active.length;
  const preferred = active.find((item) => item.id === preferredMandateId);
  if (preferred) activeSelect.value = preferred.id;
  form.elements.mandate_source_id.innerHTML = templates.length ? templates.map(mandateOption).join("") : '<option value="">No canonical template available</option>';
  form.elements.mandate_source_id.disabled = !templates.length;
  document.getElementById("proposal-mandate-create").hidden = active.length > 0;
  document.getElementById("proposal-mandate-state").textContent = active.length ? "Ready to bind" : awaiting.length ? "Activation pending" : "Authority required";
  if (active.length) {
    setMandateFeedback("proposal-mandate-feedback", "The selected active digest will be bound only when this proposal is materialized.", "success");
  } else if (awaiting.length) {
    document.getElementById("proposal-mandate-create").hidden = false;
    setMandateFeedback("proposal-mandate-feedback", `${awaiting.length} prepared mandate${awaiting.length === 1 ? " is" : "s are"} awaiting activation.`);
  } else {
    setMandateFeedback("proposal-mandate-feedback", templates.length ? "Prepare a weekly or monthly mandate, then activate its exact digest." : "No canonical template is available. Register a reviewed no-capital template before continuing.", templates.length ? "" : "error");
  }
}

function renderResearch({ knowledgeOnly = false } = {}) {
  if (!knowledgeOnly) {
    renderBacktests();
    if (!state.demo) loadBacktests();
    window.loadCandidateBlockers?.();
  }
  if (!state.dashboard) return;
  const tasks = (state.dashboard.tasks || []).filter((task) => task.task_type === "research_experiment");
  const cycles = state.dashboard.research_cycles || [];
  const domains = state.dashboard.research_domains || [];
  const domainReadiness = state.dashboard.research_domain_readiness || [];
  const intelligenceRuns = state.dashboard.research_intelligence_runs || [];
  const memoryExports = state.dashboard.research_memory_exports || [];
  const datasetManifests = state.dashboard.research_dataset_manifests || [];
  const datasetBuilds = state.dashboard.research_dataset_builds || [];
  const alphaCampaigns = state.dashboard.alpha_campaigns || [];
  const alphaDiscovery = state.dashboard.alpha_discovery || { mandates: [], cycles: [], founder_ideas: [], throughput: {}, stalls: [], agents: [] };
  const signalSurveillance = state.dashboard.signal_surveillance || { counts: {}, items: [], claim_boundary: "No canonical DISC-010 receipt is registered." };
  const dossiers = state.dashboard.evidence_dossiers || [];
  const lifecycleStates = state.dashboard.evidence_lifecycle_states || [];
  const blockedRegister = state.dashboard.blocked_artifact_register || { total: 0, counts_by_classification: {}, items: [] };
  const surveillanceSources = state.dashboard.surveillance_sources || [];
  const surveillanceCandidates = state.dashboard.surveillance_candidates || [];
  const surveillanceDigests = state.dashboard.surveillance_digests || [];
  const scientificReviewQueue = state.dashboard.scientific_review_queue || [];
  const scientificBenchmarks = state.dashboard.scientific_benchmarks || [];
  const mathematicsCapabilities = state.dashboard.mathematics_capabilities || [];
  const scientificAssurance = state.dashboard.scientific_assurance || { counts: {}, requests: [], receipts: [] };
  const intelligenceEvaluation = state.dashboard.intelligence_evaluation || { status: "not_demonstrated", domains: {}, limitations: [] };
  const derivedState = state.dashboard.derived_state || { current: false, pending_changes: 0, retrieval: { stale: true }, graph: { stale: true }, latest_run: null };
  const lifecycleItems = state.dashboard.institutional_lifecycles?.items || [];
  const consequenceItems = state.dashboard.lifecycle_consequences?.items || [];
  const memoryTasks = (state.dashboard.tasks || []).filter((task) => task.task_type === "research_memory_sync");
  document.getElementById("scientific-review-count").textContent = `${scientificReviewQueue.length} pending`;
  const derivedRun = derivedState.latest_run;
  document.getElementById("derived-state-status").innerHTML = statusBadge(derivedState.current ? "current" : (derivedRun?.state || "stale"));
  document.getElementById("derived-state").innerHTML = `
    <article class="entity-row"><div class="entity-primary"><strong>${derivedState.current ? "Derived views are current" : "Derived work is pending"}</strong><div class="entity-meta"><span>Corpus epoch ${derivedState.corpus_epoch ?? "unknown"}</span><span>${derivedState.pending_changes || 0} unclaimed changes</span><span>Retrieval ${derivedState.retrieval?.stale ? "stale" : "current"}</span><span>Graph ${derivedState.graph?.stale ? "stale" : "current"}</span>${derivedRun ? `<span>${escapeHtml(humanize(derivedRun.phase))}</span><span>${escapeHtml(derivedRun.strategy)}</span>` : ""}</div><p>${escapeHtml(derivedState.claim_boundary || "Canonical evidence remains available while derived views converge.")}</p>${derivedRun?.error_summary ? `<p>${escapeHtml(derivedRun.error_summary)}</p>` : ""}</div></article>`;
  document.getElementById("scientific-review-queue").innerHTML = scientificReviewQueue.length ? scientificReviewQueue.map((item) => `
    <article class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(humanize(item.scientific_type))}</strong><div class="entity-meta"><span>${escapeHtml(item.representation_version)}</span><span class="mono">${shortHash(item.source_region_digest)}</span><span>${item.uncertainties.length} uncertainties</span></div><p>${escapeHtml(item.normalized_content.slice(0, 240))}</p></div>
      <div class="entity-side">${statusBadge(item.status)}<button class="secondary compact" data-scientific-review="${item.id}" ${item.corpus_digest ? "" : "disabled"}>${item.corpus_digest ? "Review" : "Benchmark required"}</button></div>
    </article>`).join("") : empty("No scientific representations await independent adjudication.");
  document.getElementById("scientific-benchmarks").innerHTML = scientificBenchmarks.length ? scientificBenchmarks.slice(0, 8).map((item) => `
    <article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(item.benchmark_version)}</strong><div class="entity-meta"><span>${item.counts.adjudicated || 0}/${item.counts.sampled || 0} adjudicated</span><span>${item.counts.conflicted || 0} conflicts</span><span class="mono">${shortHash(item.sample_digest)}</span></div></div>${statusBadge(item.status)}</article>`).join("") : "";
  document.getElementById("mathematics-capabilities").innerHTML = mathematicsCapabilities.length ? mathematicsCapabilities.map((item) => `
    <article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(humanize(item.agent_role))}</strong><div class="entity-meta"><span>${item.demonstrated_tasks.length} demonstrated tasks</span><span>${item.limitations.length} limitations</span><span class="mono">${shortHash(item.record_digest)}</span></div></div>${statusBadge(item.status)}</article>`).join("") : empty("No agent mathematics capability has been independently demonstrated yet.");
  const assuranceCounts = scientificAssurance.counts || {};
  document.getElementById("scientific-assurance-status").innerHTML = statusBadge(((assuranceCounts.needs_attention || 0) + (assuranceCounts.abstained || 0)) > 0 ? "needs_attention" : "operational");
  document.getElementById("scientific-assurance").innerHTML = (scientificAssurance.requests || []).length ? (scientificAssurance.requests || []).slice(0, 12).map((item) => `
    <article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(item.purpose)}</strong><div class="entity-meta"><span>${escapeHtml(humanize(item.required_level))}</span><span class="mono">${shortHash(item.expression_digest)}</span><span>${relativeTime(item.created_at)}</span></div><p>${escapeHtml(item.expression)}</p></div>${statusBadge(item.status)}</article>`).join("") : empty("No equation has required just-in-time assurance yet.");
  const intelligenceDomains = Object.entries(intelligenceEvaluation.domains || {});
  document.getElementById("intelligence-evaluation-status").innerHTML = statusBadge(intelligenceEvaluation.status);
  document.getElementById("intelligence-evaluation").innerHTML = `
    <article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(humanize(intelligenceEvaluation.status))}</strong><div class="entity-meta"><span>${intelligenceDomains.filter(([, value]) => value.status === "qualified").length}/${intelligenceDomains.length} domains qualified</span><span>${(intelligenceEvaluation.representative_failures || []).length} representative failures</span>${intelligenceEvaluation.evaluation_digest ? `<span class="mono">${shortHash(intelligenceEvaluation.evaluation_digest)}</span>` : ""}</div><p>${escapeHtml(intelligenceEvaluation.claim_boundary || "No held-out live-corpus reasoning qualification has been recorded.")}</p>${(intelligenceEvaluation.limitations || []).length ? `<p>${intelligenceEvaluation.limitations.map(humanize).join(" · ")}</p>` : ""}</div></article>
    ${intelligenceDomains.map(([domain, value]) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(domain)}</strong><div class="entity-meta"><span>${value.passed || 0}/${value.items || 0} passed</span></div></div>${statusBadge(value.status || "not_demonstrated")}</article>`).join("")}`;
  document.querySelectorAll("[data-scientific-review]").forEach((button) => {
    button.onclick = async () => {
      const item = scientificReviewQueue.find((candidate) => candidate.id === button.dataset.scientificReview);
      if (!item) return;
      const context = await request(`/api/research/scientific-fidelity/review-context/${item.id}`);
      const sourceText = context.source?.payload?.content_text || "Source region text is unavailable.";
      const parserOutputs = item.parser_outputs.map((output) => `${output.parser}: ${output.content}`).join("\n\n");
      const proceed = window.confirm(`SOURCE REGION\n${sourceText}\n\nNORMALIZED REPRESENTATION\n${item.normalized_content}\n\nPARSER OUTPUTS\n${parserOutputs}\n\nContinue to immutable adjudication?`);
      if (!proceed) return;
      const decision = window.prompt("Decision: equivalent, material_mismatch, wrong_object_class, incomplete_region, unsupported_notation, or unreadable_source");
      if (!decision) return;
      const rationale = window.prompt("Independent rationale (at least 10 characters):");
      if (!rationale || rationale.trim().length < 10) return toast("A substantive rationale is required.");
      await mutate("/api/research/scientific-fidelity/adjudications", {
        representation_id: item.id, reviewer_id: "founder-mission-control", reviewer_role: "founder_operator",
        decision: decision.trim(), rationale: rationale.trim(), gold_payload: {}, corpus_digest: item.corpus_digest,
      }, "Immutable scientific adjudication recorded.");
      await loadDashboard();
    };
  });
  if (knowledgeOnly) return;
  const lifecycleSubjects = new Map();
  lifecycleItems.forEach((item) => {
    const key = `${item.subject_type}:${item.subject_id}`;
    const subject = lifecycleSubjects.get(key) || { subject_type: item.subject_type, subject_id: item.subject_id, states: {} };
    subject.states[item.dimension] = item;
    lifecycleSubjects.set(key, subject);
  });
  document.getElementById("lifecycle-count").textContent = `${lifecycleSubjects.size} governed subjects`;
  document.getElementById("institutional-lifecycles").innerHTML = lifecycleSubjects.size ? [...lifecycleSubjects.values()].map((subject) => `
    <article class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(subject.subject_type)} · ${escapeHtml(subject.subject_id)}</strong>
        <div class="entity-meta">${["research", "evidence", "operations", "capital"].map((dimension) => {
          const projection = subject.states[dimension];
          return `<span>${humanize(dimension)}: ${escapeHtml(projection?.state || "missing")} · v${projection?.version ?? 0}</span>`;
        }).join("")}</div>
      </div>
    </article>`).join("") : empty("No governed lifecycle subjects have been registered.");
  document.getElementById("consequence-count").textContent = `${consequenceItems.length} retained decisions`;
  document.getElementById("lifecycle-consequences").innerHTML = consequenceItems.length ? consequenceItems.slice(0, 12).map((item) => `
    <article class="entity-row">
      <div class="entity-primary"><strong>${humanize(item.action)} · ${humanize(item.status)}</strong>
        <div class="entity-meta"><span>${escapeHtml(item.prior_state)} → ${escapeHtml(item.resulting_state)}</span><span>Rollback: ${escapeHtml(item.rollback_state)}</span><span>${item.affected_descendants.length} descendants</span><span class="mono">${shortHash(item.record_digest)}</span></div>
        <p>${escapeHtml(item.reason)}</p>
      </div>
    </article>`).join("") : empty("No lifecycle consequences have been recorded.");
  const latestMemoryTask = memoryTasks[0];
  const latestMemory = memoryExports[0];
  const memoryStatus = document.getElementById("memory-sync-status");
  if (latestMemoryTask && ["queued", "leased", "running", "pending_approval"].includes(latestMemoryTask.status)) {
    memoryStatus.textContent = `${latestMemoryTask.task_number} · ${humanize(latestMemoryTask.status)}`;
  } else if (latestMemory) {
    const counts = latestMemory.export?.counts || {};
    memoryStatus.textContent = `${shortHash(latestMemory.export_digest)} · ${counts.trades ?? 0} trades · ${relativeTime(latestMemory.registered_at)}`;
  } else {
    memoryStatus.textContent = "No structured Bulletproof memory export registered.";
  }
  const accepted = tasks.filter((task) => task.result?.summary?.verdict === "accepted").length;
  document.getElementById("research-gate").innerHTML = `
    <span class="gate-symbol">G</span>
    <div><strong>Research promotion gate enforced</strong><div class="entity-meta"><span>${accepted} synthetic findings accepted</span><span>Live deployment requires a separate approval path</span></div></div>
    ${statusBadge("active")}
  `;
  document.getElementById("research-cycles").innerHTML = cycles.length ? cycles.map((cycle) => `
    <div class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(cycle.question)}</strong><div class="entity-meta"><span>${escapeHtml(cycle.cycle_date)}</span><span>${escapeHtml(cycle.question_key)}</span><span>${escapeHtml(({economic_discovery: humanize(cycle.digest?.selection?.lead?.program || "economic discovery") + " · planning only", approved_research_intelligence: "Founder-nominated literature", pre_oos_screen: "DISC-010 screen · unvalidated", static_fallback: "Standing mandate · not new research"})[cycle.digest?.selection?.mode] || "Origin unverified")}</span><span>${escapeHtml(cycle.digest?.approval?.decision || "founder review required")}</span><span class="mono">${shortHash(cycle.question_digest)}</span></div>${cycle.digest?.selection?.ranking ? `<p>Director score ${number(cycle.digest.selection.ranking.director_score)} · novelty ${number(cycle.digest.selection.ranking.novelty_score)} · evidence ${number(cycle.digest.selection.ranking.evidence_quality)}</p>` : ""}${cycle.digest?.selection?.lead ? `<p>${escapeHtml(cycle.digest.selection.lead.mechanism)}</p><p>Rival: ${escapeHtml(cycle.digest.selection.lead.rival)}</p><p>Test: ${escapeHtml(cycle.digest.selection.lead.discriminator)}</p><p>${escapeHtml(cycle.digest.selection.lead.limitation)}</p>` : ""}</div>
      <div class="entity-side">${cycle.status === "awaiting_brief" && !cycle.digest?.approval ? `<button class="secondary compact" data-research-cycle-decision="rejected" data-cycle-id="${cycle.id}" data-cycle-digest="${cycle.question_digest}">Reject</button><button class="primary compact" data-research-cycle-decision="approved" data-cycle-id="${cycle.id}" data-cycle-digest="${cycle.question_digest}">Approve</button>` : ""}${statusBadge(cycle.status)}</div>
    </div>
  `).join("") : empty("No supervised daily research cycle has been scheduled.");
  document.querySelectorAll("[data-research-cycle-decision]").forEach((button) => {
    button.addEventListener("click", () => decideResearchCycle(button));
  });
  const activeMandates = (alphaDiscovery.mandates || []).filter((item) => item.status === "active");
  document.getElementById("alpha-discovery-status").textContent = `${activeMandates.length} active mandate${activeMandates.length === 1 ? "" : "s"} · ${(alphaDiscovery.stalls || []).length} stalls`;
  renderMandateWorkbench();
  const throughput = alphaDiscovery.throughput || {};
  const throughputKeys = ["generated", "rejected", "duplicated", "accepted", "compiled", "tested", "falsified", "invalid", "failed", "awaiting_engineering", "shadow_candidates"];
  document.getElementById("alpha-discovery-throughput").innerHTML = throughputKeys.map((key) => `<div class="machine-cell"><div><strong>${throughput[key] || 0}</strong><small>${escapeHtml(humanize(key))}</small></div></div>`).join("");
  document.getElementById("alpha-discovery-mandates").innerHTML = (alphaDiscovery.mandates || []).length ? alphaDiscovery.mandates.map((mandate) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(mandate.mandate_key)} · v${escapeHtml(mandate.version)}</strong><div class="entity-meta"><span>${escapeHtml(humanize(alphaMandateKind(mandate)))}</span><span>${mandate.cycle_count} cycles</span><span>${mandate.hypothesis_count} hypotheses</span><span>${mandate.trial_count} trials</span><span>Expires ${formatDate(mandate.valid_until)}</span><span class="mono">${shortHash(mandate.mandate_digest)}</span></div><p>${escapeHtml(mandate.objective)}</p></div><div class="entity-side">${mandate.status === "awaiting_approval" ? `<button class="primary compact" data-alpha-mandate-approve="${mandate.id}">Review and activate</button>` : ""}${statusBadge(mandate.status)}</div></article>`).join("") : empty("No bounded weekly or monthly research mandate has been registered.");
  document.getElementById("alpha-founder-ideas").innerHTML = (alphaDiscovery.founder_ideas || []).length ? alphaDiscovery.founder_ideas.map((idea) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(idea.idea)}</strong><div class="entity-meta"><span>${idea.constraints?.minimum_history_days || 365} day minimum</span><span>${idea.constraints?.maximum_variants || 8} variants maximum</span><span>${escapeHtml((idea.constraints?.universe_slices || []).join(" / "))}</span><span class="mono">${shortHash(idea.idea_digest)}</span></div></div>${statusBadge(idea.status)}</article>`).join("") : empty("No founder hypothesis is queued. Ask Hermes in chat to challenge and test an idea.");
  document.getElementById("alpha-discovery-agents").innerHTML = (alphaDiscovery.agents || []).length ? alphaDiscovery.agents.map((agent) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(humanize(agent.slug))}</strong><div class="entity-meta"><span>${escapeHtml(humanize(agent.status))}</span><span>Heartbeat ${relativeTime(agent.last_heartbeat_at)}</span></div></div>${statusBadge(agent.presence)}</article>`).join("") : empty("The supervised RI director and senior researcher have not been deployed.");
  const activeDiscoveryCycles = (alphaDiscovery.cycles || []).filter((cycle) => cycle.mandate_status === "active");
  document.getElementById("alpha-discovery-cycles").innerHTML = activeDiscoveryCycles.length ? activeDiscoveryCycles.slice(0, 12).map((cycle) => `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(cycle.mandate_key || "Active mandate")} · cycle ${cycle.ordinal} · ${escapeHtml(humanize(cycle.phase))}</strong><div class="entity-meta"><span>Next: ${escapeHtml(humanize(cycle.next_action))}</span><span>${cycle.metrics?.generated || 0} generated</span><span>${cycle.metrics?.rejected || 0} rejected</span><span>Heartbeat ${relativeTime(cycle.heartbeat_at)}</span></div></div>${statusBadge(cycle.status)}</article>`).join("") : empty("No active ALPHA-004 discovery cycle has started.");
  const signalCounts = signalSurveillance.counts || {};
  const signalItems = signalSurveillance.items || [];
  document.getElementById("signal-surveillance-status").textContent = `${signalCounts.families || 0} families · ${signalCounts.question_candidates || 0} questions`;
  document.getElementById("signal-surveillance-summary").innerHTML = ["families", "trials", "evaluated", "invalid", "question_candidates"].map((key) => `<div class="machine-cell"><div><strong>${signalCounts[key] || 0}</strong><small>${escapeHtml(humanize(key))}</small></div></div>`).join("");
  document.getElementById("signal-surveillance-items").innerHTML = signalItems.length ? signalItems.slice(0, 12).map((item) => {
    const questions = item.question_candidates || [];
    return `<article class="entity-row"><div class="entity-primary"><strong>${escapeHtml(item.family_id)}</strong><div class="entity-meta"><span>${escapeHtml((item.basket || []).join(", "))}</span><span>${escapeHtml(item.research_timeframe)}</span><span>${item.evaluated_count}/${item.trial_count} evaluated</span><span>${questions.length} candidate questions</span><span class="mono">${shortHash(item.receipt_digest)}</span></div>${questions.map((candidate) => { const contract = candidate.contract || {}; return `<p>${escapeHtml(contract.predictor_instrument || "unknown")} ${escapeHtml(humanize(contract.predictor || "predictor"))} → ${escapeHtml(contract.target_instrument || "unknown")} ${escapeHtml(humanize(contract.relation || "relation"))} return · effect ${number(candidate.validation_effect)} · p ${number(candidate.validation_empirical_p_value)}</p>`; }).join("")}</div>${statusBadge(questions.length ? "question_candidate" : "retained_null")}</article>`;
  }).join("") : empty("No canonical native signal-screen receipt has been published yet.");
  document.getElementById("signal-surveillance-boundary").textContent = signalSurveillance.claim_boundary || "";
  document.querySelectorAll("[data-alpha-mandate-approve]").forEach((button) => {
    button.addEventListener("click", () => {
      const mandate = (alphaDiscovery.mandates || []).find((item) => item.id === button.dataset.alphaMandateApprove);
      if (!mandate) return;
      openMandateApproval(mandate);
    });
  });
  const activeCampaigns = alphaCampaigns.filter((item) => campaignDisplayStatus(item) === "active");
  document.getElementById("alpha-campaign-count").textContent = `${activeCampaigns.length} active · ${alphaCampaigns.length} total`;
  document.getElementById("alpha-campaigns").innerHTML = alphaCampaigns.length ? alphaCampaigns.map((item) => {
    const datasets = item.specification?.dataset_bindings || [];
    const boundary = item.claim_boundary || "No-capital research coordination only.";
    const execution = item.execution;
    return `<article class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(item.campaign_key)} · v${escapeHtml(item.version)}</strong>
        <div class="entity-meta"><span>${escapeHtml(humanize(item.phase))}</span><span>Next: ${escapeHtml(humanize(item.next_action))}</span><span>${item.hypothesis_count}/${item.budget?.max_hypotheses || 0} hypotheses</span><span>${item.trial_count}/${item.budget?.max_total_trials || 0} trials</span><span>${item.specification?.dataset_count ?? datasets.length} real-data bindings</span><span>Heartbeat ${relativeTime(item.heartbeat_at)}</span><span class="mono">${shortHash(item.campaign_digest)}</span></div>
        <p>${escapeHtml(item.objective)}</p><p>${escapeHtml(boundary)}</p>
        ${execution ? `<div class="entity-meta"><span>Executor ${escapeHtml(humanize(execution.status))}</span><span>${execution.attempt_count}/${execution.max_attempts} attempts</span><span>${escapeHtml(humanize(execution.disposition || "awaiting receipt"))}</span><span>Worker ${relativeTime(execution.heartbeat_at)}</span><span class="mono">${escapeHtml(execution.task_number)}</span></div>` : ""}
        ${item.terminal_reason?.category ? `<p class="operation-error">${escapeHtml(humanize(item.terminal_reason.category))}</p>` : ""}
      </div><div class="entity-side">${statusBadge(campaignDisplayStatus(item))}<button type="button" class="secondary" data-focus-campaign="${escapeHtml(item.id)}" data-digest="${escapeHtml(item.campaign_digest)}">Focus Home</button><button type="button" class="secondary" data-open-loop="${escapeHtml(item.id)}" data-digest="${escapeHtml(item.campaign_digest)}">Trace loop</button><button type="button" class="secondary" data-live-campaign="${escapeHtml(item.id)}" data-live-digest="${escapeHtml(item.campaign_digest)}">Inspect live</button></div>
    </article>`;
  }).join("") : empty("No admitted real-data alpha campaign has been registered.");
  document.getElementById("research-datasets").innerHTML = datasetManifests.length ? datasetManifests.map((item) => {
    const builds = datasetBuilds.filter((build) => build.manifest_id === item.id);
    const latest = builds[0];
    return `<div class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(item.manifest_key)}</strong><div class="entity-meta"><span>${escapeHtml(item.manifest.provider.name)}</span><span>${escapeHtml(item.manifest.instruments.join(", "))}</span><span>${escapeHtml(item.manifest.timeframe)}</span><span>as of ${formatDate(item.manifest.as_of)}</span></div><div class="entity-meta"><span class="mono">manifest ${shortHash(item.manifest_digest)}</span><span class="mono">data ${shortHash(latest?.content_digest)}</span><span>${latest?.rows ?? 0} rows</span></div></div>
      ${statusBadge(latest && latest.content_digest === latest.rebuild_content_digest ? "verified" : "pending")}
    </div>`;
  }).join("") : empty("No point-in-time dataset build is registered.");
  const readinessRows = domainReadiness.map((domain) => `<div class="entity-row">
    <div class="entity-primary"><strong>${escapeHtml(domain.domain_key)}</strong><div class="entity-meta"><span>curriculum v${escapeHtml(domain.curriculum_version)}</span><span>${domain.covered_topic_count}/${domain.topic_count} topics</span><span>${number(domain.topic_coverage * 100)}% coverage</span><span>${domain.quarantined_items} quarantined</span><span class="mono">${shortHash(domain.graph_manifest_digest)}</span></div>${domain.reasons.length ? `<p>${domain.reasons.map(humanize).join(" · ")}</p>` : ""}</div>
    ${statusBadge(domain.ready ? "qualified" : "gaps_detected")}
  </div>`);
  const legacyRows = domains.map((domain) => {
    const latestRun = intelligenceRuns.find((run) => run.domain_profile_id === domain.id);
    const selected = latestRun?.selected_candidate;
    return `<div class="entity-row">
      <div class="entity-primary"><strong>${escapeHtml(domain.title)}</strong><div class="entity-meta"><span>${escapeHtml(domain.domain_key)} v${escapeHtml(domain.version)}</span><span>${domain.document_keys.length} immutable sources</span><span class="mono">${shortHash(domain.corpus_digest)}</span></div>${selected ? `<p>${escapeHtml(selected.question)}</p>` : ""}</div>
      ${statusBadge(domain.status)}
    </div>`;
  });
  document.getElementById("research-domains").innerHTML = [...readinessRows, ...legacyRows].join("") || empty("No domain has passed its institutional brain evaluation.");
  const surveillanceSummary = document.getElementById("research-surveillance-summary");
  surveillanceSummary.innerHTML = `
    <div class="machine-cell"><span class="machine-symbol">SF</span><div><strong>${surveillanceSources.filter((item) => item.is_enabled).length}</strong><small>approved feeds</small></div></div>
    <div class="machine-cell"><span class="machine-symbol">CA</span><div><strong>${surveillanceCandidates.length}</strong><small>governed candidates</small></div></div>
    <div class="machine-cell"><span class="machine-symbol">WD</span><div><strong>${surveillanceDigests.length}</strong><small>weekly digests</small></div></div>`;
  document.getElementById("research-surveillance").innerHTML = surveillanceCandidates.length ? surveillanceCandidates.slice(0, 20).map((item) => `
    <button class="entity-row entity-button" type="button" data-surveillance-id="${item.id}">
      <div class="entity-primary"><strong>${escapeHtml(item.title)}</strong><div class="entity-meta"><span>${escapeHtml(item.publication_status)}</span><span>novelty ${number(item.assessment?.novelty_score)}</span><span>quality ${number(item.assessment?.evidence_quality)}</span><span>${escapeHtml(item.routing?.target || "review")}</span><span class="mono">${shortHash(item.content_digest)}</span></div></div>
      ${statusBadge(item.publication_status === "retracted" ? "failed" : "pending")}
    </button>
  `).join("") : empty("No surveillance candidates have been collected.");
  document.getElementById("research-dossiers").innerHTML = dossiers.length ? dossiers.map((item) => {
    const dossier = item.dossier || {};
    const objects = dossier.objects || {};
    return `<button class="entity-row entity-button" type="button" data-dossier-id="${item.id}">
      <div class="entity-primary"><strong>${escapeHtml(item.question)}</strong><div class="entity-meta"><span>${escapeHtml(item.dossier_key)} v${item.version}</span><span>${objects.supporting_evidence?.length ?? 0} supporting</span><span>${objects.opposing_evidence?.length ?? 0} opposing</span><span>${dossier.access_limitations?.length ?? 0} redacted</span><span class="mono">${shortHash(item.record_digest)}</span></div></div>
      ${statusBadge("frozen")}
    </button>`;
  }).join("") : empty("No frozen evidence dossier has been compiled.");
  document.getElementById("research-lifecycle").innerHTML = lifecycleStates.length ? lifecycleStates.map((item) => `
    <button class="entity-row entity-button" type="button" data-lifecycle-id="${item.object_id}">
      <div class="entity-primary"><strong>${escapeHtml(item.state)}</strong><div class="entity-meta"><span class="mono">${shortHash(item.object_id)}</span><span>version ${item.version}</span><span>${item.retention_hold ? "retention hold" : "no hold"}</span><span>${formatDate(item.effective_at)}</span></div></div>
      ${statusBadge(item.state)}
    </button>
  `).join("") : empty("No evidence has left active memory.");
  const blockedCounts = Object.entries(blockedRegister.counts_by_classification || {});
  document.getElementById("blocked-artifact-summary").innerHTML = `
    <div class="machine-cell"><span class="machine-symbol">BQ</span><div><strong>${blockedRegister.total || 0}</strong><small>requiring action</small></div></div>
    ${blockedCounts.map(([classification, count]) => `<div class="machine-cell"><div><strong>${count}</strong><small>${escapeHtml(humanize(classification))}</small></div></div>`).join("")}
  `;
  document.getElementById("blocked-artifact-register").innerHTML = blockedRegister.items?.length ? blockedRegister.items.map((item) => `
    <button class="entity-row entity-button" type="button" data-blocked-job-id="${item.original_job_id}">
      <div class="entity-primary"><strong>${escapeHtml(item.source_title || item.filename)}</strong><div class="entity-meta"><span>${escapeHtml(item.project)}</span><span>${item.attempts?.length || 0} bounded attempts</span><span class="mono">${shortHash(item.content_digest)}</span></div><p>${escapeHtml(item.action_required)}</p></div>
      ${statusBadge(item.classification)}
    </button>
  `).join("") : empty("No blocked or quarantined artifacts require action.");
  document.getElementById("research-list").innerHTML = tasks.length ? tasks.map((task) => {
    const summary = task.result?.summary || {};
    const oos = summary.out_of_sample || {};
    return `<div class="research-row" data-experiment="${task.id}">
      <div><button type="button" class="text-button" data-task-id="${task.id}">${escapeHtml(summary.hypothesis_id || task.title)}</button><div class="entity-meta"><span>${escapeHtml(summary.program_id || task.task_number)}</span><span class="mono">${shortHash(summary.evidence_sha256 || task.result?.base_commit)}</span></div></div>
      <div class="research-stat"><strong>${number(oos.annualized_sharpe)}</strong><span>OOS Sharpe</span></div>
      <div class="research-stat"><strong>${percent(oos.maximum_drawdown)}</strong><span>Max drawdown</span></div>
      <div class="research-stat"><strong>${oos.trades ?? "–"}</strong><span>Trades</span></div>
      <div>${statusBadge(summary.verdict || task.status)}<div class="entity-meta"><span>${summary.production_eligible === false ? "Not production eligible" : "Gate unknown"}</span></div><button class="secondary" type="button" data-live-task="${escapeHtml(task.id)}">Inspect live</button></div>
    </div>`;
  }).join("") : empty("No research experiments recorded.");
  bindEntityButtons();
  document.querySelectorAll("[data-surveillance-id]").forEach((element) => {
    element.onclick = async () => {
      const replay = await request(`/api/research/surveillance/${element.dataset.surveillanceId}/replay`);
      openInspector("Surveillance provenance", replay.external_id, `
        <div class="inspector-section"><p class="section-kicker">Citation replay</p><h3>${escapeHtml(replay.publication_status)}</h3><p>${replay.exact_replay ? "Fetch receipt and publication identity are available." : "Fetch receipt is unavailable; candidate cannot advance."}</p><div class="entity-meta"><span class="mono">${escapeHtml(replay.content_digest)}</span><span>${escapeHtml(replay.canonical_url)}</span></div></div>
        ${replay.daily_trace ? `<div class="inspector-section"><p class="section-kicker">Daily research</p><h3>${escapeHtml(humanize(replay.daily_trace.status))}</h3><p>${escapeHtml(replay.daily_trace.owner)} · ${Number(replay.daily_trace.age_hours)}h since ingestion</p><div class="mono">${replay.daily_trace.daily_cycle_ids.map(escapeHtml).join(", ")}</div></div>` : ""}
        <div id="daily-nomination"></div>`);
      const candidate = surveillanceCandidates.find((item) => item.id === element.dataset.surveillanceId);
      const panel = document.getElementById("daily-nomination");
      if (!panel || !candidate || !replay.exact_replay || replay.publication_status === "retracted"
          || candidate.content_digest !== replay.content_digest || candidate.provenance?.access_class !== "public"
          || !candidate.routing?.proposed_question) return;
      panel.innerHTML = `<p>${escapeHtml(candidate.routing.proposed_question)}</p>
        <button class="secondary compact" type="button">Nominate for daily review</button>`;
      const nominate = panel.querySelector("button");
      nominate.onclick = async () => {
        const rationale = window.prompt("Why nominate this question for review? No experiment will run.")?.trim();
        if (!rationale) return;
        if (rationale.length < 10 || rationale.length > 1000) return toast("Use 10 to 1,000 characters.");
        nominate.disabled = true;
        try {
          await mutate(`/api/research/surveillance/${candidate.id}/nominate`,
            { expected_publication_digest: candidate.content_digest, rationale },
            "Nomination recorded. Daily selection and approval are separate.");
          nominate.textContent = "Nominated";
        } catch (error) {
          toast(error.message);
          nominate.disabled = false;
        }
      };
    };
  });
  document.querySelectorAll("[data-blocked-job-id]").forEach((element) => {
    element.onclick = () => {
      const item = blockedRegister.items.find((entry) => entry.original_job_id === element.dataset.blockedJobId);
      if (!item) return;
      const attempts = (item.attempts || []).map((attempt) => `<div class="inspector-row"><span>${escapeHtml(humanize(attempt.method))}</span><strong>${escapeHtml(attempt.outcome || attempt.pipeline_status || "recorded")}</strong><small>${escapeHtml(attempt.failure_category || "")}</small></div>`).join("");
      openInspector("Blocked artifact", item.source_title || item.filename, `
        <div class="inspector-section"><p class="section-kicker">Required action</p><h3>${escapeHtml(humanize(item.classification))}</h3><p>${escapeHtml(item.action_required)}</p><div class="entity-meta"><span>${item.retry_eligible ? "Recovery eligible" : "Terminal decision"}</span><span class="mono">${escapeHtml(item.content_digest)}</span></div></div>
        <div class="inspector-section"><h3>Recovery ledger</h3>${attempts || '<p class="muted">No recovery attempt has run yet.</p>'}</div>
        ${item.redacted_edition_proposal ? '<div class="inspector-section"><h3>Redacted edition</h3><p>A provenance-preserving proposal exists and requires founder approval. It is not authorized for publication.</p></div>' : ""}
      `);
    };
  });
}

async function openDossier(id) {
  const dossier = await request(`/api/research/dossiers/${id}`);
  const body = dossier.dossier || {};
  const objects = body.objects || {};
  const evidenceRows = (items, label) => (items || []).map((item) => `
    <div class="inspector-row"><span>${label}</span><strong>${escapeHtml(item.object_type || "evidence")}</strong><small class="mono">${shortHash(item.content_digest)}</small>${item.citation_replay_path ? `<small class="mono">citation replay available</small>` : ""}</div>
  `).join("") || `<p class="muted">No ${label.toLowerCase()} recorded.</p>`;
  openInspector("Frozen evidence dossier", `${dossier.dossier_key} v${dossier.version}`, `
    <div class="inspector-section"><p class="section-kicker">Frozen question</p><h3>${escapeHtml(dossier.question)}</h3><p>${escapeHtml(dossier.decision_context)}</p><div class="entity-meta"><span>${formatDate(dossier.frozen_at)}</span><span class="mono">${escapeHtml(dossier.record_digest)}</span></div></div>
    <div class="inspector-section"><h3>Supporting evidence</h3>${evidenceRows(objects.supporting_evidence, "Supporting")}</div>
    <div class="inspector-section"><h3>Opposing evidence</h3>${evidenceRows(objects.opposing_evidence, "Opposing")}</div>
    <div class="inspector-section"><h3>Synthesis</h3><p>${escapeHtml(body.synthesis || "No synthesis recorded.")}</p><p><strong>Recommendation:</strong> ${escapeHtml(body.recommendation || "None")}</p><p><strong>Dissent:</strong> ${escapeHtml((body.dissent || []).join("; ") || "None recorded")}</p></div>
    <div class="inspector-section"><h3>Access ledger</h3>${(body.access_limitations || []).map((item) => `<div class="inspector-row"><span>Protected evidence exists</span><strong>${escapeHtml(item.reason)}</strong><small class="mono">${escapeHtml(item.object_id)}</small></div>`).join("") || '<p class="muted">No evidence redacted for this role.</p>'}</div>
    <button id="replay-dossier" class="secondary" type="button">Replay frozen dossier</button>
    <div id="dossier-replay-result"></div>
  `);
  document.getElementById("replay-dossier").addEventListener("click", async () => {
    const replay = await request(`/api/research/dossiers/${id}/replay`);
    document.getElementById("dossier-replay-result").innerHTML = `<div class="inspector-section"><h3>Replay result</h3><p>${replay.exact_replay ? "All frozen identities and digests match." : "Historical state preserved; later impacts detected."}</p><div class="entity-meta"><span>${replay.impacts?.length ?? 0} later impacts</span></div></div>`;
  });
}

function renderArtifacts() {
  if (!state.dashboard) return;
  const allArtifacts = state.dashboard.artifacts || [];
  populateSelect("artifact-type-filter", [...new Set(allArtifacts.map((item) => item.artifact_type))].sort(), "All types");
  const text = document.getElementById("artifact-filter").value.toLowerCase();
  const type = document.getElementById("artifact-type-filter").value;
  const artifacts = allArtifacts.filter((item) =>
    (!type || item.artifact_type === type) &&
    (!text || `${item.name} ${item.workflow} ${item.sha256} ${item.source_commit}`.toLowerCase().includes(text))
  );
  document.getElementById("artifact-list").innerHTML = artifacts.length ? artifacts.map((artifact) => `
    <div class="artifact-row" data-artifact-id="${artifact.id}">
      <div class="artifact-name"><strong>${escapeHtml(artifact.name)}</strong><span>${escapeHtml(artifact.workflow || "workflow")} · attempt ${artifact.attempt_number ?? "–"}</span></div>
      ${statusBadge(artifact.artifact_type)}
      <span>${formatBytes(artifact.size_bytes)}</span>
      <span class="digest" title="${escapeHtml(artifact.sha256)}">${escapeHtml(artifact.sha256)}</span>
      <span class="mono">${shortHash(artifact.source_commit)}</span>
      <span class="row-open">›</span>
    </div>`).join("") : empty("No artifacts match this view.");
  bindEntityButtons();
}

function bindEntityButtons() {
  document.querySelectorAll("[data-dossier-id]").forEach((element) => {
    element.onclick = () => openDossier(element.dataset.dossierId);
  });
  document.querySelectorAll("[data-lifecycle-id]").forEach((element) => {
    element.onclick = async () => {
      const dossier = await request(`/api/research/evidence/${element.dataset.lifecycleId}/lifecycle`);
      const current = dossier.state;
      const events = dossier.events || [];
      const impacts = dossier.impacts || [];
      openInspector("Evidence lifecycle", current.state, `
        <div class="inspector-section"><p class="section-kicker">Current materialized state</p><h3>${escapeHtml(current.state)}</h3><div class="entity-meta"><span class="mono">${escapeHtml(current.object_id)}</span><span>version ${current.version}</span><span>${current.retention_hold ? "retention hold active" : "no retention hold"}</span></div></div>
        <div class="inspector-section"><p class="section-kicker">Immutable lineage</p><h3>${events.length} lifecycle events</h3><p>${events.map((item) => `${escapeHtml(item.event_type)} by ${escapeHtml(item.authority)}`).join(" · ") || "No transitions recorded."}</p><div class="entity-meta"><span>${impacts.length} impact reports</span><span class="mono">${escapeHtml(dossier.dossier_digest)}</span></div></div>`);
    };
  });
  document.querySelectorAll("[data-task-id]").forEach((element) => {
    element.onclick = () => openTask(element.dataset.taskId);
  });
  document.querySelectorAll("[data-agent-id]").forEach((element) => {
    element.onclick = () => openAgent(element.dataset.agentId);
  });
  document.querySelectorAll("[data-artifact-id]").forEach((element) => {
    element.onclick = () => openArtifact(element.dataset.artifactId);
  });
}

async function openTask(id) {
  const summary = state.dashboard.tasks.find((item) => String(item.id) === String(id));
  let task = summary;
  let events = [];
  try {
    const detail = await request(`/api/tasks/${encodeURIComponent(id)}`);
    task = detail.task || summary || detail;
    events = detail.events || [];
  } catch (error) {
    toast(`Full task evidence is unavailable: ${error.message}`);
  }
  if (!task) return;
  const artifacts = (state.dashboard.artifacts || []).filter((item) => item.task_id === task.id);
  openInspector("Task", task.title, `
    <button class="secondary" data-follow="task:${escapeHtml(task.id)}">Follow task</button>
    <section class="detail-section"><h3>Lifecycle</h3><dl class="detail-grid">
      <dt>Status</dt><dd>${statusBadge(taskDisplayStatus(task))}</dd>
      <dt>Task number</dt><dd class="mono">${escapeHtml(task.task_number)}</dd>
      <dt>Type</dt><dd>${escapeHtml(humanize(task.task_type))}</dd>
      <dt>Project</dt><dd>${escapeHtml(task.project)}</dd>
      <dt>Attempt</dt><dd>${task.attempt_count} of ${task.max_attempts}</dd>
      <dt>Risk</dt><dd>${task.risk_level}</dd>
      <dt>Updated</dt><dd>${formatDate(task.updated_at)}</dd>
    </dl></section>
    <section class="detail-section"><h3>Objective</h3><p>${escapeHtml(task.objective)}</p></section>
    ${renderEpisodeEvidence(task, events)}
    <section class="detail-section"><h3>Execution evidence</h3><dl class="detail-grid">
      <dt>Artifacts</dt><dd>${artifacts.length}</dd>
      <dt>Base commit</dt><dd class="mono">${escapeHtml(task.result?.base_commit || "Not recorded")}</dd>
      <dt>Workflow</dt><dd>${escapeHtml(task.result?.workflow || task.input_contract?.workflow || "Not recorded")}</dd>
      <dt>Success</dt><dd>${String(task.result?.success ?? false)}</dd>
    </dl></section>
    ${task.result?.summary ? `<section class="detail-section"><h3>Result summary</h3><pre class="json-view">${escapeHtml(JSON.stringify(task.result.summary, null, 2))}</pre></section>` : ""}
    <section class="detail-section"><h3>Structured contract</h3><pre class="json-view">${escapeHtml(JSON.stringify(task.input_contract || {}, null, 2))}</pre></section>
  `);
}

function renderEpisodeEvidence(task, events) {
  const summary = task.result?.summary || {};
  const method = summary.method_episode?.state;
  const engineering = summary.engineering_episode;
  const progressEvents = events.filter((event) => event.event_type === "task_heartbeat" &&
    event.attempt_number === task.attempt_count && event.payload?.progress);
  const latest = progressEvents[progressEvents.length - 1];
  const terminal = ["succeeded", "failed", "cancelled"].includes(task.status);
  const retained = engineering?.progress || method;
  const progress = (terminal ? retained : latest?.payload.progress) || retained || latest?.payload.progress || {};
  const policy = task.input_contract?.engineering_episode || task.input_contract?.policy || {};
  const relevant = ["alpha_method_design", "alpha_strategy_review"].includes(task.task_type) ||
    task.input_contract?.engineering_episode || method || engineering;
  if (!relevant) return "";
  const recorded = (value) => value === undefined || value === null ? "Not reported" : String(value);
  const budget = (used, maximum) => `${recorded(used)} / ${recorded(maximum)}`;
  const receipts = progress.evidence_receipts || [];
  return `<section class="detail-section episode-evidence"><h3>Bounded episode</h3>
    <dl class="detail-grid">
      <dt>Stage</dt><dd>${escapeHtml(humanize(progress.stage || progress.phase || "not_reported"))}</dd>
      <dt>Owner</dt><dd>${escapeHtml(task.assigned_agent_id || "Unassigned")}</dd>
      <dt>Attempt</dt><dd>${escapeHtml(recorded(task.attempt_count))}</dd>
      <dt>Episode state</dt><dd>${escapeHtml(humanize(progress.status || method?.status || engineering?.status || task.status))}</dd>
      <dt>Blocker</dt><dd>${escapeHtml(progress.blocker || progress.reason || task.failure?.message || "None reported")}</dd>
      <dt>Next action</dt><dd>${escapeHtml(recorded(progress.next_action))}</dd>
      <dt>Recovery condition</dt><dd>${escapeHtml(recorded(progress.recovery_condition))}</dd>
      <dt>Repair budget</dt><dd>${escapeHtml(budget(progress.repairs, progress.max_repairs ?? policy.max_repairs))}</dd>
      <dt>Model-call budget</dt><dd>${escapeHtml(budget(progress.model_calls, progress.max_model_calls ?? policy.max_model_calls))}</dd>
      <dt>Token usage</dt><dd>${progress.usage_complete === true ? escapeHtml(recorded(progress.reported_tokens)) : "Unknown or incomplete"}</dd>
      <dt>Deadline</dt><dd>${escapeHtml(recorded(progress.deadline))}</dd>
      <dt>Evidence updated</dt><dd>${terminal && retained ? "Retained terminal result" : latest ? formatDate(latest.created_at) : "Retained result; no current heartbeat shown"}</dd>
    </dl>
    <details><summary>Episode evidence and receipts (${receipts.length})</summary>
      <ul>${receipts.map((receipt) => `<li class="mono">${escapeHtml(receipt)}</li>`).join("")}</ul>
      <pre class="json-view">${escapeHtml(JSON.stringify(summary.method_episode || engineering || progress, null, 2))}</pre>
    </details>
  </section>`;
}

function openOperation(id) {
  const operation = (state.dashboard?.operations || []).find((item) => String(item.id) === String(id));
  if (!operation) return;
  const progress = operation.progress_mode === "determinate" && operation.progress_total
    ? `${operation.progress_current}/${operation.progress_total} ${operation.progress_unit || ""}`
    : "Not reported";
  openInspector("Live process", operation.title, `
    <section class="detail-section"><h3>Current stage</h3><dl class="detail-grid">
      <dt>State</dt><dd>${statusBadge(operation.state)}</dd>
      <dt>Phase</dt><dd>${escapeHtml(humanize(operation.phase || "Unreported"))}</dd>
      <dt>Kind</dt><dd>${escapeHtml(humanize(operation.kind))}</dd>
      <dt>Machine</dt><dd>${escapeHtml(operation.machine || "Unreported")}</dd>
      <dt>Owner</dt><dd>${escapeHtml(operation.owner_type || "Unreported")} ${escapeHtml(operation.owner_id || "")}</dd>
      <dt>Started</dt><dd>${formatDate(operation.started_at)}</dd>
      <dt>Heartbeat</dt><dd>${relativeTime(operation.heartbeat_at)}</dd>
      <dt>Progress</dt><dd>${escapeHtml(progress)}</dd>
      <dt>Updated</dt><dd>${formatDate(operation.updated_at)}</dd>
      <dt>Input digest</dt><dd class="mono">${escapeHtml(operation.input_digest || "Not recorded")}</dd>
    </dl></section>
    ${operation.error_summary ? `<section class="detail-section"><h3>Current issue</h3><p>${escapeHtml(operation.error_summary)}</p></section>` : ""}
    <section class="detail-section"><h3>Process context</h3><pre class="json-view">${escapeHtml(JSON.stringify(operation.detail || {}, null, 2))}</pre></section>
  `);
}

async function openAgent(id, tab="now", fallback=null) {
  const agent = state.dashboard.agents.find((item) => String(item.id) === String(id)) || fallback;
  if (!agent) return;
  state.agentDetail = null;
  state.agentDetailTab = tab;
  state.agentDetailLoading = true;
  openInspector("Agent", agentDisplayName(agent), agentInspectorLoading());
  const loading=document.querySelector(".agent-detail-loading");
  try {
    const detail = await request(`/api/agents/${encodeURIComponent(id)}/detail?offset=0&limit=25`);
    if(!loading?.isConnected)return;
    if(String(detail.agent?.id)!==String(id))throw Error("Agent identity mismatch");
    state.agentDetail=detail;
    renderAgentInspector();
  } catch (error) {
    if(!loading?.isConnected)return;
    document.getElementById("inspector-body").innerHTML = `<section class="agent-inspector-error" role="alert"><h3>Agent evidence unavailable</h3><p>${escapeHtml(error.message)}</p><button class="secondary" type="button" id="retry-agent-detail">Retry</button></section>`;
    document.getElementById("retry-agent-detail").onclick = () => openAgent(id);
  } finally {
    state.agentDetailLoading = false;
  }
}

function agentInspectorLoading() {
  return `<div class="agent-detail-loading" role="status" aria-live="polite"><span class="loading-line wide"></span><span class="loading-line"></span><span class="loading-line short"></span><span class="sr-only">Loading canonical agent evidence</span></div>`;
}

function agentBot(agent, size = "medium") {
  const role = [agent?.slug, agent?.display_name, agent?.role, agent?.hermes_profile, ...(agent?.capabilities || [])].filter(Boolean).join(" ").toLowerCase();
  const kind = role.match(/review|causal|critic|evaluator/) ? "reviewer"
    : role.match(/data|represent|scientific/) ? "data"
      : role.match(/engineer|coder|strategy/) ? "engineer"
        : role.match(/execut|worker|capacity|bulletproof/) ? "executor"
          : role.match(/director|senior|research|discover/) ? "researcher"
            : "operator";
  return `<span class="agent-bot bot-${kind} bot-${size}" aria-hidden="true"><i class="bot-antenna"></i><i class="bot-head"><b></b><b></b><em></em></i><i class="bot-body"></i></span>`;
}

function renderAgentInspector({ focusTab = false } = {}) {
  const detail = state.agentDetail;
  if (!detail) return;
  const tabs = ["overview", "now", "journal", "history", "workflows", "governance"];
  const active = tabs.includes(state.agentDetailTab) ? state.agentDetailTab : "overview";
  const body = document.getElementById("inspector-body");
  body.innerHTML = `
    <div class="agent-inspector-summary">
      <div class="agent-inspector-identity">${agentBot(detail.agent, "large")}<div><strong>${escapeHtml(agentDisplayName(detail.agent))}</strong><span>${escapeHtml(detail.agent.machine || "Machine unreported")}</span></div></div>
      ${statusBadge(detail.agent.presence || detail.agent.status || "unknown")}
    </div>
    <button class="secondary" data-follow="agent:${escapeHtml(detail.agent.id)}">Follow agent</button>
    <div class="agent-inspector-tabs" role="tablist" aria-label="Agent evidence">
      ${tabs.map((tab) => `<button type="button" role="tab" id="agent-tab-${tab}" aria-controls="agent-panel" aria-selected="${tab === active}" tabindex="${tab === active ? "0" : "-1"}" data-agent-tab="${tab}">${escapeHtml(humanize(tab))}</button>`).join("")}
    </div>
    <div id="agent-panel" class="agent-inspector-panel" role="tabpanel" aria-labelledby="agent-tab-${active}" tabindex="0">${agentInspectorPanel(detail, active)}</div>`;
  bindAgentInspectorControls();
  if(active==="now")refreshAgentWorkspaces();
  if (active === "journal" && detail.agent.id) {
    mountDecisionJournal(body.querySelector(".decision-journal"), detail.agent.id);
  }
  if (focusTab) document.getElementById(`agent-tab-${active}`)?.focus();
}

function agentInspectorPanel(detail, tab) {
  if (tab === "journal") return '<section class="decision-journal">Loading decisions…</section>';
  const agent = detail.agent;
  if (tab === "now") {
    return `<section class="agent-workspace" data-workspace="${escapeHtml(agent.id)}">Checking execution evidence…</section>
      <section class="detail-section"><h3>Task status evidence</h3>${sourceEvidence(detail.provenance?.task_status)}</section>
      <section class="detail-section"><h3>Heartbeat at profile load</h3><dl class="detail-grid"><dt>Observed</dt><dd>${formatDate(agent.last_heartbeat_at)}</dd><dt>History</dt><dd>${escapeHtml(humanize(detail.heartbeat_history.availability))}</dd></dl><p class="evidence-boundary">${escapeHtml(detail.heartbeat_history.claim_boundary)}</p></section>
      ${referenceSection(detail.references)}`;
  }
  if (tab === "history") {
    const history = detail.task_history;
    return `<section class="detail-section"><h3>Canonical task history</h3><div class="agent-history-list">${history.items.length ? history.items.map(agentHistoryRow).join("") : '<p class="muted">No assigned tasks are recorded.</p>'}</div>${history.has_more ? '<button class="secondary agent-load-more" type="button" id="agent-history-more">Load more tasks</button>' : '<p class="history-end">End of available task history</p>'}</section><section class="detail-section"><h3>History source</h3>${sourceEvidence(detail.provenance?.task_status)}</section>`;
  }
  if (tab === "workflows") {
    const memberships = detail.workflow_memberships || [];
    return `<section class="detail-section"><h3>Workflow participation</h3>${memberships.length ? memberships.map((item) => item.instance_id ? `<button class="entity-row" type="button" data-workflow-id="${escapeHtml(item.instance_id)}"><span class="entity-primary"><strong>${escapeHtml(item.title)}</strong><span class="entity-meta">Recorded owner · ${escapeHtml(item.current_leaf?.phase || "No current stage")}</span></span>${statusBadge(item.state)}</button>` : `<details class="agent-history-entry"><summary><span><strong>${escapeHtml(humanize(item.title))}</strong><small>${escapeHtml(item.basis)} · ${item.task_ids.length} tasks in this history page</small></span></summary><div class="agent-history-content">${item.task_ids.map((id) => `<button class="secondary" type="button" data-task-id="${escapeHtml(id)}">${escapeHtml(detail.task_history.items.find((task) => task.id === id)?.task_number || id)}</button>`).join("")}</div></details>`).join("") : '<p class="muted">No workflow participation found in this history page.</p>'}</section><section class="detail-section"><h3>Authorized task types</h3>${listOrNone(detail.allowed_task_types)}<p class="evidence-boundary">Authorization is not evidence of execution.</p></section>`;
  }
  if (tab === "governance") {
    const charter = detail.charter;
    const identity = detail.workload_identity;
    const relationship = detail.reporting_relationship || {};
    return `<section class="detail-section"><h3>Charter</h3><dl class="detail-grid"><dt>Role</dt><dd>${escapeHtml(charter?.role || "No active charter")}</dd><dt>Responsibilities</dt><dd>${listOrNone(charter?.responsibilities)}</dd><dt>Allowed tasks</dt><dd>${listOrNone(charter?.allowed_task_types)}</dd><dt>Risk ceiling</dt><dd>${charter?.risk_ceiling ?? agent.risk_ceiling ?? "Not recorded"}</dd><dt>Digest</dt><dd class="mono">${escapeHtml(charter?.manifest_digest || "Not recorded")}</dd></dl></section>
      <section class="detail-section"><h3>Capabilities and grants</h3><div class="capabilities">${(agent.capabilities || []).map((item) => `<span class="capability">${escapeHtml(item)}</span>`).join("") || '<span class="muted">None recorded.</span>'}</div><div class="agent-grant-list">${(detail.grants || []).map((grant) => `<div class="inspector-row"><span>${escapeHtml(grant.capability || "Capability grant")}</span><strong>${escapeHtml(grant.machine || "Any governed machine")}</strong><small>risk ${grant.risk_ceiling ?? "unrecorded"} · expires ${formatDate(grant.expires_at)}</small></div>`).join("") || '<p class="muted">No active grants.</p>'}</div></section>
      <section class="detail-section"><h3>Workload identity</h3><dl class="detail-grid"><dt>Audience</dt><dd>${escapeHtml(identity?.audience || "Not recorded")}</dd><dt>Scopes</dt><dd>${listOrNone(identity?.scopes)}</dd><dt>Owner</dt><dd>${escapeHtml(identity?.accountable_owner || "Not recorded")}</dd></dl></section>
      <section class="detail-section"><h3>Reporting relationship</h3><p>${relationship.status === "recorded" ? escapeHtml(relationship.description || relationship.manager || "Recorded by source") : "Unknown. Mission Control does not infer an organization chart from tasks or deployments."}</p></section>`;
  }
  const deployment = detail.deployment;
  return `<section class="detail-section"><h3>Identity</h3><dl class="detail-grid"><dt>Slug</dt><dd class="mono">${escapeHtml(agent.slug)}</dd><dt>Machine</dt><dd>${escapeHtml(agent.machine || "Not recorded")}</dd><dt>Presence</dt><dd>${statusBadge(agent.presence || agent.status || "unknown")}</dd><dt>Enabled</dt><dd>${yesNo(agent.is_enabled)}</dd><dt>Runtime</dt><dd>${escapeHtml([agent.runtime, agent.runtime_version].filter(Boolean).join(" ") || "Not recorded")}</dd><dt>Last heartbeat</dt><dd>${formatDate(agent.last_heartbeat_at)} · ${relativeTime(agent.last_heartbeat_at)}</dd></dl></section>
    <section class="detail-section"><h3>Presence evidence</h3>${sourceEvidence(detail.provenance?.presence)}</section>
    <section class="detail-section"><h3>Active deployment</h3><dl class="detail-grid"><dt>Package</dt><dd>${escapeHtml(deployment ? `${deployment.package_name} ${deployment.package_version || ""}` : "None")}</dd><dt>Source commit</dt><dd class="mono">${escapeHtml(deployment?.source_commit || "Not recorded")}</dd><dt>Manifest digest</dt><dd class="mono">${escapeHtml(deployment?.manifest_digest || "Not recorded")}</dd></dl></section><p class="evidence-boundary">${escapeHtml(detail.claim_boundary)}</p>`;
}

function sourceEvidence(source) {
  if (!source) return '<p class="muted">Source metadata unavailable.</p>';
  return `<dl class="source-evidence"><dt>Source</dt><dd class="mono">${escapeHtml(source.source_identity)}</dd><dt>Class</dt><dd>${escapeHtml(humanize(source.fact_class))}</dd><dt>Freshness</dt><dd>${statusBadge(source.freshness)}</dd><dt>Timestamp</dt><dd>${formatDate(source.source_timestamp)}</dd><dt>Threshold</dt><dd>${source.freshness_threshold_seconds}s</dd>${source.reason ? `<dt>Reason</dt><dd>${escapeHtml(humanize(source.reason))}</dd>` : ""}</dl>`;
}

function referenceSection(references) {
  const artifacts = references?.artifacts || [];
  const logs = references?.logs || [];
  return `<section class="detail-section"><h3>Artifacts and logs</h3>${artifacts.map((item) => `<button class="inspector-reference" type="button" data-artifact-id="${escapeHtml(item.id)}"><span><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(humanize(item.artifact_type))} · ${escapeHtml(item.verification_status || "registered")}</small></span><span aria-hidden="true">›</span></button>`).join("") || '<p class="muted">No linked artifacts in this task window.</p>'}${logs.map((item) => `<div class="inspector-reference static"><span><strong>Operation log</strong><small class="mono">${escapeHtml(item.reference)}</small></span></div>`).join("")}</section>`;
}

function agentHistoryRow(item) {
  return `<details class="agent-history-entry"><summary><span><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.task_number)} · ${formatDate(item.updated_at)}</small></span>${statusBadge(item.status)}</summary><div class="agent-history-content"><p>${escapeHtml(item.objective || "No goal recorded.")}</p><dl class="detail-grid"><dt>Workflow</dt><dd>${escapeHtml(item.input_contract?.workflow || item.result?.workflow || "Not recorded")}</dd><dt>Attempts</dt><dd>${item.attempt_count ?? 0} of ${item.max_attempts ?? 0}</dd><dt>Completed</dt><dd>${formatDate(item.completed_at)}</dd></dl>${item.failure?.message ? `<p class="evidence-boundary">${escapeHtml(item.failure.message)}</p>` : ""}<button class="secondary" type="button" data-task-id="${escapeHtml(item.id)}">Open task evidence</button></div></details>`;
}

function agentInitials(agent) {
  return (agent.display_name || agent.slug || "A").split(/[\s-]+/).filter(Boolean).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
}

function bindAgentInspectorControls() {
  document.querySelectorAll("[data-agent-tab]").forEach((button) => {
    button.onclick = () => {
      state.agentDetailTab = button.dataset.agentTab;
      renderAgentInspector({ focusTab: true });
    };
    button.onkeydown = (event) => {
      const tabs = [...document.querySelectorAll("[data-agent-tab]")];
      const index = tabs.indexOf(button);
      let next = null;
      if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
      if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
      if (event.key === "Home") next = tabs[0];
      if (event.key === "End") next = tabs.at(-1);
      if (!next) return;
      event.preventDefault();
      state.agentDetailTab = next.dataset.agentTab;
      renderAgentInspector({ focusTab: true });
    };
  });
  document.querySelectorAll("#agent-panel [data-task-id]").forEach((button) => { button.onclick = () => openTask(button.dataset.taskId); });
  document.querySelectorAll("#agent-panel [data-artifact-id]").forEach((button) => { button.onclick = () => openArtifact(button.dataset.artifactId); });
  document.querySelectorAll("#agent-panel [data-workflow-id]").forEach((button) => { button.onclick = () => { closeInspector(); openWorkflow(button.dataset.workflowId); }; });
  const more = document.getElementById("agent-history-more");
  if (more) more.onclick = loadMoreAgentHistory;
}

async function loadMoreAgentHistory() {
  const detail = state.agentDetail;
  const button = document.getElementById("agent-history-more");
  if (!detail || !button) return;
  button.disabled = true;
  button.textContent = "Loading…";
  try {
    const history = detail.task_history;
    const next = await request(`/api/agents/${encodeURIComponent(detail.agent.id)}/detail?offset=${history.offset + history.items.length}&limit=${history.limit}`);
    if(!button.isConnected || detail!==state.agentDetail || next.agent?.id!==detail.agent.id)return;
    detail.task_history.items.push(...next.task_history.items);
    detail.task_history.has_more = next.task_history.has_more;
    for (const membership of next.workflow_memberships || []) {
      const existing = detail.workflow_memberships.find((item) => item.title === membership.title && item.instance_id === membership.instance_id);
      if (existing && membership.task_ids) existing.task_ids = [...new Set([...(existing.task_ids || []), ...membership.task_ids])];
      else if (!existing) detail.workflow_memberships.push(membership);
    }
    renderAgentInspector();
  } catch (error) {
    button.disabled = false;
    button.textContent = "Retry loading tasks";
    toast(error.message);
  }
}

function openProposal(id) {
  const item = (state.dashboard.proposals || []).find((proposal) => String(proposal.id) === String(id));
  if (!item) return;
  const proposal = item.proposal;
  const task = proposal.proposed_task;
  openInspector("Founder proposal", proposal.summary, `
    <section class="detail-section"><h3>Planner recommendation</h3><dl class="detail-grid">
      <dt>Status</dt><dd>${statusBadge(item.status)}</dd>
      <dt>Action</dt><dd>${escapeHtml(humanize(proposal.recommended_action))}</dd>
      <dt>Target role</dt><dd>${escapeHtml(proposal.target_role || "Not assigned")}</dd>
      <dt>Digest</dt><dd class="mono">${escapeHtml(item.proposal_digest)}</dd>
    </dl></section>
    <section class="detail-section"><h3>Interpretation</h3><p>${escapeHtml(proposal.interpretation)}</p></section>
    <section class="detail-section"><h3>Assumptions</h3>${bulletList(proposal.assumptions, "No assumptions recorded.")}</section>
    <section class="detail-section ${!task ? "clarification-required" : ""}"><h3>${!task ? "Clarification required before approval" : "Clarification questions"}</h3>${bulletList(proposal.clarification_questions, "No clarification required.")}</section>
    <section class="detail-section"><h3>Safety constraints</h3>${bulletList(proposal.safety_constraints, "No additional constraints recorded.")}</section>
    ${task ? `<section class="detail-section"><h3>Proposed governed task</h3><dl class="detail-grid">
      <dt>Project</dt><dd>${escapeHtml(task.project)}</dd>
      <dt>Type</dt><dd>${escapeHtml(humanize(task.task_type))}</dd>
      <dt>Risk</dt><dd>${task.risk_level}</dd>
      <dt>Machines</dt><dd>${listOrNone(task.allowed_machines)}</dd>
      <dt>Capabilities</dt><dd>${listOrNone(task.required_capabilities)}</dd>
      <dt>Approval</dt><dd>${task.approval_required || task.risk_level >= 2 ? "Required" : "Automatic policy"}</dd>
    </dl><p><strong>${escapeHtml(task.title)}</strong></p><p>${escapeHtml(task.objective)}</p></section>` : ""}
    ${item.status === "proposed" ? `<section class="detail-actions"><button class="secondary danger" data-proposal-action="reject">Reject</button>${task ? '<button class="command" data-proposal-action="materialize">Create governed task</button>' : ""}</section>` : ""}
  `);
  document.querySelectorAll("[data-proposal-action]").forEach((button) => {
    button.onclick = () => openProposalDecision(item, button.dataset.proposalAction);
  });
}

function openProposalDecision(proposal, action) {
  closeInspector();
  const form = document.getElementById("proposal-form");
  form.reset();
  form.elements.proposal_id.value = proposal.id;
  form.elements.action.value = action;
  const create = action === "materialize";
  document.getElementById("proposal-title").textContent = create ? "Create governed task" : "Reject proposal";
  document.getElementById("proposal-submit").textContent = create ? "Create governed task" : "Reject proposal";
  document.getElementById("proposal-submit").className = create ? "command" : "secondary danger";
  document.getElementById("proposal-summary").innerHTML = `<p>${escapeHtml(proposal.proposal.summary)}</p><dl><dt>Target role</dt><dd>${escapeHtml(proposal.proposal.target_role || "Unassigned")}</dd><dt>Risk</dt><dd>${proposal.proposal.proposed_task?.risk_level ?? "–"}</dd></dl>`;
  const mandatePanel = document.getElementById("proposal-mandate-panel");
  const contract = proposal.proposal.proposed_task?.input_contract || {};
  const needsMandate = create && proposal.proposal.proposed_task?.task_type === "founder_hypothesis_intake";
  mandatePanel.hidden = !needsMandate;
  if (needsMandate) {
    form.elements.mandate_objective.value = proposal.proposal.summary || proposal.interpretation || "";
    renderProposalMandatePanel(contract.mandate_id || null);
  }
  document.getElementById("proposal-dialog").showModal();
}

function activeDeployment(agentId) {
  const deployments = (state.dashboard.package_deployments || []).filter((item) =>
    String(item.deployment?.agent_id) === String(agentId) && item.deployment?.is_active
  );
  return deployments.at(-1);
}

function roleResponsibility(manifest) {
  if (!manifest) return "No active signed role package is deployed. This identity should not receive work.";
  const tasks = (manifest.task_types || []).map(humanize).join(", ");
  const repos = manifest.repository_profile?.repositories || [];
  const scope = repos.length ? ` within ${repos.join(", ")}` : " without repository access";
  return `Responsible for ${tasks || "no executable task types"}${scope}.`;
}

function listOrNone(values) {
  return values?.length ? values.map((item) => escapeHtml(humanize(item))).join(", ") : "None";
}

function yesNo(value) {
  return value ? "Yes" : "No";
}

function bulletList(values, fallback) {
  return values?.length ? `<ul class="detail-list">${values.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : `<p class="muted">${escapeHtml(fallback)}</p>`;
}

function openArtifact(id) {
  const artifact = (state.dashboard?.artifacts || []).find((item) => String(item.id) === String(id))
    || (state.agentDetail?.references?.artifacts || []).find((item) => String(item.id) === String(id))
    || (state.backtestDetail?.artifacts || []).find((item) => String(item.id) === String(id));
  if (!artifact) return;
  openInspector("Evidence", artifact.name, `
    <section class="detail-section"><h3>Provenance</h3><dl class="detail-grid">
      <dt>Type</dt><dd>${statusBadge(artifact.artifact_type)}</dd>
      <dt>Workflow</dt><dd>${escapeHtml(artifact.workflow || "–")}</dd>
      <dt>Version</dt><dd>${escapeHtml(artifact.workflow_version || "–")}</dd>
      <dt>Attempt</dt><dd>${artifact.attempt_number ?? "–"}</dd>
      <dt>Size</dt><dd>${formatBytes(artifact.size_bytes)}</dd>
      <dt>Verification</dt><dd>${escapeHtml(artifact.verification_status || "registered")}</dd>
    </dl></section>
    <section class="detail-section"><h3>Integrity</h3><dl class="detail-grid">
      <dt>SHA-256</dt><dd class="mono">${escapeHtml(artifact.sha256)}</dd>
      <dt>Source commit</dt><dd class="mono">${escapeHtml(artifact.source_commit)}</dd>
      <dt>Location</dt><dd class="mono">${escapeHtml(artifact.location || "Workspace-local")}</dd>
    </dl></section>
  `);
}

function openInspector(kicker, title, body) {
  window.stopLiveInspection?.();
  document.getElementById("inspector-kicker").textContent = kicker;
  document.getElementById("inspector-title").textContent = title;
  document.getElementById("inspector-body").innerHTML = body;
  document.getElementById("inspector").classList.add("open");
  document.getElementById("inspector").setAttribute("aria-hidden", "false");
  document.getElementById("inspector-backdrop").classList.add("open");
}

function closeInspector() {
  window.stopLiveInspection?.();
  document.getElementById("inspector").classList.remove("open");
  document.getElementById("inspector").setAttribute("aria-hidden", "true");
  document.getElementById("inspector-backdrop").classList.remove("open");
}

function openGlobalSearch() {
  const dialog = document.getElementById("search-dialog");
  dialog.showModal();
  const input = document.getElementById("global-search-input");
  input.value = "";
  renderGlobalSearch();
  window.setTimeout(() => input.focus(), 0);
}

function renderGlobalSearch() {
  if (!state.dashboard) return;
  const query = document.getElementById("global-search-input").value.toLowerCase();
  const results = [
    ...(state.dashboard.tasks || []).map((item) => ({ type: "Task", label: item.title, meta: item.task_number, open: () => openTask(item.id) })),
    ...(state.dashboard.agents || []).map((item) => ({ type: "Agent", label: item.display_name || item.slug, meta: item.machine, open: () => openAgent(item.id) })),
    ...(state.dashboard.artifacts || []).map((item) => ({ type: "Evidence", label: item.name, meta: shortHash(item.sha256), open: () => openArtifact(item.id) })),
  ].filter((item) => !query || `${item.label} ${item.meta} ${item.type}`.toLowerCase().includes(query)).slice(0, 12);
  document.getElementById("global-search-results").innerHTML = results.length ? results.map((item, index) => `
    <button class="search-result" data-search-index="${index}"><span class="search-result-type">${item.type}</span><strong>${escapeHtml(item.label)}</strong><span class="mono">${escapeHtml(item.meta)}</span></button>
  `).join("") : empty("No matching entities.");
  document.querySelectorAll("[data-search-index]").forEach((button) => {
    button.addEventListener("click", () => {
      document.getElementById("search-dialog").close();
      results[Number(button.dataset.searchIndex)].open();
    });
  });
}

function setCopilotState(label, busy) {
  const element = document.getElementById("copilot-state");
  element.classList.toggle("busy", busy);
  element.innerHTML = `<span class="state-dot"></span>${escapeHtml(label)}`;
}

function renderResearchWorkspaceStatus() {
  const element = document.getElementById("research-workspace-status");
  if (!element) return;
  const graph = state.atlasSummary || state.graphData || {};
  const domains = state.dashboard?.research_domains || [];
  const blocked = state.dashboard?.blocked_artifacts || {};
  const graphReady = Boolean(graph.projection_version);
  element.innerHTML = `
    <div><span>Projection</span><strong>${escapeHtml(graph.projection_version || (state.graphData ? "Unavailable" : "Not loaded"))}</strong><small>${graphReady ? "Bounded read model" : state.graphData ? "Graph evidence unavailable" : "Open Explore to load"}</small></div>
    <div><span>Visible graph</span><strong>${(graph.nodeCount ?? graph.nodes?.length ?? 0).toLocaleString()} / ${(graph.edgeCount ?? graph.edges?.length ?? 0).toLocaleString()}</strong><small>${escapeHtml(graph.caption || "Nodes / relationships")}</small></div>
    <div><span>Qualified domains</span><strong>${domains.length.toLocaleString()}</strong><small>Authorized research curricula</small></div>
    <div><span>Ingestion attention</span><strong>${Number(blocked.total || 0).toLocaleString()}</strong><small>Blocked or quarantined artifacts</small></div>`;
}

function addResearchContext(item) {
  if (!item?.id) return;
  const normalized = {
    id: String(item.id),
    label: String(item.label || item.object_type || "Canonical evidence"),
    type: String(item.type || item.object_type || "evidence"),
    digest: String(item.digest || item.content_digest || ""),
    source: item.source || null,
  };
  state.researchContext = [normalized, ...state.researchContext.filter((entry) => entry.id !== normalized.id)].slice(0, 8);
  renderResearchContext();
}

function renderResearchContext() {
  const element = document.getElementById("research-context-items");
  if (!element) return;
  const clear = document.getElementById("clear-research-context");
  clear.disabled = state.researchContext.length === 0;
  element.innerHTML = state.researchContext.length ? state.researchContext.map((item) => `
    <span class="research-context-item">
      <button type="button" data-context-open="${escapeHtml(item.id)}"><strong>${escapeHtml(truncate(item.label, 38))}</strong><small>${escapeHtml(humanize(item.type))}${item.digest ? ` · ${escapeHtml(shortHash(item.digest))}` : ""}</small></button>
      <button type="button" class="context-remove" data-context-remove="${escapeHtml(item.id)}" aria-label="Remove ${escapeHtml(item.label)} from working context" title="Remove from context">×</button>
    </span>`).join("") : `<span class="context-empty">Select a citation or graph node to keep it in view.</span>`;
  element.querySelectorAll("[data-context-remove]").forEach((button) => button.addEventListener("click", () => {
    state.researchContext = state.researchContext.filter((item) => item.id !== button.dataset.contextRemove);
    renderResearchContext();
  }));
  element.querySelectorAll("[data-context-open]").forEach((button) => button.addEventListener("click", async () => {
    const item = state.researchContext.find((entry) => entry.id === button.dataset.contextOpen);
    if (item?.source) return openCopilotSource(item.source);
    setResearchMode("explore");
    await queryGraphRoot(item.id);
  }));
}

function appendCopilotQuestion(question) {
  const thread = document.getElementById("copilot-thread");
  thread.querySelector(".copilot-empty")?.remove();
  thread.insertAdjacentHTML("beforeend", `
    <article class="copilot-message founder-message">
      <div class="message-author">Founder</div>
      <p>${escapeHtml(question)}</p>
    </article>
    <article id="copilot-pending" class="copilot-message copilot-message-pending" aria-label="Research Copilot is preparing an answer">
      <div class="message-author">Research Copilot</div>
      <div class="thinking-line"><span></span><span></span><span></span>Retrieving and validating canonical evidence</div>
    </article>
  `);
  thread.scrollTop = thread.scrollHeight;
}

function appendCopilotFailure(message) {
  document.getElementById("copilot-pending")?.remove();
  const thread = document.getElementById("copilot-thread");
  thread.insertAdjacentHTML("beforeend", `
    <article class="copilot-message copilot-failure" role="alert">
      <div class="message-author">Research Copilot</div>
      <p>${escapeHtml(message)}</p>
    </article>
  `);
}

function renderCopilotAnswer(answer) {
  document.getElementById("copilot-pending")?.remove();
  const sourceIndex = new Map((answer.sources || []).map((source, index) => [String(source.object_id), index + 1]));
  const claims = (answer.claims || []).map((claim) => {
    const citations = (claim.citation_object_ids || []).map((id) => {
      const source = (answer.sources || []).find((item) => String(item.object_id) === String(id));
      return `<button class="inline-citation" type="button" data-copilot-source="${escapeHtml(id)}" aria-label="Open citation ${sourceIndex.get(String(id))}">[${sourceIndex.get(String(id))}]</button>`;
    }).join("");
    return `<li><span>${escapeHtml(claim.text)}</span>${citations}<small>${claim.evidence_class === "agent_inference" ? "Agent inference" : "Source evidence"}</small></li>`;
  }).join("");
  const thread = document.getElementById("copilot-thread");
  thread.insertAdjacentHTML("beforeend", `
    <article class="copilot-message assistant-message">
      <div class="answer-header"><div class="message-author">Research Copilot</div>${confidenceBadge(answer.confidence)}</div>
      <p class="copilot-answer">${escapeHtml(answer.answer)}</p>
      ${claims ? `<ol class="answer-claims">${claims}</ol>` : ""}
      ${(answer.limitations || []).length ? `<div class="answer-limitations"><strong>Limits</strong>${answer.limitations.map((item) => `<span>${escapeHtml(item)}</span>`).join("")}</div>` : ""}
      <div class="answer-receipt"><span class="mono">Corpus ${escapeHtml(shortHash(answer.corpus_digest || ""))}</span><span class="mono">Context ${escapeHtml(shortHash(answer.context_pack_digest || ""))}</span><span>${number((answer.retrieval_confidence || 0) * 100)}% retrieval confidence</span></div>
    </article>
  `);
  renderCopilotSources(answer);
  bindCopilotCitations(answer);
  thread.scrollTop = thread.scrollHeight;
}

function confidenceBadge(confidence) {
  const label = confidence === "insufficient_evidence" ? "Insufficient evidence" : humanize(confidence);
  return `<span class="confidence ${escapeHtml(confidence)}">${escapeHtml(label)}</span>`;
}

function renderCopilotSources(answer) {
  const sources = answer.sources || [];
  document.getElementById("copilot-answer-meta").innerHTML = `
    <div class="answer-status-line">${confidenceBadge(answer.confidence)}<span>${sources.length} cited object${sources.length === 1 ? "" : "s"}</span></div>
    <dl><dt>Corpus</dt><dd class="mono">${escapeHtml(shortHash(answer.corpus_digest || ""))}</dd><dt>Context</dt><dd class="mono">${escapeHtml(shortHash(answer.context_pack_digest || ""))}</dd></dl>
  `;
  document.getElementById("copilot-sources").innerHTML = sources.length ? sources.map((source, index) => `
    <button class="copilot-source" type="button" data-copilot-source="${escapeHtml(source.object_id)}">
      <span class="source-number">${index + 1}</span>
      <span><strong>${escapeHtml(humanize(source.object_type))}</strong><small>${escapeHtml((source.excerpt || "").slice(0, 180))}</small><span class="mono">${escapeHtml(shortHash(source.content_digest))}</span></span>
    </button>
  `).join("") : empty("No source met the evidence threshold.");
}

function bindCopilotCitations(answer) {
  document.querySelectorAll("[data-copilot-source]").forEach((button) => {
    button.addEventListener("click", () => {
      const source = (answer.sources || []).find((item) => String(item.object_id) === button.dataset.copilotSource);
      if (source) openCopilotSource(source);
    });
  });
}

function openCopilotSource(source) {
  addResearchContext({ id: source.object_id, label: source.object_type, type: source.object_type, digest: source.content_digest, source });
  const coordinates = source.citation?.coordinates || {};
  openInspector("Canonical citation", humanize(source.object_type), `
    <section class="detail-section"><h3>Evidence</h3><p class="replay-excerpt">${escapeHtml(source.excerpt)}</p></section>
    <section class="detail-section"><h3>Identity</h3><dl class="detail-grid">
      <dt>Object</dt><dd class="mono">${escapeHtml(source.object_id)}</dd>
      <dt>Digest</dt><dd class="mono">${escapeHtml(source.content_digest)}</dd>
      <dt>Page</dt><dd>${escapeHtml(coordinates.page || "Unavailable")}</dd>
      <dt>Lines</dt><dd>${escapeHtml(coordinates.line_start || "–")}–${escapeHtml(coordinates.line_end || "–")}</dd>
      <dt>Access</dt><dd>${statusBadge(source.access_class)}</dd>
    </dl></section>
    <div class="inspector-actions"><button class="secondary replay-citation" type="button" data-replay-object="${escapeHtml(source.object_id)}">Replay exact citation</button><button class="secondary" type="button" data-explore-object="${escapeHtml(source.object_id)}">Explore relationships</button></div>
    <div id="citation-replay-result"></div>
  `);
  document.querySelector("[data-replay-object]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const replay = await request(`/api/research/copilot/citations/${encodeURIComponent(button.dataset.replayObject)}`);
      document.getElementById("citation-replay-result").innerHTML = `<pre class="citation-replay">${escapeHtml(JSON.stringify(replay, null, 2))}</pre>`;
    } catch (error) {
      document.getElementById("citation-replay-result").innerHTML = empty(error.message);
    } finally {
      button.disabled = false;
    }
  });
  document.querySelector("[data-explore-object]").addEventListener("click", async (event) => {
    closeInspector();
    navigate("knowledge");
    setResearchMode("explore");
    await queryGraphRoot(event.currentTarget.dataset.exploreObject);
  });
}

async function loadLibraryCatalog() {
  const container = document.getElementById("library-catalog");
  if (!container) return;
  container.innerHTML = '<p class="stage-empty">Loading the indexed title catalog…</p>';
  try {
    if (state.demo) {
      state.libraryCatalog = {
        canonical: [
          { id: "demo-source-1", title: "Advances in Financial Machine Learning", project: "systematic-research", origin: "Synthetic demo catalog", content_digest: "a68317817f2b39c760f1c4743050ad6a5d5719b51db543c5b0eb9983b4d398c8", kind: "canonical", access_class: "internal" },
          { id: "demo-source-2", title: "Market Microstructure and Trading Strategies", project: "systematic-research", origin: "Synthetic demo catalog", content_digest: "8914a183e66b1aefa292d8f8728e0be1dbef2be0e8d0d8a6f21fc893c97b42aa", kind: "canonical", access_class: "internal" },
        ], private: [], generated_at: new Date().toISOString(), pagination: { offset: 0, limit: 30, total: 2, has_more: false }, counts: { canonical: 2, private: 0 },
      };
    } else {
      const query = document.getElementById("library-filter").value.trim();
      const kind = document.getElementById("library-kind").value;
      const parameters = new URLSearchParams({ kind, offset: String(state.libraryOffset), limit: String(state.libraryLimit) });
      if (query) parameters.set("q", query);
      state.libraryCatalog = await request(`/api/knowledge/catalog?${parameters}`);
    }
    renderLibraryCatalog();
    if (!state.libraryDeepLinkOpened && requestedLibrarySource && ["canonical", "private"].includes(requestedLibraryKind)) {
      state.libraryDeepLinkOpened = true;
      await openLibrarySource(requestedLibraryKind, requestedLibrarySource, { citation: requestedLibraryCitation, updateUrl: false });
    }
  } catch (error) {
    state.libraryCatalog = null;
    container.innerHTML = empty(`Source catalog unavailable: ${error.message}`);
    document.getElementById("library-catalog-count").textContent = "Unavailable";
  }
}

function renderLibraryCatalog() {
  const data = state.libraryCatalog;
  const container = document.getElementById("library-catalog");
  if (!data || !container) return;
  const canonical = (data.canonical || []).map((item) => ({ ...item, catalog_kind: "canonical" }));
  const privateSources = (data.private || []).map((item) => ({ ...item, catalog_kind: "private" }));
  const all = [...canonical, ...privateSources].sort((left, right) => String(left.title).localeCompare(String(right.title)));
  const pagination = data.pagination || { offset: 0, limit: all.length || 1, total: all.length, has_more: false };
  document.getElementById("library-catalog-count").textContent = `${pagination.total} title${pagination.total === 1 ? "" : "s"}`;
  const snapshot = data.generated_at ? `Index refreshed ${relativeTime(data.generated_at)}` : "Index refresh time unavailable";
  const counts = data.counts || { canonical: canonical.length, private: privateSources.length };
  container.innerHTML = all.length ? `<div class="library-catalog-status"><span>${escapeHtml(snapshot)}</span><span>${counts.canonical} canonical · ${counts.private} private</span>${data.canonical_error ? `<span class="catalog-warning">Canonical catalog unavailable: ${escapeHtml(data.canonical_error)}</span>` : ""}</div>${all.map((item) => `<button class="library-source-row" type="button" data-library-id="${escapeHtml(item.id)}" data-library-kind="${item.catalog_kind}">
    <span class="library-source-kind" aria-hidden="true">${item.catalog_kind === "canonical" ? "Research" : "Private"}</span>
    <span class="library-source-title"><strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.project || item.confidentiality || "Private library")} · ${item.catalog_kind === "canonical" ? escapeHtml(item.access_class || "canonical") : "Mac-local index"}</span></span>
    <span class="library-source-meta">${escapeHtml(item.origin || "Source origin unavailable")}<small>${escapeHtml(shortHash(item.content_digest || item.digest || ""))}</small></span>
    <span class="row-open" aria-hidden="true">›</span>
  </button>`).join("")}` : empty(document.getElementById("library-filter").value ? "No titles match this filter." : "No sources have been indexed yet.");
  container.querySelectorAll("[data-library-id]").forEach((button) => {
    button.onclick = () => openLibrarySource(button.dataset.libraryKind, button.dataset.libraryId);
  });
  renderLibraryPagination(pagination);
}

function renderLibraryPagination(pagination) {
  const nav = document.getElementById("library-pagination");
  const first = pagination.total ? pagination.offset + 1 : 0;
  const last = Math.min(pagination.offset + pagination.limit, pagination.total);
  nav.innerHTML = `<button class="secondary" type="button" data-library-page="previous" ${pagination.offset <= 0 ? "disabled" : ""}>← Previous</button><span>${first}–${last} of ${pagination.total}</span><button class="secondary" type="button" data-library-page="next" ${pagination.has_more ? "" : "disabled"}>Next →</button>`;
  nav.querySelectorAll("[data-library-page]").forEach((button) => {
    button.onclick = () => {
      state.libraryOffset = button.dataset.libraryPage === "next" ? pagination.offset + pagination.limit : Math.max(0, pagination.offset - pagination.limit);
      loadLibraryCatalog();
    };
  });
}

function renderSearchResults(results) {
  document.getElementById("search-results").innerHTML = results.length ? results.map((item) => `
    <article class="result"><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.excerpt)}</p><div class="citation">${escapeHtml(item.citation)}</div></article>
  `).join("") : empty("No cited matches.");
}

function renderDemoSearch(query) {
  const q = query.toLowerCase();
  const results = [
    {
      title: "M8 Research Mission Validation",
      excerpt: "The bounded synthetic pilot succeeded on attempt 1 under vm1-research-runner. The finding is explicitly ineligible for production.",
      citation: "docs/m8-validation.md:49-118 · sha256:a6831781…",
    },
    {
      title: "Hermes Swarm Delivery Plan",
      excerpt: "VM1 performs engineering and research execution, VM2 performs production operations, and the Mac is the founder command center.",
      citation: "docs/hermes-swarm-delivery-plan.md:43-68 · sha256:8914a183…",
    },
  ].filter((item) => `${item.title} ${item.excerpt}`.toLowerCase().includes(q));
  renderSearchResults(results);
}

function taskEntityRow(task) {
  return `<button class="entity-row" data-task-id="${task.id}">
    <div class="entity-primary"><strong>${escapeHtml(task.title)}</strong><div class="entity-meta"><span class="mono">${escapeHtml(task.task_number)}</span><span>${relativeTime(task.updated_at)}</span></div></div>
    <div class="entity-side"><span class="risk ${task.risk_level >= 3 ? "high" : ""}">${task.risk_level}</span>${statusBadge(taskDisplayStatus(task))}</div>
  </button>`;
}

function populateSelect(id, values, placeholder) {
  const select = document.getElementById(id);
  const selected = select.value;
  select.innerHTML = `<option value="">${placeholder}</option>${values.map((value) => `<option value="${escapeHtml(value)}">${escapeHtml(humanize(value))}</option>`).join("")}`;
  select.value = selected;
}

function statusBadge(status) {
  const safe = String(status || "unknown").toLowerCase().replace(/[^a-z0-9_-]/g, "");
  return `<span class="status ${safe}">${escapeHtml(humanize(status || "unknown"))}</span>`;
}

function agentStatus(agent) {
  if (agentIsRetired(agent) || agent.enabled === false) return "retired";
  const age = Date.now() - Date.parse(agent.last_heartbeat_at);
  if (!Number.isFinite(age) || age < 0) return "unknown";
  if (age > 300000) return "offline";
  if (age > 90000) return "degraded";
  return agent.presence || "unknown";
}

function taskDisplayStatus(task) {
  if (!["running", "leased"].includes(task.status)) return task.status || "unknown";
  const observation = task.execution_observation || {};
  if (!["running", "awaiting_start"].includes(observation.state)) return observation.state || "unknown";
  const now = Date.now();
  const lease = Date.parse(observation.lease_expires_at);
  const heartbeat = Date.parse(observation.execution_heartbeat_at);
  const observed = Date.parse(observation.observed_at);
  if (![lease, heartbeat, observed].every(Number.isFinite) || heartbeat > now || observed > now) return "unknown";
  if (lease <= now || now - heartbeat > 180000 || now - observed > 180000) return "stalled";
  return observation.state;
}

function campaignDisplayStatus(campaign) {
  if (!["running", "needs_attention"].includes(campaign.status)) return campaign.status || "unknown";
  const observation = campaign.observation || {};
  if (["unknown", "blocked"].includes(observation.state)) return observation.state;
  const age = Date.now() - Date.parse(observation.last_reconciled_at);
  if (!Number.isFinite(age) || age < 0 || age > 120000) return "unknown";
  return campaign.status === "running" ? "active" : "blocked";
}

function number(value) {
  return typeof value === "number" ? value.toFixed(2) : "–";
}

function percent(value) {
  return typeof value === "number" ? `${(value * 100).toFixed(2)}%` : "–";
}

function humanize(value) {
  return String(value ?? "").replaceAll("_", " ").replaceAll("-", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function shortHash(value) {
  return value ? `${String(value).slice(0, 8)}…` : "–";
}

function formatBytes(value) {
  if (!Number.isFinite(Number(value))) return "–";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MiB`;
}

function formatDate(value) {
  if (!value) return "–";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "–";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

function relativeTime(value) {
  if (!value) return "unknown";
  const delta = Date.now() - new Date(value).getTime();
  if (!Number.isFinite(delta)) return "unknown";
  const minutes = Math.max(0, Math.floor(delta / 60000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function empty(message) {
  return `<div class="empty-state">${escapeHtml(message)}</div>`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
}

function truncate(value, length) {
  const text = String(value ?? "");
  return text.length > length ? `${text.slice(0, length - 1)}…` : text;
}

async function request(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch (_) {
    data = {};
  }
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed.");
  return data;
}

async function mutate(url, payload, message) {
  const data = await request(url, { method: "POST", headers: intentHeaders, body: JSON.stringify(payload) });
  toast(message);
  return data;
}

function toast(message) {
  const element = document.getElementById("toast");
  element.textContent = message;
  element.classList.add("show");
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => element.classList.remove("show"), 3200);
}

function showDecisionError(message) {
  const element = document.getElementById("decision-error");
  element.textContent = message;
  element.hidden = !message;
  if (message) toast(message);
}

function setLoading(loading) {
  document.getElementById("refresh").disabled = loading;
  document.getElementById("refresh").setAttribute("aria-busy", String(loading));
}

function renderUnavailable() {
  if (state.dashboard) return;
  document.getElementById("metrics").innerHTML = [
    metric("–", "Active tasks", "Control plane unavailable"),
    metric("–", "Pending decisions", "State not loaded"),
    metric("–", "Online agents", "State not loaded"),
    metric("–", "Verified outcomes", "State not loaded"),
  ].join("");
  document.getElementById("machine-strip").innerHTML = ["VM1", "VM2", "Mac"].map((label) => `<div class="machine-cell"><span class="machine-symbol">${label.slice(0, 2)}</span><div><strong>${label}</strong><small>State unavailable</small></div>${statusBadge("offline")}</div>`).join("");
}

function updateClock() {
  document.getElementById("clock").textContent = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" }).format(new Date());
}

function dashboardFreshness(provenance, now, failed) {
  if (failed) return "unavailable";
  const generated = Date.parse(provenance?.generated_at);
  if (!Number.isFinite(generated) || generated > now) return "unknown";
  const limit = (provenance.freshness_threshold_seconds || 45) * 1000;
  return now - generated >= limit ? "stale" : "current";
}

function sourceHealth(data, now) {
  return Object.entries(data?.provenance?.sources || {}).map(([key, source]) => {
    const expired = Date.parse(source.expires_at) <= now;
    const status = expired ? "stale" : source.freshness || "unknown";
    const venues = data.execution_telemetry?.venues;
    const historical = key === "execution_telemetry" && status === "stale" &&
      Array.isArray(venues) && venues.length > 0 && venues.every(row =>
        row?.environment === "demo" && Date.parse(row.observed_at) + source.freshness_threshold_seconds * 1000 <= now);
    return {key, source, status: historical ? "historical demo" : status};
  });
}

function observationIssues(key, data, seconds, now) {
  const issues = [];
  function check(name, timestamp, signal) {
    const time = Date.parse(timestamp);
    if (Number.isFinite(time) && time <= now && now - time < seconds * 1000) return;
    const reason = !Number.isFinite(time) ? "missing" : time > now ? "future timestamp" : "overdue";
    issues.push([name, signal, reason, timestamp].filter(Boolean).join(" · "));
  }
  if (key === "agents" && Array.isArray(data.agents)) {
    for (const agent of data.agents) {
      if (agent?.is_enabled === false || !["busy","running","executing","idle","degraded"].includes(agent?.status)) continue;
      check(agent.slug, agent.last_heartbeat_at, "heartbeat");
    }
  } else if (key === "fleet_health" && Array.isArray(data.fleet_health?.machines)) {
    for (const machine of data.fleet_health.machines) check(machine?.machine, machine?.last_observed_at, "probe");
  } else if (key === "execution_telemetry" && Array.isArray(data.execution_telemetry?.venues)) {
    for (const row of data.execution_telemetry.venues) check([row?.venue, row?.environment].join(" "), row?.observed_at, "receipt");
  }
  return issues;
}

function streamState(session) {
  if (session.overviewPollingFallback) return "Polling";
  if (session.replayUnavailable) return "Replay unavailable";
  return session.overviewEventSource?.readyState === 1 ? "Stream connected" : "Connecting";
}

function renderSnapshotAge() {
  const element = document.getElementById("snapshot-age");
  if (!element) return;
  const now = Date.now();
  const meta = state.dashboard?.provenance;
  const status = dashboardFreshness(meta, now, state.dashboardRefreshError);
  const age = Math.floor((now - Date.parse(meta?.generated_at)) / 1000);
  const ageLabel = age >= 0 ? " · " + (age < 60 ? age + "s ago" : Math.floor(age / 60) + "m ago") : "";
  const summary = state.demo ? "Demo snapshot" : state.dashboardRefreshError ? "Refresh failed" :
    !state.dashboardFetchedAt ? "Waiting for dashboard" : status === "current" ? "Dashboard updated" :
    status === "stale" ? "Dashboard stale" : "Dashboard time unknown";
  for (const target of [element, document.getElementById("autonomy-snapshot-age")]) {
    if (!target) continue;
    target.textContent = summary + ageLabel;
    target.title = state.dashboardRefreshError || meta?.generated_at || "";
    target.classList.toggle("snapshot-stale", status === "stale" || status === "unavailable");
    target.classList.toggle("snapshot-unknown", status === "unknown");
  }
}

function renderSourceDetails() {
  const panel = document.getElementById("source-details");
  if (!panel || !document.getElementById("inspector").classList.contains("open")) return;
  const now = Date.now();
  const data = state.dashboard;
  const rows = sourceHealth(data, now);
  const summary = [document.getElementById("snapshot-age").textContent, streamState(state),
    state.replayUnavailable === false ? "Replay available" : null].filter(Boolean).join(" · ");
  const content = '<p class="muted">' + escapeHtml(summary) + '</p>' + rows.map(({key,source,status}) => {
    const issues = observationIssues(key, data, source.freshness_threshold_seconds, now);
    const lines = issues.length ? issues : [source.source_timestamp, source.reason && humanize(source.reason)];
    if (status === "historical demo") lines.unshift("No live venue observation");
    return `<section class="detail-section"><h3>${escapeHtml(humanize(key))} · ${escapeHtml(status)}</h3>
      ${lines.filter(Boolean).map(line => `<p>${escapeHtml(line)}</p>`).join("")}</section>`;
  }).join("");
  if (panel.innerHTML !== content) panel.innerHTML = content;
}

function renderConnectionStatus() {
  const now = Date.now();
  const rows = sourceHealth(state.dashboard, now);
  const issues = rows.filter(row => !["current","historical demo"].includes(row.status)).length;
  const historical = rows.some(row => row.status === "historical demo");
  const status = dashboardFreshness(state.dashboard?.provenance, now, state.dashboardRefreshError);
  const stream = streamState(state);
  const summary = !rows.length ? "Sources unknown" : issues ? `${issues} degraded` : historical ? "Demo history" : "Sources current";
  const label = document.getElementById("health");
  const prefix = status === "current" ? stream : status === "unavailable" ? "Refresh failed" : "Dashboard " + status;
  label.textContent = state.demo ? "Demo isolated" : prefix + " · " + summary;
  label.parentElement.setAttribute("aria-label", "Inspect source health. " + label.textContent);
  document.getElementById("health-dot").classList.toggle("ok",
    !state.demo && status === "current" && stream === "Stream connected" && rows.length > 0 && !issues && !historical);
  renderSourceDetails();
}

document.getElementById("source-health").addEventListener("click", () => {
  openInspector("Mission Control", "Source health", '<div id="source-details"></div>');
  renderSourceDetails();
  document.getElementById("close-inspector").focus();
});

updateClock();
window.setInterval(updateClock, 30000);
window.setInterval(() => {
  if (state.dashboard && !state.dashboardLoading) renderConnectionStatus();
  renderSnapshotAge();
}, 1000);
window.setInterval(() => {
  if (!state.demo && document.visibilityState === "visible" &&
      (state.overviewPollingFallback || state.replayUnavailable ||
       dashboardFreshness(state.dashboard?.provenance, Date.now(), state.dashboardRefreshError) !== "current")) {
    loadDashboard({ silent: true, incremental: true });
  }
}, 15000);
window.setInterval(() => {
  if (!state.demo && state.activeView === "work") loadConversations();
}, 10000);
window.setInterval(() => {
  if (state.activeView === "approvals" && !document.hidden && !inboxPending && !document.querySelector("dialog[open]")) void refreshResearchInbox();
  if (!state.demo && state.activeView === "research") loadBacktests();
  if (!state.demo && state.activeView === "research") window.loadCandidateBlockers?.();
}, 15000);
document.addEventListener("visibilitychange", () => {
  if (state.demo) return;
  if (document.visibilityState === "visible") {
    state.overviewPollingFallback = true;
    startOverviewEvents();
    loadConversationWorkEvents();
    loadDashboard({ silent: true });
  } else {
    stopOverviewEvents();
    stopWorkStream();
  }
});

// Start independent reads together. Consume this response only on the initial
// Work navigation. Subsequent refreshes always ask the server for current data.
let initialThreads = state.activeView === "work" && !state.demo
  ? request("/api/conversations").catch(() => null)
  : null;
loadDashboard().finally(() => { initialThreads = null; });
