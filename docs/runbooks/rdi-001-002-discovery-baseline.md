# Daily discovery routing and retrieval baseline | 2026-12-20

Scope: RDI-001 and RDI-002A through D only. Local changes, not rollout evidence.
No new model, agent, approval, experiment or automated surveillance disposition.

## What actually fed the daily channel

VM2 read-only 30-day observation: 30 proposal_created events, all static_fallback,
all candidate_count zero, five distinct question digests, 30 BTC/Bitcoin mentions.
2,743 published surveillance entries (2,561 ML review, 182 research proposal);
zero propose_question events. The empty join preceded ranking. The active program
was M14-DAILY-SUPERVISED-RESEARCH in bulletproof-bt. No proof about why a person
did not nominate a publication. The operator UI replayed provenance but lacked a
nomination action. The poller produces metadata, not founder decisions. Telegram
suppressed the distinction and the digest independently rotated the mandate.

| Program | Current producer and route | Boundary |
|---|---|---|
| Literature | alpha_discovery._discovery_corpus and _bounded_context use retrieval and citations in ALPHA-004. | Not an always-on daily author; a passage is not itself a proposal. |
| External | surveillance.poll_source, _route and dispose_candidate; alpha_discovery._recent_external_surveillance also reads public metadata. | Daily requires explicit nomination, not mere publication or a title template. |
| Statistical | quantitative_receipt._validate_disc010; alpha_discovery._recent_signal_surveillance; daily_signals.screen_questions. | Registered development nomination only. Not ML training, evidence of alpha or sealed validation. |
| Microstructure | Surveillance execution-method targets and _mechanism_primitive_catalog data requirements. | No dedicated order-flow generator. Bar proxies cannot establish queue position. |
| Structural / relative value | _discovery_queries, _exploration_frontier, mechanism catalog and cross-asset screens. | Timing and common exposure need independent tests; cross-venue/basis coverage not assumed. |
| Regime / portfolio | _recent_research_memory, discovery_portfolio._source and register_portfolio, surveillance risk targets. | Selecting research opportunities is not learning conditional returns or allocating capital. |

## Economic discovery programs (post-baseline)

The last three directions now share `economic_discovery.economic_slate`, not
three new agents. Given a digest-bound DATA-002 availability manifest, it produces
one bounded question per eligible family plus explicit gaps. Each lead identifies
its venue, symbols, inputs, overlap, mechanism, rival explanation, discriminator,
limitation and digest. Require successful one-minute perpetual panels spanning
at least 365 days and 525,600 rows apiece. This does not prove gap-free alignment
or point-in-time availability. Do not use the historical manifest as current prices.

* Microstructure: completed volume versus price movement and subsequent reversal;
  control for activity and volatility, without claiming direct order-flow access.
* Structural relative value: overlapping same-market trade/mark/index inputs;
  contrast trade-price convergence with mechanical mark smoothing.
* Regime and portfolio: two to four contemporaneous constituents under the
  asset cap; compare downside risk against volatility and correlation baselines.

ALPHA-004 supplies the slate to intelligence, hypothesis and representation
only within catalog authority and historical bounds. Recovery prompts remove it.
These are proposed experiments, not measurements or evidence citations. The
daily channel is deterministic; the autonomous stages reason about these leads
only under their own mandates. No new paid call or new backtest scheduler.

## Selection contract and release checks

1. Mission Control surveillance inspector: verify receipt and question, then explicitly
   nominate with rationale. This uses existing founder intent and orchestrator APIs.
   A nomination is not approval. Latest founder disposition wins. Current enabled
   public source, matching project, fetch receipt, version and age <=30 days required.
   Recheck before approval and linking. Monitor/dismiss supersedes prior nomination.
2. With no ranked nomination, the supervised Bulletproof program prefers the
   least recently selected eligible economic family. Every fourth non-founder
   opportunity prefers a DISC-010 screen. If one route is empty, try the other.
   The program uses the latest registered catalog for planning and considers
   the newest 120 DISC-010 receipts from the past seven days. Validate the ledger,
   final OOS closed, nomination and trial digest. Only supported log-return
   same/opposite-direction contracts with no additional parameters become questions.
   Preserve source, dataset, receipt and trial identity. Skip used trials and exact
   normalized questions. Newest first, not largest effect. This is a deterministic
   follow-up, not an original LLM design. A read-only sample produced 39 distinct
   questions (one BTC mention) from 120 receipts before deployment. Count is not
   a forecast, independent family count, or an assessment of scientific quality.
