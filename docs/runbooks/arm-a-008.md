# ARM-A-008 prospective comparison

VM2 freezes the protocol and journals independent inputs and reviews.
VM1 scores observed decisions and replays the ARM-A-005 ledger. VPS1
continues to supply public observations. Mission Control reads the registry.
The evaluator has no trading, promotion, admission or inference interface.

## Before collection

1. Complete supervised commissioning and obtain a separately confirmed
   timed generalist mandate for exactly 30 UTC days beginning on an hour.
   Verify budget, watch cadence, depth for the complete basket, current
   [model competency and current rules](arm-a-qualification.md) and protection. Budget for reviews as well as scans.
   Preserve the signed ARM-A-006 cache for the entire pilot. Require
   a fresh paper account, no prior orders and one position at most.
2. On VM2 migrate through ae008ace0008 and install the API, Mission
   Control assets and private Caddy routes together. Provision different
   random secrets of at least 32 characters via ARM_A_COMPARISON_B_FILE,
   ARM_A_COMPARISON_C_FILE, ARM_A_COMPARISON_EVALUATOR_FILE and
   ARM_A_COMPARISON_REVIEWER_FILE. Give each producer only its own
   credential. Keep the reviewer independent of all producers.
3. Use the authenticated founder channel under /v1/arm-a/comparisons.
   POST /protocol-preview with mandate digest, fee_ppm per side,
   notional_cents, minimum_coverage_pct, sources, policy (digest of
   the frozen policy artifact), parent null and factor baseline. Compare
   the returned plan against the approval. POST the identical body to
   /{cohort}/register before the start. One plan per mandate. Registration
   grants no activation. Record a failure with reason and evidence digest
   at /{cohort}/failure even for abandoned variants. Use a new mandate
   for any replacement. A child names its parent digest and exactly one
   changed factor from policy, challenge or model. Use separate baselines
   for different objectives. Do not pool successive calendar windows.
4. Sources is an object with optional B (assisted Bulletproof) and C
   (research-first) entries. Each binds candidate, admission (registered
   RISK-004 receipt digest with zero requested capital), start and end
   in UTC milliseconds inside both validity windows. Verify independent
   strategy provenance, objective, policy and authorization against the
   source artifacts before registration. The receipt establishes review
   eligibility only. Keep absent strategies unregistered. Never backfill.
5. Install worker/scripts/arm_a_compare.py alongside arm_a_reflect.py
   on VM1 with the pinned Bulletproof checkout. Use the agent's
   reflection.env for SSL_CERT_FILE, ARM_A_REFLECTION_MANDATE,
   ARM_A_REFLECTION_DB, ARM_A_RESERVATION_DB, ARM_A_SIGNING_KEY_FILE
   and ARM_A_BULLETPROOF_COMMIT. Set ARM_A_COMPARISON_URL to the
   private HTTPS origin, ARM_A_COMPARISON_COHORT and the evaluator
   file path in comparison.env. Protect files with mode 0600.
   Install the user service and timer from ops/arm-a. After authorization
   enable arm-a-compare@AGENT.timer for hourly scoring at minute five.
   Check the user journal and Mission Control after the first complete hour.

## Prospective source contract

The isolated B or C process uses the same private URL, CA and cohort with
its own key. Run arm_a_compare.py B or C to read the current public
opportunity. A null result means there is no eligible anchor. Do not expose
A's answer, balances, journal or another source's signal. The independent
strategy must record its own decision before the common deadline.

Use bt.exec.shadow.ProspectiveJournal with the registered candidate_digest,
strategy_digest and source_commit, dataset_digest equal to the snapshot,
and cost_model_digest equal to the cohort. Append one comparison_signal
carrying cohort, route, candidate, anchor, snapshot, listing, action
(enter, abstain or veto), side (-1 or 1 for entry and 0 otherwise) and
probability_ppm (null if unspecified). Seal and retain the original.
Run arm_a_compare.py B --segment PATH or equivalent for C. The bridge
verifies the sealed segment and forwards the normalized signal and journal
digest. VM2 trusts the distinct signer for provenance. Independently replay
the retained segments against the strategy artifacts at review. A changed
submission or a first submission after the deadline is ineligible.

X-Comparison-Signature is hex HMAC-SHA256 over the ASCII SHA256 hex
digest of canonical compact sorted JSON [version, cohort, kind, body].
Version is arm-a-008/v1. Kind is opportunity, signal, inputs, reports or
review. Sign the normalized body including null fields. GET inputs uses
an empty object and GET opportunity uses the route object.

## Reading the score

Each of 720 hours uses the first flat A reservation in its first five
minutes. This conditions comparisons on A's availability. Timeouts never
trigger a replacement. Require the entire registered basket at both ends,
matching revisions, fresh quotes, adequate depth on both sides and drift
within the mandate. The common entry uses the first observable quote
after the shared deadline plus latency, within the execution window.
Exit uses the latest fresh observation available by cutoff plus horizon.
Skip hour crossings to avoid modeling funding. Cash always abstains.
The depth rule follows the largest absolute bid-minus-ask size divided
by total size at or above 0.20, breaking ties by ascending listing ID.

The hypothetical score uses fixed notional divided by entry midpoint.
Longs buy at ask and sell at bid. Shorts reverse those sides. Subtract
fees and impact on both touches. No compounding or position simulation.
Risk vetoes contribute zero. Missing signals contribute no observation.
Use pair deltas only on common slots. Coverage uses all elapsed hours.
Brier scores use explicit P(mid up)=0.6 | ... style forecasts or source
probabilities against the change from the original snapshot to horizon.
Tail loss uses the mean of the worst rounded-up 5% of observations.
Aligned and opposing bets count simultaneous same-listing exposures.
These diagnostics do not measure causal skill or portfolio returns.

Only the paper ledger records fills, fees, funding, turnover and realized
net. VM1 checks acknowledgments and applies versioned corrections.
An unchanged VM2 input digest permits only one score. Investigate cache
conflicts and retain the original evidence. Changes to canonical inputs
invalidate the displayed report and review until rescored.

## Closeout and recovery

After expiry submit /{cohort}/operations with reconciled, shutdown_tested,
unauthorized_orders, violations, evidence digest, previous digest (null
initially) and effort for A and each registered source. Each entry includes
spend_cents, operator_seconds, interventions and discoveries (evidence
digests). Unknown time and spend are null and block review. Reconcile both
directions against the VM1 ledger including any pending acknowledgments.
Check shutdown evidence, every exclusion, journal binding and correction
using founder GET /{cohort}/history. Rerun arm_a_compare.py EVALUATOR.
The independent reviewer submits report digest, evidence digest, verdict
(reject or reviewed), note and previous review digest to /{cohort}/review
through the founder channel with the separate reviewer signature.
No verdict authorizes expansion. Require a separate human decision.

For recovery disable the comparison timer, stop comparison producers,
revoke comparison credentials and remove the comparison routes. Preserve
registry rows, caches and journals. Keep protection and reconciliation
running for any active paper account. Never downgrade a populated registry.
