# RQ-004/005 | Gap investigation and claim review

2026-12-29 UTC deployment: VM2 API and discovery director verified on image
`sha256:fd91d05ab21337773203b2910c6e478d27afbd89dbb0f409bc4cf292ddbc3e7f`.
VM1 discovery worker already had the matching task contract. Registered
`ALPHA004-RQ45-20261229T001359` after preflight with three internal seed
citations. Registration is not commissioning: check the live mandate,
cycle, four task results and assessed event before reporting a conclusion.
No market-data test or scientific acceptance implied.
See [RI-017](ri-017-deep-research.md) for the egress boundary.

## What changes

RQ-009 (local implementation): new gap investigations with discovery
reasoning enabled freeze `query_policy=concepts-v1`. Workers propose two
to four distinct terms or phrases, each at most five words and 40 characters.
The worker and API compile the same normalized internal query; an invalid
proposal cannot dispatch a search. Reformulation shares the two failed-stage
successor slots with quotation recovery. Prior checkpoints keep their legacy
query shape. Deploy worker and controller together while idle.

Inspect `investigation_round.queries` for the proposed concepts, dispatched
query, eligible count, duplicate/navigation exclusions and search outcome.
Compare new passages, role coverage and scientific grades on frozen topics,
not just hit count. The public RI-017C grant is independent: internal search
terms never authorize public disclosure.

Only a new mandate specifying `investigation_mode: adaptive_v2` requests this
path. Keep adaptive_v1 as the default until the comparison and commissioning.
Roll out API, director and discovery worker together. Do not change a signed
mandate or reinterpret an existing checkpoint.

All six programs use the same controller. The initial search considers up to
18 hits per query, retaining the existing top-three seed rule. Each of three
intelligence tasks chooses an unresolved role, tactic, expected observation and
internal query. Each follow-up considers up to 18 hits and adds at most two
readings. A miss requires a change of target or tactic; one search must challenge
the thesis. Invalid plans stop at the controller, not an unbounded retry.
A fourth task reads the accumulated windows. The search/citation budget is
not an increase in execution authority. No web permission is implied.

Trace: intelligence task input, investigation_round.queries (including plans,
object IDs and cumulative evidence digest), discovery_investigation_advanced,
research_brief.investigation_handoff, discovery_investigation_assessed. The
existing task handoff is the checkpoint. On restart continue from the latest
committed input; this does not guarantee exactly-once provider calls before
commit. Prior readings remain available. A changed corpus or checkpoint stops
the session. Expiry, other admission requirements and independent review stay
in force.

The three propositions describe the mechanism, rival and distinguishing
observation. Their support is derived from role-bound quotations. Contrary
quotations must resolve to the named windows. Scope, transfer and missing
information are required even for conjectures. Text checks cannot establish
that a quote entails a conclusion, that two sources are independent, or that
the author disclosed every contrary observation. Review these separately.

- literature_supported: the existing role coverage threshold is met. Not
  scientific acceptance. Check whether rival and test actually discriminate.
- partial_support: relevant but incomplete. Keep limitations through drafting.
- empirical_exploratory: a statistical investigator identified a nominated
  pre-OOS DISC-010 trial by receipt and trial digest without full literature
  support. Check that the observation actually motivates this question. No
  invented empirical origin from a route name or unsourced intuition.
- exploratory_lead: no supported mechanism. Preserve for investigation, do
  not silently relabel as an empirical discovery.
- contested: contrary evidence recorded. Preserve the claims and withhold
  automatic drafting. This is not a finding that the thesis is false.

The track supplements, never replaces, the existing status. In particular
insufficient evidence still stops automatic handoff, even with a nomination.
This is not an independent empirical-only admission policy.

## RI-017C boundary

