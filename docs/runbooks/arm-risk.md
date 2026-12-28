# Managed paper Risk Architect

ARM-RISK-001 through 006 and 009 extend the Arm A simulator. The founder
controls the outer limits for each account. An architect proposes tighter
limits, a separate reviewer challenges the evidence, and the founder decides.
Neither role can place orders or create mandates. No pooled budget, automatic
tightening, certification or live routing is included. Keep slot five isolated
from these roles. Existing generalist, research-first and self-managed
admission rules remain separate.

## Prepare the machines

* On VM2 apply Alembic revision ae009ace0009 after ae008ace0008. Configure
  ARM_RISK_REGISTRY_KEY_FILE with a dedicated server signing secret and
  ARM_A_ARCHITECT_PUBLIC_FILE and ARM_A_REVIEWER_PUBLIC_FILE with distinct
  raw Ed25519 public keys encoded as hex. Protect and retain the keys for
  replay. Missing or changed keys invalidate verification. Deploy the matching
  Mission Control backend and static assets to hosted and companion clients.
* On VM1 pin BT_ROOT and ARM_A_BULLETPROOF_COMMIT to the same clean
  Bulletproof revision used by VM2. Install the worker arm-risk extra in the Bulletproof runtime with its dependencies.
  Use two isolated service accounts with different SWARM_CODEX_HOME,
  SWARM_AGENT_TOKEN and owner-only ARM_RISK_ROLE_KEY_FILE files containing
  raw Ed25519 private seeds as hex. Each needs its assigned ARM_RISK_IDENTITY,
  ARM_RISK_ROLE (architect or reviewer), ARM_A_ARCHITECT_PUBLIC_FILE,
  ARM_A_SIGNING_KEY_FILE for public evidence verification, SWARM_CODEX_MODEL,
  ChatGPT subscription authentication and an HTTPS SWARM_API_URL with ordinary
  worker capacity admission. Keep founder credentials, trading access and
  the other role's private key out of each process. The named identities and
  key custody must be verified operationally.
* VPS1 continues to supply signed public ARM-A-002 frames and venue captures.
  Keep model calls, policy keys and founder authority off VPS1. Use fresh
  feed evidence after authorization. Replaying a fixture cannot qualify a venue.

## Issue and review one version

Use the authenticated VM2 founder channel under /v1/arm-a/risk. Retain
the full original evidence and returned JSON in protected storage.

1. Prepare the Authority object defined in backend/app/api/routes/arm_risk.py.
   Specify registered agent UUIDs in slots 1 to 4, objective, virtual endowment
   per agent, gross, loss, daily and total caps and buffer in USDT cents,
   products, future UTC millisecond window, hold seconds, quote age, shock
   assumptions, margin mode, venue leverage setting and independent effective
   ceiling in basis points. Pin the source commit, rule version and canonical
   environment, history and source digests using institutional.receipt.digest.
   Use null previous on first issue, then the latest event digest for that
   contract and roster. POST /authority-preview, inspect the exact record,
   and POST the unchanged object to /authority/{digest} upon founder approval.
   Save the returned event as authority.json.
2. Assemble inputs.json using the shape in backend/tests/fixtures/arm_risk.json.
   Include environment, frame, capture, account and history. Each row contains
   the outcome availability timestamp, net outcome and paired benchmark in
   integer basis points, in increasing time order. The source manifest binds
   the original artifact digest, history digest, benchmark name, horizon_seconds,
   available_ms and unit net_bps. The operator and reviewer must check the
   upstream artifact, costs, selection process and applicability. Digest
   checks alone cannot establish these. Paper proposals require flat accounts
   at the approved initial equity. Study mode can model encumbered balances.
3. Run the first command as architect and POST the resulting signed JSON to
   /submit. Continue only on a proposed result. Use the original signed file
   and identical inputs for the second command as reviewer. POST its output
   to /submit. Use a new output path per invocation. Each role can use one
   structured call with a 120-second deadline. No automatic resubmission.

       python worker/scripts/arm_risk_policy.py authority.json inputs.json proposal.json
       python worker/scripts/arm_risk_policy.py authority.json inputs.json review.json --proposal proposal.json

4. Inspect findings and proposal in Mission Control. Rejection, stale rules,
   missing signatures or a failed reproduction block approval. Use a fresh
   authority revision to retry. POST /decision/{review_digest}/approved or
   /decision/{review_digest}/declined before start. Approval requires the
   original specification proof to remain current. For paper only, copy
   record.policy verbatim into the architect experiment, obtain both final
   signatures over the experiment compilation scopes and confirm the exact
   mandate under [the experimental runbook](arm-a-experiment.md). Use the
   review digest as the prospective comparison policy. Normal competency,
   quote freshness, watchdog and reservation gates still apply.

## Interpret the replay

The simulator requires 30 to 10,000 paired observations with wins, losses
and defined correlation. Insufficient evidence leads to abstention. Check
the fixed fractional and volatility-target ceilings against the observed
payoff, volatility, correlation and mean worst 5% net loss rounded up to
whole observations. Drawdown paths use consecutive complete ten-observation
blocks, reset to initial equity, and count actual depletion as ruin. Wilson
intervals for wins and ruin are descriptive. Dependence, overlapping horizons
and selection bias can make them too narrow.

The simulator searches executable lot increments within depth and limits.
It charges round-trip fees, adverse funding, existing and pending exposure,
and the most conservative maintenance rate with no deduction or hedge credit.
It checks gaps through stops, simultaneous losses, lost depth, partial fills
and an outage with double gap and slippage, triple funding and a 50 bp
collateral haircut. Liquidation distance is a stress bound. A stop cannot
guarantee exit. At 1×, 1,200 cents of notional requires 1,200 cents initial
margin before costs. At 3× the same exposure requires 400 cents. Tripling
notional at 3× restores the original margin and increases loss exposure.
Only 1× cross paper can enter the mandate flow. Higher settings up to 10×
and isolated mode are offline study contracts.

Use the Arm A policy view for the latest 50 authorities, signatures, review
state and scenario results. Follow the linked mandate and episode receipts
for requested and permitted quantity, binding rule, vetoes, remaining limits,
margin and reflections. Check observation times before interpreting any
balance. Missing or old data cannot establish current headroom. A failed
margin check freezes new risk and invokes the existing protective path on
eligible fresh depth. Inspect the journal and reconcile any outstanding
reservation before restarting. Never edit signed event history.
