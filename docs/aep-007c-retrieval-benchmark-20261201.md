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

### Observed commissioning outcome

After exact founder campaign approval, `579fa891-0b50-446c-a25d-242849b768c1`
automatically advanced through successful draft task
`c9f3f577-0bbe-4e92-a559-75a0f35387ea` to method task
`46c2a715-9e47-4c3c-8cad-ad1d97be317f`. The method result digest is
`43ea3ae352ef47d8663bc3bf7b0c47aecbe69162438292e2aa4d2fe21fba8479`.
It deferred after one model call and one diagnostic, with no investigation or
correction. The director then recorded `completed_no_candidate` automatically.
No manual reconciliation was used for either handoff. This proves automatic
orchestration of this deferral, not successful scientific recovery or engineering.

The author now explicitly acknowledges available capacity. Its claim is missing
scientific support/amendment authority, not exhausted calls. Three model calls and
five tools remain unspent, but the closed episode must not be restarted.

### Deferral assessment

Read-only comparison against original review tasks
`e4ec3dde-0734-4eab-8cd5-976cd957005d` and
`c2900cd6-81cb-4d68-82aa-483db4d697bf` establishes:

- The method's sign-only/HAC text conflicts with frozen stronger requirements.
  This is a real specification defect, not a missing-results objection.
- The reviewers explicitly allow canonical methodological evidence or an
  independently justified derivation for dependence treatment. An exact-asset
  publication or observed backtest is not explicitly required.
- Their conditional estimation-only alternative does not override the founder's
  subsequent choice to retain and justify the stronger requirements.
- The author distinguishes missing justification from proven infeasibility but
  declines further investigation. That refusal has not been independently
  assessed and is not proof that no valid derivation or design exists.
- Retaining predeclared thresholds does not establish their economic relevance,
  attainable precision or valid inferential coverage. None is certified here.

`backend/app/services/alpha_method_adjudication.py::adjudicate_method` only routes
a dispute after independent method reviewers reject a packet. It cannot currently
assess an author's self-deferral before a review packet exists. The present
campaign also disallows repeat adjudication. Do not manufacture a ready packet,
reinterpret author escalation as an independent verdict, or silently create a
paid reviewer outside that authority.

The next routing design should distinguish an author-reported evidence gap from
controller-observed capacity exhaustion, retain the claim and its evidence, and
permit an explicitly authorized independent assessment without conferring
scientific approval or execution authority. It must be bounded and idempotent,
preserve reviewer independence and historical charges, and support confirmation
of a legitimate deferral as well as a supported repair recommendation. This is
an identified operational gap. The December 2 increment below addresses
assessment routing; observed scientific assessment remains unproven.

### December 2: independent author-escalation assessment

`method_escalation_policy: independent_once` is an explicit campaign opt-in,
not a new default or permission inherited from historical adjudication. For a
verified deferred method result, `assess_escalation` in
`backend/app/services/method_escalation_assessment.py` locks the campaign and
publishes at most one assessment route per candidate. Reconciliation waits for
that route before preserving the assessment beside the original deferral.
Changed packets are rejected on replay. Closed historical campaigns are not
reopened.

The packet retains the complete initial catalog, directly cited observations,
current proposal, frozen requirements, definition dependencies, original claim,
policy and actual accounting. It also records the source mandate and deadline.
`MethodEscalationReview` is a distinct non-approving result, with evidence-bound
checks for authority, remaining capacity, scientific support and permitted
alternatives. Decisions are `confirm_deferral`, `repair_path_identified` or
`insufficient_evidence`; all have `scientific_approval=false` and
`execution_authority=false`.

The existing independent review executor performs one read-only model invocation
subject to the provider-capacity circuit. The existing method reviewer can opt
into the dedicated capability via a new registered profile; no additional agent
runtime is required. Author identity exclusion and normal routed-profile custody
still apply. Lease start/heartbeat authority validation rejects an expired,
revoked or changed assessment authority, policy or packet.

A fresh campaign can instead use `method_escalation_assessment_requests`, binding
the historical task ID, result digest, packet digest and a new assessment expiry.
This path dispatches before drafting and cannot share that candidate's scope with
authoring, engineering or execution requests. It reads the original terminal
result without renewing its old authority. The assessment campaign and mandate
must be independently activated and current, with matching source and digests.

Read-only replay against real task `46c2a715-9e47-4c3c-8cad-ad1d97be317f`
produced assessment packet
`d007cd58089c56c927a09bb80c4e9e417586b11225562ae995e8e693c6f30279`:
220,373 bytes, 33 evidence documents, five requirements and nine dependencies.
The worker accepted the exact contract using the existing lossless file transport
with a 3,301-byte index. No model was invoked and no live record was mutated.