See [RI-017C acquisition and verification](ri-017-deep-research.md#ri-017c-acquisition-and-verification).
Do not mix new sources into an active frozen corpus. The two papers
below were inspected manually, not acquired by this connector.

## Assisted cases (outside the primary comparison)

### P4-04 | Positive-bar volume versus net returns

The previous design used the last six completed hours' share of volume in
up bars to predict next-hour reversal conditional on net return. Exclude zero
denominators. [Cont, Kukanov and Stoikov, pp. 19-21](https://arxiv.org/pdf/1011.6402#page=19)
distinguish trade volume from order-book imbalance in equities. This supports
a measurement objection, not a crypto reversal forecast.

Synthetic check: for prints at 100, 101 and 102 with quantities 1, 8 and 1,
changing the middle aggressor changes signed volume from +10 to -6 without
changing OHLCV. Thus do not claim a measurement of signed demand. Treat
the share as a bar-level proxy. Compare a frozen return/volatility/volume,
asset and hour baseline with an up-bar count and then the weighted share.
Predeclare a within-window volume permutation placebo. Require incremental
holdout improvement and the predicted negative direction; a comparable
placebo undermines the weighting explanation. Keep the original 180/60 day
proposal provisional until data, costs and dependence-aware inference are reviewed.

### P5-01 | Low-turnover catch-up versus stale pricing

The previous design selected a turnover-ranked leader and a bottom-quartile
peer basket after a large move with opposite median peer direction.
[Huth and Abergel, pp. 1 and 6](https://arxiv.org/pdf/1111.7103#page=6)
address asynchronous trading with tick observations. Their estimator is not
reproducible from hourly bars alone. A last-trade price of 99 followed by
103 can arise from both immediate but unprinted repricing and actual delay.
The synthetic fixture uses identical observed prices under both latent paths.

Keep rankings lagged, turnover in comparable quote units, the leader out of
the peer benchmark, and membership point-in-time. Test a synchronous
market/beta baseline, reverse direction placebo, and sensitivity to trading
gaps. Nonzero hourly volume cannot prove a fresh close. Require trade-age
or quote timestamps to distinguish stale printing from delayed response;
without them limit interpretation to predictive association. Do not claim
tradable catch-up. The proposed 12/6 month split and weekly resampling need
support checks before freezing. Neither case has an authorized backtest.

## Matched comparison

Run from backend in the test environment with the original private directory
and a distinct mode-0700 output directory:

    python -m benchmarks.rq004 SOURCE OUT freeze
    python -m benchmarks.rq004 SOURCE OUT author --approved-digest STUDY_DIGEST
    python -m benchmarks.rq004 SOURCE OUT review --approved-digest BLIND_DIGEST
    python -m benchmarks.rq004 SOURCE OUT report --approved-digest BLIND_DIGEST

The last three commands require the corresponding approvals. Never publish
the directories. The existing benchmark runner binds each completed call to
the model, effort, prompt and schema. Never delete a reservation to force a
retry. Grading is separately authorized after masking. Two isolated reviews
and disagreement-only tiebreaks are not independent human confirmation.

Freeze on December 27: epoch 637436, 60 topics, 883 eligible text slots
across topic pools, 102 seed slots. These are not unique document counts.
The fixed arm selected 459 slots: 49 topics reached eight, three seven,
six six and two five. P4-04 and P5-01 each reached eight, from 17 and 16
eligible slots respectively. No new model scores at freeze.

Both arms have the same topic-local archive, up to two seeds and three
follow-ups of up to two new windows. Both use lexical overlap within the
frozen pools, grounded reading, claim maps, the same drafting gates and
identical blind rubric. The incumbent here means fixed queries, not a
reused old grade. The adaptive arm adds up to 30 planning calls; this is
matched on passage capacity, not token cost. Compare verified outcomes per
assigned topic, latency and usage, not draft count alone. Use the 58
unassisted pairs as primary and show all 60 as sensitivity. These are repeat
topics, not an unseen generalization test. This measures selection inside
the old pools, not new online hybrid recall, independent source acquisition
or trading profitability. Commission live searches separately.
