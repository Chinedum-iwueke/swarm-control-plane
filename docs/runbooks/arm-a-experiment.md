# ARM-A-005E experimental paper admission

Local implementation. Before rollout, review the paired Hermes and
Bulletproof revisions and the dated VPS1 evidence. Keep the previous
standby approval and draft RISK-004 request as historical records. Neither
can activate this pathway.

## Select the pathway

Use the founder API under /v1/arm-a/{agent_id}. A mandate without
`experiment` retains [research-first admission](arm-a-003.md). For a
prospective experiment, use the existing [005](arm-a-005.md) simulator
with a new private book. Omit PORT and historical dependencies. There
is no automatic fallback in either direction. Legacy mandates simulate one Bybit USDT linear perpetual at 1×.
New experimental mandates can enable the [portfolio simulator](arm-a-portfolio.md). No broker account, demo, API order keys, capital or promotion.

1. On VM2 bind the roster identity and virtual endowment. Use slots 1–4
   for generalist or architect, slot 5 for self-managed. Only one
   experimental window may run at once. An approved self-managed
   endowment cannot be replenished or reissued.
2. Route public listing, risk rules and quotes through VPS1. VM1 retains
   the frozen environment, model competency record and signed 002
   frames. Follow [three-layer qualification](arm-a-qualification.md)
   before compiling. Use its actual revision and certificate digest.
   Configure the same
   clean ARM_A_BULLETPROOF_COMMIT on VM1 and VM2. Provision a distinct
   ARM_A_EXPERIMENT_KEY_FILE of at least 32 random ASCII bytes for the
   VM2 signer and trusted VM1 book only. Keep it outside the Codex process.
3. Set model to codex and pin a version. Permit only snapshot, own_account
   and own_journal. Set max_orders to 1 and include the following object
   in the 001 terms. Replace the example commit with the installed revision.

```json
{
  "experiment": {
    "version": "arm-a-experiment/v1",
    "cohort": "generalist",
    "competency_revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "source_commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "latency_ms": 250,
    "impact_bps": 1,
    "protection": "reduce_at_touch",
    "policy": null,
    "challenge": null
  }
}
```

4. POST the objective to /experiment/compile. For this calculation only,
   use a zero digest for paper_risk.candidate and zero signature fields
   for an unsigned policy. The compiler returns policy, candidate and
   role-specific signing scopes. Insert the candidate and applicable
   signatures, POST /preview, inspect the complete response, and require
   founder approval of that exact digest before POST /confirm. An opaque
   objective is untrusted data. Only explicit fields confer limits.
5. GET /experiment on the founder channel. Transfer the returned contract,
   policy, admission and null dossier to the trusted VM1 directory as
   experiment.json with the exact environment added. Keep the private
   competency directory beside it. Install the runner, feed and separate
   watchdog per [007](arm-a-007.md). Follow 005 for health and STOP.
6. For each attention wake run preflight with the current frame.json.
   Merge its signed account fields into the trusted 004 reserve request.
   Include remaining limits, session, episode, wake, portfolio, mandate,
   environment and reconciliation status. A changed frame requires fresh
   preflight. A failed check or expired window cannot start a model call.
   Only a journaled final decision can obtain /paper-risk/input. Use
   that full response as approval for submit. Exclude portfolio dossiers
   and dependencies from the context. Supply the VM1 account, signed
   competency and rule validation, environment, frame and decision binding.
7. Publish, acknowledge, reconcile and seal as in 005. Retain the journal
   and observations for abstentions, missing reviews, vetoes, outages
   and losses as well as successful fills. A simulated liquidation latches
   the book and triggers protective reduction on subsequent fresh depth.
   Record any unfilled balance. Never reset insolvency or infer a fill.
   A synthetic replay supplies no prospective performance evidence.

## Policy and optional challenge

Generalists choose within founder limits. New architect experiments require
the approved [Risk Architect registry record](arm-risk.md). Copy the exact
policy including policy.registry from the approval. The record supplies
policy.architect and policy.reviewer identities, explicit assumptions,
evidence, fractional_vs_volatility and independent_calculation digests,
allocation_bps and stressed_loss_bps of current equity. Review the
underlying artifacts independently. VM1 applies the tighter of founder
and policy ceilings. The API verifies signatures and the native risk
engine enforces limits. The two independent roles must also sign the final experiment scopes.

Use distinct Ed25519 keys. VM2 reads raw public keys encoded as hex from
ARM_A_ARCHITECT_PUBLIC_FILE and ARM_A_REVIEWER_PUBLIC_FILE. Each role
signs the ASCII hex digest in its own signing_scopes entry and supplies
the hex signature in architect_signature or reviewer_signature. Keep
private keys off the trading worker. Any change to the signed inputs
requires both signatures again.

For either managed cohort, optional challenge fields sample_bps,
timeout_ms and extra_cost_cents precommit the random audit rate,
reviewer deadline and combined additional budget. Use 10000 for every
wake. Selected wakes reserve three calls at the configured ceiling.
The original, one isolated reviewer response and one reconsideration
share a cutoff and overall expiry. Failed reviews leave no trading
intent. Never extend a stale decision to complete a debate.

