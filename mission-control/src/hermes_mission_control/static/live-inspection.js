// The stream is a wake-up signal. Only a fresh, exact read can change the inspector.
(() => {
  let session;
  const esc = value => escapeHtml(String(value ?? "Unknown"));
  const label = value => value ? humanize(value) : "Unknown";
  const stamp = value => value ? new Date(value).toLocaleString() : "None recorded";
  const field = (key, value) => `<dt>${esc(key)}</dt><dd style="overflow-wrap:anywhere">${esc(value)}</dd>`;
  const block = (title, fields) => `<section class="detail-section"><h3>${esc(title)}</h3><dl class="detail-grid">${fields}</dl></section>`;
  const button = (action, text) => `<button type="button" class="secondary" data-inspect="${esc(action)}">${esc(text)}</button>`;

  function render({campaign:c, task:t}, query) {
    let html = "";
    if (c) {
      const o = c.observation;
      html += block(c.key, field("Campaign", c.id) + field("Digest", c.digest) +
        field("Operator mode", label(c.mode)) + field("Recorded state", label(o.recorded_status)) +
        field("Phase", label(o.phase)) + field("Next action", label(o.next_action)) +
        field("Reconciliation", label(o.reason)) + field("Campaign heartbeat", stamp(o.last_reconciled_at) + " · " + o.freshness) +
        field("Recorded totals", c.hypotheses + " hypotheses · " + c.trials + " trials"));
      html += `<section class="detail-section"><h3>Campaign tasks</h3>
        <select aria-label="Inspect campaign task" id="inspection-task" style="max-width:100%">
        <option value="" ${!query.task_id ? "selected" : ""}>Follow active or newest task</option>
        ${c.tasks.map(row => `<option value="${esc(row.id)}" ${row.id === query.task_id ? "selected" : ""}>${esc(row.number)} · ${esc(label(row.status))}</option>`).join("")}
        ${query.task_id && !c.tasks.some(row=>row.id===query.task_id) ? `<option selected value="${esc(t.id)}">${esc(t.number)} · pinned</option>` : ""}
        </select> ${c.offset ? button("prev","Previous tasks") : ""} ${c.more ? button("next","More tasks") : ""}</section>`;
    }
    if (!t) return html + '<p>No bound task on this page.</p>';
    const o = t.observation;
    html += block(t.number, field("Task", t.id) + field("Plan digest", t.plan_digest) +
      field("Type", label(t.type)) + field("Attempt", t.attempt ? t.attempt + " of " + t.max_attempts : "No attempt yet") +
      field("Lifecycle", o ? label(o.recorded_status) : "Historical attempt") +
      field("Execution", o ? label(o.state) + " · " + label(o.reason) : "See attempt events") +
      field("Worker", t.worker ? t.worker.slug + " · " + t.worker.machine : t.worker_conflict ? "Conflicting evidence" : "Unassigned or unknown") +
      (t.worker ? field("Worker ID", t.worker.id) : "") +
      field("Execution heartbeat", stamp(o?.execution_heartbeat_at || t.heartbeat)) +
      (o ? field("Lease expires", stamp(o.lease_expires_at)) : ""));
    html += (t.attempt > 1 ? button("older","Previous attempt") : "") +
      (t.attempt < t.latest_attempt ? button("newer","Next attempt") : "") +
      (query.attempt != null ? button("latest","Follow latest attempt") : "") + button("task","Task details");
    html += block("Measured progress", t.measurements.map(sample =>
      field(stamp(sample.at),Object.entries(sample.values).map(([k,v])=>label(k)+" "+v).join(" · "))).join("") ||
      field("Work counters","None reported in recent heartbeats. Heartbeats only show contact."));
    const n = t.native;
    if (n) {
      html += block("Native completion", n.receipt ? field("Receipt",n.receipt.digest) + field("Completion event",n.event_id) +
        field("Attempt key",n.attempt_key || "Unavailable") + field("Campaign attempt",n.registered?.id || "No matching registration") +
        (n.registered ? field("Attempt digest",n.registered.digest) + field("Registered outcome",label(n.registered.outcome)) : "") +
        n.evidence.map(d=>field("Evidence digest",d)).join("") : field("Receipt","No matching native completion receipt for this attempt"));
      html += block("Scientific evaluation", n.receipt ? field("Reported outcome",label(n.outcome)) + field("Trials",n.trials) +
        Object.entries(n.gates).map(([k,v])=>field(label(k),label(v))).join("") : field("Result","Unverified"));
    }
    return html + block("Recent attempt events", t.events.map(e=>field(stamp(e.at),label(e.type)+" · #"+e.id)).join("") || field("Events","None recorded"));
  }

  function stop() {
    if (!session) return;
    clearTimeout(session.timer);
    clearTimeout(session.expiry);
    session.controller?.abort();
    session = null;
  }
  window.stopLiveInspection = stop;

  async function refresh(s) {
    if (s !== session || document.hidden || s.busy) return;
    clearTimeout(s.timer);
    s.busy = true;
    s.controller = new AbortController();
    const timeout = setTimeout(()=>s.controller.abort(), 10000);
    try {
      const data = await request("/api/research/inspection?" + new URLSearchParams(s.query),
        {cache:"no-store",signal:s.controller.signal});
      if (s !== session) return;
      const {campaign:c, task:t} = data;
      const age = Date.now() - Date.parse(data.observed_at);
      if (!Number.isFinite(age) || age < -5000 || age > 15000 ||
          (s.digest && s.digest !== c?.digest) || (s.query.campaign_id && s.query.campaign_id !== c?.id) ||
          (s.query.task_id && s.query.task_id !== t?.id) || (s.query.attempt != null && s.query.attempt !== t?.attempt))
        throw Error("Stale or mismatched inspection");
      if (c) { s.query.campaign_id = c.id; s.digest = c.digest; }
      s.data = data;
      const content = render(data,s.query);
      if (content !== s.html) {
        s.content.innerHTML = content;
        s.html = content;
      }
      s.content.hidden = false;
      s.status.textContent = "Live read · " + stamp(data.observed_at);
      clearTimeout(s.expiry);
      s.expiry = setTimeout(()=>{
        if (session !== s) return;
        s.content.hidden = true;
        s.status.textContent = "Reading expired · refreshing";
      }, 15000 - Math.max(age, 0));
    } catch {
      if (session !== s) return;
      s.status.textContent = "Inspection unavailable or stale · retrying";
      s.content.hidden = true;
    } finally {
      clearTimeout(timeout);
      s.busy = false;
      if (s === session && !document.hidden) s.timer=setTimeout(()=>refresh(s),4000);
    }
  }

  function start(query,digest) {
    stop();
    const status=document.getElementById("inspection-status");
    const content=document.getElementById("inspection-content");
    status.textContent="Reading execution evidence…";
    content.innerHTML="";
    session={query,digest,status,content};
    refresh(session);
  }
  document.addEventListener("click", event=>{
    const target=event.target.closest("[data-live-campaign],[data-live-task],[data-inspect]");
    if (!target) return;
    if (state.demo) return toast("Live inspection requires a connected control plane.");
    const {liveCampaign,liveTask,liveDigest,inspect}=target.dataset;
    if (!inspect) {
      target.closest("dialog")?.close();
      openInspector("Research","Live inspection",'<p id="inspection-status" role="status"></p><div id="inspection-content"></div>');
      start(liveCampaign ? {campaign_id:liveCampaign} : {task_id:liveTask},liveDigest);
      return;
    }
    if (!session?.data) return;
    const {query,digest,data:{task,campaign}}=session;
    if (inspect==="task") return openTask(task.id);
    if (inspect==="next" || inspect==="prev")
      return start({campaign_id:campaign.id,offset:campaign.offset+(inspect==="next"?25:-25)},digest);
    const next={...query,task_id:task.id};
    if (inspect==="latest") delete next.attempt;
    else next.attempt=task.attempt+(inspect==="older"?-1:1);
    start(next,digest);
  });
  document.addEventListener("change",event=>{
    if (event.target.id!=="inspection-task" || !session) return;
    const {campaign_id,offset}=session.query;
    const next={campaign_id,offset:offset || 0};
    if (event.target.value) next.task_id=event.target.value;
    start(next,session.digest);
  });
  document.addEventListener("visibilitychange",()=>{
    if (!session) return;
    if (document.hidden) {
      session.controller?.abort();
      session.content.hidden=true;
      session.status.textContent="Paused";
    } else refresh(session);
  });
  document.addEventListener("institution.transport",event=>{
    if (session && ["connected","reset"].includes(event.detail)) refresh(session);
  });
})();
