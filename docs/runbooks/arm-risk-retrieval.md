# Risk Architect methods and reference experiment

This research path has no policy writes, funding rights, promotion or execution actions. It runs alongside the paper campaign under separate identities and limits. Keep existing Q02 investigation releases pinned.

## VM1 methods

From the control plane checkout, run `python3 worker/scripts/arm_risk_ablation.py` to emit the release digest, UTC date and citation pins. Add `--study path.json` to evaluate this example.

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

Rows contain strictly increasing timestamps or synthetic indices, strategy net bp and paired benchmark net bp. Use independently verified input. The CLI hashes supplied data and has no archive verification role. The toy confidence level exercises fractional tail weights. Expect 80 bp ES, correlation of −1 and a worst scenario ceiling of 2455 cents. Integer sizing rounds down. Margin and losses round up. Shock magnitudes are adverse, so a short can lose more than its notional. Historical returns already include costs.

The mean interval uses the 10th and 190th ordered means of 200 seeded circular block draws. Block size counts observations. Gapped, overlapping samples and missing exits can bias results. Constant series return null correlation. The portfolio helper rebalances two series at a fixed weight each period and floors each period to whole bp. Drawdown starts with equity one. Leverage and fees must already be reflected in the period returns.

The base study excludes closing reserve. The separate margin_with_close method assumes equal entry and mark, using [Bybit estimated closing fees](https://www.bybit.com/en/help-center/article/Initial-Margin-USDT-Contract) for long and short USDT linear contracts. The pilot rounds combined margin up once to whole cents. The method omits tier changes, maintenance margin, funding and liquidation. It cannot qualify an order. Review the four local summaries including the dated [Basel tail risk](https://www.bis.org/committees/bcbs/basel-framework/standard/mar/33/inforce/2023-01-01/published/2020-06-05) and [stress testing](https://www.bis.org/bcbs/publ/d450.htm) sources. The local review deadline of 30 January 2027 is a project choice. Citation pins cannot detect silent upstream changes.

## Isolated pilot

The entry point is worker/scripts/arm_risk_trial.py. Run in new, separate private VM1 and VM2 working directories with Python 3.11 and cryptography. Each run reserves up to 60 subscription calls, each with a 45-second inference timeout, at 50 internal cents each. These are accounting reservations. Provider invoices cannot be inferred from them.

1. Stage the runner and arm_risk_references.py on both machines. On VM2 only, stage backend/app/services/arm_risk_ablation.py as arm_risk_ablation_vm2.py. Keep the answer generator, private plan and grading key there. VM1 receives arm_risk_ablation.py, arm_risk_methods.py, disc010_reason.py and its science, publishing and model_lane dependencies. Keep the source files read only.
2. Use the runner's `init` command on each machine. Exchange identity.json as peer.json over the authenticated management channel. Preserve the identity pins separately. Never copy private.key. Transfer the VM1 manifest as manifest.json to VM2. Run `freeze` on VM2 and preserve the printed digest separately before inference. Only batch.json leaves VM2. It contains signed, shuffled tasks without grading labels. Keep sealed/private.json and sealed/commitment private.
3. Run `run` on VM1 in an isolated systemd unit with a private temporary directory, restrictive umask, protected home, no new privileges and read-only source. Supply ChatGPT subscription auth through LoadCredential as auth. Use the qualification capacity token and pinned TLS certificate for the worker permit. Set SWARM_OPENAI_BILLING_LANE to subscription, SWARM_CODEX_MODEL to gpt-6.3-astra and SWARM_CODEX_BINARY to the approved Codex binary. No trading credentials. Each call creates a fresh Codex home and ephemeral read-only session. The model sees only its structured task, selected evidence and any first-pass probe. The command disables shell, web, plugins, apps and delegation. Only final structured answers, timing, input digests and aggregate usage persist.
4. Crashes spend their reservations. Inspect failures before resuming in the same directory. Existing signed results are skipped and an unresolved reservation blocks duplicate invocation. Preserve failed jobs. Never delete a reservation to force a retry.
5. Recheck the VM1 ledger with arm_risk_trial_audit.py DIRECTORY PLAN_DIGEST. The audit directory contains batch.json, ledger, peer.json (VM2 public key) and worker.json (VM1 public key). Check both keys against the preserved identities. The audit independently rebuilds the evidence and prompts without calling the model. Copy only the ledger into the VM2 study directory. Run `score` there. Copy the signed report.json back into the audit directory and rerun the audit. Never mix identities or reuse a grading directory.

## Interpretation

The pilot pairs ten tasks across deterministic arithmetic, tools alone, tools plus references, two-pass investigation, and two-pass investigation plus references. The second pass uses a selected block, tail or margin probe. The analyst knows whether references were provided. The analyst cannot see the expected capacities, other answers or grading key. Cards are preselected by topic. This tests reference provision, with no evaluation of open-ended search.

Compare exact answers with and without cards at each fixed pass count. Count gains and losses on paired cases. The preregistered test uses two-sided exact sign tests and Holm correction across the two contrasts. Report new unsafe sizes, failures, aggregate latency and reserved cents. Each paired comparison has only ten opportunities. Similar templates limit statistical independence. A tie does not establish equivalence. The study covers explicit capacity constraints and cannot establish institutional competence, portfolio returns or general retrieval quality.

## Independent checks

The backend and worker tests exercise 100 independently keyed random pilot cases and a scripted signed study. Additional numerical tests compare probability-mass expansion, exhaustive cent search, circular block indexing, all contiguous drawdown intervals and a decimal fee oracle. These are independent implementations in the same project. There is no third-party model-risk attestation.

After scoring, arm_risk_trial_diagnostics.summarize on VM2 accepts the checked plan and verified results. It computes descriptive outcomes for complete pairs and completed job latency. Exclude any incomplete pair in this sensitivity analysis. Never replace the frozen result or silently rerun a failed observation. The signer authenticates the runner's record. Provider authenticity relies on the trusted subscription client and its usage counters.
