(() => {
  const desk = document.getElementById("research-desk");
  const $ = selector => desk.querySelector(selector);
  const standalone = desk.hasAttribute("data-offline");
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#039;"})[c]);
  const label = value => String(value ?? "").replaceAll("_", " ").replace(/\b\w/g,c=>c.toUpperCase());
  const modes = {
    autonomous: "Automatic dispatch and recovery within existing authority.",
    assisted: "Automatic dispatch and recovery, with founder alerts for observed blockers and long waits.",
    guided: "Hold each new task plan. Retries of a released plan may proceed automatically.",
    direct: "Hold every queued attempt, including retries, until individually released."
  };
  const options = names => names.map(name => `<option value="${esc(name)}">${esc(label(name))}</option>`).join("");
  let generation = 0;
  const header = title => `<div class="dialog-heading"><div><p class="section-kicker">Research desk</p><h2 id="desk-title">${title}</h2></div>
    <button class="icon-button close" type="button" aria-label="Close" id="desk-close">×</button></div>`;
  function open(title, body) {
    if (!standalone && state.demo) return toast("Unavailable in demonstration mode.");
    generation++;
    desk.innerHTML = header(title) + body + '<p role="status" id="desk-status"></p>';
    $("#desk-close").onclick = () => desk.close();
    desk.showModal();
  }
  desk.onclose = () => { generation++; };
  if (!standalone) document.getElementById("research-modes").onclick = () => {
    if (state.demo) return toast("Unavailable in demonstration mode.");
    const list = [...(state.dashboard?.alpha_campaigns || [])];
    const rank = c => ["running", "needs_attention", "awaiting_activation"].includes(c.status) ? 0 : 1;
    list.sort((a,b) => rank(a)-rank(b));
    open("Research modes", `<label>Campaign<select id="desk-campaign">${list.map(c =>
      `<option value="${esc(c.id)}">${esc(c.campaign_key)} · ${esc(c.version)}</option>`).join("")}</select></label>
      <div id="desk-content"></div>`);
    if (!list.length) { $("#desk-content").textContent = "No campaigns in the current snapshot."; return; }
    $("#desk-campaign").onchange = load;
    load();
  };
  async function load() {
    const ticket = ++generation;
    const id = $("#desk-campaign").value;
    const base = "/api/research/campaigns/" + encodeURIComponent(id);
    const content = $("#desk-content");
    content.textContent = "Reading campaign…";
    $("#desk-status").textContent = "";
    let data;
    try {
      data = await request(base + "/operation", {cache:"no-store"});
      if (!data.mode || !data.tasks) throw new Error("Controls unavailable.");
    } catch (error) {
      content.textContent = error.message;
      return;
    }
    if (ticket !== generation) return;
    const {mode, tasks, sources, reports} = data;
    content.innerHTML = `<div class="desk-line"><strong>${esc(humanize(data.status))} · ${esc(humanize(data.next_action))}</strong>
      <button class="text-button" id="desk-refresh">Refresh</button></div>
      <div class="desk-modes" role="group" aria-label="Campaign dispatch mode">${Object.keys(modes).map(m =>
        `<button data-mode="${m}" title="${modes[m]}" aria-pressed="${mode===m}" ${data.editable ? "" : "disabled"}>${humanize(m)}</button>`).join("")}</div>
      <p>${modes[mode]}</p><small>Campaign-bound tasks only. Active leases finish. Approvals and deadlines still apply.</small>
      <h3>Dispatch · ${tasks.length}</h3>
      ${tasks.map((t,i) => `<div class="desk-line"><div><strong>${esc(t.task_number)} · ${esc(humanize(t.task_type))}</strong>
        <p>${esc(t.issue || humanize(t.status))} · ${esc(t.id)}</p></div>
        ${t.held && data.editable ? `<button class="command" data-step="${i}">Release ${mode==="direct"?"attempt":"plan"}</button>`:""}</div>`).join("") || "No open campaign tasks."}
      <h3>Correction history · operator reports</h3>
      ${reports.map(r => `<details><summary>${r.campaign_id===id?"This campaign":"Similar task"} · ${esc(humanize(r.stage))} · ${esc(r.reason)}</summary>
        <p>${esc(r.change)}</p><small>${esc(r.task_id)} · ${esc(r.regression_test || "No test recorded")} · Unverified</small>
        <p>${esc(r.before_digest)} → ${esc(r.after_digest)}</p></details>`).join("") || "No matching reports."}
      ${sources.length ? `<details><summary>Record a correction</summary><form id="desk-report">
        <label>Frozen question<select name="candidate">${sources.map((s,i)=>`<option value="${i}">${esc(s.question)}</option>`).join("")}</select></label>
        <label>Task UUID<input name="task_id" required list="desk-ids"><datalist id="desk-ids">${tasks.map(t=>`<option value="${esc(t.id)}">${esc(t.task_number)}</option>`).join("")}</datalist></label>
        <div class="form-grid"><label>Stage<select name="stage">${options(["discovery","representation","method","engineering","review","execution","publication","memory"])}</select></label>
        <label>Correction<select name="kind">${options(["clarification","scientific_correction","implementation_repair","infrastructure_recovery","manual_reconciliation"])}</select></label></div>
        <label>Observed failure<textarea name="reason" required minlength="10" maxlength="1000"></textarea></label>
        <label>Change and when it applies<textarea name="change" required minlength="10" maxlength="1000"></textarea></label>
        ${["before","after","test_receipt"].map(k=>`<label>${humanize(k)} · SHA-256<input name="${k}_digest" required pattern="[a-f0-9]{64}"></label>`).join("")}
        <label>Regression test identifier<input name="regression_test" required minlength="3" maxlength="300"></label>
        <label>Future discovery reminder<select name="discovery_check"><option value="">Report only</option>${options(["verify_field_availability","check_point_in_time_alignment","justify_numerical_choices","define_replay_and_rounding","check_support_and_partition_lengths","specify_rival_and_discriminator"])}</select></label>
        <label>Operator time (seconds)<input name="operator_seconds" type="number" min="1" required></label>
        <p>Reported evidence only. No task is modified or restarted.</p><button class="command">Save report</button></form></details>`:""}`;
    $("#desk-refresh").onclick = load;
    async function save(path, payload) {
      if (state.demo || ticket !== generation) return;
      const controls = desk.querySelectorAll("button:not(:disabled),select:not(:disabled)");
      controls.forEach(b => b.disabled=true);
      try {
        await mutate(base+path,payload,"Recorded.");
        if (ticket === generation) await load();
      } catch(error) {
        if (ticket === generation) $("#desk-status").textContent=error.message;
      } finally { controls.forEach(b => b.disabled=false); }
    }
    const expected = {expected_campaign_digest:data.campaign_digest,expected_revision:data.revision};
    desk.querySelectorAll("[data-mode]").forEach(b => b.onclick=()=>{
      const next = b.dataset.mode;
      if (next !== mode && confirm(modes[next]+" Previous releases reset. Apply to this campaign?"))
        save("/operation",{...expected,mode:next});
    });
    desk.querySelectorAll("[data-step]").forEach(b => b.onclick=()=>{
      const t = tasks[b.dataset.step];
      if (confirm("Release "+t.task_number+" subject to existing gates?"))
        save("/operation",{...expected,mode,task_id:t.id,plan_digest:t.plan_digest,attempt_count:t.attempt_count});
    });
    const form = $("#desk-report");
    if (form) {
      const intervention_id = crypto.randomUUID();
      form.onsubmit = e => {
        e.preventDefault();
        const {candidate,...fields}=Object.fromEntries(new FormData(form));
        if (!fields.discovery_check) delete fields.discovery_check;
        const {source_candidate_id,source_candidate_digest}=sources[candidate];
        save("/interventions",{...fields,operator_seconds:Number(fields.operator_seconds),intervention_id,
          expected_campaign_digest:data.campaign_digest,source_candidate_id,source_candidate_digest});
      };
    }
  }

  document.getElementById("research-assessment").onclick = () => {
    if (!standalone && state.demo) return toast("Unavailable in demonstration mode.");
    open("Blind review", '<label>Local masked question packet or retrieval comparison (JSON)<input type="file" accept=".json" id="desk-file"></label><div id="desk-review"></div>');
    $("#desk-file").onchange = async e => {
      const target = $("#desk-review");
      target.replaceChildren();
      try {
        const file = e.target.files[0];
        if (!file || file.size > 5000000) throw Error();
        const {packet,packet_digest,summary,fixture} = JSON.parse(await file.text());
        if (summary?.all?.ranked_pool) {
          target.innerHTML = `<h3>Known-anchor recall · top 20</h3>`+["direct","paraphrase","all"].map(key=>{
            const row = summary[key], alt = row.ranked_pool;
            const pct = n => (100*n).toFixed(1)+"%";
            return `<div class="desk-line"><strong>${label(key)} · ${Number(row.count)}</strong><span>${pct(row.recall20)} → ${pct(row.recall20+alt.deltas.recall20)} · median Δ ${Number(alt.median_ms_delta).toFixed(1)} ms</span></div>`;
          }).join("")+`<p>Baseline → ranked pool · fixture ${esc(fixture)}</p>`;
          return;
        }
        if(packet.version!=="daily-questions-dev-v1" || !packet.cards.length || packet.cards.length>500 ||
          !/^[a-f0-9]{64}$/.test(packet_digest) || packet.criteria.join()!=="falsifiability,observable_inputs,mechanism,rival,discriminator") throw Error();
        target.innerHTML = '<form>'+packet.cards.map((card,i)=>`<fieldset><legend>${i+1}. ${esc(card.question)}</legend>
          ${packet.criteria.map(key=>`<label>${label(key)}<select required name="${key}"><option value="">Not rated</option>${options(["yes","no","unclear"])}</select></label>`).join("")}
          <label>Rationale<textarea name="reason" required></textarea></label></fieldset>`).join("")+'<button class="command">Download judgments</button></form>';
        target.querySelector("form").onsubmit = ev => {
          ev.preventDefault();
          const reviews = [...target.querySelectorAll("fieldset")].map((row,i)=>({id:packet.cards[i].id,
            ratings:Object.fromEntries(packet.criteria.map(k=>[k,row.elements[k].value])),reason:row.elements.reason.value.trim()}));
          if (reviews.some(r=>!r.reason)) { $("#desk-status").textContent="Each card needs a rationale."; return; }
          const link = document.createElement("a");
          link.href=URL.createObjectURL(new Blob([JSON.stringify({packet_digest,reviews})],{type:"application/json"}));
          link.download="judgments.json"; link.click();
          setTimeout(()=>URL.revokeObjectURL(link.href),1000);
        };
      } catch { target.textContent="Invalid or unsupported local review packet."; }
    };
  };
  if (standalone) document.getElementById("research-assessment").click();
})();
