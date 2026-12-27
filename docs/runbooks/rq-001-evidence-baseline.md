# RQ-001: scientific retrieval baseline, 2026-12-26

Development pilot only. One newly specified topic per discovery program,
not a sealed evaluation of six agents. The external topic probes internal
literature about public events, not online browsing. This tests the
incumbent RI paragraph search before the publisher's sentence selector.
Neither passage relevance nor an empty result evaluates trading performance.

## Protocol

Freeze the CASES fixture before retrieval. Use the read-only reporting
environment, an approved internal reviewer and a fresh private directory.
From backend:

```bash
set -o pipefail
python -m benchmarks.rq001 collect | python -m benchmarks.rq001 mask "$PRIVATE"
python -m benchmarks.rq001 score "$PRIVATE" < "$LABELS"
```

Keep raw snapshots, seed and packets private. Only show packet.json to
reviewers. It pools identical question/passage pairs, hides rank and query
variant, and uses the same canonical question for both phrasings. Record
the printed packet and snapshot hashes with a grades map keyed by every
card ID. Grade 0 unrelated or no substance, 1 topical background only,
2 concrete partial mechanism or test, 3 directly answers with explanation.
Passage utility requires at least 2. Counts use query slots, not unique
sources. Reject missing labels and changed bindings. For a matched comparison
pool both systems' outputs before grading; do not reuse these labels on
different snapshots. Preserve errors and re-run only as a distinct study.

Known negatives outside the query denominator: ASD-005A source digest
prefixes 8d40ca2ca19b (plot annotation) and ac454ec9eca9 (section pointer).
Their delivered excerpts do not substantiate the proposed asset mechanism.
Grade those excerpts 0 for that claim, not the entire underlying documents.
Require any replacement evidence selector to reject both as support.

## Independent review and adaptive pilot

Only with explicit authorization for the private packet and external model,
run `python -m benchmarks.rq001_review "$PRIVATE" "$MODEL"` from backend.
This sends full masked passages, not just IDs. It uses two isolated calls
with reversed presentation order and at most one additional blind call
for disagreements. Use the median ordinal vote, report disagreement across
the grade-2 cutoff and retain reservations. Same-model sessions are not
independent human or cross-provider evidence.

Use the DISC-010 worker's absolute SWARM_CODEX_BINARY (default
`/opt/invariance/codex-0.177.1/codex`) with the reviewer's own credentials.
The initial PATH client (0.146.0) failed to parse the model cache and
reported model_not_in_accessible_catalog. The same login succeeded on
0.177.1. Before reserving new reviews the benchmark tests structured
output with a synthetic prompt on the requested client/model/effort.
An authentication error requires checking the reviewer login; a runtime
error requires checking the executable and CLI compatibility first.
Never retry an ambiguous reservation without verifying its disposition.

To produce a separate offline adaptive packet, pipe
`python -m benchmarks.rq002` to `python -m benchmarks.rq001 mask "$NEW_PRIVATE"`.
The adapter conditionally retries once with three underrepresented query
terms. It preserves explicit identifier/date anchors by skipping the retry,
uses the original permission scope and graph-enabled retrieval, records
source coordinates and graph ranks, and orders the union by original-term
coverage. This lexical heuristic is not semantic understanding or full
document navigation. Keep production unchanged until pooled blind review.

Dec 26 RQ-002 smoke check on the same epoch: 18/18 substantive prompts
triggered a retry and returned two review slots; 6/6 future controls
remained empty without retries. No quality inference from these counts.

## First measurement

VM2 systematic-research, public/internal, repeatable-read, 8s statement
timeout, 18 requested, first two graded. 24 queries, 36 returned slots
at depth two, 35 pooled cards. Median 1186.5 ms, nearest-rank p95 2201 ms.
One provisional Codex triage using passage previews, keyword context and
targeted inspection, not independent expert adjudication of full passages.