3. Otherwise retain explicitly labelled standing-mandate reminders. Never predict
   tomorrow's question from the rotation. Previously stored cycles are not rewritten.
4. Roll out API and daily reconciler together with both clients. Verify the next
   scheduled cycle's selection, matching proposal event, Telegram label and digest,
   reply linkage, duplicate avoidance and budget. No task or trial from nomination.
   Do not re-run live campaigns to test display. Old clients may mislabel new records.

## IRB-R-1 (development pilot)

- A: Source baseline bc881f2. The legacy research.evaluate_retrieval document/term
  pass rate is not passage recall. Use retrieval._hybrid_search for the actual
  authorization, candidate generation, ranking and hydration without emitting
  false operator activity. Frozen corpus, epoch, projection, channels, calibration,
  query set hash and per-case scores are in backend/benchmarks/irb1-baseline.json.
- B: The runner accepts development data only. The paired queries stay together.
  Keep future validation and sealed families in separately controlled storage,
  never in the indexed corpus. No hidden evaluation or independently adjudicated
  sealed set claimed. No model training or ranking changes using sealed answers.
- C: irb1-development.json contains 15 internal canonical reference passages,
  each with an ID and digest, two query forms per passage. Selected via independent
  phrase search and passage inspection before measuring hybrid results. Not an
  exhaustive relevance pool; no independent human sign-off. The reference set is
  biased toward identifiable phrases and includes OCR artifacts.
- D: From backend with an authorized internal reporting environment:
  `PYTHONPATH=. .venv/bin/python benchmarks/retrieval_baseline.py benchmarks/irb1-development.json`.
  Use a read replica with matching source, corpus and permissions. Read-only
  transactions, one pair member per transaction, 8s statement timeout, no writes.
  Changed corpus or stale state blocks comparisons; retain old files and adjudicate
  a new version. Bounded SQL candidate selection without a total order may vary.
  No corpus text or returned snippets in the report.

| Queries | Known passage hits @10 / @20 | MRR@20 | Median / p95 ms |
|---|---|---|---|
| Direct (15) | 13 / 13 | 0.789 | 1081 / 1538 |
| Paraphrase (15) | 0 / 0 | 0 | 1194 / 1557 |
| Overall (30) | 13 / 13 | 0.394 | 1143 / 1538 |

The same anchor was not found for any paraphrase. This does not establish that
no relevant alternative passage was returned. Completeness here equals anchor
recall because each case has one anchor. Graded precision and nDCG require pooled
judgments; unjudged hits are not negatives. Contradiction coverage, abstention,
scientific question scoring and generalization are not established. Before any
embedding comparison inspect candidate inclusion separately from ranking:
retrieval._authorized_projections uses exact and lexical preselection before
vector scoring. Merely swapping the vector function can leave absent candidates
unreachable. Stop here before trained embeddings or RDI-002E.

## Development before operator review

The baseline above is historical. Do not assign causes to its misses without a
new matched run. The offline runner now reports per-case candidate counts and
anchor stages, with totals by query form. Each verified anchor has one terminal
stage: outside the authorized candidate pool, no enabled channel score, outside
the channel cutoff, explicit-term rejection, insufficient overlap, low confidence,
outside the final limit, or returned. Absence from the pool does not by itself
prove a lexical selection defect. No anchor IDs are added to the public response.

For a question-only development review, use an authorized local export, not a
live query from the benchmark. Keep the export and judgments outside Git and
the searchable corpus. Input is JSON with a private nonempty `seed` and `cycles`
containing daily cycle `id`, `question`, `question_digest` and `digest.selection`.
From backend in the configured reporting environment:

```sh
PYTHONPATH=. .venv/bin/python benchmarks/question_review.py /private/input.json
PYTHONPATH=. .venv/bin/python benchmarks/question_review.py /private/input.json --reveal /private/reviews.json
```

