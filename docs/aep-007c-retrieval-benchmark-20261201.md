# AEP-007C recovery retrieval investigation

## Status

December 1, 2026: incomplete. No retrieval ranking repair from this experiment
was deployed. Scientific requirements, historical receipts and execution authority
were not changed. No model calls or market-data executions were used for these
benchmarks.

Worker repair `ceea5b0` is deployed separately. It exposes reservation-aware
action capacity to method reasoning; 96 focused tests passed. This does not
certify scientific reasoning or end-to-end autonomy.

## Retained failure

Task `9de8c7ee-89a3-491f-971a-7903634b5fb1` published a deferred method result
after two model calls, two tools and zero corrections. Its search observation
`35dfd801616ef551b2c586d888f5c8c37cec1ad086ca59e97770859b560552f5`
used paragraph filtering and the query:

> moving block bootstrap optimal block length dependent time series sample mean

The returned material included bibliography text and unrelated or fragmentary
methods passages. Its later capacity explanation did not agree with the remaining
call-count budget. Missing scientific support remains distinct from capacity.
The campaign was reconciled to `completed_no_candidate`; that reconciliation was
operator-driven, not proof of autonomous continuation.

## Implementation findings

In `backend/app/services/retrieval.py`:

- `_authorized_projections` ranks the all-term conjunction, but truncates its
  broad OR query to 500 rows without ordering. Ranking cannot recover passages
  omitted from that candidate pool. Repeated identical probes returned different
  candidates; exact causes of each database plan/order change were not traced.
- `calibrated_rankings` ranks by term-coverage confidence before fused rank.
  A low lexical-rank bibliography block can outrank substantive content.
- `hashed_vector` uses 64-dimensional signed feature hashing with a small concept
  dictionary. It is not a learned semantic embedding model.
- Canonical `paragraph` objects include bibliography blocks. This filter alone
  does not establish that a hit contains substantive methodological evidence.

## Read-only production-corpus comparison

Queries used the same systematic-research project, internal access ceiling,
paragraph type and three-hit response. Database transactions were read-only,
with statement timeouts and rollback. These are engineering probes, not
task-bound scientific receipts. No projection was rebuilt.

First experiment: rank all broad matches with `ts_rank_cd` before LIMIT.
This exceeded a 15-second statement timeout. The code was removed.

Second experiment: rank conjunctions of adjacent three informative query terms
as a supplemental pool of at most 100, subtracting that allocation from the broad
500-row allowance. Exact lookup, precise conjunction and graph behavior remained.
Temporary source was evaluated only inside the probe process, not installed.

| Query | Existing seconds | Grouped seconds | Inspection outcome |
| --- | ---: | ---: | --- |
| moving block bootstrap optimal block length dependent time series sample mean | 1.341 | 3.762 | Improved: substantive bootstrap passages entered top three |
| heteroskedasticity autocorrelation consistent covariance overlapping returns | 0.893 | 0.907 | Regressed: references displaced useful overlapping-return material |
| transaction costs momentum strategy turnover | 1.196 | 0.968 | Same top three in this comparison |
| smallest effect size of interest | 0.867 | 1.118 | Still inadequate; glossary/reference material, no established justification |

These are single paired observations, not latency percentiles or a blinded
relevance evaluation. PostgreSQL candidate order and cache state are confounders.
The grouped prototype passed 30 unit tests but failed the cross-query relevance
check; both prototype and its tests were removed rather than shipped.

Useful observed object identifiers for subsequent bounded replay include:

- `44f5eb69-c825-5f38-8441-798a9ef38711`: bootstrap implementation discussion.
- `9224535b-33b3-55b0-9826-89f98a01f7c6`: dependent-process resampling discussion.
- `2e253c5f-155f-5d15-98b9-107c2801adcb`: moving-block bootstrap discussion.
- `64873763-b10b-5ba5-ae73-49d1131a2e3f`: overlapping-return standard errors.

Presence of these passages does not justify the candidate's numeric effect,
precision or block-length requirements. Applicability and any derivation still
require independent review.

Subsequent probes of the unchanged live API separated broad questions into shorter
queries. `block bootstrap` returned substantive resampling passages in 0.701s;
`confidence interval precision` returned general interval material in 1.058s;
`effect size` returned replication-study material in 1.868s; `economic significance`
returned mixed material in 0.851s. These observations show a usable investigation
path, not adequate support for the frozen numeric requirements. They are not
candidate scientific receipts and were not injected as accepted evidence.

The closed episode leaves one model call and two tools unspent. A new initial
diagnostic, search, and verified correction cannot fit that allowance. A replacement
mandate proposal is registered but NOT approved or activated:
`ALPHA004-AEP007C-BOUNDED-INVESTIGATION-20261201`, digest
`b044f4d32e9d59a0312d17b27a05c36667f8ec92c464bae7fd161d3c03c8df9b`.
It requests a separately activated two-hour method-only episode with four model
calls, six tools and two corrections (three calls/four tools additional; old
charges retained), fresh independent reviews and no engineering or backtests.
It expires December 1 at 20:20:28 UTC. No successful outcome is assumed.

## Next acceptance conditions

### Deployment finding after mandate approval

Mandate `b044f4d3...c8df9b` was subsequently approved. Its campaign
`579fa891-0b50-446c-a25d-242849b768c1` is awaiting separate activation, digest
`cd27b1abe620902b3dfedd52be939b70ae7cf36d1215d4382b9ad23715074c24`.

Investigation of the earlier manual reconciliation found a separate operational
defect: the systemd campaign director still used a November 23 image while the
API used the December 1 image. Its logs rejected investigation tools, retrieval
scope, the new diagnostic and context size as an older method schema. Recreating
the API had not recreated this `docker compose run` consumer.

The already-active director was restarted, without enabling discovery. The API
and director now both use image
`sha256:831c6d287bb9d29fb962c35c2c437c80c74362e4edae133b5d4dcc00d1797520`.
The read-only `scripts/check_backend_runtime_parity.py` check passed. Its five
tests cover matching/mismatched images, stopped containers and inspection failures.
The rollout runbook now requires consumer parity checks; a genuine automatic
handoff must still be observed after campaign activation.

### Remaining checks

1. Freeze replayable, access-scoped query/object judgments for more than the
   current hypothesis: methods, economic mechanisms, exact identifiers and
   genuinely unsupported questions. Do not optimize for one bootstrap query.
2. Compare candidate recall separately from final ranking. Test long queries,
   paraphrases, bibliography-heavy documents and explicit asset/date anchors.
3. Measure repeated latency and query plans under bounded concurrency; a result
   cap does not bound database work. Reject timeout regressions.
4. Preserve canonical provenance and lifecycle/access filtering. Distinguish
   substantive text from references without treating references as worthless or
   silently deleting them from the knowledge corpus.
5. Validate reasoning that can reformulate a failed search within remaining
   authority, or report an honest evidence gap. No-match is not infeasibility;
   neither founder approval nor a citation establishes numerical adequacy.
6. Only then commission a bounded successor with exact authority. Closed
   episodes must not be restarted or have their spent allowances refunded.