| Topic | Direct grades | Paraphrase | Rival | Future realization control |
|---|---|---|---|---|
| Literature: earnings drift | 3,0 | 0,0 | 0,0 | empty |
| External: monetary surprises | 0,0 | 0,0 | 0,0 | empty |
| Statistical: lead-lag | 0,0 | 0,1 | 0,1 | empty |
| Microstructure: inventory | 0,0 | 0,0 | 1,1 | empty |
| Structural: basis | 0,0 | 0,1 | 0,1 | empty |
| Regime: correlation | 0,0 | 0,1 | 0,1 | empty |

Only one direct query had useful top-two evidence. None of the paraphrases
or rivals did. All six 2099 controls returned no hits; these are easy
negatives, not evidence of robust abstention. The study does not measure
recall, absence from the corpus or whether an agent would reason correctly.
Next: harder plausible negatives and a held-out, multi-topic comparison before
changing production retrieval. Separate candidate generation from ranking
by checking for independently verified relevant passages at larger depths.

Epoch 637436. Reproduction bindings:

- Corpus: d31643046e526b7994afafaebf5a8753b69d098f249f95c78f8352af585c3715
- Fixture: 7f7938542b8279f0de461e1d67fa6e9d6e1400f29a136d157f84dbb1fde56b0f
- Snapshot: fefbed7ad38aabeb4ac1f72a222f64f9ec9d5651968bec37c3e9ebb7b00174be
- Masked packet: 197b91613aea509bbe4d0b8e640622e656b7a3124cfcf4aa187de440d7b84e59
- Grades in P001 through P035 order: 00000001000100100010001301000010001

## Full-passage adjudication, 2026-12-26

Same bindings as above. Two isolated, tool-disabled gpt-6.3-astra calls
agreed on 34/35 exact grades and all 35 utility classifications. One blind
tie-break call resolved the remaining ordinal difference. These full-passage
grades supersede the preview triage: `02101011000100100011002301000011002`.

| Query | Queries with useful evidence | Useful slots |
|---|---:|---:|
| Direct | 2/6 | 2/12 |
| Paraphrase | 1/6 | 2/12 |
| Rival explanation | 0/6 | 0/12 |
| Future controls | 0/6 | 0 returned |

Direct hits were literature and regime; both useful paraphrase slots
were structural. No claim about RQ-002 improvement follows from this baseline.

## RQ-002 pooled comparison, 2026-12-26

From backend, use a read-only reporting environment and a new private
directory. The four cumulative arms share the initial search per query in
one repeatable-read transaction. All review slots are standalone paragraphs.

```bash
set -o pipefail
python -m benchmarks.rq002_compare collect | python -m benchmarks.rq002_compare prepare "$PRIVATE"
python -m benchmarks.rq002_compare score "$PRIVATE" < "$LABELS"
```

For local grading disclose only packet.json. Bind labels to the printed
snapshot and packet digests as for RQ-001. Alternatively, only after
explicit external approval for this new packet, use
`python -m benchmarks.rq002_compare review "$PRIVATE" "$MODEL" "$PACKET_DIGEST" "$SNAPSHOT_DIGEST"`.
Never reuse the old packet's labels. Compare paired gains and losses of
grade >=2 at depth two on the 18 substantive queries, separately reporting
the six controls. This is a development pilot, not a production switch.

VM2 epoch 637436, same corpus and fixture as RQ-001. The fresh baseline
differed from the historical top two on 11/18 substantive queries. The
default broad candidate limit in retrieval._authorized_projections lacks
an ORDER BY; test ordering separately before attributing the drift to it.
Use only the same-run baseline for paired results.

| Cumulative arm | Top-two changes from prior arm | Median cumulative ms, all 24 |
|---|---:|---:|
| Current hybrid search | reference | 1032.5 |
| Conditional lexical rewrite and reranking | 17 | 1636 |
| Additional graph hop | 0 | 1654 |
| Local document navigation | 1 | 1894 |

