# Numerical Definition Review, December 11, 2026

## Evidence and Conclusion

This is an operator inspection, not independent scientific approval or an
executed numerical replay. No candidate specification was edited during it.

- Current method task: `569bd951-e1ed-4b4d-8400-ae29dd8b546a`.
- Verified result: `b2ac6249342a7389f3e41f9084d1d8993869ea725f83219f8e181f36145470ac`.
- Reviewed packet: `fce688389428b53707a65556a2558745c520607f4d1a970ecb6904729fd04fca`.
- Review route: `ec078cb0-3c6e-4c22-ba65-a892d95424ee`.
- Specification review rejected; causality review approved.

Inspection covered every field of the exact current method, its requirements,
planning/representation dependency, prospectively named runtime observation and
the complete two review results. Historical proposals were not substituted for
the current proposal. Native source was read at Bulletproof `82f9557`.

### Log1p

The current control rule requires log1p quote volume in matching and regression.
The estimator names a scalar NumPy log primitive for price returns, but not a
corresponding normative log1p conversion/computation path. It requires exact
control-array bytes and replay; generic little-endian float64 array serialization
is already present. Thus the finding should not be read as "serialization is
entirely absent": the gap is binding this transformation's input conversion,
primitive, ordered computation and verification to that existing byte contract.

There is an available implementation:
`src/bt/experiments/adaptive_representation.py:_apply_transform` converts input
with `pandas.to_numeric`, filters invalid values, then applies NumPy log1p to the
Series. The representation plan names the operation. Neither fact alone resolves
whether the method's independently authored implementation must reproduce that
exact path or another explicitly selected path. Source existence is not a missing
data problem, and installed-library identity is not an observed replay result.

This is a supported specification/binding gap. The session should investigate
reuse of the existing implementation, not assume a new mathematical feature is
necessary. Replacing log1p with a different control would change frozen science
and is outside the prepared scope.

### QR Fixture

The falsification rule explicitly rounds the modular fraction, then says to add
an identity-row contribution when i equals j. It also requires float64 matrices,
a locked runtime, canonical serialization and exact replay. The final diagonal
addition is not spelled out with the same explicit operation/rounding sequence
used elsewhere in this method.

This supports a narrow request to make the fixture construction explicit. It
does **not** prove that two actual implementations produce different bytes. No
such divergence was reproduced in this inspection; ordinary float64 evaluation
may already agree. The successor must distinguish clarification from a scientific
change or a demonstrated numerical failure. It must not fabricate fixture bits.

## Why Recovery Stopped

The prior campaign intentionally allowed zero author calls/corrections and one
native diagnostic. That diagnostic passed. Fresh independent review then raised
the two findings. `alpha_method_recovery.require_recovery_capacity` found no
remaining diagnostic capacity and recorded `native_recheck_budget_exhausted`.
The director retained a candidate deferral and closed the exhausted queue.

This was not evidence that the recovery controller lacked a correction branch:
`correction_contract` and `materialize_correction` already create immutable,
budget-conserving successors from complete rejected reviews. Their permissions
and budgets cannot be inferred from a previous, different campaign.

## Review and Recovery Architecture

`alpha_strategy_review.py` already sends the exact full method packet to both
reviewers and requires every method requirement to be checked. The reviewer named
`strategy_spec` is performing a **method specification** review in this scope, not
yet reviewing a Python strategy. `alpha_method_tasks` requires both approvals.

Keep one coherent current method contract and combined acceptance decision, with
separate independent reviews. Do not merge the author with its verifier or treat
the causal approval as overriding the specification rejection. Later code review
must remain separate because it checks a concrete implementation, not just its
design. Reusing source-bound accepted definitions can reduce repeated discovery
of requirements, but cannot turn old acceptance into acceptance of changed code.

The same recovery pattern applies downstream, with stage-specific permissions:

| Failure | Responsible repair | Boundary |
| --- | --- | --- |
| Method definition or ambiguity | Method episode, targeted artifact edits and fresh review | Preserve frozen experiment and minima |
| Strategy implementation/test defect | Existing engineering episode, focused tests, independent code review | Do not rewrite the approved method to make code pass |
| Shared runner/transport defect | Infrastructure investigation and repair proposal | Separate shared-code validation/release authority |
| Missing data, changed question, exhausted authority | Evidence-backed deferral/escalation | No fabricated evidence or hidden budget reset |

Equivalent implementation choices can be reasoned about within authorized fields.
A different mathematical feature, estimator or acceptance requirement is not
automatically equivalent. Its scientific scope and affected dependencies must be
explicit before independent review.

## Prepared Authority

Mandate `ALPHA004-AEP-NUMERICAL-DEFINITIONS-20261211` was approved and activated:
`1a5efc5e5dc12f81cf64fe3df750aebc0b2e4973dcb24bfcb86c4a484c82f19a`.
Expiry: December 11, 2026, 17:22:29 UTC. Its approved numerical-definition campaign
expired at 11:28:07 UTC; later review continuation requires separate activation.

Proposed two-hour session: 32 model calls including staged reading, eight tools,
two corrections, 2,000,000 work units, fresh independent reviews, and automatic
review-driven recovery within the same remaining allowance. Only estimator and
falsification-rule definitions may change. Mathematical log1p control, question,
experiment, support minima, byte-replay obligations, data and windows stay fixed.
Historical charges are retained, not reset.

The prospective contract preserves all 116 evidence documents and the exact
current proposal. Both backend and worker validators and dependency closure pass.
Initial staged reading needs 19 calls; 13 remain before investigation/correction
usage. These are finite limits, not a guarantee of completion or sufficient room
for every possible second review-driven repair. Actual reading, repair and review
costs must be measured during commissioning.

Preparation script: `scripts/prepare_numerical_definition_correction.py`.
It never approves mandates or activates campaigns. No production code change,
engineering, calibration, market-data backtest, order or promotion is authorized
by preparation. Existing recovery/dependency/requirements tests: 58 passed.

## Observed Correction and Publication Failure

Task `d968f122-91cf-4459-a759-9af1f71de6b9` reached the saved
`ready_for_independent_review` checkpoint after 22 model calls, three tools and
one correction (750,000 reserved work units). This is not scientific approval.
Publication then failed because one result plus 22 automatic delivery traces
exceeded the old 20-reference envelope. No fresh independent reviews ran.

The general repair separates the full inventory from the completion envelope;
see [Artifact Publication](artifact-publication.md). Historical task failure and
charges remain intact. The publication-recovery preparation script verifies and
packages the saved result without further model calls, and prepares a separately
activated static-refresh/review successor rather than extending expired authority.
