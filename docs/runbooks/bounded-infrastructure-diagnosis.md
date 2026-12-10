# Bounded Infrastructure Diagnosis

Deployed on 2026-12-10 at source `a1cf95c`. Opt-in; the first live commissioning
attempt deferred before inference. Existing campaign approvals do not grant these tools.

## Purpose

Let the existing method investigation session diagnose shared-code and
producer/consumer boundary failures, rather than interpreting every failure as
a scientific defect. It uses the same durable observations, lease checks,
reasoning calls, elapsed-time limits, tool reservations and terminal publication.
There is no additional orchestrator or automatic infrastructure deployment.

## Authority Contract

`MethodTaskContract.infrastructure_diagnosis` binds:

- `control_plane_commit`: an exact Git commit, not a moving branch.
- `source_files`: explicit lists for `control_plane` and/or `bulletproof`, at
  most 32 Python files total.
- Bulletproof source remains bound by the existing `base_ref`.

Only implementation and test paths are allowed. The model cannot supply a
repository location, shell command, environment variable or service name.
The producer must select useful adapter, contract and test files before approval.
This is a bounded inspection scope, not unrestricted repository exploration.
An unlisted dependency requires a separately authorized scope extension.

Both API and worker validate the scope. Its presence requires at least one
infrastructure tool in the approved policy; those tools require the scope.
Legacy contracts omit the new field and retain their serialized identity.
The source scope is included in the existing task contract digest.

Assessment-only commissioning sets `policy.investigation_only=true` and
`max_repairs=0`: reasoning and inspection remain available, but a correction
response fails closed. The independent escalation assessment receives all
recorded investigative observations and the authorized infrastructure scope,
not just the author's repair recommendation.

## Tools

| Tool | Observation or output | Boundary |
| --- | --- | --- |
| `inspect_infrastructure_source` | Complete pinned file with component, commit, task binding and operation ID | Explicit scoped path only; regular Git blob; 64 KiB bound; oversized files report unavailable, never partial content |
| `inspect_diagnostic_boundary` | Resource manifest and complete transitive-evidence capacity preflight, or explicit blocked/unavailable result | Static check only; no calibration or market-data execution |
| `propose_infrastructure_repair` | Durable unverified diagnosis, affected paths, evidence references, proposed change, regression test and verification plan | Requires a recorded investigative observation; never writes a patch or changes a service |

Existing tools remain separately authorized: numerical runtime inspection,
retained evidence reading, native source inspection, synthetic RNG fixtures and
reproduction of the exact registered native diagnostic. Literature is for
methodological evidence, not identification of installed software.

Pinned source inspection proves what that commit contains, not which commit a
running service loaded. Runtime identity requires the separate runtime tool.
Raw service logs, credentials, arbitrary Python/pytest, network tools, database
access, service restarts and source release are not exposed.

## Failure and Recovery

```mermaid
flowchart TD
    A[Exact approved native diagnostic] --> B{Capacity mismatch or nonzero process exit?}
    B -->|No| C[Existing scientific checks and independent review]
    B -->|Yes| D{Explicit infrastructure diagnosis scope?}
    D -->|No| E[Existing deferral or fail-closed behavior]
    D -->|Yes| F[Retain bound failure evidence]
    F --> G[Budgeted reasoning chooses approved investigation tools]
    G --> H[Static boundary replay / pinned source / permitted native diagnostics]
    H --> G
    G --> I[Record unverified shared-code repair proposal]
    I --> J[Explicit infrastructure_repair escalation]
    J --> K[Separate independent repair verification and release authority]
```

Native nonzero process exits retain source, subject, tool, exit code and a stderr
digest. Raw stderr is not delivered to the model. Other integrity failures
(including forged receipts), timeouts and unregistered commands retain their
existing fail-closed handling; this extension does not broadly catch every error
and reinterpret it as repairable.

An infrastructure finding can enter reasoning without pretending the native
diagnostic passed. Candidate corrections still must rerun native checks.
Repair proposals remain in the audit and escalation record but are excluded from
the diagnostic scientific evidence catalog. They do not authorize execution or
constitute independently verified fixes.