Only rewritten queries explore. From four seeds inspect up to 16 projected
neighbors per seed, then up to three publication positions either side of
each document seed within the same artifact. Require authorized paragraphs
and matching canonical content. The additional hop yielded zero eligible
paragraphs; this does not test richer multi-hop reasoning. Document traversal
returned 250 references to 242 distinct paragraphs; only external:rival
changed at depth two. All arms left future controls empty. Counts and
latencies alone cannot establish improved scientific relevance.

Private packet: 55 unique question/passage pairs from 144 returned slots.

- Snapshot: 21bb39d925f09c4d257ae80b24882c23edeff6f5ca0dead3a4c06a9d4d56d0e5
- Packet: 244339d99adb415b4612e6f1a23bc1ce89b14774eab8ee8b72241fbf702e9bff

### Pooled blind adjudication

Two tool-disabled gpt-6.3-astra sessions agreed on 53/55 exact grades.
Both disagreements crossed the utility cutoff; one blind tie-break graded
only these two cards. Before adjudication A scored baseline/full 4/6 useful
queries respectively out of 18, B scored 3/5. These are separate contexts
on the same model, not independent human evidence.

Final grades P001-P055: `1000100000213010001100000100120201110012010010100211200`.

| Arm | Direct /6 | Paraphrase /6 | Rival /6 | Useful queries /18 | Useful slots /36 |
|---|---:|---:|---:|---:|---:|
| Same-run baseline | 3 | 0 | 0 | 3 | 4 |
| Rewrite + lexical reranking | 2 | 2 | 1 | 5 | 5 |
| Plus graph | 2 | 2 | 1 | 5 | 5 |
| Plus document | 2 | 2 | 1 | 5 | 5 |

Gained microstructure paraphrase and rival, regime paraphrase. Lost regime
direct. The two-query gain is descriptive only. It cannot separate extra
candidate sampling from reformulation and reranking. Keep production
unchanged. Next compare a repeated unchanged-query control, deterministic
candidate ordering, rewrite-only and rerank-only arms on held-out topics.
Audit eligible edge coverage before testing typed traversal; test context
windows separately from ranking individual adjacent paragraphs.

## RQ-002: fresh-topic contextual study

Development set two, same corpus and epoch. The questions in
`backend/benchmarks/rq002_questions.py` were written before retrieval:
Friday announcements, index additions, overlapping observations, adverse
selection, twin shares and volatility targeting. New to this benchmark,
not guaranteed absent from model training. Each includes direct, paraphrase,
rival and 2099 control cases. Use the same rubric, depth and access as above.

From backend, only authorize external processing separately for question
rewrites and the final masked packet. Omit --generate for receipt-only
rewrite validation. Collect on the reporting host with private receipts.

```bash
set -o pipefail
python -m benchmarks.rq002_questions "$PLANS" --generate
python -m benchmarks.rq002_compare context "$PLANS" | python -m benchmarks.rq002_compare prepare "$PRIVATE"
python -m benchmarks.rq002_compare review "$PRIVATE" gpt-6.3-astra "$PACKET" "$SNAPSHOT" 4
python -m benchmarks.rq002_compare replay "$PRIVATE" gpt-6.3-astra "$PACKET" "$SNAPSHOT" 4
```

Do not review a new packet using old approval. Replay never calls the
provider. Keep all passages, plans, seeds and review receipts private.

- Snapshot: d2cdf739887371df1284dc7320cad39a368cdb092873e1980f7dab0c857b46bc
- Packet: 433ce06d76a73800b79ccc18afb2620f6b0ce96b176ef841f9fd867166775fae
- Independent repeat of ordered pool and top-two bindings for 24 queries:
  4e0533fae31b59ab2c0b1a370690b7df5584e0bf293dedf297c8d730133585eb

