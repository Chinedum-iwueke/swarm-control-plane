# Risk Architect methods and reference experiment

Offline development only. No production model calls, keys, policy writes or execution actions. Keep the existing Q02 investigation release and active mandates pinned.

## VM1 methods

From the control plane checkout, run `python3 worker/scripts/arm_risk_ablation.py` to emit the release digest, UTC date and citation pins. Add `--study path.json` to run a study with input like this.

```json
{
  "rows": [[1,-100,20],[2,-40,8],[3,0,0],[4,60,-12]],
  "inputs": {
    "loss_cents": 3200, "collateral_cents": 100000, "leverage": 1,
    "shocks_bps": [500,13000], "cost_bps": 33,
    "confidence_bps": 6250, "block": 2, "seed": 42
  }
}
```

Rows contain strictly increasing timestamps or synthetic indices, strategy net bp and paired benchmark net bp. Use independently verified input. The CLI hashes supplied data and has no archive verification role. The toy confidence level exercises fractional tail weights. Expect 80 bp ES, correlation of −1 and a worst scenario ceiling of 2455 cents. Integer sizing rounds down. Margin and losses round up. Shock magnitudes are adverse, so a short can lose more than its notional. Base margin omits tier rules, liquidation and fee reserves. Historical returns already include costs.

The mean interval uses the 10th and 190th ordered means of 200 seeded circular block draws. Block size counts observations. Gapped, overlapping samples and missing exits can bias results. Treat this as sensitivity analysis. Constant series return null correlation.

## VM2 private registration

1. Review the three local summaries against the dated sources in worker/scripts/arm_risk_references.py. The local review deadline of 30 January 2027 is a project choice. A changed rule requires a new pin. Only topic lookup is available. Citation verification checks local content integrity. It cannot detect silent upstream changes.
2. Use app.services.arm_risk_ablation.synthetic_cases with the manifest reference pins for synthetic development. For a genuine study, prepare independent held-out cases, have the answer keys reviewed and preregister the sample size, effect thresholds, model, time and cost limits. Keep the grading material on VM2.
3. Call register(cases, release, as_of, model, call_cents) and freeze(directory, plan, commitment) once. Retain the commitment independently before dispatch. The directory is a local file record. Production still needs a signed append-only registry and authenticated delivery.
4. Deliver one public job at a time to an isolated VM1 session. Never send private.json or reuse model context between arms. The research adapter run(job, call) accepts a controlled callback. Supply only approved fresh sessions with provider identity checks, cost reservation and timeout enforcement. These live controls are still pending integration. No model callback is enabled by the CLI.
5. Independently replay(job, result) on VM1. Check timing and usage against provider receipts separately. Submit the complete result set to score(plan, commitment, results) on VM2. Include failed attempts. Missing jobs block scoring.

## Interpretation

Compare identical cases across deterministic arithmetic, tools alone, tools plus references, two-pass investigation, and two-pass investigation plus references. The second pass uses a selected block, tail or margin probe. Treatment is visible to a model that receives references. Expected capacities and other answers remain hidden. Compare reference effects within each call budget. Count exact matches gained and lost, new unsafe overallocations, failures, aggregate latency and internal reserved cents. Deterministic arithmetic ignores discretionary restrictions. Its missing-evidence failures are an intentional test of that limitation.

This narrow pilot evaluates exact capacity under explicit constraints. It does not establish institutional competence, portfolio performance or reference usefulness on open-ended decisions. No assessment can grant authority.
