# Investigation Capability Preflight

Status: released as `5b7d54a` and deployed December 10, 2026. A bounded live
commissioning observed appropriate runtime/source selection, initially blocking
on a native evidence-catalog limit. After the shared-resource repair, an approved
zero-author continuation reached both reviewers automatically: specification
accepted and causality rejected a quantile-arithmetic definition. Overall method
acceptance is incomplete; the corrected-source handoff is demonstrated for this case.
No expired campaign has been resumed or historical specification overwritten.
See [commissioning record](../investigation-planning-commissioning-20261210.md).

## Contract and Ownership

New method contracts may declare `investigation_obligations`. Each mapping names
an existing requirement, its evidence source, permitted tool, verification stage,
owner and recovery condition. For example, after adding a reviewed `runtime`
requirement to a prospective contract:

```json
{
  "requirement": "runtime",
  "source": "runtime_identity",
  "tool": "inspect_numerical_runtime",
  "stage": "method",
  "owner": "numerical-runtime custodian",
  "recovery_condition": "Authorize runtime inspection and bind its observation before method review"
}
```

The approved contract producer owns this mapping; model output cannot grant a
capability. API and worker validate the same source/tool compatibility rules.
Literature search cannot be declared as a runtime-identity investigation route.
Unknown requirement keys, duplicate mappings and malformed ownership are rejected.

Before the initial native diagnostic or model call, the method executor checks
whether current-stage obligations have their tools in the approved allowlist.
Missing tools produce an evidence-backed `await_authority_or_capacity` deferral
through the existing durable episode and publication mechanism. The deterministic
preflight retains the existing diagnostic reservation; it does not make a paid
call. Engineering/execution obligations remain explicitly later-stage work.

Authors receive the mappings and evidence-source routing guidance. The existing
typed escalation mechanism remains the way to report new capability gaps; agents
cannot install tools, launch shell commands or enlarge their allowlist themselves.

## Read-Only Numerical Runtime Inspection

`inspect_numerical_runtime` accepts no arguments. Its adapter invokes only a fixed
worker-owned probe using the configured native Python, isolated import mode and a
minimal environment without credentials. It records Python/NumPy versions, build
configuration and hashes of selected loaded numerical binaries. File count,
hashed bytes, output size and wall time are bounded; cancellation kills the probe.
The observation is bound to task, source, mandate, contract and operation through
the existing evidence-digest mechanism.

This identifies an observed runtime, not an approved future execution environment.
It does not run QR, calibration, market-data experiments or independent replay.
It does not establish bit-identical output across CPUs, thread configurations,
implementations or deployments. Such claims need separately specified checks.

## Evidence-Selection Planning

New model-produced inspections require a structured plan: the claim, required
observation, evidence source, source component, tool justification, interpretation
of possible results and remaining uncertainty. The plan accompanies the existing
tool request; it does not require another model call or grant any capability.
Requests and plans are retained alongside observation evidence references and the
proposal digest, and returned to subsequent reasoning calls. Existing durable
requests without plans remain readable for compatibility.

Session guidance requires agents to compare observations with their plans and
revise subsequent investigation accordingly. Multiple sources can be investigated
sequentially; unfamiliar obligations may describe new evidence needs, but cannot
invent tools or permissions. Missing capabilities use the existing escalation
path. Duplicate inspection detection still uses proposal, tool and arguments,
so rewording a plan cannot bypass it. Independent review remains separate.

Structural validation is not proof of correct evidence-selection reasoning.
Regression tests cover plan retention through investigation/correction and replay;
The December 10 session selected runtime inspection followed by exact retained
evidence retrieval without scientific steering from chat. Broader mixed-source
and unfamiliar-obligation commissioning is still outstanding. The initial packet's
19-document closure exceeded the old 16-document limit; source-bound continuation
at `82f9557` passed the repaired resource contract and received fresh separate
reviews, without new author calls. See the commissioning record for mixed verdicts.

## Verification and Limits

- Release verification: 178 focused worker tests and 191 backend method-task tests passed.
- Tests demonstrate missing-capability deferral before model/native calls,
  source/tool mismatch rejection, later-stage separation, API/worker parity,
  legacy serialization compatibility, bounded probe output and timeout cleanup.
- A read-only adapter probe observed NumPy 2.2.6, OpenBLAS 0.3.29 and six hashed
  numerical binaries in the configured Bulletproof environment. This was not
  registered as campaign evidence or scientific acceptance.

Legacy contracts omit this field without changing their digests. Reports expose
unmapped requirements rather than claiming complete capability coverage. The
system does not yet derive reliable mappings from arbitrary scientific prose.
New commissioning must explicitly carry the reviewed mappings and authorized
tools. Broader discovery/requirements producers still need to populate these
mappings before this can be claimed as a universal upstream safeguard.

Implementation: `worker/src/swarm_worker/investigation_capabilities.py`, mirrored
in backend contracts; `executors/alpha_method_design.py`; `numerical_runtime.py`
and `numerical_runtime_probe.py`. No new orchestration framework is introduced.

## Deployment receipt - December 10, 2026 UTC

Source `5b7d54a` was pushed to GitHub main and fast-forwarded on VM2. API image
`sha256:0883594f874a23ccf784d69123d1174756a60c94ba9fdf33cfd246c058a53bf0`
is healthy; the previously active discovery director and derived-state orchestrator
were restarted and verified on the identical image. The VM1 method designer was
restarted and reports `no_work`. Active-task API checks returned no leases before
and after the API rollout. No schema migration or authority change was needed.

The derived-state service exceeded its graceful-stop timeout before successful
recreation; its new process reported reconciliation `no_change`. This is a rollout
caveat, not a silently clean restart. The already failed campaign-director and
deployment-architect units were not started or repaired by this release. Other
historical one-off containers are not covered by the parity claim. Existing pause
and authority settings remain unchanged. No paid inference, backtest or trading
operation was commissioned.