Ranking the broad pool by full-text score exceeded the 8s SQL budget.
Instead, require co-occurrence of at least one consecutive pair of query
terms (not necessarily adjacent in the document). Take up to 500 eligible
rows ordered by object ID, then use the existing calibrated scorer. Stable
ordering is not relevance ordering. This changes both eligibility and
ordering; it is not an isolated test of SQL order. Two sequential reads
matched all pools and all result lists; a separate transaction matched
24/24 pool and top-two digests against the stored run.

Three isolated Astra batches generated six rewrites each, one batch per
question kind without access to the paired wording, passages or grades.
Frozen rewrites are reusable; generation itself is not deterministic.
Keep the first stable hit, then prefer the first distinct alternative.
This tests a single reasoning pass, not iterative reading and replanning.

Traversal takes four seeds and up to two hops, 64 edges per hop, eight
intermediate nodes. Scope edges by validity and access and check authorized
project, schema and canonical content on targets. The 72 section and 321
paragraph traversals were all derived_from links, not corroboration.
Traversal also reranks by query-term overlap, so its effect is not purely
graph connectivity. Each reading window contains the section and seed plus
at most one immediately adjacent paragraph per side in that section.
All 36 windows included a section. The snapshot's document digest names
the seed; adaptive_trace.windows records the ordered constituent bindings.
Longer passages can be recognizable despite masked rank and arm.

Median retrieval ms for all 24 queries: incumbent 1057.5; stable 563;
stable plus rewrite 1014; traversal 1960.5; context 2100.5. Timings exclude
rewrite generation and grading, include shared steps within each variant,
and are subject to cache/order effects. No production settings changed.

### Fresh-topic adjudication

180 slots, 134 pooled pairs, four size-balanced batches (34/33/34/33).
Two isolated Astra sessions per batch in opposite order agreed on 113/134
grades and 123/134 utility labels. Four blind disagreement-only calls
resolved 21 differences by median vote. Receipt-only replay reproduced
the full report. Reviewer A useful-query counts before adjudication:
2/3/7/6/7 in table order; B: 2/5/7/6/9. Same-model agreement is not human
verification. P001-P134:
`11100212020011010031121111330201001011010312012001010111120001000111001020102000110112010103110001102200101100012002010110001001101131`.

| Arm | Direct /6 | Paraphrase /6 | Rival /6 | Useful queries /18 | Useful slots /36 |
|---|---:|---:|---:|---:|---:|
| Incumbent | 1 | 0 | 0 | 1 | 1 |
| Stable | 4 | 0 | 1 | 5 | 6 |
| Reasoned rewrite | 5 | 3 | 0 | 8 | 9 |
| Traversal and reranking | 5 | 1 | 0 | 6 | 7 |
| Context | 5 | 2 | 1 | 8 | 9 |

All arms returned zero passages for the six future controls. Compared to
stable, rewriting lost the external direct and regime rival hits. Traversal
lost the literature and external paraphrases versus rewriting. Context
added the literature rival and statistical paraphrase versus traversal.
These are paired differences, not a monotone improvement. Do not use
post-hoc best-of-arm grades as an operational policy. Next test retaining
original candidates and routing by evidence quality with an explicit
alternative-explanation search. Include a rerank-only control and context
without traversal, with fixed review slots and a fresh cohort.

## RQ-002: iterative investigation, cohort three

The new development fixture in `backend/benchmarks/rq002_session.py`
covers stock momentum, trading halts, multiple testing, order splitting,
fund price deviations and portfolio estimation error. It was frozen before
retrieval. These topics were not in the two prior fixtures; training-set
novelty is unknown. Use same-run comparisons, not differences across cohorts.

Four arms: incumbent, stable candidate pool, stable plus reading windows
without graph reranking, and investigation starting from those exact windows.
All have at most two final slots. A window includes the seed, its authorized
section and up to one paragraph on each side. Investigator and context-only
arms use the same unit. The other two return standalone paragraphs.

