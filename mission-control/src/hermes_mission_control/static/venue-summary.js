/* Read-only paper checks and canonical venue replay on Home. */
function renderPaperRisk(paper) {
  const panel = document.getElementById("arm-a-risk");
  if (!panel) return;
  clearTimeout(renderPaperRisk.timer);
  const risk = paper?.latest;
  const counts = paper?.counts;
  const age = Date.now() - Number(paper?.as_of);
  const status = paper?.feed === "observed" && age >= 0 && age <= 15000 ? "observed" :
    paper?.feed === "unknown" || !paper ? "unknown" : "degraded";
  if (status === "observed") {
    renderPaperRisk.timer = setTimeout(() => renderPaperRisk(paper), 15001 - age);
  }
  const coverage = counts ? `${counts.fresh} fresh at scan · ${counts.subscribed} subscribed · ${counts.listed} listed` : "Coverage unknown";
  const details = ["Paper only", paper?.execution ? "See last simulated inventory" : "Positions unknown", coverage];
  if (risk) {
    const m = risk.metrics || {};
    details.push(risk.listing_id, risk.rule_version, `${risk.leverage}×`,
      `Requested ${m.requested ?? "?"} / limit ${m.maximum ?? "?"} USDT`,
      `Gross ${m.gross ?? "?"} · Initial margin ${m.initial_margin ?? "?"} · Headroom ${m.headroom ?? "?"} USDT`,
      `Stress loss ${m.stress_loss ?? "?"} · Costs ${m.costs ?? "?"} USDT`,
      new Date(risk.observed_ms).toISOString());
    if (risk.status === "veto") details.push(risk.reasons.join(", "));
  }
  const outcome = !risk ? "No risk receipt" : risk.status === "veto" ? "Last check vetoed" : "Last check reserved · no fill implied";
  panel.innerHTML = `<article class="entity-row"><div class="entity-primary"><strong>Arm A · USDT perpetuals · ${outcome}</strong>
    <div class="entity-meta">${details.map(text => `<span>${escapeHtml(text)}</span>`).join("")}</div></div>
    <div class="entity-side">VPS1 ${statusBadge(status)}</div></article>`;
}

function renderVenueSummary(telemetry = {}) {
  renderCommandVenues(telemetry);
  renderPaperRisk(telemetry.arm_a);
  renderPaperDecision(telemetry.arm_a?.decision);
  renderPaperExecution(telemetry.arm_a?.execution);
}

function renderPaperDecision(decision) {
  const panel = document.getElementById("arm-a-decision");
  if (!panel) return;
  const d = decision || {};
  const detail = d.status === "journaled" ? [
    ["Forecast", d.forecast], ["Horizon", d.horizon_ms + " ms"],
    ["Evidence", [d.evidence_field, d.evidence_value].join(" ")],
    ["Estimated cost", d.expected_cost_usdt_cents + " USDT cents"], ["Exit", d.exit_trigger],
    ["Why now", d.why_now], ["Assumptions", d.assumptions],
    ["Strongest objection", d.strongest_objection], ["Alternative", d.alternative_explanation],
    ["Opportunity", d.opportunity_case], ["Invalidation", d.invalidation],
    ["Uncertainty", d.uncertainty], ["Review", d.review_trigger]
  ] : [];
  if (detail.length && d.cohort) {
    detail.push(["Virtual sizing", d.allocation_case], ["Risk plan", d.risk_plan],
      ["Estimated downside", d.downside_usdt_cents + " USDT cents"]);
  }
  const title = detail.length ? [d.action, d.listing].join(" · ") :
    ({timeout:"Decision timed out", capacity:"Subscription unavailable", mandate_expired:"Mandate expired",
      expired:"Decision window elapsed", observation_invalidated:"Observation invalidated"}[d.reason || d.status] || d.status || "No confirmed decision");
  panel.innerHTML = `<article class="entity-row"><div class="entity-primary">
    <strong>Last paper decision · ${escapeHtml(title)}</strong>
    ${d.cohort ? `<p>Experimental paper · ${escapeHtml(d.cohort)} · challenge ${escapeHtml(d.review)}</p>` : ""}
    ${d.original_action ? `<p>Initial action ${escapeHtml(d.original_action)} · ${escapeHtml(d.review_finding || "review missing")} · ${escapeHtml(d.disposition || "no final response")}</p>` : ""}
    ${d.committed_at ? `<time>${escapeHtml(d.committed_at)}</time>` : ""}
    ${detail.map(([name, value]) => `<p><b>${name}</b> ${escapeHtml(value)}</p>`).join("")}
    </div></article>`;
}

function renderPaperExecution(event) {
  const panel = document.getElementById("arm-a-execution");
  if (!panel) return;
  if (!event) {
    panel.textContent = "No confirmed paper execution";
    return;
  }
  const details = [
    event.listing, new Date(event.observed_ms).toISOString(),
    `Inventory ${event.quantity} · Remaining ${event.remaining}`,
    `Net realized P&L ${event.net} USDT · Fees ${event.fees} · Funding reserve ${event.funding}`,
    `Episode ${event.episode}`
  ];
  if (event.halt) details.push(`Halted · ${event.halt}`);
  if (event.protecting) details.push("Protective exit pending");
  const rows = (event.timeline || []).map(row => {
    const fill = ["partial", "filled", "closed"].includes(row.kind)
      ? ` · ${row.fill_quantity} at ${row.fill_price} · Fee ${row.fee}` : "";
    return `<li>${escapeHtml(new Date(row.observed_ms).toISOString())} · ${escapeHtml(row.kind + fill)} · ${escapeHtml(row.intent_id)}</li>`;
  }).join("");
  panel.innerHTML = `<article class="entity-row"><div class="entity-primary">
    <strong>Last paper simulation · ${escapeHtml(event.kind)}</strong>
    <div class="entity-meta">${details.map(v => `<span>${escapeHtml(v)}</span>`).join("")}</div>
    <details><summary>Recent order events</summary><ol>${rows}</ol></details>
    </div></article>`;
}