Focused regression verification: 442 backend tests passed; 93 worker tests passed
with 12 existing conditional skips. This includes current authority rechecks,
wrong-lane and self-review rejection, changed evidence, route replay, all three
assessment decisions, large-packet read-only evidence access, historical
assessment without author reruns, and rejection of scientific-approval output.

Deployment: implementation `3904829` and reviewer registration compatibility
`9ef109f` are on GitHub main. VM2 API and campaign director are healthy/running
on the same backend image
`sha256:e743c6256080fc433ea976103769631d0e9e7dc0685f2a0f4ab3e769d73051f9`;
database current/head both report `d0a2b5f83c71`. The existing VM1 method reviewer
uses package version 1.1.1 and active profile
`134a850b-6cff-4f54-8a02-55e00fabc137`, with both method adjudication and
escalation-assessment capabilities, without action authority. A checkout ownership
problem was repaired only after confirming each partial-update file matched the
incoming commit; no historical records or unrelated edits were reset.

The founder approved assessment-only mandate
`279eeb2f-ac60-4c2e-a5d6-60abcea1bf85`, digest
`f016568093180e23995da0e30fba209ebc22f2e2c14fc5260f335aa3294a96fa`.
Campaign `fcfb228a-afa3-4d98-b436-27ada1724fd0`, digest
`ed8f9cf155153bcf3ddb72724324feb84765899e5072d5bfd5db23a03c19b19c`,
was activated after exact founder approval, with an assessment deadline of
December 2 at 12:42 UTC. It allows one independent read-only assessment call,
not new drafting, authoring, corrections, diagnostics or execution.

The automatic reviewer task `450e59fe-e3af-4cb5-95cd-84b8d641b318` failed before
producing an assessment: the provider rejected its nested output schema because
defaulted `schema_version` was not included in `required`. Repair `20e855a`
requires explicit properties recursively for all independent-review output
schemas; 44 worker tests passed with 12 conditional skips, and the reviewer was
restarted with the repair. This is a transport failure, not a scientific finding.
The attempt stays charged; it was not automatically retried.

The live director, on failure-handling repair `3533276`, recorded
`needs_attention / repair_method_escalation_assessment`, retained the exact failed
task and route, and did not stall indefinitely or invent an independent receipt.
API and director image parity was verified at
`sha256:ebfefa409ba7fe0f83f4e88dafb8d28138b0e5bb7b37fed54661669eece441d1`.

Replacement assessment-only mandate `d7e5b454-5f20-4cbd-b999-7a3fae79aa96`,
digest `663be485e6fef29abfce9a8d57d7a7aa018dbdc57dbf93d1ab3ef9d6ade2be8c`,
was approved on December 2 at 11:12 UTC. It explicitly adds one assessment call without
refunding the prior attempt or extending the December 2 18:37 UTC mandate expiry.
Campaign activation was separately approved for R2 campaign
`14716d60-cd8c-4222-8a9f-86c24045cf1b`, digest
`97431188c4edc06c9ddfd326ce592d49f8b7b5186ce2899b35efd3a47a24ab28`,
and applied at 11:55 UTC.

Reviewer task `07a52259-465c-48ad-b86b-4ec093b0ea21` succeeded in 158 seconds;
review digest `f4cd9a41d1c90ff13eac5cb4179fe0820f66d42c30aad73023f0fd68cfe90f4f`.
Its decision was `confirm_deferral`: the retained evidence does not justify the
frozen 0.20 standardized-effect/precision choices or the 24/48/96-bar bootstrap
design, and the sign-only HAC alternative contradicts those obligations. This
does not establish empirical infeasibility or exhausted capacity. The reviewer
requires canonical evidence or an independently reviewable derivation before a
coherent correction can proceed; it does not establish that such a correction
will succeed. Stronger requirements remain unchanged.

The director automatically recorded `method_escalation_assessed` (event digest
`bf0c0def88b15c42d3779fcdc166ff0bf68d955dd5e17e8778c9c8f0f26e276d`),
retained deferred attempt `59d8e4b3-cff7-4539-8a7e-fdc70f011912`, and closed the
campaign as `completed_no_candidate`. This proves live assessment transport,
evidence-bound publication and safe deferral, not scientific acceptance.

