(() => {
  const panel=document.getElementById("paper-policies");
  if(!panel)return;
  const result=document.getElementById("paper-policy-results");
  const add=(root,tag,text)=>{
    const el=document.createElement(tag);
    el.textContent=text??"";
    root.append(el);
    return el;
  };
  const date=ms=>new Date(ms).toISOString();
  function render(item,at){
    const a=item.authority;
    const card=add(result,"article");
    add(card,"h3",a.architect+" / "+a.reviewer+" · "+item.state+" · "+(a.contract==="study"?"Simulation only":"Paper"));
    if(a.evidence_only)add(card,"strong","Experimental evidence only · virtual capital · no promotion");
    add(card,"p",a.objective);
    if(item.cash_outcome)add(card,"strong","Cash comparator · 0% authorized · 0 USDT benchmark return · no active trading mandate from this decision");
    add(card,"p",a.products.join(" · ")+" · "+date(a.start_ms)+" to "+date(a.end_ms));
    add(card,"p","Virtual USDT "+a.budget_cents/100+" per agent · loss "+a.loss_cents/100+" · daily "+a.daily_cents/100+" · total "+a.total_cents/100+" · venue "+a.venue_leverage+"× "+a.margin+" · gross ceiling "+a.ceiling_bps/10000+"×");
    add(card,"p",(item.verified?"Signatures verified":"Signature or history unavailable")+" · "+a.agents.join(" · "));
    if(a.controls){
      const k=a.controls;
      add(card,"p","Frozen loss budget "+k.loss_bps+" bp · additional gap "+k.extra_gap_bps+" bp · "+k.budget_reason);
      add(card,"p",k.acknowledgment+" · up to "+k.retries+" revisions · "+k.cooldown_seconds+"s cooldown");
    }
    if(a.pool){
      const p=item.portfolio;
      add(card,"strong","Shared paper budget · "+a.pool.gross_cents/100+" USDT gross · "+a.pool.loss_cents/100+" USDT stressed loss");
      if(!p)add(card,"p","No verified portfolio observations");
      else{
        add(card,"p","Reserved "+p.gross_cents/100+" gross · "+p.loss_cents/100+" loss · drawdown "+p.drawdown_cents/100+" USDT · "+p.factor/100+"% of approved limits · "+date(p.at));
        const change=p.last_change;
        if(change)add(card,"p",change.trigger+" · "+change.delta/100+" percentage points · "+date(change.at)+(change.until?" · earliest founder review "+date(change.until):""));
        for(const [id,x] of Object.entries(p.members))add(card,"p",id+" · "+(x.binding||"flat")+" · reserved "+x.gross_cents/100+" USDT · loss "+x.loss_cents/100+" · held "+x.quantity+" · pending "+x.remaining);
        add(card,"p","Portfolio receipt "+p.digest);
      }
    }
    for(const row of item.events){
      const detail=add(card,"details");
      add(detail,"summary",row.kind+" · "+date(row.recorded_ms)+" · "+row.digest.slice(0,12));
      add(detail,"p",row.digest+" · parent "+row.parent);
      if(row.kind==="authority")add(detail,"p","Source "+a.source+" · history "+a.history+" · rule "+a.rule_version+" · environment "+a.environment);
      if(row.kind==="review"){
        add(detail,"strong",row.model+" · "+row.verdict);
        for(const [ref,ok] of Object.entries(row.clearances||{}))add(detail,"p",ref.slice(0,12)+(ok?" · resolved":" · unresolved"));
        if(row.objection) add(detail,"p","Objection · "+row.objection);
        add(detail,"p",row.challenge+" "+row.findings);
        add(detail,"p","Reproduction "+row.reproduction);
      }
      if(row.kind!=="proposal")continue;
      const r=row.report,c=row.choice,h=r.history,p=r.paths;
      add(detail,"p",row.model+" · "+r.status+" · "+c.method+" · allocation "+c.allocation_bps/100+"% · stressed loss "+c.stressed_loss_bps/100+"%");
      if(r.feasibility) add(detail,"p","Extreme stress ceiling "+r.feasibility.max_bps+" bp · "+r.feasibility.two_sided_at_max.length+" two-sided contracts at ceiling");
      if(r.reconciliation) add(detail,"p","Q01 "+r.reconciliation.model_exam+" · venue rules "+r.reconciliation.public_rules);
      for(const field of ["budget_basis","exit_plan","uncertainty","resolution"])if(c[field])add(detail,"p",field.replace("_"," ")+" · "+c[field]);
      if(r.investigation){
        const log=r.investigation;
        const lab=add(detail,"details");
        add(lab,"summary","Q02 · "+log.steps.length+" calls · "+log.reserved_cents+" internal cents reserved");
        for(const s of log.steps){
          const q=s.request;
          add(lab,"strong",s.index+" · "+(q.tool||"Recommendation")+" · "+(s.end_ms-s.start_ms)+" ms");
          if(q.tool){
            add(lab,"p","Hypothesis · "+q.hypothesis);
            add(lab,"p","Alternative · "+q.rival);
            add(lab,"p","Assessment · "+q.finding);
          }
          if(q.tool==="history")add(lab,"p",q.expression+" · rows ["+q.start+", "+q.stop+") · "+(s.result.error||("mean "+s.result.mean+" · lower tail "+s.result.lower_tail_mean)));
          if(q.tool==="compare"){
            add(lab,"p","Additional gap "+q.extra_gap_bps+" bp · loss cap "+q.loss_bps+" bp");
            for(const v of Object.values(s.result))add(lab,"p",v.method+" · "+v.allocation_bps+" bp · stressed loss "+v.shock_loss_cents/100+" USDT · "+(v.eligible?"eligible":[...v.reasons,...v.shock_vetoes].join(", ")));
          }
          if(s.usage)add(lab,"p",s.usage.input_tokens+" input tokens · "+s.usage.output_tokens+" output tokens");
        }
      }
      for(const field of ["assumptions","alternatives","reward_risk","hedging","rationale"])add(detail,"p",c[field]);
      add(detail,"p","Fixed fractional "+(r.alternatives.fixed_fractional_bps??"unknown")+" bp · volatility target "+(r.alternatives.volatility_target_bps??"unknown")+" bp");
      add(detail,"p","Paired observations "+h.observations+" · correlation "+(h.correlation_bps==null?"unknown":h.correlation_bps/10000)+" · expected shortfall "+(h.expected_shortfall_bps??"unknown")+" bp");
      if(h.win_interval_bps)add(detail,"p","Win rate "+h.win_bps/100+"% · descriptive interval "+h.win_interval_bps.join("–")+" bp · mean win "+(h.mean_win_bps??"unknown")+" bp · mean loss "+(h.mean_loss_bps??"unknown")+" bp");
      add(detail,"p","Study inputs "+r.input_digest+" · frame "+r.frame+" · qualification "+r.qualification+" · "+(r.rules_until>at?"Fresh at refresh":"Historical or stale"));
      if(p)add(detail,"p","Peak drawdown "+p.drawdown_bps+" bp · worst 5% mean "+p.tail_drawdown_bps+" bp · simulated ruin "+p.ruined+"/"+p.paths+" · descriptive interval "+p.ruin_interval_bps.join("–")+" bp");
      if(r.reasons.length)add(detail,"p",r.reasons.join(" · "));
      for(const [name,test] of Object.entries(row.cases)){
        const s=test.sizing;
        if(s.permitted==null && !s.binding){
          add(detail,"p",name+" · excluded at assessment · "+(r.excluded?.[name.split(":")[0]]||"unavailable"));
          continue;
        }
        add(detail,"strong",name+" · "+s.requested+" requested · "+s.permitted+" permitted · "+s.binding);
        add(detail,"p","Effective "+s.effective_bps/10000+"× · initial margin "+test.stress.initial_margin_cents/100+" USDT · liquidation distance "+(s.distance_bps??"unknown")+" bp");
        const scroll=add(detail,"div");scroll.className="paper-scroll";
        const table=add(scroll,"table");table.className="paper-fleet";
        const header=add(table,"tr");
        for(const title of ["Full request stress","Loss","Equity","Maintenance","Headroom (USDT)"])add(header,"th",title);
        for(const [shock,m] of Object.entries(test.stress.matrix)){
          const tr=add(table,"tr");add(tr,"td",shock+(m.liquidated?" · liquidation":""));
          for(const k of ["loss_cents","stressed_equity_cents","maintenance_cents","headroom_cents"])add(tr,"td",m[k]/100);
        }
      }
    }
  }
  let seq=0;
  async function refresh(){
    const id=++seq;
    result.textContent="Checking policy history…";
    try {
      const response=await fetch("/api/arm-a/risk-policies",{cache:"no-store",signal:AbortSignal.timeout(8000)});
      const data=await response.json();
      if(id!==seq)return;
      if(!response.ok||data.order_rights!==false)throw Error();
      result.textContent=data.policies.length?"Latest 50 authorities · as of "+date(data.as_of):"No recorded risk authorities.";
      for(const study of data.allocation_studies||[]){
        const detail=add(result,"details"), report=study.report;
        add(detail,"summary","Allocation research · "+study.symbols.join(", ")+" · "+study.choice.selected+" · no authority");
        for(const [key,value] of Object.entries(study.choice))add(detail,"p",key+" · "+value);
        for(const [method,row] of Object.entries(report.methods)){
          const panel=add(detail,"details");
          add(panel,"summary",method+" · "+(row.unavailable||(row.feasible?"feasible":row.binding.join(", "))));
          add(panel,"pre",JSON.stringify(row,null,2));
        }
        add(detail,"pre",JSON.stringify({before:report.before,estimates:report.estimates,receipt:study.digest},null,2));
      }
      const v=data.model_validation;
      if(v){
        const detail=add(result,"details");
        add(detail,"summary","Q06 · "+v.status+(v.renewal_due?" · renewal due":""));
        add(detail,"strong",v.eligible?"Eligible for independent paper policy review":v.experimental_paper_review?"Experimental paper applications only · separate approvals required · no real capital":"New Architect authority blocked");
        for(const trial of v.experimental_paper_books||[])add(detail,"p",["Experimental book",trial.mandate,trial.result,trial.decisions+" decisions",trial.fills+" fills",trial.closed+" closes",trial.net_usdt==null?"No settled return":trial.net_usdt+" net USDT"].join(" · "));
        if(v.expires)add(detail,"p","Renew from "+date(v.renew_from)+" · expires "+date(v.expires));
        if(v.identity)add(detail,"p",v.identity+" · "+v.model+" · separate key and session");
        if(v.drift)add(detail,"p",v.drift.scored+" forecasts · "+v.drift.flags.join(" · "));
        if(v.opinion)for(const k of ["competence","limitations","drift","reassessment"])add(detail,"p",k+" · "+v.opinion[k]);
        if(v.previous)add(detail,"p","Receipt "+v.previous);
      }
      for(const exam of data.architect_exams||[]){
        const detail=add(result,"details"),who=exam.candidate,s=exam.score;
        add(detail,"summary",(exam.exam==="arm-risk-021/v1"?"R021 methodology · ":"Q01 · ")+(who?.architect||"Unknown architect")+" · "+exam.status+(exam.current?" · current":"")+(s?" · "+s.points+"/"+s.maximum:""));
        if(who)add(detail,"p",who.model+" · "+who.release+" · revision "+who.revision);
        if(exam.issued_ms)add(detail,"p","Issued "+date(exam.issued_ms)+" · submission deadline "+date(exam.deadline_ms));
        if(s){
          add(detail,"p",Object.entries(s.hits).map(([field,n])=>field+" "+n+"/"+s.cases).join(" · ")+" · critical misses "+s.critical.length);
          for(const miss of s.misses)add(detail,"p",miss.domain+" · "+miss.fields.join(", "));
        }
        add(detail,"p","Receipt "+exam.digest+" · rubric "+(exam.rubric||"unverified"));
        add(detail,"p","Synthetic competency screen only. No trading authority.");
      }
      for(const study of data.forward_reports||[]){
        const detail=add(result,"details"),s=study.calibration;
        add(detail,"summary","Q05 · BTCUSDT shadow · "+study.locked_answers+"/"+study.expected+" forecasts · "+date(study.settled));
        add(detail,"p","One-minute observations · simulated 15 bp round trip · no trading authority");
        if(s)add(detail,"p","90% forecast coverage "+(100*s.coverage).toFixed(1)+"% · "+s.n+" scored · mean absolute error "+s.mae_bp.toFixed(2)+" bp");
        for(const [arm,v] of Object.entries(study.arms))add(detail,"p",arm+" · net "+v.mean_net_bp.toFixed(2)+" bp · score "+v.score.toFixed(2)+" · drawdown "+v.max_drawdown_bp.toFixed(2)+" bp · cash "+v.cash+"/"+v.n);
        add(detail,"p","Small dependent sample. No promotion. Receipt "+study.digest);
      }
      for(const c of data.certifications||[]){
        const detail=add(result,"details");
        add(detail,"summary","Paper certification · "+c.status+" · "+date(c.at));
        add(detail,"p",c.digest+" · "+c.control);
        if(c.shared_limits)add(detail,"p","Shared managed limits can couple outcomes. Use isolated budgets for independent performance comparisons.");
        for(const [id,x] of Object.entries(c.books))add(detail,"p",id+" · "+x.executions+" events · "+x.closures+" closures · "+(x.interruptions||[]).join(", ")+" · "+(x.seal||"missing seal")+" · "+x.blockers.join(", "));
        add(detail,"p",c.blockers.concat(c.outstanding).join(" · "));
        add(detail,"strong","No automatic promotion · control permanently excluded");
      }
      for(const item of data.policies)render(item,data.as_of);
    }catch{if(id===seq)result.textContent="Policy history unavailable. Check VM2 and operator access.";}
  }
  panel.ontoggle=()=>{if(panel.open)refresh();};
  document.getElementById("paper-policy-refresh").onclick=refresh;
})();
