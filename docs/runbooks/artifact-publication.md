# Lossless Artifact Publication

## Contract

`WorkflowExecutionResult` is the internal evidence inventory, not the network
envelope. `WorkflowCompletionResult` retains the 20-reference wire ceiling.
`WorkerService` alone turns the full inventory (including execution logs) into:

- The primary method result reference, when present.
- `artifacts/publication/manifest.json`.
- `artifacts/publication/evidence.zip` containing every original file and index page.

No artifact is discarded to satisfy the completion limit. Manifest pages contain
up to 100 entries with relative path, SHA-256, byte size and purpose. The root
binds page hashes, the archive hash, complete inventory hash and total count.
Files are hashed while streaming; unsafe paths, symlinks, changed content,
incomplete pages and altered checkpoints fail closed. Repeated construction is
deterministic. File size, metadata and storage/transport budgets still apply;
this is not a claim of unlimited disk or network capacity.

## Producer and Consumer Agreement

Before execution, the worker compares its transport contract with authenticated
`GET /v1/agent/artifacts/transport-contract`. Incompatible budgets stop before
authoring. Worker artifact-request validation matches backend limits. Cross-package
tests prevent drift in these publication contracts; they do not establish that
every unrelated contract in the system has been audited.

The shared publisher registers every original file and page, followed by archive
and manifest. The final manifest registration is the inventory commit marker.
Registration replay under the task lock returns the same artifact rather than
inserting duplicates; changed content at the same attempt/location is rejected.

Authorized consumers can retrieve the complete inventory through:

`GET /v1/tasks/{task_id}/artifact-manifest?attempt_number=1&offset=0&limit=100`

Follow `next_offset` until null, preserving the returned manifest identity, and
verify SHA-256 of the canonical concatenated inventory against `inventory_sha256`.
An incomplete registration returns HTTP 409, not a misleading partial manifest.
`read_manifest_page` supplies local hash-checked retrieval of index pages and files.
Archive/file bytes remain in the existing workspace artifact storage, not in Git;
the API serves inventory metadata, not unauthenticated filesystem downloads.

## Retry and Authority

A digest-bound publication checkpoint records the completed result, source,
task/contract binding and manifest identity before registration. Transient API
failures retry publication three times with lease heartbeats. A pending pointer
also survives a new lease workspace for the same task/source/contract: the complete
verified files are copied, original attempt provenance is retained, and the
executor is not invoked again. Changed task/source/contract bindings cannot reuse it.
Successful terminal acknowledgement clears the pending pointer. Publication
failure is reported as `artifact_publication_pending`, not scientific failure.

The checkpoint does not override lease, task, mandate or campaign authorization.
Expired scientific authority needs a separately approved continuation; publication
recovery is not independent scientific acceptance. Publication checkpoints and
archives must remain with the task workspace's normal retention policy.

## December 11 Regression

Task `d968f122-91cf-4459-a759-9af1f71de6b9` saved a corrected method and ready native
diagnostics, then failed while constructing the old 20-reference result with
23 references: one method result plus 22 delivery traces. The trace producer was
deterministic instrumentation, not an LLM selecting an invalid output length.

`scripts/prepare_publication_review_successor.py` verifies the saved checkpoint
against the complete backend method-result consumer, builds the lossless inventory
without a model call, and optionally registers a **pending**, zero-author-call
review successor. It does not change the failed task's historical state, activate
authority, or claim review acceptance. One new static refresh and two fresh
independent reviews remain subject to the successor's exact approval.

## Verification and Rollout

Regression coverage includes the original 23-artifact failure, the maximum
32-call method session plus result, a 513-file paged inventory, repeated publication,
cross-lease recovery, corrupt/missing content, unsafe paths, changed bindings,
producer/consumer mismatch before execution, API idempotency and incomplete manifests.

Deploy API first, verify its advertised contract, then restart idle workers using
the updated package. Follow `alpha-001-real-data-campaign.md` for the compose API
rollout and `m12-research-knowledge.md` for long-lived director image parity.
No database migration or Bulletproof source transition is needed. Keep model and
scientific scopes unchanged. Record actual deployment verification separately.