Give only the first output to the reviewer. Inspect the text for accidental
source clues before sharing; masking metadata cannot hide distinctive wording.
Judge only what the question states. Is there a falsifiable prediction? Are
inputs observable? Does it explain a mechanism, name a rival, and identify an
observation separating them? Mark missing information unclear. This does not
adjudicate the underlying evidence or represent data admission.

Return `{"packet_digest":"...","reviews":[{"id":"Q001","reason":"...","ratings":{"falsifiability":"yes","observable_inputs":"unclear","mechanism":"no","rival":"no","discriminator":"unclear"}}]}`
with one entry per card. Reveal verifies the frozen assignment and completeness,
then reports ratings by distinct normalized question, cycle counts by mode and
the private linkage. Repeats still count as exposures. Standing reminders are
controls, not new proposals. Never promote a question from this report.

## Priorities 3–5: candidate comparison and pre-representation checks

From backend in an authorized reporting environment with the matching frozen corpus:

```sh
PYTHONPATH=. .venv/bin/python benchmarks/retrieval_baseline.py benchmarks/irb1-development.json --compare
```

Each query compares the original bounded broad match against PostgreSQL cover
density ranking before the same cutoff (object ID breaks ties). Both run in
the same read-only snapshot with identical exact, precise, graph, authorization,
hydration and final scoring rules. Order alternates across queries. Inspect
`summary.paraphrase.ranked_pool.transitions` for recovered AND lost anchors,
paired recall and reciprocal-rank deltas, and latency. A timeout invalidates
the comparison; do not drop slow cases. Both variants still require matching
terms or graph links. This is not independent semantic retrieval or evidence
that the alternative is better. Live search is unchanged.

If the 8-second comparison times out, preserve that failure. A separate
`--compare --diagnostic` run gives both variants a transaction-local 60-second
statement timeout and marks its JSON `diagnostic_only`. It must still complete
every pair on the frozen corpus. Compare recall and latency within that run;
it cannot count as a standard-budget pass.

New ALPHA-004 cycles advertise discovery reasoning v1 in method_design_policy.
Deploy the matched worker before the producing API. The six programs share
one gate at hypothesis generation, not six separate agents. Raw daily leads
and reminders remain suggestions, not reviewed hypotheses. Legacy contexts
and retained recovery identities do not acquire new scientific obligations.

Each candidate identifies a rival and falsifier by zero-based index, different
predictions about a common observable, a discriminating test and rejection rule.
Decision paths cover predictor, target, horizon, parameter budget, research
timeframe, history minimum, liquidity floor and falsification criteria. Empirical
assumptions require supplied candidate citations; prospective choices require
rationale, alternatives and limitations. No self-declared frozen requirements.
The controller records discovery_reasoning_rejected per invalid candidate
before representation. Valid siblings can proceed. The initial record and
values remain digest-bound in scientific_design_evidence.discovery_reasoning
on the review card; subsequent method choices still require separate checks.
Structural checks do not establish plausibility, citation entailment, completeness
of numerical claims embedded in prose, or experimental feasibility. Independent
review must assess the actual predictions, controls and changes.

## Independent trained retrieval (development only)

Use the same frozen development packet, not the sealed split. This is a
pretrained static English encoder, not a model fitted to our questions.
Download only tokenizer.json and model.safetensors from 0_StaticEmbedding
in sentence-transformers/static-retrieval-mrl-en-v1 at commit
f60985c706f192d45d218078e49e5a8b6f15283a. The loader verifies both hashes;
no remote model code or corpus transfer is required. From backend:

```sh
docker build -f benchmarks/Dockerfile.semantic --build-arg BASE=<matching-api-image> -t irb-semantic:offline .
```

Run the image with the authorized reporting DB connection, evidence objects
and password mounted read-only, the two model files mounted read-only at
/model, a 7 GiB memory limit and four CPUs. No orchestrator token is needed.
The equivalent command inside the benchmark environment is:

```sh
PYTHONPATH=. python benchmarks/retrieval_baseline.py benchmarks/irb1-development.json --semantic-model /model
```

Only the initial scope scan uses a 60-second build statement limit. Each
query pair keeps the standard 8-second statement timeout and shares a
read-only repeatable-read snapshot, alternating variant order. Fail on a
changed corpus, projection, caller scope or content digest. Discard partial
runs. The index lives in RAM for one invocation and is capped at one
million authorized records. No live API, graph or campaign is reconfigured.

