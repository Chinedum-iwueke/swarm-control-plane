# Scientific completeness: SCI-001 to SCI-006

Scope: new campaigns with native requirements method requests
(`requirements_feasibility_v1`). The registration service binds
`scientific_completeness_v1` before computing the campaign digest. Existing
registrations and verdicts retain their original scope. Design-adequacy-only
episodes, historical assessments and unrelated strategy reviews are not
retrospectively certified. Deploy the matched API, director, method worker,
reviewers and engineering verifier before commissioning. Never use mixed versions.

## What is checked

1. SCI-001: derive an inventory from each current proposal, not a historical
   review summary. Each scientific field, declared variable, quantile gate and
   detected cross-field topic gets an ID. Source and planning bindings remain
   the native contract's responsibility. The episode retains the inventory under
   its content digest. A subsequent edit changes the proposal binding.
2. SCI-002: explicit dependencies can be declared in permitted method text,
   e.g. `[[sci:spread <- target_equation]]` and `[[sci:rank <- spread]]`.
   The declaration supplements the actual computation; it does not define it.
   Duplicate, shadowed, dangling and cyclic declarations block readiness.
   UTC hour controls require an explicit binding to one of the two supported
   clocks via `utc_hour := hour_utc(<timestamp>)`. Neither is a default.
   Reviewers must assess consistency with frozen semantics. Changes to frozen
   controls or unsupported clocks require escalation, not guessing.
3. SCI-003: each reviewer independently supplies ordered synthetic outputs for
   applicable registered probes: UTC rollover, strict tail ties, log1p, rank and
   binary64 rounding. The validator recomputes expectations without evaluating
   model code. These are limited mathematical probes, not strategy execution,
   calibration, scientific validity, or a substitute for later runner parity tests.
4. SCI-004: each reviewer must cover the full inventory, supply current field
   excerpts, direct dependencies, distinct alternatives and resolutions.
   Verified means the fixture matched; justified means reasoned, not executed.
   Unresolved and contradictory items require a linked rejection. Pending
   empirical obligations remain in subsequent execution gates. The worker,
   backend and engineering verifier check the packet rather than a verdict label.
5. SCI-005: coverage and authority deferrals take priority. Static issues join
   retained reviewer findings. Only existing authorized method fields can be
   corrected. Each edit goes through diagnosis again, then fresh independent
   review. No new budget, authority or conclusion is inferred. A malformed
   reviewer response is a contract failure, not a scientific rejection.
   Capacity beyond 64 obligations or 32 diagnosis findings must be escalated;
   automatic multi-packet verdict aggregation is not implemented.
6. SCI-006: replay retained tasks using the read-only command below. Compare
   historical decisions with inventory issues, not with inferred correctness.
   Count unique proposals and independent lineages separately.

```sh
PYTHONPATH=backend backend/.venv/bin/python scripts/replay_scientific_obligations.py --limit 28
```

Optional repeated `--task-id UUID` selects exact registered records. Run only
in an authorized database environment. The script starts a read-only transaction,
verifies retained packets and completed reviews, and emits identifiers and counts
only. It does not call models, register tasks, update history or execute trades.

## December 12, 2026 regression observation

18 reviewed packets (16 distinct proposal digests) from the retained method
lineage: 2 double approvals, 16 with at least one rejection. All lacked the new
machine-readable hour binding. This includes the identical proposal under
`c4255940` and `6488c5bd`. This is a migration signal, not a count of 18 proven
scientific errors. A written convention without the new syntax can be flagged.
Novel prose, undeclared variables, deceptive or incomplete justifications, and
contradictions outside registered probes still require independent human or
model judgment. Synthetic controls do not establish generalization.

## Commissioning acceptance

Observe an authorized correction on the retained case without supplying
the timestamp choice. Verify the new receipt, native plan and both independent
decisions on the same corrected packet. Inject a stale verdict and a missing
dependency offline; neither may pass. Repeat on materially different methods,
including valid controls, before broad rollout. Track missed defects, unnecessary
deferrals, review failures, author calls and interventions. Approval of an
experiment or engineering work is separate from passing these checks.