After initial retrieval, one tool-disabled Astra call per question kind
chooses a competing-explanation or falsification search for each substantive
question. The controller executes the model's search terms, not arbitrary
tools. The second assessment may stop or request the other search type;
the third must stop. These are reconstructed sessions with previous decisions
and the complete deduplicated windows, not persistent model threads. There
is no fixed requirement to perform both searches. A search label is not
proof the query genuinely tests the intended explanation.

Retain all windows and self-assessments privately. Select the earliest
previously supported window still graded >=2 and then the highest remaining
supported alternative. A downgrade does not delete a window. An insufficient
answer may still return partial evidence. Blind graders also grade unselected
windows; audit-only cards cannot improve top-two scores. The diagnostic
ceiling counts queries with any useful window, not recall across the corpus.

### Reproduction and authorization

Use a fresh private working directory. Keep model calls on the authorized
investigation host, not the reporting service. From backend:

1. On the read-only reporter, `python -m benchmarks.rq002_session collect`.
   Stream JSON privately into `python -m benchmarks.rq002_session save "$ROOT" 0`
   on the investigator. No corpus text in console logs.
2. With explicit question/window approval, run
   `python -m benchmarks.rq002_session investigate "$ROOT" 0 --generate`.
   Omit `--generate` for receipt-only model replay. An ambiguous reservation
   requires inspection, not a retry. Do not change the fixture mid-run.
3. If request-1.json exists, supply only that file as the argument to
   `collect` on the reporter, save round 1 and investigate round 1. Repeat
   once if request-2.json exists. Stop at pool creation. The Python
   `drive(root, retrieve, generate=False)` helper accepts a trusted read-only
   reporting callback for automatic continuation. In this trial the CLI
   round transfers were operator-orchestrated; no human supplied search terms.
4. With separate packet approval, use the pooled review command from cohort
   two with `$ROOT/pool` and four batches. The `replay` command is local only.
   Never expose the private ledger or investigator judgments to graders.

### Frozen run

Same corpus as above, epoch 637436. Round 0 chose 16 falsification and
two rival searches. Round 1 ended eight investigations as sufficient and
requested nine rival searches and one falsification search. Round 2 ended
one as sufficient and nine as insufficient. Nine investigator calls total.
The six future controls were not sent to the investigator. No live service,
trading, model routing or retrieval configuration was changed.

- Round 0: b442d8bf06298e22f3fb1d19dba82b3653dc6e26641ff16e32f6eb59f34c28b2
- Round 1: 8b4c4ceec29bc0fb1ebad10baf6030476da517019c34fdc75bbda13b9589c3eb
- Round 2: 726312a1de0f1c71a4ca77f2b61ec1fe68c422e0c2dfa2da8f40bade0fde8ed5
- Snapshot: 1a180ffecc872ec78dc5f07e5fe639f24ae83f5fec5c014391e349e4fb561d8d
- Masked packet: 5fc619d6bcd686b9f43d66144bd3640be6288bdf5a992ad431809795b38c9da3

### Cohort three blind results

153 distinct masked pairs including the unselected inventory. Four batches,
opposite presentation orders, two isolated Astra calls each and four blind
tie-breaks. Initial agreement was 146/153 exact and 150/153 on utility.
Each reviewer independently measured 1, 8, 8, 16 useful queries. Local
receipt replay reproduced the adjudicated labels and scores. Grades P001-P153:
`111011020120130212110013001000000100020000012000100002130000121310301100100100200010200301010002111022213212133032121020100001010102013201102011022022002`.

| Arm | Direct /6 | Paraphrase /6 | Rival /6 | Useful queries /18 | Useful slots / returned |
|---|---:|---:|---:|---:|---:|
| Incumbent | 1 | 0 | 0 | 1 | 2/36 |
| Stable | 4 | 2 | 2 | 8 | 10/36 |
| Context without graph reranking | 4 | 2 | 2 | 8 | 11/36 |
| Iterative session | 5 | 5 | 6 | 16 | 24/26 |