## Verification and Remaining Commissioning

Offline tests cover API/worker scope parity, missing authority, traversal/secret
paths, immutable source versus dirty working trees, symlink rejection, oversized
file refusal, complete evidence preservation, sanitized process failure receipts,
bounded investigation-to-proposal-to-escalation and duplicate-checkpoint replay.
Scripted model responses test controller behavior, not reasoning quality.

Next live proof requires fresh exact-digest campaign authority with useful
pinned source files and a bounded investigative budget. Measure source/tool
choice, observed-versus-inferred diagnosis, reproducibility, proposed regression
coverage, charged calls, and independent assessment of the repair recommendation.
Do not claim infrastructure autonomy until that proof succeeds.

Arbitrary sandbox reproduction and autonomous shared-code patch execution are
not implemented here. Reproduction remains limited to registered trusted native
diagnostics, approved synthetic fixtures and static boundary checks; the native
subprocess's minimal environment is not a general-purpose security sandbox.

## Deployment and Commissioning Preparation

- Source `a1cf95c280e532e9561c0a1da7e11d01ed46b0ec` is on GitHub main.
- VM2 API and the three previously active directors were verified on image
  `sha256:4057b27118c35a7f39b982f785c53168fa4ad7cad0f1bb868fa977cad500501c`.
  API health passed. Old director containers exited after their graceful-stop
  timeout; all three services restarted. This was not a timeout-free rollout.
- VM1 method worker restarted at 06:20 UTC and resumed `no_work` polling after
  the brief API recreation interruption. Pre/post rollout active-task checks
  returned no leases. Existing pause settings were not changed.
- Founder approved mandate `1666e35b-67ef-470c-a494-640d5ac6a919`, digest
  `e5f5f6094283e8e51b3449feabdd1bcc17ffc96ac3ca16f95ef3b7ac33968a76`.
  It expires December 10 at 14:22 UTC. Campaign activation is separate.
- Preparation preserves 95 evidence records and the unchanged current proposal.
  The 1,605,752-byte contract validates in both API and worker. Complete initial
  evidence requires 13 staged-reading calls. Bounds are 32 model calls including
  reading, eight tools, zero corrections and 2,000,000 reserved work units within
  two hours, followed by at most one independent escalation assessment.
- `scripts/prepare_infrastructure_diagnosis_commission.py` validates by default;
  explicit registration flags create proposals but never approve or activate them.

No live diagnosis result or standard-default eligibility is claimed yet.

### First Live Attempt

Campaign `2b37afac-e579-4155-8d30-67dae36f48e4`, exact activation digest
`687232180f93c2ce3202c89ad2e91444636aa5a6ac11d80bf15fc89285fa6b8f`, was
explicitly approved and activated. Task `b0ac2a13-0d44-4892-a553-0f3759211433`
published verified result
`16633c482c0f0ef59f015afaf8dd1781218f098380661b6d51ef8cd0f7af6918`:
`deferred / evidence_processing_budget_exhausted`, zero model calls, one static
diagnostic, zero corrections and 250,000 reserved work units. Campaign closure
was automatic; no diagnosis or independent assessment was produced.

The controller's staged-reading guard still required correction capacity, despite
the new read-only mode. The repair permits complete staged reading plus a terminal
reasoning call without a correction reservation in read-only mode only. Ordinary
correction episodes still reserve a subsequent native check. Regression tests
cover staged read-only escalation and forbidden edits. No scientific requirement
or retained proposal was changed. A successor must retain the original deadline
and charges, using only the remaining allowance.

Repair `114af5f` is on main and deployed to the VM1 method worker. Eighty focused
tests passed; a read-only replay of the actual terminal task produced its complete
13-page reading plan without inference or state changes. R2 adds retained charge
lineage, producing 14 initial reading pages. Proposed campaign
`e1e4385d-bc3f-4d50-835e-40dfd738877c`, digest
`ee836582bcd0efdd90137b0dfb27a400bc03b7ee2112df95dc4ae1d47dd4f761`, awaits exact
activation approval. It retains the original 08:23:59 UTC deadline, 32 unspent
model calls, seven tools, 1,750,000 reserved work units and zero corrections.