The independent list uses exact cosine over normalized 1,024-dimensional
mean token embeddings without truncation. Its first 500 positive matches are
resolved against authorized projections, independently of the baseline pool.
Numeric terms remain mandatory. Rank-fuse that list and up to 500 calibrated
baseline results using reciprocal rank fusion. Do not interpret a semantic
match as calibrated evidence: semantic-only results have zero baseline
confidence. Rehydrate and check canonical digests before scoring. The
semantic_anchor_ranks field measures candidate recall before numeric filtering
and fusion; an empty list means no known anchor in the semantic top 500.
Review the final semantic_pool transitions, latency and regressions separately.
Known-anchor recall is not a precision or relevance judgment.

Paired observation (2026-12-23, epoch 637436, fixture
`6d94ea9ad2fd6f0a746578b3518b0eceb8886be84616144574ea012618508fc3`):
798,085 records indexed in 255.172 s; 654 zero vectors cannot contribute
positive cosine matches. All 30 query pairs completed with the 8 s statement
limit. No production promotion.

| Query set | Baseline @20 | Semantic alone @500 / @20 | Combined @20 |
| --- | ---: | ---: | ---: |
| Direct | 13/15 | 15/15 / 12/15 | 13/15 |
| Paraphrase | 0/15 | 2/15 / 0/15 | 0/15 |

Baseline median/p95 was 585/1383 ms vs 1437/2411 ms combined. MRR@20 fell
from 0.394 to 0.383. The two missing direct anchors entered semantic retrieval
at ranks 313 (R2) and 16 (R10); paraphrases at 481 (R4) and 44 (R10).
None reached the fused top 20. Separate model recall from fusion loss in the
next comparison; do not tune to these known passages or infer that all
alternative results are irrelevant.

### Contextual retrieval and reranking (offline only)

Use the same image and read-only reporting scope. Place tokenizer.json and
onnx/model_quint8_avx2.onnx (basename only) for each pinned revision in:

* /model: sentence-transformers/paraphrase-MiniLM-L3-v2 at
  4ca70771034acceecb2e72475f72050fcdde4ddc
* /model/cross: cross-encoder/ms-marco-MiniLM-L-2-v2 at
  1b5cd67b15209f24824c50370e0397743aa9b787

The hashes in benchmarks/contextual_index.py are checked before loading.
Use a private, empty writable /cache on a trusted indexing host. The stream
contains internal passages: never log it or send it to an inference service.
From backend, with the reporting environment on the exporting side:

```bash
set -o pipefail
python -c 'import json; from benchmarks.contextual_index import export; export(json.load(open("benchmarks/irb1-development.json")))' |
  python -c 'import sys; from pathlib import Path; from benchmarks.contextual_index import build; build(iter(list(sys.stdin)), Path("/model"), Path("/cache"), 18)'
sha256sum /cache/index.npz
```

Buffering the snapshot in RAM releases the database transaction before CPU
encoding. Each 512-record checkpoint depends on the ordered input, model
revision and pooling version. Reuse only trusted checkpoints. Record the
index digest at build time. Mount the index read-only on the benchmark host
and pass the recorded digest, not a fresh hash of the received file:

```bash
python benchmarks/retrieval_baseline.py benchmarks/irb1-development.json \
  --semantic-model /model --contextual-index /index.npz \
  --index-sha256 "$INDEX_SHA256" --cross-encoder /model/cross
```

In the three-arm test, fetch the incumbent's authorized pool once per
query and charge its measured shared_pool_ms to every arm. Repeated reads
of the unordered broad SQL LIMIT can differ even at repeatable read.
This controls within-query variance, not differences between runs. The
independent encoder still searches the entire authorized index.

The independent search uses 384-dimensional normalized embeddings, with
126-token windows combined by content length. The optional third arm scores
the same fused top 50 with the cross-encoder, using the maximum logit across
passage windows. Mismatched shortlists invalidate the comparison. The third
arm runs last, so latency may benefit from warm caches. Delete temporary
copies of indexes and checkpoints after use; treat them as internal evidence.

2026-12-24: same fixture and epoch as above, 798,085 records, 654 zero
vectors, 747.469 s build. All 30 incumbent reciprocal ranks reproduced.
All 30 paired shortlist digests matched. No deployment.