All six future controls stayed empty. The session gained eight queries
over context and lost none. Of 87 retained question/window entries, four
useful windows were not selected, but all four queries had another useful
selection. Neither the momentum paraphrase nor the direct fund arbitrage
question had any useful window in its pool. This is not evidence of absence
from the corpus. Eight queries had grade 3 support, eight only grade 2,
two none. All nine sufficient stops had useful support but only seven had
grade 3. Seven insufficient stops returned useful material, including one
grade 3. Passage relevance does not independently certify answer sufficiency.

Investigation alone: 294,704 input tokens (zero reported cached), 2,827
output tokens and 89.97 seconds summed CLI time. Median substantive-query
database timings in ms: 1033 incumbent, 717.5 stable, 887.5 context,
2234 session cumulative, excluding model and transfer time. Both the search
budget and the selection policy changed. Compare against matched-cost
nonadaptive searches before attributing the entire gain to reasoning.
Same-model review, one topic per route, paired phrasings and easy negatives
limit generalization. No production rollout or scientific acceptance implied.

## RQ-002: matched searches and hypothesis quality, cohort four

24 fresh benchmark topics (four per program, not guaranteed unseen in
training), frozen in `backend/benchmarks/rq002_matched.py`. Same epoch
637436. Literature, external, statistical, market microstructure, structural
relative value and regime/portfolio are research lenses on internal RI;
this is not a test of live surveillance, venue feeds or anomaly scanners.

The fixed arm locks rival and falsification search terms before seeing
evidence. Adaptive reads the initial windows before selecting the rival
query and the rival results before choosing falsification terms. Both arms
assess windows and then draft or abstain. The initial retrieval is shared.
Both have three searches and four window slots per topic, no graph rerank,
the same scorer, schema, model and generation budget. Each arm ran 16
tool-disabled calls grouped across topics. Repeats were deduplicated rather
than filled by more searches. The maximums match, not actual token spend:

| Measure | Fixed | Adaptive |
|---|---:|---:|
| Distinct windows summed over topics | 90 | 88 |
| Input tokens | 470329 | 511801 |
| Output tokens | 9300 | 9242 |
| Evidence at least partially relevant | 18 | 19 |
| Directly explanatory evidence | 5 | 7 |
| Blind mechanism + rival + discriminating test | 3 | 5 |
| Drafts / abstentions | 15 / 9 | 15 / 9 |
| Drafts passing all five checks | 10 | 11 |
| All checks plus complete evidence | 1 | 3 |

Blind review: two separate Astra contexts per mixed six-case batch,
reversed order, no competing version of a topic in the same batch.
Eight batches each plus three disagreement batches. Seven cases had at
least one disputed field. Use per-field majority (median for ordinal
relevance), not a presumption of independent scientific approval.
Reviewers saw the draft alongside the windows, so evidence grading can be
influenced by the draft. Both abstentions and invalid drafts count as
non-completions. Checks: citation grounding, observable proxies, point-in-time
measurement and horizon, distinguishing rival with rejection rule, bounded
out-of-sample validation. All five passed on eight shared topics; adaptive
gained three and lost two. Reviewer A counted 10 fixed / 11 adaptive and
reviewer B counted 12 fixed / 9 adaptive. No established winner. The
intersection with complete evidence is a stricter secondary screen.

| Program | Five checks fixed / adaptive (out of four each) |
|---|---:|
| Literature | 2 / 3 |
| External | 1 / 1 |
| Statistical | 1 / 3 |
| Microstructure | 1 / 1 |
| Structural relative value | 3 / 2 |
| Regime/portfolio | 2 / 1 |

Secondary shortlist: T02 lottery preferences after extreme positive returns
and T12 impact versus trading volume under scarce liquidity (adaptive only);
T19 common liquidity and correlated illiquid-asset returns (both). These
are exploratory OHLCV proxies, not verified mechanisms or executable cards.
Check asset universe, tradability, power, leakage and model assumptions
before authorizing any experiment.

