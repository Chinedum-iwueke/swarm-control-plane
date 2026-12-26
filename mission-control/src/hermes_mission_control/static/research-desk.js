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
  if (!standalone) {
    document.getElementById("find-campaign").onclick = async () => {
      if (state.demo) return toast("Campaigns are unavailable in demonstration mode.");
      open("Find a campaign", `<label>Search open campaigns<input id="desk-search" type="search" placeholder="Campaign key, UUID, phase or status"></label>
        <div id="desk-results">Loading campaigns…</div>`);
      const ticket = generation;
      const search = $("#desk-search");
      const results = $("#desk-results");
      search.focus();
      try {
        const campaigns = await request("/api/conversations/campaigns/open", {cache:"no-store"});
        if (ticket !== generation) return;
        search.oninput = () => {
          const query = search.value.trim().toLowerCase();
          const matches = campaigns.filter(c =>
            [c.id, c.campaign_key, c.status, c.phase, c.next_action].some(v =>
              String(v).replaceAll("_", " ").toLowerCase().includes(query.replaceAll("_", " "))));
          results.innerHTML = matches.map((c,i) =>
            `<button class="campaign-result" data-result="${i}"><strong>${esc(c.campaign_key)} · ${esc(c.version)}</strong>
              <span>${esc(label(c.status))} · ${esc(label(c.phase))} · ${esc(label(c.next_action))}</span>
              <small>${esc(c.id)}</small></button>`).join("") || "No matching open campaigns.";
          results.querySelectorAll("[data-result]").forEach(button => button.onclick = () => {
            const campaign = matches[Number(button.dataset.result)];
            desk.close();
            const existing = state.conversations.find(thread =>
              thread.messages?.[0]?.detail?.campaign?.id === campaign.id &&
              !["archived","stopped","finished"].includes(thread.status));
            selectThread(existing?.id || null, existing ? null : campaign);
          });
        };
        search.oninput();
      } catch (error) { results.textContent = error.message; }
    };
    document.getElementById("thread-controls").onclick = () => {
      const ref = threadCampaign();
      if (!ref || state.demo) return;
      open("Campaign controls", `<select id="desk-campaign" hidden><option value="${esc(ref.id)}"></option></select>
        <strong>${esc(ref.campaign_key || ref.id)}</strong><p>${esc(ref.id)}</p><div id="desk-content"></div>`);
      $("#desk-campaign").dataset.digest = ref.campaign_digest;
      load();
    };
  }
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
    const expectedDigest = $("#desk-campaign").dataset.digest;
    if (expectedDigest && expectedDigest !== data.campaign_digest) {
      content.textContent = "Campaign identity changed. Refresh the campaign list.";
      return;
    }
    const {mode, tasks, sources, reports} = data;
    content.innerHTML = `<div class="desk-line"><strong>${esc(humanize(data.status))} · ${esc(humanize(data.next_action))}</strong>
      ${standalone ? "" : `<button type="button" class="secondary" data-live-campaign="${esc(id)}" data-live-digest="${esc(data.campaign_digest)}">Inspect live</button>`}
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

  function reviewEvidence(target, packet, packet_digest) {
    if (!standalone || !/^[a-f0-9]{64}$/.test(packet_digest) ||
        !packet.cards.length || packet.cards.length > 100) throw Error();
    const cards = packet.cards;
    const rows = cards.map(c => ({id:c.id, ratings:{relevance:""}, reason:""}));
    function show(i) {
      const card = cards[i], row = rows[i];
      const selected = () => rows.filter((r,j) =>
        cards[j].question === card.question && r.ratings.relevance === "select").length;
      target.innerHTML = `<form><h3>Passage ${i+1} of ${cards.length} · ${esc(card.id)}</h3>
        <strong>${esc(card.question)}</strong>
        <p class="desk-passage" tabindex="0">${esc(card.passage)}</p>
        <label>Usefulness for a testable hypothesis<select required>
          <option value="">Not rated</option><option value="select">Select for hypothesis design</option>
          <option value="relevant">Relevant, not selected</option>
          <option value="unrelated">Unrelated</option><option value="unclear">Unclear</option>
        </select></label>
        <label>Scientific rationale (required for selections)<textarea></textarea></label>
        <p class="selection"></p><div class="desk-line">
          <button type="button" class="text-button" ${i===0?"disabled":""}>Previous</button>
          <button class="command">${i===cards.length-1?"Download judgments":"Next"}</button>
        </div></form>`;
      const form = target.querySelector("form"), select = form.querySelector("select"), note = form.querySelector("textarea");
      select.value = row.ratings.relevance;
      note.value = row.reason;
      function sync() {
        row.ratings.relevance = select.value;
        row.reason = note.value.trim();
        form.querySelector(".selection").textContent = selected()+" / 3 selected for this question";
        select.setCustomValidity(selected()>3 ? "Select at most three per question." : "");
        note.setCustomValidity(select.value==="select" && !row.reason ? "Explain why this passage helps." : "");
      }
      sync();
      form.oninput = sync;
      form.querySelector("button").onclick = () => show(i-1);
      form.onsubmit = e => {
        e.preventDefault();
        if (i+1 < cards.length) return show(i+1);
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([JSON.stringify({packet_digest,reviews:rows})],{type:"application/json"}));
        link.download="evidence-judgments.json";
        link.click();
        setTimeout(()=>URL.revokeObjectURL(link.href),1000);
      };
      desk.scrollTop = 0;
    }
    show(0);
  }

  document.getElementById("research-assessment").onclick = () => {
    if (!standalone && state.demo) return toast("Unavailable in demonstration mode.");
    open("Blind review", '<label>Local review packet or retrieval comparison (JSON)<input type="file" accept=".json" id="desk-file"></label><div id="desk-review"></div>');
    $("#desk-file").onchange = async e => {
      const target = $("#desk-review");
      target.replaceChildren();
      try {
        const file = e.target.files[0];
        if (!file || file.size > 5000000) throw Error();
        const {packet,packet_digest,summary,fixture,diagnostic_only,statement_timeout_seconds,semantic_index,cross_encoder} = JSON.parse(await file.text());
        if (packet?.version==="discovery-evidence-dev-v1") return reviewEvidence(target,packet,packet_digest);
        if (summary?.all?.ranked_pool || summary?.all?.semantic_pool) {
          const variant = summary.all.semantic_pool ? "semantic_pool" : "ranked_pool";
          const notice = diagnostic_only ? `<p><strong>Diagnostic only · ${Number(statement_timeout_seconds)} s statement limit</strong></p>` : "";
          if (summary.all.reranked && semantic_index && cross_encoder) {
            const score = (row, arm) => {
              const recall = row.recall20 + (arm?.deltas.recall20 ?? 0);
              return `<td>${(100 * recall).toFixed(1)}%<br><small>${Math.round(arm?.median_ms ?? row.median_ms)} ms</small></td>`;
            };
            target.innerHTML = notice + `<h3>Known-anchor recall · top 20</h3>
              <table class="desk-comparison"><thead><tr><th>Queries</th><th>Baseline</th><th>Hybrid + semantic</th><th>Reranked</th></tr></thead>
              <tbody>${["direct","paraphrase","all"].map(key => {
                const row = summary[key];
                return `<tr><th scope="row">${label(key)} (${Number(row.count)})</th>${score(row)}${score(row,row.semantic_pool)}${score(row,row.reranked)}</tr>`;
              }).join("")}</tbody></table>
              <p>Median query latency · ${Number(statement_timeout_seconds)} s statement limit</p>
              <p>Encoder: ${esc(semantic_index.model)}<br>Reranker: ${esc(cross_encoder.model)}</p>
              <small>Fixture ${esc(fixture)}</small>`;
            return;
          }
          target.innerHTML = notice + `<h3>Known-anchor recall · top 20</h3>`+["direct","paraphrase","all"].map(key=>{
            const row = summary[key], alt = row[variant];
            const pct = n => (100*n).toFixed(1)+"%";
            return `<div class="desk-line"><strong>${label(key)} · ${Number(row.count)}</strong><span>${pct(row.recall20)} → ${pct(row.recall20+alt.deltas.recall20)} · median Δ ${Number(alt.median_ms_delta).toFixed(1)} ms</span></div>`;
          }).join("")+`<p>Baseline → ${variant === "semantic_pool" ? "hybrid + semantic" : "ranked pool"} · fixture ${esc(fixture)}</p>`;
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