| Arm | Direct @20 | Paraphrase @20 | MRR@20 overall | Median / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Incumbent | 13/15 | 0/15 | 0.394 | 427 / 780 |
| Plus contextual RRF | 13/15 | 0/15 | 0.355 | 836 / 1278 |
| Plus reranking | 13/15 | 0/15 | 0.365 | 4054 / 6027 |

Before fusion, contextual search found 13 direct anchors at 500 and 11
at 20. It found only two paraphrase anchors at 500 (R1 rank 369 and R7
rank 49), neither at 20. Reranking cannot recover absent candidates.
Pool and blindly judge alternative passages before inferring relevance
or training on these queries. Keep the sealed split separate.

### Discovery evidence pilot (offline, not a production admission)

From backend with the read-only reporting environment and current benchmark
code, stream internal passages only to a trusted private directory:

```bash
set -o pipefail
python -m benchmarks.discovery_pilot collect | python -m benchmarks.discovery_pilot export /private/pilot
python -m benchmarks.discovery_pilot assemble /private/pilot --judgments /private/evidence-judgments.json
```

Between commands, open the standalone blind-review.html with masked.json.
Only an authorized internal reviewer may see these passages. Select up to
three per topic that support a computable predictor, rival mechanism, or
discriminating test. Explain selections; relevant background alone need not
be selected. No selection means insufficient pool. Preserve the private
assignment file separately. Do not send it or reviewer rationales to authors.

This is a new pilot on the frozen development corpus, not a rerun of IRB-R-1.
Pool the first three results for each plain question and two predefined
expansions. The four arms use no passages, the plain top three, round-robin
fusion across queries, or the reviewer subset. Curation is limited to the
pool, not a literature gold standard. Different passage lengths and counts
may confound results. Record input tokens and abstentions.

Assembly creates private pilot.json, not model calls. Run only individual
jobs in isolated contexts under the same approved model, effort, tools
(none), and output budget. Model-only is a diagnostic, never an admissible
uncited candidate. Blindly judge plausibility, novelty against prior work,
grounding, falsifiability, methodology, data feasibility, information gain
and distinctiveness before revealing assignments. Do not infer scientific
validity or generalization from three topics.

### Offline paired science review

The following is for the AI-curated pilot only. Each of the first three
commands can consume subscription inference. From backend, use an absolute
private directory containing the pilot and ai-evidence-judgments.json:

```bash
.venv/bin/python benchmarks/discovery_compare.py "$PILOT" generate
.venv/bin/python benchmarks/discovery_compare.py "$PILOT" review
.venv/bin/python benchmarks/discovery_compare.py "$PILOT" grounding
.venv/bin/python benchmarks/discovery_compare.py "$PILOT" summarize
```

The runner checks the assembled input against the private export and review.
One ephemeral call per proposal, three separate topic panels and at most
one citation panel. No task dispatch. The same model judges all arms, not
an independent human or an independent provider. Matched instructions and
requested length are not equal actual token usage. Review panels see the
question and four scientific bodies, not the arm, limitations field,
curator notes, citations or passages. Wording may still reveal conditions.
Only the separate grounding call sees claim/passage pairs; it cannot grade
uncited assertions. No study of novelty against the full literature.
Reserved/changed calls stop for inspection. Never clear a reservation just
to repeat inference. Keep private outputs out of version control.

The three fixed topics **do not measure six-path discovery**. For a route
evaluation freeze a common as-of cutoff and the eligible input inventory.
Sample consecutive opportunities per route, not only completed questions.

| Path | What this pilot exercised | Required input for route evaluation |
|---|---|---|
| Literature | Retrieval for fixed questions only | Discovery corpus, live-equivalent context and issued lead with citation lineage |
| External | None | Public source receipt, nomination or disposition, and freshness gate |
| Statistical | None | Development-only DISC-010 nomination and trial ledger |
| Microstructure | None | Eligible bar-proxy lead and limits on what is observable |
| Structural | Related topic only | Actual overlapping trade, mark and index lead |
| Regime / portfolio | Related topics only | Actual multi-asset lead, overlap and baseline constraints |

Report eligibility, no-input, abstention, duplicate and error counts before
scoring. Compare issued proposals against matched controls on the same
available inputs. Never count missing routes as zero scientific quality or
use an evidence-arm comparison to rank discovery programs.