### Matched replay and handoff

Use a private directory and explicit approval for outbound processing.
From backend the module is `python -m benchmarks.rq002_matched`. On the
reporter run `collect ROOT 0` and pipe privately to `save ROOT 0` on the
investigator. For n=1,2 run `plan ROOT n --generate`, transfer only
request-n.json to reporting, then collect and save n. Run `assess ROOT 0`
and `draft ROOT 0` with --generate only under authority. `mask ROOT 0`
prepares a private packet. After separate approval use
`review ROOT 0 PACKET_DIGEST --generate`. `report ROOT 0 PACKET_DIGEST`
replays without generation. Preserve the private read, model and label
receipts; digests alone cannot reconstruct them.

- Packet: 3146d31ccab00ff86db24faeac8a6ab977663d519be435bf7afb2d5712abd071
- Mapping: f57f00de75caeba87fb9c4a2dfcfacf4a3e29775643fee825a89d968758052c7
- Votes: 595408084ec9f9a7781a1cf235f1360ffbfbe798be2056f5cec2d2acdcd36d7d

`handoffs ROOT 0 adaptive` (or fixed) prepares private reference packets,
not mandates. Optional Alpha discovery mandate field `investigation`
accepts one packet matching its objective, one cycle, explicit activation,
no retained recovery. Its assessment is a proposal, not blind approval.
The trace digest identifies the retained trace; the runtime rechecks
canonical references, not the historical inference. Retain explicit
limitations, freeze the six-program choice to the selected one and require
mechanism citations. VM2 isolated read-only replay resolved 36 supported
or partial packets and deferred 12 without mechanism evidence. Seven unused
navigation-only windows are retained as references, not citations.
No mandate was submitted by the benchmark.

### Prospective Alpha discovery default

New discovery mandates default to signed investigation_mode=adaptive_v1.
Existing signed mandates without the field remain fixed. Explicit replay
packets and retained scientific recoveries bypass new searches. A new mandate
can explicitly specify fixed for rollback. Never edit an approved digest.

The director schedules three intelligence steps per ordinary cycle (two
additional tasks before existing retries): rival, falsification, assessment.
Initial grounding retains the existing discovery query set, not the matched
benchmark's exact window budget. Each follow-up selects at most one new
non-navigation passage from six hits, under systematic-research/internal.
Earlier citations stay available. A changed corpus blocks the handoff.
Inspect discovery_investigation_advanced, discovery_investigation_assessed
and discovery_investigation_deferred and the cycle's investigation_handoff.
Insufficient mechanism support ends the cycle without hypothesis generation.
Partial support remains exploratory. This is not scientific acceptance.
Deploy matching workers before enabling the API. Commission separately.

Public web acquisition is a separate [RI-017 delivery plan](ri-017-deep-research.md).

## RQ-002E / RQ-003 | 2026-12-26

New adaptive investigations use adaptive-distinct-passages-v2 for seed and
follow-up selection. Inspect navigation_only_object_ids and
duplicate_passage_object_ids in the query receipts. Excluded objects remain
in canonical storage. The filter recognizes some clipped multi-author reference
lists, not arbitrary scientific relevance. It does not increase the six-hit
pool. Compare false exclusions as well as useful slots on the next blind run.

The final intelligence call in new grounded-roles-v1 rounds supplies a
passage_analysis for each window: kind, transfer_limit and zero or more
role/quote/inference records. Match each excerpt to that window after
whitespace normalization. Compare assigned roles with the assessment.
Proxies cannot be direct; navigation, mentions and unrelated text cannot
support a role. The signed handoff carries the analysis into later stages.
This checks attribution, not entailment. Legacy assessments, fixed mode
and pre-bound offline packets are not retrospectively regraded. All six
programs share this check at adaptive discovery, not at raw lead generation.

