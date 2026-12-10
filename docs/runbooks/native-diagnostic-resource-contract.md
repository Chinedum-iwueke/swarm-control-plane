# Native Diagnostic Resource Contract

Status: worker `3752ae1` pushed to main and deployed on VM1 December 10, 2026;
VM2 checkout synchronized. Bulletproof `82f9557` passed its full suite and is on
GitHub main. The separately approved continuation reached native readiness and
both independent reviews automatically. Specification accepted; causality rejected
a quantile-arithmetic definition. Resource handoff passed this case; overall
scientific acceptance remains withheld.

## Boundary

`diagnostic_resources.py` is a versioned, byte-identical validator in the worker
and Bulletproof. The worker reads the validator at the task's pinned Git commit,
not from an uncommitted checkout. A differing validator requires a compatible
release; sources predating this contract retain their legacy 16-document cap.
Source lookup failure is a capacity/compatibility deferral, not an author retry.

The v1 limits are 1,024 documents, 1 MiB per document and 3 MiB for the complete
canonical request-plus-catalog envelope. These are resource ceilings, not targets
for scientific prose or evidence count. Each content hash is verified. Nothing
is truncated, sampled, summarized or deleted to fit. Unrelated historical
documents remain in the durable episode; native processing receives the complete
transitive closure of referenced evidence, not an arbitrary first-N subset.

Existing segmented transport handles envelopes above 256 KiB, within the 3 MiB
decoded/5 MiB wire ceilings. Segmentation is lossless transport, not permission
to exceed aggregate memory capacity. Oversized dependent work is preserved and
deferred; automatic execution across aggregate ceilings is not implemented.

## Checks and Recovery

The method adapter checks known native dependencies before returning initial
review findings to a paid correction call. It repeats the check after a corrected
proposal is submitted, and the native client validates again before launching
the subprocess. If the initial specification is malformed, its final dependency
closure may not yet be computable; corrected proposals still cannot bypass the
submission check. Newly selected references can grow the closure after authoring,
so preflight cannot guarantee every later packet fits.

Capacity failures publish `native-diagnostic-capacity-v1` with measurements,
proposal identity, responsible component and a source-bound recovery condition.
The episode returns `await_authority_or_capacity`, retaining evidence and prior
charges. Incompatible versions fail closed. Invalid content hashes remain
integrity failures, never scientific rejection or permission to drop evidence.

Author context receives the resource contract and instructions not to sacrifice
scientific completeness. Independent review and execution authority are unchanged.

## Validation

- Worker regressions cover 19/300/1,024 complete transitive documents, each
  overflow dimension, corrupted content, pinned/legacy/mismatched versions and
  capacity deferral before native execution or paid authoring.
- Native regressions cover the same cardinalities, overflow and custody checks.
- The retained December 10 corrected proposal with 19 documents and a 383,348-byte
  envelope returns native `ready` in offline repaired-code replay. No scientific
  review or live source-bound acceptance follows from that test.
- See [commissioning record](../investigation-planning-commissioning-20261210.md)
  for the original blocked outcome and subsequent release/commissioning status.
- Release checks: 196 focused worker tests; 31 focused native tests; complete
  native suite 2,267 passed, 37 skipped, 17 warnings in 1,525.07 seconds.