### Six-path historical baseline

From backend, use the reporting environment and a new private directory.
Keep the snapshot off shared logs. The two optional review commands each
consume one model call on first use; no nomination or execution is created.

```bash
set -o pipefail
python -m benchmarks.six_paths snapshot | python -m benchmarks.six_paths save "$PRIVATE"
python -m benchmarks.six_paths review "$PRIVATE"
python -m benchmarks.six_paths review "$PRIVATE" --paired "$PRIVATE"
```

Compare question-only reviews with context reviews by record ID. The first
deduplicates text and includes static controls. The second excludes controls
and rates each issued record. Missing routes have null ratings. Literature
attribution means matched ID/digest citations in ALPHA context, not exclusive
origin. The M14 records are earlier-stage questions. Current supply probes
are not a historical replay of eligibility or all attempted opportunities.
The rubric measures explicit information, not scientific validity or alpha.

## Priorities 6–8: assisted research, recall and replay

**Assistance.** Use the orchestrator-authenticated campaign API. Under
`/v1/research/alpha-campaigns/{campaign_id}`, POST `interventions` once per
manual clarification, scientific correction, implementation repair, infrastructure
recovery or manual reconciliation. Ordinary approvals are not interventions.
Supply a stable intervention UUID, expected campaign digest, source candidate
ID and digest from the frozen queue, stage, kind, reason, change, before and
after evidence digests and positive operator_seconds. Do not include secrets,
private reasoning or raw data. Use the same ID and payload after a lost response.
A conflicting replay returns 409. The campaign lock serializes ledger appends.

GET `learning` returns reported effort, each linked intervention, trial counts,
attempt dispositions, failure stages, smoke event references and publication
links. Reports are operator assertions, not cryptographic proof of authorship
or a grant of permission. Recording a change does not execute it. No reports
means unverified, never autonomous. Reports are not captured automatically
from chat; record each one explicitly. Older unmatched attempts stay visible
without attributing scientific conclusions or inventing missing links.

**Reuse.** On new governed ALPHA-003-envelope execution completions, retain the
candidate, task, plan, consumed approval, dataset, commit, trial, run object,
bridge, publication, result, decision and memory evidence identities with the
consumption event. An explicit native evaluation must agree with the outcome
and meet qualification and validity requirements. Otherwise its conclusion
is unresolved. Smoke, failed operations, deferred work and an administrative
negative label alone cannot establish a negative scientific finding.

New discovery snapshots include up to six recent confirmed negatives and six
positives. Intelligence must assess one to three distinct delivered lessons
when supplied, including the option to explain non-applicability. Inspect
`research_brief.prior_result_assessments` against
`recent_research_memory.verified_publications` in that cycle's context.
The receipt proves a recorded assessment, not that it improved a prediction.
This is bounded recent recall, not exhaustive semantic search or a backfill.

**Recovery.** Preserve the completed worker output. Reconcile through the
normal campaign path; do not rerun the experiment to replace a missing
acknowledgement. Reuse matching committed transitions only. Investigate a
409 before retrying. Never substitute a new envelope, change stored receipts
or count unmatched history as completed science. Deploy the matching worker
before enabling the updated backend. No schema migration is required.

Offline coverage: `backend/tests/test_research_learning.py`,
`backend/tests/test_alpha_campaign.py` and
`worker/tests/test_alpha_discovery_contract.py`. Failure injection uses
simulated committed state at projection, memory and both final bridge steps.
It does not certify production worker interruption, database concurrency,
model judgment, or real-data completion. For commissioning, verify one real
authorized case end to end, then check its receipt in a subsequent cycle.

Operator gates: independent relevance judgments, assessment of question quality
and scientific trade-offs, then selection of an assisted experiment. These are
not supplied by unit tests. No new model, live campaign or execution is implied.

## Research modes and operator handback

Mission Control > Command > Research modes selects one campaign. Controls
are append-only campaign events. A stale revision, wrong plan, changed attempt
or closed campaign rejects a release. This is an extra dispatch condition for
tasks carrying the campaign digest in their approval policy, not a global
pause, a discovery switch, or authority to execute. Leases already issued,
independent reviews outside that binding, reconciliation and expiry continue.

