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
  const details = ["Paper only", "Positions unknown", coverage];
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
  const title = detail.length ? [d.action, d.listing].join(" · ") : d.status || "No confirmed decision";
  panel.innerHTML = `<article class="entity-row"><div class="entity-primary">
    <strong>Last paper decision · ${escapeHtml(title)}</strong>
    ${d.committed_at ? `<time>${escapeHtml(d.committed_at)}</time>` : ""}
    ${detail.map(([name, value]) => `<p><b>${name}</b> ${escapeHtml(value)}</p>`).join("")}
    </div></article>`;
}
