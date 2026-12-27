(() => {
  const panel = document.getElementById("paper-audits");
  if (!panel) return;
  const output = document.getElementById("paper-audit-results");
  function add(parent, tag, text) {
    const child = document.createElement(tag);
    if (text != null) child.textContent = text;
    parent.append(child);
    return child;
  }
  const value = x => x == null ? "unavailable" : Number(x).toLocaleString("en-US", {maximumFractionDigits: 6});
  const label = s => s.replaceAll("_", " ");
  function render({plan,gate,report,review}) {
    const card = add(output,"article");
    add(card,"h3","Agent "+plan.agent.slice(0,8)+" · "+plan.mandate.slice(0,12));
    add(card,"p","Tight spread up to "+plan.spread_bps+" bps · "+plan.abstention_bps/100+"% abstention sample");
    for (const [name,s] of Object.entries(gate.regimes)) {
      const min = plan.minimum[name];
      add(card,"p",name+" · "+s.usable+"/"+min.closed+" required closes · "+s.forced+" forced · "+value(s.span_ms/1000)+"/"+min.span_seconds+" seconds · "+s.covered+"/"+s.sampled+" covered ("+min.coverage_pct+"% required)");
    }
    if (gate.status !== "eligible") {
      add(card,"strong","Insufficient history · "+gate.reasons.map(label).join(" · "));
      return;
    }
    if (!report) {
      add(card,"p","Eligible · Awaiting current independent replay");
      return;
    }
    add(card,"strong","Independent review · "+label(review || "pending")+" · No policy changes");
    add(card,"p",plan.benchmark+" beta "+value(report.market.beta)+" over "+report.market.n+" matched holding windows");
    for (const [name,r] of Object.entries(report.exposures||{}))
      add(card,"p",name+" · Directional exposure correlation "+value(r.correlation)+" · "+r.n+" windows");
    for (const [pair,r] of Object.entries(report.correlations))
      add(card,"p",pair+" · Return correlation "+value(r.correlation)+" · "+r.n+" windows");
    if (!report.calibration.length) add(card,"p","No explicit probabilities to calibrate.");
    for (const b of report.calibration)
      add(card,"p",b.n+" forecasts · Mean probability "+value(b.predicted)+" · Observed "+value(b.observed)+" · Brier "+value(b.brier));
    for (const p of report.proposals)
      add(card,"p","Proposed test · "+label(p.error)+" in "+p.episodes.length+" episodes · "+p.test);
    for (const t of report.lesson_tests)
      add(card,"p","Lesson "+t.lesson.slice(0,8)+" · "+label(t.error)+" rate change "+value(t.rate_change)+" · "+t.before.length+" before and "+t.after.length+" after · Adoption unverified");
    const detail = add(card,"details");
    add(detail,"summary",report.cases.length+" audited episodes");
    for (const r of report.cases) {
      const link = add(detail,"a",r.listing+" · "+r.episode);
      link.href="?"+new URLSearchParams({arm_agent:plan.agent,arm_mandate:plan.mandate,arm_episode:r.episode});
      add(detail,"p",[r.regime,r.forced?"Forced exit":null,r.net_usdt==null?"Abstention · Hypothetical move per unit "+value(r.hypothetical_move):value(r.net_usdt)+" USDT net",...r.errors.map(label)].filter(Boolean).join(" · "));
      add(detail,"p","Forecast · "+r.forecast+" · "+r.original_status+" · Reflection · "+r.reflection);
      add(detail,"p","Objection · "+r.objection+" · "+r.objection_status+" · Invalidation · "+r.invalidation);
      if (r.critic) add(detail,"p","Critic · "+r.critic.explanation+" · "+(r.critic_status||r.critic.finding));
      if (r.review) add(detail,"p","Prior lesson · "+r.review.lesson);
    }
  }
  let generation=0;
  async function refresh() {
    const id=++generation;
    try {
      const res=await fetch("/api/arm-a/audits",{cache:"no-store",signal:AbortSignal.timeout(30000)});
      if (!res.ok) throw Error();
      const audits=await res.json();
      if (generation!==id) return;
      output.replaceChildren();
      if (!audits.length) add(output,"p","No preregistered audits.");
      audits.forEach(render);
    } catch {
      if (generation===id) output.textContent="Audit evidence unavailable.";
    }
  }
  panel.ontoggle=()=>{if(panel.open)refresh();};
  document.getElementById("paper-audit-refresh").onclick=refresh;
})();