Remaining work: a justified, separately authorized correction. This increment
records advisory evidence and does **not** automatically execute a recommended
repair, certify the author's scientific claim, produce an accepted method,
authorize engineering or start a backtest. Bounded repair continuation must use
an explicitly authorized successor and preserve prior charges and findings.

### Retrieval acceptance checklist

### Explicit reasoning comparison, December 2

Follow-up assessment campaign `5081d17d-8753-4568-a1e6-31fd5a851407`
was separately approved. Assessment task `ba58df99-4e67-40d6-8ab6-86ee86a003c1`
published review `f7189a1fd29868b4e6200b6a952d6bfd97f9fc5d3e073a3c3c5db3e33a72fa47`
with `confirm_deferral`. Its description of the current proposal as HAC/sign-only
is contradicted by the retained current proposal
`2c8149662f1c7d32c273b87762b9439324ae27cdded4ab9bff2e15a55fac9862`,
which retains the bootstrap and 0.20 thresholds. Recovery preserved this proposal;
the erroneous interpretation is not evidence of a proposal rollback. Scientific
justification remains separately contested. Neither this observation nor the
assessment grants scientific acceptance or execution authority.

The earlier current-proposal guide covered method review, not escalation
assessment. The follow-up repair applies it to assessment as well and places the
exact current proposal beside its digest in the prompt. Full historical evidence
remains available. Regression tests check prompt content and authority boundaries;
they do not establish that a future model will interpret evidence correctly.
The assessment allowance is consumed; no automatic paid retry is authorized.

Optional task-bound reasoning effort shipped in `0b3fd09`. Omission preserves
legacy serialization; an explicit value changes the approved contract digest.
Tests: 57 worker and 175 backend passed. Campaign
`fcac0fec-7ae5-40f3-abff-3f44b09ee8a9` was separately approved and activated with
`high`; the Codex runtime banner confirmed that setting. This is not proof that
earlier unset calls performed no reasoning, or a controlled causal benchmark.

Task `2180cf36-b5b2-4d8c-8e6e-38bf4956393f` performed a scoped periodicity search,
one correction and native diagnostics with two model calls and three tools.
Verified result: `21052d4c3601945c56c4e145db740f9a934bdd18a0176cc444b55011cf77d86b`.
The director automatically routed independent specification and causality
reviews (`4b41f7a2-e771-4255-8bf7-87ae6a63acdb` and
`12e5355f-c170-42fa-b7d6-fab6639a4f98`). Both rejected scientific justification;
they differed on whether the revised packet preserved the frozen obligations.
That disagreement requires evidence-level checking, not automatic dismissal of
either review or automatic acceptance of every claim.

Automatic post-review correction task `35e65949-db02-4126-8848-9f7711d48632`
inherited `high` and only remaining budgets. It deferred after one model call
and one diagnostic; verified result
`f3e791ea03f5da33298ed16b3946331f1ca484ae44188878a76977967e2cd1c4`.
The campaign closed `completed_no_candidate`. Total across these two method
tasks: three author calls, four tools and one repair. Separate reviewer calls
are additional, not included in those author counters. No engineering,
calibration or backtest occurred. The observed autonomous segment is
investigation -> correction -> native diagnostics -> independent reviews ->
bounded post-review correction -> retained deferral, not scientific acceptance
or end-to-end discovery-to-results certification.

The separately approved assessed-investigation campaign
`a9797d65-29c6-4a36-9589-32c35be807fd` activated on December 2. Its method task
`11e81b83-4276-4b6f-870c-78a272b520c1` retained another author deferral after one
model call, one diagnostic and no correction or new investigation. Publication
then failed with `Method result exceeds bounded expanded transport`.

The retained diagnostic history contains nested catalog envelopes. One-level
compaction left a 593,577-byte result; dependency-ordered compaction reduces it
to 251,717 bytes without dropping evidence or increasing transport limits.
Offline API custody replay reconstructed the exact real checkpoint. Regression
coverage includes nested history, reverse transport order and cycle rejection:
35 worker and 174 backend tests passed. This repairs publication, not the
scientific justification or the author's failure to investigate. Repair
`b4c35bd` was deployed to the API, director and method worker. API/director image
parity passed at `sha256:957516034919589e2af42b6e7ded74a8fa6631d0d04684535ec5fddb628e1c38`.
Governed recovery under the unchanged, unexpired contract republished the exact
terminal checkpoint on attempt two, without another model or diagnostic call.
Verified result digest:
`81986c598a4db0365f51239becf3dbdd2987765690cd2751b23da3ea03db69f7`.
The director retained the deferral and closed `completed_no_candidate`. No
scientific acceptance, engineering completion or backtest is implied.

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
