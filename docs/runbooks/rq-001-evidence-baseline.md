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
Next: independent full-passage labels with disagreements adjudicated,
harder plausible negatives and a held-out, multi-topic comparison before
changing production retrieval. Separate candidate generation from ranking
by checking for independently verified relevant passages at larger depths.

Epoch 637436. Reproduction bindings:

- Corpus: d31643046e526b7994afafaebf5a8753b69d098f249f95c78f8352af585c3715
- Fixture: 7f7938542b8279f0de461e1d67fa6e9d6e1400f29a136d157f84dbb1fde56b0f
- Snapshot: fefbed7ad38aabeb4ac1f72a222f64f9ec9d5651968bec37c3e9ebb7b00174be
- Masked packet: 197b91613aea509bbe4d0b8e640622e656b7a3124cfcf4aa187de440d7b84e59
- Grades in P001 through P035 order: 00000001000100100010001301000010001
