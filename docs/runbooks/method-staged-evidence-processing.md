# Staged Evidence Processing

## Scope and Status

Released in Swarm `a68f68a` on GitHub main; VM2 API health and affected VM1 worker
restarts verified December 9, 2026. A bounded live reading run has since published
a deferral, not an accepted correction or end-to-end certification. The opt-in method-author path
processes retained evidence in bounded calls before proposing a correction.
It does not change scientific requirements, authorize execution, or stage every
downstream reviewer. Independent review still consumes the original evidence.

## Contract

Set `policy.evidence_processing` to `staged` only in a newly approved,
source-bound contract. The default remains `inline`. Staged processing requires
`author_continuity: reconstructed`; persistent author sessions are not combined
with this mode. Inline episodes retain their eight-call ceiling; staged episodes
may prospectively authorize up to 32 calls. No existing allowance is increased.

1. Verify every source document against its canonical digest.
2. Build a deterministic manifest with recorded digest dependencies. Dependency
   closure conservatively includes the entire retained catalog, including cycles;
   digest references do not assert scientific causality.
3. Split canonical JSON into stable 16 KiB units, preserving document digests and
   byte offsets. Pack units into calls of at most 128 KiB, reduced for context
   overhead. Originals remain intact.
4. Reserve sufficient remaining calls for all unread batches and a correction,
   plus available native-check capacity. Otherwise defer before a paid call.
5. Charge each reading call through existing authority, quota and episode-budget
   controls. Persist source-bound processing receipts and bounded working notes.
6. Resume from completed coverage after interruption. Interrupted calls remain
   charged. New observations add units without rereading unchanged units.
7. Allow correction only after complete coverage. Provide working notes plus
   verified original-source delivery for exact definitions and dependencies.
8. Run existing deterministic diagnostics and separate independent reviews.

Processing receipts establish recorded delivery and model acknowledgement, not
comprehension or scientific acceptance. Notes are not inserted into the scientific
evidence catalog. Publication checks bindings, manifests, receipt/event custody,
call charges and correction coverage. Existing checkpoint, storage, time and work
ceilings still apply; exceeding them must fail explicitly, never truncate science.

## Verification and Commissioning

Tests cover segmentation/reassembly, recorded dependencies, restart reuse,
capacity interruption, insufficient budgets, new dependencies, premature
correction rejection, custody tampering and compact author handoff with original
sources retained. API and worker contract implementations are checked for parity.

A read-only replay of R2's 888,285-byte evidence catalog produced eight batches
at the maximum page size: at least nine model calls including one correction,
before additional investigation or repair. This is a static sizing result, not
a successful model run. Actual context overhead may require more batches.

Before enabling: deploy matching API/worker revisions, prepare a fresh exact-digest
contract with explicit staged-call allowance and deadline, then commission one
retained case. Verify durable processing receipts, complete correction coverage,
fresh independent reviews and terminal publication. Record human interventions
and cost. Do not claim end-to-end autonomy from reader tests alone.

Primary implementation: `worker/src/swarm_worker/evidence_processing.py`,
`worker/src/swarm_worker/method_episode.py`, and
`worker/src/swarm_worker/executors/evidence_reader.py`. Publication verification:
`backend/app/contracts/evidence_processing.py` and
`backend/app/services/alpha_method_tasks.py`.

## Downstream Deliverable Orientation and Trace

`worker/src/swarm_worker/downstream_contract.py` supplies a compact, versioned
orientation at discovery/intelligence/representation, Bulletproof model-call and
standalone reviewer boundaries. It describes the whole intended lifecycle and
the caller's own obligation. Its implementation hash, workspace source, supplied
binding, task/attempt identity and before/after prompt hashes are recorded in
`*.downstream-delivery.json` artifacts. The traces are listed in workflow outputs.
They prove what was prepared for invocation, not that a model understood it.

The approved task contract and current native schemas remain authoritative.
This summary neither changes output schemas nor adds scientific acceptance
criteria. Deterministic execution/publication continue to use their existing
typed artifact and receipt validation; they do not receive an LLM prompt.
No new downstream scientific preflight is claimed by this orientation layer.

Example verification is intentionally narrow: the released worktree at
`4d3898c06a76a5fbc8934e25c0fe15dc36b5ccf3` contains the autonomous
`research/hypotheses/aep_007c_btc_seasonal_quote_volume_volatility_2h.yaml`,
`src/bt/strategy/btc_seasonal_quote_volume_volatility_2h.py` and
`tests/test_btc_volume_volatility_accepted_method.py`. Historical L2-H1 also has
a paired YAML, implementation and focused test file. Existence does not establish
current scientific eligibility or a market-data backtest result. No examples are
injected into prompts in this increment; the delivery trace records an empty list.
Focused verification on that source passed 31 tests across
`tests/test_btc_volume_volatility_accepted_method.py` and
`tests/hypotheses/test_l2_h1_htf_trend_filter_pullback.py`. This is synthetic/local
test evidence, not an observed market-data execution or scientific acceptance.

Swarm verification passed 200 worker tests (12 skipped) and 190 backend tests.
Read-only prospective successor validation preserved R2's exact proposal and
historical charges (two model calls, two tools, zero repairs, 500,000 reserved
work units). The 1,139,412-byte serialized contract produced nine initial batches
at the maximum page budget. No model was invoked and no campaign was activated.

Historical commissioning proposal `ALPHA004-AEP-STAGED-EVIDENCE-20261209` had digest:
`d6794d65f173e205b09b23694b5cd1008345a0144845b9db4143eba78266af41`.
It proposed 16 model calls inclusive of reading, six tools, two corrections and
1,500,000 work units, then fresh separate reviews. Campaign activation remains
separate; no engineering or backtest is authorized by this proposal.

## Observed Closeout - December 10

R2 campaign `3d57cf38-6477-4116-a219-b26bbf645315`, task
`ca117467-ac1f-4da9-8fe6-094b2460c7b1`, published 11 reading receipts after 14 model
calls and three tools, with zero repairs and `await_authority_or_capacity`.
The numerical investigation did not establish the required replay evidence.
Operator reconciliation subsequently closed the expired campaign as
`completed_no_candidate` with `duration_budget_exhausted`; the detailed method
deferral remains immutable. No fresh independent acceptance, engineering or
backtest was produced. Further commissioning requires fresh exact authority.
The [capability preflight and planning increment](investigation-capability-preflight.md)
addresses tool availability and auditable evidence selection, not scientific acceptance.
