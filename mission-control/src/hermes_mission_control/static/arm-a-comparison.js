(() => {
  const panel = document.getElementById("paper-comparisons");
  if (!panel) return;
  const target = document.getElementById("paper-results");
  const names = {A:"Codex",cash:"Cash",rule:"Depth rule",B:"Assisted Bulletproof",C:"Research-first"};
  function add(parent,tag,text) {
    const child = document.createElement(tag);
    if (text != null) child.textContent = text;
    parent.append(child);
    return child;
  }
  function amount(value) {
    return value == null ? "—" : Number(value).toLocaleString("en-US",{maximumFractionDigits:5});
  }
  function render(c) {
    const card = add(target,"article");
    add(card,"h3",c.plan.factor+" · "+c.status+" · "+c.cohort.slice(0,12));
    add(card,"p",c.plan.objective+" · "+new Date(c.plan.start).toISOString().slice(0,10)+" to "+new Date(c.plan.end).toISOString().slice(0,10)+" UTC · Review "+c.review);
    for (const f of c.failures) add(card,"p","Failure · "+f.reason);
    if (!c.fresh || !c.report) {
      add(card,"p",c.report_digest?"Evidence changed. Awaiting an updated score.":"No comparison report yet.");
      return;
    }
    const r=c.report, a=r.paper_account;
    add(card,"p",r.matured+" / "+r.expected+" hours elapsed · "+new Date(r.as_of).toISOString());
    add(card,"strong","Paper ledger · "+a.fills+" fills · "+a.closes+" closes · "+amount(a.net_usdt)+" USDT net");
    add(card,"p","Fees "+amount(a.fees_usdt)+" · Funding "+amount(a.funding_usdt)+" · Turnover "+amount(a.turnover_usdt)+" USDT · "+r.diagnostics.vetoes+" vetoes");
    if(a.risk){
      const v=a.risk;
      add(card,"p","Marked return "+amount(v.return_pct)+"% · Peak effective leverage "+amount(v.peak_effective_leverage)+"× · Drawdown "+amount(v.drawdown_usdt)+" USDT · Worst 5% of closes "+amount(v.tail_5pct_usdt)+" USDT");
      add(card,"p","Near liquidation "+amount(v.near_liquidation_ms)+" ms · Observed "+v.observed_position_ms+" ms · Missing "+v.unknown_position_ms+" ms · Liquidations "+v.liquidations+(v.insolvent?" · Insolvent":"")+(v.halt?" · Halt "+v.halt:""));
    }
    if(r.control){
      const n=r.control.net_usdt;
      add(card,"strong","Matched risk · simulated at "+amount(r.control.notional_cents/100)+" USDT per entry");
      add(card,"p",r.control.count?r.control.count+" common windows · Self-managed "+amount(n.self_managed)+" · Architect "+amount(n.architect)+" · Architect with sampled challenge "+amount(n.challenged)+" USDT":"No matched evidence across all three agents.");
    }
    add(card,"strong","Hypothetical fixed-notional outcomes · USDT");
    add(card,"p","Each row uses its available windows. Use paired differences for matched comparisons. Missing windows do not count as abstentions.");
    const scroll=add(card,"div");scroll.className="paper-scroll";
    const table=add(scroll,"table");table.className="paper-fleet";
    const head=add(table,"tr");
    for(const title of ["Arm","Windows","Coverage %","Net","Costs","Drawdown","Worst 5% mean","Turnover","Abstain","p95 ms","Brier"])add(head,"th",title);
    for(const [id,label] of Object.entries(names)) {
      const s=r.hypothetical[id],row=add(table,"tr");
      add(row,"td",label);
      for(const field of ["windows","coverage_pct","net_usdt","cost_usdt","drawdown_usdt","worst_5pct_mean_usdt","turnover_usdt","abstentions","p95_latency_ms","brier"])add(row,"td",amount(s[field]));
    }
    for(const id of ["cash","rule","B","C"]) {
      const pair=r.pairs["A-"+id];
      add(card,"p","Codex vs "+names[id]+" · "+(pair.overlap?
        pair.overlap+" matched · Δ "+amount(pair.delta_usdt)+" USDT · "+pair.same_direction+" aligned bets · "+pair.opposite_direction+" opposing":
        "No matched evidence"));
    }
    if(r.challenge){
      const report=r.challenge,c=report.challenge,a=report.alternatives;
      add(card,"h4","Randomized challenge · simulated");
      for(const [label,g] of [["Self-criticism",report.self],["With critic",c]]){
        add(card,"p",label+" · "+g.assigned+" assigned · "+g.priced+" priced · "+g.no_signal+" without signal · "+g.vetoes+" vetoes · "+amount(g.mean_usdt)+" USDT per priced window · "+amount(g.mean_latency_ms)+" ms mean decision time");
      }
      add(card,"p","Difference per priced window "+amount(report.difference_per_window_usdt)+" USDT after trading costs. Missing decisions count as flat here. Missing quotes are excluded.");
      const verified=r.operations?.challenge_evidence;
      add(card,"p",verified?"After inference "+amount(report.after_inference_usdt)+" USDT per priced window · "+verified.unsupported_objections+" objections judged unsupported":"Inference costs and independent objection assessment pending.");
      add(card,"p",c.revisions+" revised · "+c.maintained+" maintained · "+c.none_supported+" found no objection · "+c.unsupported_citations+" unsupported citations · "+amount(c.review_ms)+" ms mean review time · "+c.extra_reserved_cents+" extra cents reserved");
      add(card,"p","Simulated original vs final · "+a.pairs+" pairs · Loss avoided "+amount(a.avoided_loss_usdt)+" · Gain missed "+amount(a.missed_gain_usdt)+" · Net change "+amount(a.net_change_usdt)+" USDT");
    }
    add(card,"p","Reserved model budget "+amount(r.diagnostics.reserved_cost_cents/100)+" USD · Actual spend and operator time require separate evidence.");
    for(const [route,effort] of Object.entries(r.operations?.effort||{})){
      add(card,"p",names[route]+" · "+amount(effort.spend_cents)+" cents spent · "+amount(effort.operator_seconds)+" operator seconds · "+effort.interventions+" interventions · "+effort.discoveries.length+" discoveries");
    }
    if(r.operations)add(card,"p",r.operations.violations+" violations · "+r.operations.unauthorized_orders+" unauthorized orders");
    add(card,"p","Excluded · "+Object.entries(r.skipped).map(([k,n])=>k+" "+n).join(" · "));
    add(card,"p","Operational evidence only · "+(r.blockers.join(" · ")||"No automatic expansion"));
  }
  let request=0;
  async function refresh(){
    const seq=++request;
    try{
      const res=await fetch("/api/arm-a/comparisons",{cache:"no-store",signal:AbortSignal.timeout(12000)});
      if(!res.ok)throw Error();
      const cohorts=await res.json();
      if(seq!==request)return;
      target.replaceChildren();
      if(!cohorts.length)add(target,"p","No preregistered pilot.");
      cohorts.forEach(render);
    }catch{if(seq===request)target.textContent="Comparison evidence unavailable.";}
  }
  panel.ontoggle=()=>{if(panel.open)refresh();};
  document.getElementById("paper-compare-refresh").onclick=refresh;
})();