### Replacement With Candidate-Repair Authority

The founder subsequently requested replacing diagnosis-only commissioning with
bounded repair. Read-only R2 was cancelled without activation; its evidence and
proposal remain available. It must not be activated using the earlier request.

Prospective mandate `e36f00a5-09ca-48ed-ad04-7fff613738d9`, digest
`a650c0b798cd612eb857d6ad96f915c937c23616069a90cc0253a7b93f2710fa`, was approved
by the founder. It permits two new targeted method-correction slots within the existing
allowed fields, native checks, fresh independent specification/causality reviews
and bounded automatic review-driven recovery. It retains the unspent 32 model
calls, seven tools, 1,750,000 work units and original 08:23:59 UTC method deadline.
All 98 evidence records are preserved; API/worker contract validation, dependency
closure and the actual staged-context preflight pass (15 initial reading pages).

The new prospective authority explicitly replaces historical read-only directives;
those records are retained, not rewritten. Frozen science, data, windows and prior
charges remain unchanged. Shared infrastructure changes remain proposals only:
arbitrary sandbox patch execution, engineering, calibration, backtests and
production release are not authorized. Success requires accepted candidate repair
and automatic handoff to the next authorization gate, not merely a diagnosis.

`scripts/prepare_bounded_repair_commission.py` validates by default. Its explicit
registration flags never approve or activate authority; its cancellation flag
targets only the exact unactivated read-only R2.

The founder also approved replacement campaign
`cf6691f5-813d-4357-8a94-6663f7e7ba6a`, exact digest
`13d96f9df691b3d9c5892623c58e2383dc28b71ef00224a7d323be6a355295c6`.
This approval permits candidate-level repairs, not automatic infrastructure patch
application. Standard-default eligibility remains unproven.

### Accepted Repair and Coverage Handoff Boundary

Task `3636e4de-2de9-45ad-8bfd-3a527388c85d` completed a correction without
chat-supplied scientific edits: 15 staged-reading calls, one correction call,
two native diagnostics and one repair. Both independent reviewers accepted
the packet on route `d0ddd962-c537-440e-959b-3ae7362f9fb5`. No infrastructure
investigation tools were used, so their live diagnostic effectiveness is not
established by this result.

The subsequent deterministic publisher rejected the legacy packet's missing
`requirements_clock` dependency. Existing coverage intervals are not a substitute
for the explicit admitted-clock custody needed to bind a successor's requirements.
The controller now records an idempotent `requirements_handoff_blocked` event and
sets `restore_requirements_clock_lineage`, preserving accepted method reviews and
the current native receipt without publishing an engineering-ready handoff.
Source, campaign, review and receipt mismatches still fail closed. A separately
authorized successor must restore coverage provenance, replay native planning and
obtain fresh review before engineering. No backtest has been authorized by this
method acceptance. Regression verification: 237 focused tests passed.

Release `b432399` is on main and deployed to the API and all three API-backed
directors. Live reconciliation now records `restore_requirements_clock_lineage`
with no reconciliation errors; repeated ticks retain one blocker event. The API
is healthy and the four containers share image
`sha256:f739896ce4fa33ab09bedc847eb27089a158b5a48a29a8e64f7f38d50eacbbe6`.

Next mandate `ffa0c1a7-480c-468c-9e5b-0253950a0587`, digest
`743cf8e8623ef3ed3b7739c0578aa016b9d84e2c684ef9fb4372ddc41915ad5d`, was
explicitly approved by the founder and is active. It permits one predictor-only coverage
replay and planning refresh, zero new method-author corrections, fresh reviews,
and separately approved synthetic engineering (eight calls, two repairs,
twelve files, 3,200 patch lines). Expiry is December 10 at 15:18:43 UTC.
Campaign activation remains separate. No market-data backtests, calibration,
source release, orders or promotion are included. Preparation is reproducible via
`scripts/prepare_accepted_method_engineering_mandate.py`; default mode validates
only and `--register` does not approve authority.

Approval of the mandate did not itself start a successor campaign or engineering
task. Clock-bound successor preparation and exact activation remain outstanding.
