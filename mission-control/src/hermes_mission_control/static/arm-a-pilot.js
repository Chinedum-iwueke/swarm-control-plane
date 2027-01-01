// A selection is always a UUID. A command is bound to the displayed mandate and revision.
(() => {
  const root = document.getElementById("paper-pilot");
  if (!root) return;
  // Keep the stop controls in the shell. Mount the roster and review panels around them.
  root.querySelector("[data-pilot=stop]").parentElement.insertAdjacentHTML("beforebegin", `
    <details id="paper-storage">
      <summary>Evidence storage · <span id="paper-space">Waiting for telemetry</span></summary>
      <div id="paper-volumes"></div>
      <p class="heading-context">The 30-day estimate uses recent writes. It excludes private ledgers and other services. Decisions pause under storage pressure. Protection stays active.</p>
    </details>
    <details id="paper-market">
      <summary>Perpetual market coverage and history</summary>
      <button type="button" class="secondary" id="paper-read-market">Read latest signed snapshot</button>
      <label>Filter symbol <input id="paper-filter-market" type="search" maxlength="80"></label>
      <p id="paper-market-status" role="status">Snapshot only. Subscription does not authorize trading.</p>
      <div class="paper-scroll" style="max-height:22rem" id="paper-market-rows"></div>
    </details>
    <div class="paper-scroll"><table class="paper-fleet">
      <thead><tr><th>Agent</th><th>State</th><th>Position</th><th>Net USDT</th><th>Fees</th><th>Vetoes</th><th>Reviews</th></tr></thead>
      <tbody id="paper-roster"></tbody>
    </table></div>
    <div class="paper-toolbar">
      <button class="secondary" data-group="start" type="button" disabled>Start eligible</button>
      <button class="secondary" data-group="pause" type="button" disabled>Pause running</button>
      <button class="secondary" data-group="drain" type="button" disabled>Drain all</button>
    </div>
    <p class="heading-context">Separate virtual accounts. Concurrent observations may share market conditions.</p>
    <details id="paper-campaign"><summary>Matched 30-day study · readiness and results</summary>
      <button type="button" id="paper-readiness">Check six slots</button>
      <div id="paper-matched"></div></details>
    <p id="paper-state" role="status">Connecting to VM2…</p>
    <div class="metric-row" id="paper-health"></div>
    <p id="paper-account"></p>
    <section id="paper-activity" aria-label="Decision activity"></section>
  `);
  document.getElementById("paper-message").insertAdjacentHTML("beforebegin", `
    <p class="heading-context">Pause blocks new decisions. Protection stays active. Drain requests a protective exit and retires this mandate. Emergency Stop locks this mandate and requests a protective exit on fresh depth.</p>
    <p id="paper-details"></p>
    <details id="paper-config">
      <summary>Configure objective</summary>
      <label>Objective<textarea id="paper-objective" maxlength="1000" rows="3"></textarea></label>
      <fieldset id="paper-control-builder" hidden>
        <legend>Slot five · fixed virtual endowment</legend>
        <p>Use the Architect baseline’s clock, venue and model budget. This agent chooses its own allocation and risk plan. No top-ups, critic or Architect advice.</p>
        <label>Baseline mandate digest<input id="paper-template" maxlength="64"></label>
        <label>New portfolio UUID<input id="paper-portfolio" maxlength="36"></label>
        <label>Agent competency digest<input id="paper-exam" maxlength="64"></label>
        <button id="paper-build" class="secondary" type="button">Build self-managed draft</button>
      </fieldset>
      <label>Mandate settings · JSON<textarea id="paper-terms" rows="9" spellcheck="false"></textarea></label>
      <fieldset id="paper-margin">
        <legend>Portfolio · cross margin</legend>
        <div class="paper-toolbar">
          <label>Position mode<select id="paper-mode"><option value="">Legacy single position</option><option value="one_way">One-way per symbol</option><option value="hedge">Hedge · long and short</option></select></label>
          <label>Leverage ×<input id="paper-leverage" type="number" min="1" max="150" value="1" step="1"></label>
          <label>Maximum legs<input id="paper-legs" type="number" min="1" max="200" value="200" step="1"></label>
        </div>
        <small id="paper-ceiling"></small>
        <p>Venue tiers can lower the effective maximum. All positions share collateral. Liquidation can exhaust the account.</p>
        <button type="button" id="paper-approve-leverage" disabled>Approve leverage for preview</button>
      </fieldset>
      <fieldset id="paper-audit" hidden>
        <legend>Independent challenge</legend>
        <label><input type="checkbox" id="paper-critic"> Sample flat decisions for one review and one reconsideration</label>
        <div class="paper-toolbar">
          <label>Rate (basis points)<input type="number" id="paper-rate" min="1" max="10000" step="1"></label>
          <label>Review timeout (ms)<input type="number" id="paper-timeout" min="1"></label>
          <label>Extra cost ceiling (USD cents)<input type="number" id="paper-extra" min="1"></label>
        </div>
        <small>5,000 basis points selects about half. Both groups retain self-criticism. All calls share the decision deadline. Protection continues independently.</small>
      </fieldset>
      <button id="paper-preview" class="secondary" type="button">Preview mandate</button>
      <p id="paper-interpretation" role="status"></p>
    </details>
    <div class="paper-toolbar">
      <label>Episode <select id="paper-episodes"></select></label>
      <button class="text-button" id="paper-open" type="button">Inspect episode</button>
    </div>
    <section id="paper-replay" aria-label="Paper episode" hidden></section>
    <details id="paper-policies">
      <summary>Risk Architect · authority and independent review</summary>
      <button id="paper-policy-refresh" class="text-button" type="button">Refresh policies</button>
      <div id="paper-policy-results" aria-live="polite"></div>
    </details>
    <details id="paper-audits">
      <summary>Retrospective audits</summary>
      <button id="paper-audit-refresh" class="text-button" type="button">Refresh audits</button>
      <div id="paper-audit-results" aria-live="polite"></div>
    </details>
    <details id="paper-comparisons">
      <summary>Prospective comparisons · 30 days</summary>
      <button id="paper-compare-refresh" class="text-button" type="button">Refresh comparisons</button>
      <div id="paper-results" aria-live="polite"></div>
    </details>
  `);
  const el = name => document.getElementById("paper-" + name);
  const button = name => root.querySelector('[data-pilot="' + name + '"]');
  const node = (tag,text) => {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    return n;
  };
  const args = new URLSearchParams(location.search);
  let selected = args.get("arm_agent"), current, generation = 0, busy = false, replayRequest = 0, draft = 0;
  let initial = true;
  const groups = root.querySelectorAll("[data-group]");
  const label = x => ({timeout:"Decision timed out",capacity:"Subscription unavailable",
    exhausted:"Call budget exhausted",mandate_expired:"Mandate expired",
    expired:"Decision window elapsed",observation_invalidated:"Observation invalidated"}[x] || x || "—");
  const stamp = ms => new Date(ms).toISOString().slice(11,23) + " UTC";
  const count = r => ["pending","late","missing","failed","quarantined"].reduce((n,k)=>n+(r?.[k]||0),0);
  function sizing(s){
    return s ? "Quantity requested "+s.requested+" · permitted "+s.permitted+" · binding rule "+s.binding+" · worst headroom "+s.worst_headroom_cents/100+" USDT" : "";
  }
  function remaining(r,now,age) {
    if(!r?.as_of_ms)return "Remaining limits unavailable";
    const status=now>=r.as_of_ms && now-r.as_of_ms<=age ? "Last reserve" : "Stale reserve";
    return status+" "+stamp(r.as_of_ms)+" · remaining exposure "+r.remaining_exposure_cents/100+" · daily loss "+r.remaining_daily_loss_cents/100+" · total loss "+r.remaining_total_loss_cents/100+" USDT";
  }
  async function api(path,body) {
    const response = await fetch("/api/arm-a/"+path, {
      cache:"no-store",signal:AbortSignal.timeout(body ? 8000 : 30000),
      ...(body ? {method:"POST",headers:{"Content-Type":"application/json","X-Hermes-Intent":"founder-action"},body:JSON.stringify(body)} : {})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail==="string" ? data.detail : "Invalid request");
    return data;
  }
  let market=null;
  function renderMarket(){
    const panel=el("market-rows");
    panel.replaceChildren();
    if(!market)return;
    const filter=el("filter-market").value.trim().toUpperCase();
    const news=node("details");
    news.append(node("summary",market.catalysts?"Public catalysts · "+new Date(market.catalysts.as_of).toISOString():"No verified catalyst feed"));
    for(const e of market.catalysts?.events||[])news.append(node("p",e.source+" · "+e.title+" · published "+new Date(e.published).toISOString()+" · observed "+new Date(e.seen).toISOString()+(e.scheduled?" · scheduled "+new Date(e.scheduled).toISOString():"")));
    panel.append(news);
    const table=node("table"); table.className="paper-fleet";
    const header=node("tr");
    for(const h of ["Symbol","Stream","Quote","Ticker lag ms","Quote lag ms","History · change in bp"]){
      header.append(node("th",h));
    }
    table.append(header);
    for(const row of market.rows){
      if(!row.symbol.toUpperCase().includes(filter))continue;
      const line=node("tr");
      for(const value of [row.symbol,row.stream,row.reason,row.tick_lag_ms,row.quote_lag_ms]){
        line.append(node("td",String(value??"—")));
      }
      const cell=node("td");
      if(row.history){
        const detail=node("details");
        detail.append(node("summary","Mid "+row.history.point.mid));
        detail.append(node("p","Seconds · mid / rolling 24h volume / open interest / depth"));
        for(const [seconds,w] of Object.entries(row.history.windows)){
          detail.append(node("p",seconds+" · "+(w.change_bp?.map(x=>x??"—").join(" / ")||w.state)));
        }
        cell.append(detail);
      }else cell.textContent="Unavailable";
      line.append(cell);table.append(line);
    }
    panel.append(table);
  }
  el("filter-market").oninput=renderMarket;
  el("read-market").onclick=async()=>{
    const read=el("read-market"), status=el("market-status");
    read.disabled=true; market=null;renderMarket();
    status.textContent="Verifying latest VM2 receipt…";
    try{
      market=await api("surveillance");
      status.textContent=(market.age_ms>15000||market.age_ms<0?"Expired · ":"")+new Date(market.as_of).toISOString()+
        " · "+market.subscribed+"/"+market.supported+" subscribed · "+market.fresh+" fresh at sample · "+market.stale+" stale · "+market.missing+" missing";
      renderMarket();
    }catch{status.textContent="No verified market snapshot available.";}
    finally{read.disabled=false;}
  };
  function select(agent) {
    if(busy)return;
    invalidateLeverage(); ++draft; ++replayRequest;
    selected = agent; current = null;
    el("replay").hidden = true;
    el("open").disabled=true;
    root.querySelectorAll("[data-pilot]").forEach(b=>b.disabled=true);
    el("config").open = false;
    el("control-builder").hidden=true;
    for(const id of ["template","portfolio","exam"])el(id).value="";
    el("message").textContent = "";
    el("terms").value = el("objective").value = "";
    refresh();
  }
  function qualified(s){
    const h=s.health||{};
    return h.competency_ok==null || (h.competency_ok && h.specs_until>s.now_ms);
  }
  function evaluation(panel,s) {
    const book=s.one_step, p=book.progress, cash=s.endowment/100;
    const title=node("h3","HyroTrader One-Step · paper evaluation");
    panel.append(title,node("p",book.objective),node("p",
      cash+" USDT initial · "+cash*.04+" daily allowance · "+cash*.92+" absolute floor · "+cash*.1+" target"),
      node("p","Simulator · "+(s.leverage||1)+"× · VPS1 market data · external compliance unverified"));
    const rules=node("details");
    rules.open=true;
    rules.append(node("summary","Evaluation rules and review requirements"));
    const list=node("ul");
    for(const rule of book.rules)list.append(node("li",rule));
    rules.append(list);panel.append(rules);
    if(!s.mandate){panel.append(node("p","Standby · no approved window or trades"));return;}
    panel.append(node("p","Credited "+(p.credit||0)+" USDT · "+(p.days||0)+"/3 qualifying days · last marked equity "+(p.equity??"unavailable")+" · last observed daily floor "+(p.floor??"unavailable")),
      node("p","Inactivity deadline "+new Date(book.inactivity_ms).toISOString()),
      node("strong",book.breaches.length+" recorded breaches · "+book.reviews.length+" items requiring verification"));
    for(const [items,name] of [[book.breaches,"Breach"],[book.reviews,"Review required"]]){
      for(const b of items){
        const alert=node("p",name+" · "+new Date(b.time).toISOString()+" · "+b.rule.replaceAll("_"," ")+" · "+(b.event||"clock"));
        alert.style.overflowWrap="anywhere";
        if(name==="Breach")alert.setAttribute("role","alert");
        panel.append(alert);
      }
    }
    for(const [i,d] of book.days.entries()){
      const group=node("details");
      group.open=i===0;
      group.append(node("summary",new Date(d.date_ms).toISOString().slice(0,10)+" UTC · "+d.trades.length+" fills · "+d.net+" USDT closed net · "+d.credited+" credited · "+(d.qualified?"qualifying":"unqualified")+" · "+d.blocked.length+" blocked"));
      for(const t of d.trades){
        group.append(node("p",[stamp(t.time),t.listing,t.kind,t.quantity+" @ "+t.price,"fee "+t.fee,"decision "+t.decision].join(" · ")));
        if(t.review)group.append(node("p",["Post-trade",t.gross+" gross",t.net+" net",t.qualifies?"qualifies":"does not qualify",t.review.state,t.review.assessment,t.review.follow_up,"opening decision "+t.opening].filter(Boolean).join(" · ")));
      }
      for(const b of d.blocked)group.append(node("p",stamp(b.time)+" · blocked · "+b.listing+" · "+b.reason));
      const journal=node("details");
      journal.append(node("summary",d.decisions.length+" decision records"));
      for(const a of d.decisions)journal.append(node("p",[stamp(a.time),a.action,a.listing,a.id,"Reason · "+a.why_now,"Objection · "+a.strongest_objection,"Sizing · "+a.allocation_case,"Risk · "+a.risk_plan,"Exit · "+a.exit_trigger].join(" · ")));
      group.append(journal);panel.append(group);
    }
  }
  function activity(s) {
    const panel=el("activity"), a=s?.activity;
    const open=[...panel.querySelectorAll("details")].map(d=>d.open);
    const same=panel.dataset.agent===s?.agent_id;
    panel.dataset.agent=s?.agent_id||"";
    panel.replaceChildren();
    if(s?.one_step){
      evaluation(panel,s);
      if(same)panel.querySelectorAll("details").forEach((d,i)=>{if(i<open.length)d.open=open[i];});
    }
    if(!a)return;
    const c=a.counts;
    panel.append(node("strong","Decision activity"),
      node("p",[c.scans+" scans",c.wakes+" review triggers",c.reservations+" reservations",
      c.finishes+" finishes",c.valid+" valid decisions",c.abstentions+" abstentions",
      c.entries+" entries proposed",c.proposals+" order proposals"].join(" · ")),
      node("p",[c.launches+" recorded Codex starts",c.critics+" critic starts",
        c.revisions+" reconsiderations started",c.challenges+" challenges completed",
        c.unknown_usage?"Finishes without launch telemetry · "+c.unknown_usage:"",
        c.unfinished?c.unfinished+" unfinished reservations":""].filter(Boolean).join(" · ")),
      node("p",[c.attempts+" recorded attempts",c.grant_requests+" decisions sent for grant",c.grants+" grants received",
        c.grant_denials+" grant denials",c.vetoes+" execution vetoes",
        c.fills+" fills including partials and exits",c.closes+" closes",
        c.missing_traces?c.missing_traces+" proposals without a trace":"",
        c.unconfirmed_submissions?c.unconfirmed_submissions+" submissions awaiting journal":""].filter(Boolean).join(" · ")));
    for(const [name,entries] of [["Decision outcomes",a.outcomes],["Rejections and stops",a.rejections],["Risk reasons",s.risk_reasons||{}]]){
      if(Object.keys(entries).length)panel.append(node("p",name+" · "+Object.entries(entries).map(([k,v])=>label(k)+" "+v).join(" · ")));
    }
    if(a.last)panel.append(node("p",[s.online?"Latest attempt":"Historical attempt",stamp(a.last.observed_ms),
      a.last.stage,a.last.reason,a.last.http_status?"HTTP "+a.last.http_status:"",
      a.consecutive_failures>=3?a.consecutive_failures+" consecutive infrastructure failures":""].filter(Boolean).join(" · ")));
    for(const r of a.regimes||[]){
      const drift=r.drift_millibp;
      panel.append(node("p",r.regime+" · "+r.filled+"/"+r.proposals+" decisions filled · "+(drift?"p95 drift "+drift.p95/1000+" bp ("+drift.n+" samples)":"drift unavailable")+" · "+(r.result_ms?"p95 result "+r.result_ms.p95+" ms":"no timing")+" · "+Object.entries(r.outcomes).map(([k,v])=>label(k)+" "+v).join(", ")));
    }
    if(!Object.keys(a.latency_ms).length)return;
    const details=node("details"), table=node("table"), header=node("tr");
    details.append(node("summary","Stage latency and quote age"));
    table.className="paper-fleet";
    for(const title of ["Stage","Samples","Median (ms)","P95 (ms)"])header.append(node("th",title));
    table.append(header);
    for(const [key,t] of Object.entries(a.latency_ms)){
      const row=node("tr");
      for(const value of [key.replaceAll("_"," "),t.n,t.p50,t.p95])row.append(node("td",value));
      table.append(row);
    }
    details.open=Boolean(panel.dataset.open);
    details.ontoggle=()=>{if(details.open)panel.dataset.open="1";else delete panel.dataset.open;};
    details.append(table);panel.append(details);
  }
  el("readiness").onclick=async()=>{
    const area=el("matched");
    area.textContent="Checking VM2…";
    try{
      const info=await api("campaign");
      area.textContent=info.registered?"Preregistered · "+info.digest:"No preregistered study. No study activation.";
      for(const r of info.readiness)area.append(node("p",r.slot+" · "+r.role+" · "+r.state+" · "+(r.assigned?"assigned":"no matched mandate")+" · "+(r.online&&r.configured&&r.watchdog&&r.journal?"monitors ready":"check services")));
      if(info.engineering_probe){
        const e=info.engineering_probe, panel=node("details");
        panel.append(node("summary","Isolated ETHUSDT engineering probe · "+e.fills.length+" simulated fills · flat · excluded from performance"),node("pre",JSON.stringify(e,null,2)));
        area.append(panel);
      }
      if(!info.report)return;
      const q=info.report;
      area.append(node("p",q.matched_windows+" of "+q.elapsed_windows+" elapsed windows with an identical receipt across active books"));
      for(const r of q.slots)area.append(node("pre",JSON.stringify(r,null,2)));
      const button=node("button","Start or resume matched group");
      button.type="button";
      button.onclick=async()=>{
        if(!confirm("Activate matched paper study "+info.digest+"?"))return;
        try{
          const latest=await api("fleet"), revisions={};
          for(const item of Object.values(info.plan.slots)){
            if(item.mandate)revisions[item.mandate]=latest.agents.find(r=>r.mandate===item.mandate).revision;
          }
          await api("group",{action:"start",campaign:info.digest,revisions});
          area.append(node("p","Group command recorded. Verify worker acknowledgements."));
        }catch(e){area.append(node("p","Activation unconfirmed. "+e.message));}
      };
      area.append(button);
    }catch(e){area.textContent="Readiness unavailable. "+e.message;}
  };
  function volumes(data) {
    const fmt=x=>Number.isFinite(x)?(x/2**30).toFixed(2)+" GiB":"unknown";
    const panel=el("volumes");
    panel.replaceChildren();
    const observations=data.agents.filter(x=>x.online&&x.health?.public_storage).map(x=>x.health.public_storage);
    const vm1=observations.sort((a,b)=>Number(a.ok)-Number(b.ok)||(b.last||0)-(a.last||0))[0];
    const vm2=data.storage?.enabled?data.storage:null;
    let warning=false,blocked=false;
    for(const [name,s] of [["VM1 shared market archive",vm1],["VM2 registered evidence",vm2]]){
      if(!s){panel.append(node("p",name+" · no current telemetry"));continue;}
      const available=Math.min(s.limit-s.used,s.free-s.floor);
      const pressure=s.forecast!=null&&s.forecast>s.used+available;
      warning ||= pressure;
      blocked ||= !s.ok;
      panel.append(node("p",name+" · "+(s.ok?"Within limits":"Storage blocked")+" · "+fmt(s.used)+" of "+fmt(s.limit)+" · free "+fmt(s.free)+" · reserve "+fmt(s.floor)+" · 30-day estimate "+(s.forecast==null?"insufficient history":fmt(s.forecast))+(pressure?" · projected shortfall":"")));
    }
    el("space").textContent=blocked?"Blocked":warning?"Projected shortfall":!vm1||!vm2?"Incomplete telemetry":"Within limits";
  }
  function render(data) {
    volumes(data);
    const a = data.aggregate;
    el("total").textContent = [data.agents.length+"/6 slots", (a.states.active||0)+" active", a.calls+" reserved calls", a.vetoes+" risk vetoes",a.pending+" reviews"].join(" · ");
    if(a.activity?.finishes!=null)el("total").textContent+=" · "+a.activity.valid+" valid decisions · "+a.activity.launches+" recorded Codex starts · "+a.activity.fills+" fills · "+a.activity.closes+" closes";
    if(a.activity?.unknown_usage)el("total").textContent+=" · incomplete launch telemetry";
    if(a.reported_books) el("total").textContent+=" · "+a.reported_books+" journaled books · "+a.open_books+" open · "+a.realized_net+" net USDT · "+a.fees+" fees";
    if (!selected) selected = (data.agents.find(x=>x.configured) || data.agents[0])?.agent_id;
    current = data.agents.find(x=>x.agent_id===selected);
    el("roster").replaceChildren(...data.agents.map(s=>{
      const tr=node("tr"),td=node("td"),b=node("button",s.slot+" · "+s.identity);
      b.className="text-button"; b.disabled=busy; b.onclick=()=>select(s.agent_id);
      td.append(b);tr.append(td);tr.setAttribute("aria-selected",String(selected===s.agent_id));
      for(const v of [s.state,s.execution?.book?Object.keys(s.execution.book.legs).length+" legs":s.online?s.health.quantity:"—",s.execution?.net,s.execution?.fees,s.vetoes,count(s.reviews)]) tr.append(node("td",v??"—"));
      return tr;
    }));
    for(const b of groups){
      const action=b.dataset.group;
      const targets=data.agents.filter(r=>r.configured&&!["stop","drain"].includes(r.action)&&
        (action==="start" ? !r.campaign&&r.active&&r.online&&qualified(r)&&r.action==="pause"&&r.health.journal&&r.health.watchdog&&!r.health.halt&&r.calls<r.limit :
         action==="pause" ? r.action==="start" : true));
      b.disabled=busy||!targets.length;
      b.onclick=()=>command(action,targets);
    }
    const s=current, h=s?.health||{}, age=s?.now_ms-h.quote_ms;
    activity(s);
    if(s?.budget){
      const q=s.budget,c=s.continuity;
      el("activity").append(node("p",q.used+" calls reserved · "+q.remaining+" remaining · "+q.released+" released"+(q.next_flat_ms?" · next flat allowance "+stamp(q.next_flat_ms):"")));
      if(c)el("activity").append(node("p",c.gaps+" heartbeat gaps · "+Math.round(c.unavailable_ms/1000)+"s unavailable since monitoring began · peak backlog "+c.peak_pending+(c.recovering?" · recovery pending":"")));
    }
    if(s?.lineage){
      const l=s.lineage;
      el("activity").append(node("h3","Continued account · carried through event "+l.sequence),
        node("p","Prior mandate "+l.parent+" · checkpoint "+l.event),node("pre",JSON.stringify(l.latest,null,2)));
    }
    if(s?.board){
      const board=s.board,panel=el("activity");
      panel.append(node("h3","Opportunity board · "+(board.count||0)+" extra reviews"));
      for(const idea of Object.values(board.ideas||{})){
        const state=idea.expiry_ms<=s.now_ms?"expired":idea.state;
        panel.append(node("h4",idea.id+" · "+idea.listing+" · "+state),
          node("p",idea.thesis+" "+idea.reassessment),
          node("p",idea.conditions.map(c=>c.metric+" "+(c.op==="gte"?"≥":"≤")+" "+c.threshold).join(" and ")+
            " · expires "+new Date(idea.expiry_ms).toISOString()+" · "+idea.decision));
      }
      if(s.findings?.length){
        panel.append(node("h4","Last investigations"));
        for(const f of s.findings){
          panel.append(node("p",f.request.listing+" · "+f.request.method+" · "+f.request.seconds+"s · "+f.version+
            (s.used_findings?.includes(f.id)?" · cited":"")+" · "+stamp(f.at)),
            node("p",Object.entries(f.result).map(([k,v])=>k+" "+(v??"unknown")).join(" · ")),
            node("small","Evidence "+f.id+" · snapshot "+f.receipt));
        }
      }
      panel.append(node("p","Skipped · "+Object.entries(s.exclusions||{}).map(([k,v])=>k+" "+v).join(" · ")));
      if(board.last)panel.append(node("p","Last alert "+stamp(board.last.at)+" · "+board.last.hits.map(h=>h.listing+" "+h.kind).join(", ")));
    }
    const book=s?.execution?.book;
    if(book){
      const panel=el("activity"), amount=v=>Number(v).toFixed(2);
      panel.append(node("h3","Cross margin · "+book.leverage+"× · "+Object.keys(book.legs).length+" open legs"),
        node("p",["Equity "+amount(book.equity),"Available "+amount(book.available),"Initial margin "+amount(book.initial),"Maintenance "+amount(book.maintenance),"Gross "+amount(book.gross),"Net exposure "+amount(book.net_exposure),"Unrealized "+amount(book.floating),"Funding paid "+amount(book.funding)].join(" · ")+" USDT"));
      const table=node("table");table.className="paper-fleet";
      const tr=node("tr");
      for(const title of ["Contract","Side","Quantity","Entry","Mark","Fees","Funding"])tr.append(node("th",title));
      table.append(tr);
      for(const leg of Object.values(book.legs)){
        const row=node("tr");
        for(const value of [leg.listing,leg.side,leg.quantity,leg.entry,book.marks[leg.listing].mark,amount(leg.fees),amount(leg.funding)])row.append(node("td",value));
        table.append(row);
      }
      panel.append(table);
    }
    const ready = !busy && s?.configured && s?.mandate && !["stop","drain"].includes(s.action);
    button("start").disabled=!ready || !qualified(s) || !s.active || !s.online || h.halt || !h.watchdog || !h.journal || s.calls>=s.limit || s.action==="start";
    button("pause").disabled=!ready || s.action!=="start";
    button("drain").disabled=!ready;
    button("stop").disabled=!s?.configured || s.action==="stop";
    el("name").textContent=s ? s.identity+" · "+(s.cohort||"standby") : "No selected agent";
    el("state").textContent=!s?.mandate ? "Standby · No approved mandate" :
      [s.state==="expired"?"Mandate expired":s.state,s.configured?"Requested "+s.action:"No configured worker",
       s.online&&h.revision!==s.revision?"Awaiting VM1 acknowledgement":"",s.online?(h.halt||h.fault):(h.halt||h.fault?"Last heartbeat · "+(h.halt||h.fault):""),
       "Window ends "+new Date(s.end_ms).toISOString()].filter(Boolean).join(" · ");
    el("health").replaceChildren(...(!s?.mandate ? [] : [
      ...(h.competency_ok==null?[]:[
        ["Competency",h.competency_ok?"Passed":"Required"],
        ["Venue rules",h.specs_until>s.now_ms?"Valid until "+stamp(h.specs_until):"Awaiting validation"]
      ]),
      ["VPS1 quote",age>=0&&age<=s.max_age?age+" ms":"Stale"],
      ["Watchdog",h.watchdog?"Active":"Missing"],
      ["Codex",!h.capacity?"Subscription unavailable":s.calls>=s.limit?"Call budget exhausted":label(h.decision)],
      ["VM2 journal",h.journal?"Synced":h.pending+" pending"]
    ]).map(([key,value])=>{
      const cell=node("div",key);cell.className="metric";
      cell.append(node("br"),node("strong",s.online?value:"Unknown")); return cell;
    }));
    el("account").textContent=s?.mandate ? [s.model,s.calls+"/"+s.limit+" reserved calls",s.symbol,
      "Last decision "+label(s.last?.action || s.outcome),s.last?.listing,
      s.online?(book?Object.keys(book.legs).length+" positions":"Position "+h.quantity)+" · Realized net "+h.net+" USDT":"Current position unknown"].filter(Boolean).join(" · ") : "";
    el("details").textContent=s?.mandate ? [s.objective,"Virtual USDT "+s.endowment/100,
      s.cohort==="self_managed"?"Self-managed · No top-ups · "+(s.leverage||1)+"× · "+(s.execution?.halt||"isolated"):"",
      s.registry?"Managed policy "+s.registry:"",s.registry?remaining(s.remaining,s.now_ms,s.max_age):"",sizing(s.sizing),
      ...(s.discovery?.groups ? [Object.entries(s.discovery.groups).map(([k,v])=>k+" "+v.length).join(" · ")+(s.discovery.requested?" · Inspect "+s.discovery.requested:"")] : []),
      "Last review coverage "+s.coverage.length+"/"+s.universe.length+(s.coverage_ms?" at "+stamp(s.coverage_ms):""),
      "Initial margin "+(s.margin.initial_margin??"—"),"Maintenance "+(s.margin.maintenance??"—"),"Headroom "+(s.margin.headroom??"—"),
      "Funding "+(s.execution?.funding??"—"),"Last veto "+(s.veto_reasons.join(", ")||"—"),
      "Reviews "+Object.entries(s.reviews).map(([k,v])=>k+" "+v).join(", ")].join(" · "):"";
    el("config").hidden=!s;
    const choices=el("episodes"), before=choices.value;
    choices.replaceChildren(...(s?.episodes||[]).map(id=>new Option(id,id)));
    if (s?.episodes?.includes(before)) choices.value=before;
    el("open").disabled=!choices.value;
    if (initial && args.get("arm_episode") && selected) {
      initial=false;
      inspect(selected,args.get("arm_mandate"),args.get("arm_episode"));
    }
    initial=false;
  }
  let reading=0;
  async function refresh() {
    if(busy)return;
    const version=++generation;
    reading=version;
    try {
      const data=await api("fleet");
      if (generation===version && data.mode==="paper_only") render(data);
    } catch {
      if(generation!==version)return;
      volumes({agents:[]});
      el("state").textContent="VM2 disconnected · last snapshot unverified";
      activity(null);
      el("health").replaceChildren();
      el("roster").replaceChildren();
      el("total").textContent="Roster unavailable";
      el("account").textContent=el("details").textContent="";
      button("start").disabled=true;
      groups.forEach(b=>b.disabled=true);
    } finally {
      if(reading===version)reading=0;
    }
  }
  async function command(action,targets) {
    const all=action==="stop-all", s=current;
    if (!all && !targets && !s?.configured) return;
    if (busy && !all && action!=="stop")return;
    if(targets && !confirm(action+" · "+targets.map(t=>t.identity).join(", ")+"?"))return;
    if (!targets && ["start","drain","stop-all"].includes(action) && !confirm(all?"Latch emergency stop for every configured paper mandate?":action+" "+s.identity+" under the displayed mandate?"))return;
    const version=++generation;
    busy=true;
    el("message").textContent="Sending "+action+"…";
    try {
      if(targets && action==="start"){
        const replies=await Promise.allSettled(targets.map(t=>api("command",{action,mandate:t.mandate,revision:t.revision})));
        const failed=targets.filter((_,i)=>replies[i].status==="rejected");
        if(version===generation)el("message").textContent="Start recorded for "+(targets.length-failed.length)+" of "+targets.length+(failed.length?". Unconfirmed · "+failed.map(t=>t.identity).join(", "):". Check worker acknowledgements.");
        return;
      }
      if(targets)await api("group",{action,revisions:Object.fromEntries(targets.map(t=>[t.mandate,t.revision]))});
      else await api(all?"stop-all":"command",all?{}:{action,mandate:s.mandate,revision:s.revision});
      if(version===generation)el("message").textContent="VM2 recorded "+action+". Check worker acknowledgement and flat inventory.";
    } catch(e) {
      if(version===generation)el("message").textContent="Command unconfirmed. "+e.message;
    } finally {
      if(version===generation){busy=false;refresh();}
    }
  }
  function chart(container,report,fills,decision) {
    const points=report.price_path||[];
    if(!points.length){container.append(node("p","No observed midpoint path available."));return;}
    const canvas=node("canvas");canvas.width=820;canvas.height=230;
    canvas.setAttribute("role","img");canvas.setAttribute("aria-label","Observed midpoints and simulated fills over UTC time");
    container.append(canvas);
    const ctx=canvas.getContext("2d"), horizon=decision.cutoff_ms+decision.answer.horizon_ms;
    const rows=points.map(p=>[p.ms,Number(p.mid)]);
    const trades=fills.map(p=>[p.observed_ms,Number(p.execution.fill_price)]);
    const all=rows.concat(trades), prices=all.map(p=>p[1]);
    const target=/^mid\s*(?:>=|<=|>|<)\s*(\d+(?:\.\d+)?)(?: \| |$)/.exec(report.forecast);
    if(target)prices.push(Number(target[1]));
    const low=Math.min(...prices),high=Math.max(...prices),start=decision.cutoff_ms,end=Math.max(horizon,...all.map(p=>p[0]));
    const x=t=>85+690*(t-start)/Math.max(1,end-start), y=p=>185-150*(p-low)/(high-low||1);
    if(target){
      ctx.strokeStyle="#888";ctx.setLineDash([4,4]);ctx.beginPath();
      ctx.moveTo(x(start),y(Number(target[1])));ctx.lineTo(x(horizon),y(Number(target[1])));ctx.stroke();ctx.setLineDash([]);
    }
    ctx.strokeStyle="#3987cf";ctx.lineWidth=2;ctx.beginPath();
    rows.forEach(([t,p],i)=>i?ctx.lineTo(x(t),y(p)):ctx.moveTo(x(t),y(p)));ctx.stroke();
    ctx.fillStyle="#3987cf";rows.forEach(([t,p])=>ctx.fillRect(x(t)-1,y(p)-1,3,3));
    ctx.fillStyle="#e08a35";trades.forEach(([t,p])=>{ctx.beginPath();ctx.arc(x(t),y(p),5,0,Math.PI*2);ctx.fill();});
    ctx.fillStyle=getComputedStyle(root).color;ctx.font="13px sans-serif";
    ctx.fillText(high,2,36);ctx.fillText(low,2,187);
    ctx.fillText(stamp(start),85,215);ctx.fillText(stamp(end),654,215);
    ctx.fillRect(x(horizon),23,1,166);ctx.fillText("Horizon",x(horizon)-30,16);
    container.append(node("p","Blue · sampled midpoint   /   Orange · simulated fill   /   "+report.forecast_status+" · "+report.forecast));
  }
  async function inspect(agent,mandate,episode) {
    const seq=++replayRequest, panel=el("replay");
    panel.hidden=false;panel.textContent="Loading episode…";
    try {
      const data=await api("episode/"+[agent,mandate,episode].map(encodeURIComponent).join("/"));
      if(seq!==replayRequest)return;
      if(data.agent_id!==agent || data.mandate!==mandate || data.episode_id!==episode)throw new Error("Episode mismatch");
      const rows=data.timeline, fills=rows.filter(r=>Number(r.execution?.fill_quantity));
      const link=node("a","Episode "+episode);
      link.href="?"+new URLSearchParams({arm_agent:agent,arm_mandate:mandate,arm_episode:episode});
      panel.replaceChildren(link,node("p","Mandate "+mandate));
      if(data.policy)panel.append(node("p","Reviewed policy "+data.policy));
      for(const d of rows.filter(r=>r.answer)){
        const reports=rows.filter(r=>r.decision_id===d.decision_id&&r.report);
        const r=reports.filter(r=>r.phase==="horizon").pop()||reports.pop();
        if(r)chart(panel,r.report,fills.filter(f=>f.observed_ms>=d.cutoff_ms&&f.execution.listing===d.answer.listing),d);
        else panel.append(node("p","Assessment pending · "+d.answer.forecast));
      }
      for(const r of rows) {
        const line=node("article"), a=r.answer,e=r.execution,p=r.report;
        line.append(node("strong",stamp(r.observed_ms)+" · "+r.stage+" · "+(e?.kind||a?.action||r.phase||r.status||r.kind)));
        const detail=a?[a.listing,a.why_now,a.forecast,a.assumptions,a.strongest_objection,a.alternative_explanation,a.invalidation]:
          e?[e.listing,"Position "+e.quantity,Number(e.fill_quantity)?e.fill_quantity+" at "+e.fill_price:"","Fee "+e.fee,"Net "+e.net,e.halt]:
          p?[p.assessment,p.follow_up,...p.unresolved]:[r.listings?.join(", "),r.reason,r.reasons?.join(", "),r.verdict,r.failure,r.fill_price,r.wake];
        line.append(node("p",detail.filter(Boolean).join(" · ")));
        if(r.gate)line.append(node("p",[r.listing,r.gate,r.http_status?"HTTP "+r.http_status:"",
          ...Object.entries(r.times).map(([k,v])=>k+" "+stamp(v))].filter(Boolean).join(" · ")));
        if(e?.gate)line.append(node("p","Watchdog veto · "+e.gate));
        if(r.starts)line.append(node("p",Object.entries(r.starts).map(([k,v])=>k+" started "+stamp(v)).join(" · ")));
        if(a?.allocation_case)line.append(node("p","Target "+a.target_signed_cents+" cents · "+a.allocation_case+" · "+a.risk_plan+" · Estimated downside "+a.downside_usdt_cents+" cents"));
        if(e?.valuation)line.append(node("p","Mark "+e.valuation.mark+" · Maintenance rate "+e.valuation.maintenance_rate));
        if(r.stage==="Risk" && r.metrics)line.append(node("p",[sizing(r.sizing),"Initial margin "+(r.metrics.initial_margin??"unknown"),"Maintenance "+(r.metrics.maintenance??"unknown"),"Headroom "+(r.metrics.headroom??"unknown"),"Frame "+(r.frame||"missing")].filter(Boolean).join(" · ")));
        if(r.qualification)line.append(node("p","At reserve · "+(r.qualification.spec_validation?"Rules "+r.qualification.spec_validation:"No continuous rule receipt")+" · "+(r.qualification.qualified_until>r.observed_ms?"Fresh":"Missing or stale")+" · Frame "+(r.frame||"missing")));
        if(r.audit) {
          const d=r.debate||{}, audit=r.audit;
          const original=d.original, review=d.review, final=d.final;
          line.append(node("p",({self:"Self-criticism only",challenge:"Independent challenge",management:"Position management"})[audit.group]+" · "+r.review_status));
          if(original)line.append(node("p","Original · "+original.action+" "+original.listing+" · "+original.target_signed_cents+" cents · "+original.strongest_objection));
          if(review)line.append(node("p","Critic · "+review.finding+" · "+review.explanation+(audit.citation_valid===false?" · Invalid citation":"")));
          if(final)line.append(node("p","Reconsideration · "+final.disposition+" · "+final.action+" · "+final.target_signed_cents+" cents · "+final.response));
          line.append(node("small","Evidence · "+(r.evidence||[audit.snapshot]).join(" · ")));
        }
        if(r.stage==="Decision")line.id="paper-decision-"+r.decision_id;
        if(e?.kind==="closed")line.id="paper-close-"+r.event_id;
        if(r.decision_id) {
          const ref=node("small","Decision "+r.decision_id+" ");
          const close=rows.find(item=>item.execution?.kind==="closed");
          const target=r.stage==="Decision"?(close&&"paper-close-"+close.event_id):"paper-decision-"+r.decision_id;
          if(target){
            const jump=node("button",r.stage==="Decision"?"Go to close":"Go to decision");
            jump.className="text-button";jump.onclick=()=>document.getElementById(target)?.scrollIntoView({block:"center"});
            ref.append(jump);
          }
          line.append(ref);
        }
        panel.append(line);
      }
      panel.scrollIntoView({block:"nearest"});
    } catch {if(seq===replayRequest)panel.textContent="Episode unavailable or access denied.";}
  }
  let pendingLeverage;
  function invalidateLeverage(){
    pendingLeverage=null;el("approve-leverage").disabled=true;
  }
  function showPolicy(terms){
    invalidateLeverage();
    const config=terms?.experiment?.positions;
    el("mode").value=config?.mode||"";
    el("leverage").value=terms?.paper_risk?.leverage||1;
    el("legs").value=config?.max_legs||200;
    el("ceiling").textContent="Mandate gross ceiling "+((terms?.max_exposure_usdt_cents||0)/100)+" USDT · preview required";
    const exp=terms?.experiment, policy=exp?.challenge;
    el("audit").hidden=!exp || exp.cohort==="self_managed";
    el("critic").checked=!!policy;
    for(const [id,key] of [["rate","sample_bps"],["timeout","timeout_ms"],["extra","extra_cost_cents"]]){
      el(id).disabled=!policy;
      el(id).value=policy?.[key]??"";
    }
  }
  el("audit").oninput=()=>{
    try{
      const terms=JSON.parse(el("terms").value);
      if(!terms.experiment || terms.experiment.cohort==="self_managed")return;
      const enabled=el("critic").checked;
      for(const id of ["rate","timeout","extra"])el(id).disabled=!enabled;
      terms.experiment.challenge=enabled?{sample_bps:el("rate").valueAsNumber,timeout_ms:el("timeout").valueAsNumber,extra_cost_cents:el("extra").valueAsNumber}:null;
      el("terms").value=JSON.stringify(terms,null,2);
      ++draft;
      el("interpretation").textContent="Unconfirmed edits";
    }catch{el("interpretation").textContent="Fix the mandate JSON before configuring review.";}
  };
  el("config").ontoggle=async()=>{
    if (!el("config").open||!current)return;
    const seq=++draft;
    el("interpretation").textContent="Loading settings…";
    try{
      const {terms}=await api("settings/"+current.agent_id);
      if(seq!==draft)return;
      el("control-builder").hidden=current.slot!==5 || !!current.mandate;
      showPolicy(terms);
      el("objective").value=terms?.objective||"";
      const rest={...terms};delete rest.objective;
      el("terms").value=JSON.stringify(rest,null,2);
      el("interpretation").textContent="Preview only. Exact founder confirmation is required before activation.";
    }catch{if(seq===draft)el("interpretation").textContent="Settings unavailable";}
  };
  el("terms").oninput=()=>{
    try{showPolicy(JSON.parse(el("terms").value));}catch{showPolicy(null);}
    el("objective").oninput();
  };
  for(const id of ["leverage","mode","legs"])el(id).onchange=()=>{
    invalidateLeverage();
    try{
      const t=JSON.parse(el("terms").value), exp=t.experiment, risk=t.paper_risk;
      if(!exp||!risk)throw Error("Load a paper mandate draft first.");
      if(!el("mode").value&&el("leverage").valueAsNumber>1)el("mode").value="hedge";
      const lev=el("mode").value?el("leverage").valueAsNumber:1;
      if(!Number.isInteger(lev)||lev<1||lev>150||!el("legs").checkValidity())throw Error("Use whole numbers within the displayed ranges.");
      if(el("mode").value)exp.positions={mode:el("mode").value,max_legs:el("legs").valueAsNumber};
      else delete exp.positions;
      risk.leverage=lev;
      if(["self_managed","hyro_one_step"].includes(exp.cohort)){
        t.max_exposure_usdt_cents=risk.gross_cents=risk.net_cents=risk.cluster_cents=current.endowment*lev;
      }
      el("terms").value=JSON.stringify(t,null,2);
      showPolicy(t);el("objective").oninput();
    }catch(e){el("interpretation").textContent=e.message;}
  };
  el("approve-leverage").onclick=async()=>{
    const d=pendingLeverage;
    if(!d||d.agent_id!==current?.agent_id||d.seq!==draft)return;
    if(!confirm("Approve "+d.leverage+"× cross margin for "+current.identity+" only? Gross cap "+d.terms.max_exposure_usdt_cents/100+" USDT. Only this paper draft "+d.digest+" is covered. No start."))return;
    invalidateLeverage();
    try{
      const {seq,...body}=d;
      const result=await api("leverage",body);
      if(seq===draft&&result.digest===d.digest)el("interpretation").textContent=d.leverage+"× approved for "+d.digest+" · founder mandate confirmation still required";
    }catch(e){el("interpretation").textContent="Approval unavailable. "+e.message;}
  };
  el("objective").oninput=()=>{invalidateLeverage();++draft;el("interpretation").textContent="Unconfirmed edits";};
  for(const id of ["template","portfolio","exam"])el(id).oninput=el("objective").oninput;
  el("build").onclick=async()=>{
    const seq=++draft;
    try{
      const r=await api("preview",{agent_id:current.agent_id,objective:el("objective").value,template:el("template").value.trim(),portfolio:el("portfolio").value.trim(),exam:el("exam").value.trim()});
      if(seq!==draft)return;
      const {objective,...settings}=r.terms;
      el("objective").value=objective;
      el("terms").value=JSON.stringify(settings,null,2);
      showPolicy(settings);
      el("interpretation").textContent=r.interpretation+" · Unapproved digest "+r.digest;
    }catch(e){if(seq===draft)el("interpretation").textContent="Draft unavailable. "+e.message;}
  };
  el("preview").onclick=async()=>{
    const seq=++draft;
    try{
      const terms={...JSON.parse(el("terms").value),objective:el("objective").value};
      invalidateLeverage();
      const agent_id=current.agent_id;
      const r=await api("preview",{agent_id,terms});
      if(seq===draft&&terms.experiment?.positions&&terms.paper_risk.leverage>1){
        pendingLeverage={seq,agent_id,terms,digest:r.digest,leverage:terms.paper_risk.leverage};
        el("approve-leverage").disabled=false;
      }
      if(seq===draft)el("interpretation").textContent=r.interpretation+" · Unapproved digest "+r.digest;
    }catch(e){if(seq===draft)el("interpretation").textContent="Preview failed. "+e.message;}
  };
  root.querySelectorAll("[data-pilot]").forEach(b=>b.onclick=()=>command(b.dataset.pilot));
  el("kill").onclick=()=>command("stop-all");
  el("open").onclick=()=>inspect(selected,current.mandate,el("episodes").value);
  el("refresh").onclick=refresh;
  refresh();setInterval(()=>{if(!document.hidden&&!reading)refresh();},3000);
})();
