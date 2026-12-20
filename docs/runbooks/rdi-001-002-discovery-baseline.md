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