| Mode | Dispatch |
| --- | --- |
| Autonomous (default) | Existing scheduler and approval gates |
| Assisted | Same, plus founder intervention alerts |
| Guided | Release each queued task plan; same-plan retries may proceed |
| Direct | Release each queued attempt, including retries |

Changing modes clears releases. Returning to Assisted or Autonomous removes
the additional hold. On the next founder notification poll, supervised modes
report needs-attention campaigns, blocked tasks, expired leases, stale
execution heartbeats, operator checkpoints and observed 15-minute queue waits.
A queue wait does not establish a worker failure. Delivery depends on the
founder gateway polling and Telegram availability. Inspect current state
before acting on an old message. Refresh the dialog for current dispatch state.

1. Use the task UUID and frozen question to locate the failed stage. In
   Assisted, let permitted recovery continue unless a hold is necessary.
2. Reproduce the defect in isolation. In VS Code change the smallest responsible
   component and retain the failing case as a regression test. Capture SHA-256
   of the original and corrected artifacts and the saved test report, e.g.
   `sha256sum original.yaml corrected.yaml test-report.xml`. Never upload secrets.
3. Record a correction against the exact task and candidate. Select an optional
   future discovery reminder. Matching task types surface prior reports; only a
   fixed checklist key and report digest can reach new discovery contexts.
   This is not fine-tuning, independent validation, or executable prompt text.
4. Use ordinary change review and rollout for shared code, or a reviewed
   successor for frozen artifacts. A report never requeues failed work or edits
   a signed plan. Return eligible work to Assisted; verify an actual new lease,
   independent review and eventually the governed receipt. Reconcile or seek
   new authority for terminal work. Count this as an assisted run.

### VS Code assisted handback

Tell Codex: "Intervene on task <UUID> using AGENTS.md. Bind the correction
before editing, run the regression and publish the intervention receipt."
From a separate checkout such as Bulletproof, reference the absolute path to
this repository's AGENTS.md and CLI. The CLI uses the authenticated Mission
Control loopback service (on Linux via SSH alias mac2; directly on macOS).
No browser, operator token in VS Code, or manual matching is required.

For campaign tasks, lookup requires a unique frozen question. Before a campaign
exists, a failed canonical discovery task can instead return
`binding_scope: discovery`. Check the mandate objective, recorded founder
question (if present), cycle, current stage, task UUID, attempt and plan.
No registered candidate is assumed. Only the failed task currently referenced
by the matching stage of a cycle needing attention is eligible. Stop if the
binding is not the work you intend to repair. Use the same begin/test/report
commands, with `--stage discovery` for intelligence or hypothesis generation,
or `--stage representation` for representation selection. For a demonstrated
transport capacity regression, `--check verify_delivery_capacity` is available.

The CLI posts to `/api/research/discovery-cycles/{cycle_id}/interventions`.
The control plane checks the mandate and cycle digests, stage pointer, plan
and attempt under lock. Reports append to the discovery event chain without
changing the question, budget, operational state or authority. Only a typed
check and receipt digest enter future discovery reminders. When that exact
cycle links to a campaign, its reports appear in the learning ledger and
recent operations reports without copying events or attributing them to
individual candidates. A different cycle does not inherit this attribution.

Before/after digests hash sorted JSON maps of relative names to SHA-256 or
null for missing files. The test receipt binds the original session, changed
files, command, exit and log hash. Private manifests and test output remain
under ~/.local/state/invariance/interventions/<UUID>/ on the initiating
machine. The server receives hashes, test identifier and operator report,
not the local files. Reported success is not independent verification.
Do not use the command with sensitive logs or credentials. A changed plan
or attempt blocks first publication. An identical replay after a lost
acknowledgement returns the original receipt even if the task has moved on.

### Offline review

The question CLI also accepts an authorized cycle array on stdin using
`--export /new/private/directory`. Only share masked.json with the reviewer.
Open `mission-control/src/hermes_mission_control/static/blind-review.html`
locally or use Command > Blind review. Select masked.json, complete all five
ratings per distinct question, explain each judgment and download judgments.json.
Use private.json with the --reveal command above only after scoring.
The same page displays a successful --compare JSON report. A timed-out run
is invalid; never compare partial rankings or silently omit slow queries.