Representation now enumerates the actual definition paths in the generation
schema. The worker and API report duplicate, unknown and missing assignments
together; unknown strings are identified by position. Do not infer which
defect occurred historically from the older combined error.

Retained investigation 557dafdd-51ba-44c2-89ae-289dffcd01ab: first-pass
filter missed both bibliographies. Read-only replay of the revised filter
flagged W1/W3 and retained W2/W4. W4 is off-topic prose; its scientific
classification requires a separate test. No new grades, approved candidates
or model calls follow from this replay. Test counts: 440 backend/benchmark
and 76 worker. VM2 overlay tag rq003-52d2904e-1526508 uses arm-a-1526508
as base. The concurrent arm-a-4a04c22-rq003 rollout retained the four
verified API file hashes. API and discovery director shared image
115e5d436d7b; API healthy, director completing reconciliation polls.
The director inherits the API HTTP health check; use its reconciliations
as independent progress evidence, not the container's starting badge.
For rollback retain compatible workers until new-format rounds
are drained; do not revert unrelated changes from a subsequent rollout.

Commissioning still required: pair the same corpus epoch, topics, budget
and permissions with the incumbent. Stratify by all six programs. Blindly
review attribution, transfer limitations, supporting and opposing material,
discriminators, unsupported direct grades, justified abstentions and draft
quality. Report counts per program, calls, failures and operator interventions.
Worker completion alone is not candidate acceptance.

### RQ-003 paired commissioning | 2026-12-26

Offline ablation, not a live six-producer trial. The 60 manually specified
topics in `backend/benchmarks/rq003_topics.py` have no exact repeats from
the prior 24-topic comparison. No claim about prior model exposure.
Each program contributes ten topics. Freeze three identical searches per
topic (question, rival and discriminator); do not let arm-specific queries
confound selection and reading. Use the production hybrid search and
DISCOVERY_ACCESS on VM2, read-only, six hits per search. Keep up to two
seed windows plus one per follow-up. Both arms see complete selected text.
This isolates selection and interpretation, not the adaptive planning loop.

Epoch 637436, 180 searches. Each arm returned 222 windows with zero empty
topics. Counts in program order: 37, 35, 38, 38, 36, 38. There were 195
distinct incumbent and 194 distinct grounded object IDs. Selection changed
for P4-06, P4-10 and P6-01. Compare those three separately from the other
57 when interpreting changes. These are not utility grades.

Private VM1 directory: `/tmp/rq003-paired-20261226`. Do not commit contents.
Study digest: `0a18a0d1ccde9ab28699018183742a3f72e65de402ceea945f24da1c36f74960`.
The separate retained-question proposal is mandate 291be4d5-0073-4006-b632-685b5c325327.
It is not a 61st topic or authorization for outbound benchmarking.

From backend in the configured environment, use a private ROOT:

1. `python -m benchmarks.rq003_capture ROOT` collects missing batches only.
   `python -m benchmarks.rq003 ROOT freeze` checks bindings and prints the study digest.
2. Only after exact outbound approval:
   `python -m benchmarks.rq003 ROOT author --approved-digest STUDY`.
   Up to 40 tool-disabled calls, plus runtime compatibility check. Keep
   failed reservations for investigation. Do not regenerate to improve scores.
3. Independently approve the printed blind packet before
   `python -m benchmarks.rq003 ROOT review --approved-digest BLIND`.
   Two isolated reviews per six-case group in reverse orders plus at most
   one disagreement-only batch per group. Identical topics stay in separate
   groups. No arm labels, grader history or additional grounded-only fields.
   Same model, not independent human replication. Draft visibility can bias
   interpretation scores. Use `report` with the same digest for offline replay.
4. Primary shortlist: correct interpretation, complete evidence, cited draft
   passing all five checks. Report both, gains and losses, retaining every
   topic in the denominator. Inspect original evidence and feasibility before
   assisted nomination. This benchmark never installs mandates or starts BT.