For self_managed set max_hold_seconds to the entire window and all
gross, net, cluster, exposure, loss and drawdown ceilings to the initial
virtual balance. Omit policy and challenge. Stress metrics are diagnostic.
Venue constraints, commissions, funding, margin, liquidation, data
quality, expiry and emergency controls remain compulsory. The trader
chooses sizing, risk and allocation within the one-instrument pilot.

## Rollback

Stop scheduling and create STOP. Keep the old watch, feed, acknowledgement
and replay services running through a verified flat book. Preserve the
sealed evidence before retiring the experiment key or rolling back both
revisions. Do not delete approval or journal history. No database migration.

### Generalist basket extension

A timed experimental agent can compare two to eight USDT
perpetuals in a single experimental book. List every symbol in the
mandate. Set experiment.flat_scan_seconds at least as long as the
position review interval. Omission preserves single-contract semantics.
Use an environment with a members object keyed by symbol and one agent
competency record. Each symbol must match the common rule version and
current signed VPS1 evidence. Recheck the complete basket before entry.

The budget, equity, drawdown and reservation pool apply once to the
whole basket. Require the complete basket at decision time and bind the
selected listing to the fresh execution grant. A position or pending
order prevents switching symbols. The independent watchdog follows the
actual held contract even after restart. A skipped scan or an abstention
never requires a replacement order. Retain compressed market evidence
and the uncompressed risk and execution records for replay.

## Experimental Architect evidence and slot six

On VM2 a current signed Q06 research_only result permits a separate
`evidence_only: true` paper authority application for slots 3 and 4. Bind
the current Q01 and Q06 receipts and end within qualification validity.
The uncertainty acknowledgment, review of policy, exact founder decisions,
pool reservations where configured, mandates, supervision and watchdog
remain mandatory. No general eligibility, real funds or order authority
follows. Natural abstention is allowed. Expired trial books enter the next
independent review with their authority, policy review, decision counts,
fills, fees, funding, stops and settled net. An empty or unsettled book has
no settled return. Compare matched performance separately under ARM-A-008.
A changed evidence set requires another signed review.

### One-Step evaluation replay on public prices

Rules checked 2026-12-31 against [checkout](https://www.hyrotrader.com/checkout/),
[One-Step](https://www.hyrotrader.com/one-step-evaluation-prop-firm/),
[programme rules](https://www.hyrotrader.com/trading-rules/),
[terms §10](https://www.hyrotrader.com/terms-and-conditions/),
[Bybit restrictions](https://www.hyrotrader.com/faq/bybit-platform/bybit-demo-compliance-rules-/),
[minimum days](https://www.hyrotrader.com/faq/evaluation-process/minimum-trading-days/),
[profit distribution](https://www.hyrotrader.com/faq/trading-restrictions/i-have-one-trading-day-that-exceeds-the-profit-distribution-rule-what-happens-now/)
and [inactivity](https://www.hyrotrader.com/faq/rules/do-you-have-an-inactivity-rule/).
Use current new evaluation rules only. No provider login, funded phase,
deposit, payout, official result or automatic transition is supported.

Register slot 6 as arm-a-hyro-one-step with 500000 virtual USDT cents.
Use cohort hyro_one_step, UTC, the exact objective from arm_a_onestep,
and the whole approved window as the holding horizon. Set gross, net,
cluster and exposure to 500000 times approved leverage, daily loss to 20000 and total to 40000.
Use a fresh private book and credentials. Recheck the product before
approval. Portfolio mode applies loss floors and low-cap limits across all legs.
Changing leverage leaves the initial balance and loss floors unchanged. There is no reset or renewal of a spent book. A bounded
mandate ends data collection even though the evaluation has no deadline.

Require the reviewed VM1 Bulletproof release and matching
VM2 ARM_A_ONE_STEP_COMMIT and ARM_A_BULLETPROOF_COMMIT before confirmation.
Changing the shared release invalidates the previous Q06 engine binding.
Requalify that release independently. Check identical VM1 and VM2
arm_a_onestep.py bytes, fresh competency, VPS1 coverage, isolated reflection
service, watchdog and VM2 acknowledgments before Start.

The optional experiment.classifications maps a symbol to a founder-pinned
evidence digest, observed_ms, market_cap_usd, turnover_usd and innovation_zone.
Review the evidence off-platform. Below $100M cap, at most $5M turnover,
or an Innovation Zone listing triggers the combined $250 limit. Unknown or
day-old data uses the same ceiling. This can prevent a qualifying $250
minimum trade after lot rounding. Use verified classifications. A size
increase after loss is held for review even when intent is unclear.
External ownership, linked accounts, venue conduct and eligibility require
operator verification. Isolation alone cannot prove these facts.

The midnight reference uses the first fresh boundary mark. Missing boundary
data freezes risk and requests review. Monitoring sees sampled marks only.
Daily participation and capped credit use whole positions on final close,
including partial fills. Activity shows decision objections, allocation,
fills, post-trade assessment status and recorded breaches separately from
blocked proposals. Missing reviews cannot count as learning.
