# DISC-010 Native OHLCV Signal Surveillance

## Purpose and ownership

DISC-010 continuously searches admitted OHLCV panels for reproducible observations
that deserve governed hypotheses. Bulletproof owns every market-derived calculation.
Hermes schedules bounded families, validates signed receipts and routes accepted
observations into DISC-002/003/009; it does not become a second quantitative engine.

## Search families

The initial registry should cover, without privileging any one result:

- serial dependence, reversal, continuation and calendar structure;
- cross-asset lead/lag and conditional dependence;
- correlation, beta and residual-distribution shifts;
- volatility, volume, liquidity and tail anomalies;
- change points, clustering and persistence;
- cross-sectional dispersion and concentration;
- representation comparisons such as causal aggregation, returns, scale normalization
  and train-fitted fractional differentiation.

Each family declares admissible instruments, point-in-time membership, predictor and
target clocks, transformations, missing-data behavior, cost proxy, search budget and
null. Stable/volatile labels are optional metadata, not hard universe boundaries.

## Outcome separation

Universe and representation selection use metadata and predictor history only. Search
uses exploration/training partitions with purging, embargo and a complete family
ledger. A separate validation partition tests stability. The final OOS partition is
sealed and can be opened only by the registered evaluation. Multiple-testing and
selection-bias corrections apply across all attempted transforms, horizons, assets and
subgroups, including failed and duplicated trials.

The output is an immutable observation and candidate question with support, effect,
uncertainty, costs, stability, falsifiers and complete trial lineage. It is not a
strategy, alpha claim or promotion. Surviving questions still pass mechanism review,
strategy engineering, independent review and BT-009.

## Relationship to ML

The first pass uses transparent statistical baselines. ML-002 materializes causal
features, labels and splits only after a signal/state contract exists. ML-003 compares
registered model families against unconditional and linear baselines; ML-004 calibrates
uncertainty and abstention. Nonlinear mining is a later bounded family, not permission
to search the sealed OOS set.

## Native source and scheduling

Bulletproof PR 353 implements the authoritative producer, content-bound CLI,
capacity-queue adapter and manifest-only replenisher. The producer supports arbitrary
safe minute/hour/day aggregation above the native one-minute panels, cross-asset
lead/lag families, train-fitted fractional differentiation, empirical circular-shift
nulls, whole-family correction and a complete invalid/null/survivor ledger.

The replenisher inspects DATA-002 coverage metadata only. It rotates three-asset
baskets across every quality-visible Bybit perpetual panel with sufficient overlap;
stable/volatile group labels are not selection constraints. It maintains at most
three active fallback screens, six workers each under the current memory estimate,
at queue priority 10. Approved BT-009 assignments retain priority 50. The scientific
receipt is invariant to one-versus-eight worker execution.

Each trial ledger entry retains its complete preregistered contract as well as the
contract digest. Hermes recalculates that digest before registration. The VM1
publisher scans only atomically completed `receipt.json` files, recovers registrations
already present in Hermes, and maintains a mode-0600 local publication ledger. It does
not publish partial output or grant strategy authority.

Registered screens are projected into the next ALPHA-004 bounded context. Both
survivors and null/invalid trials are included so the senior researcher can formulate
or reject a new hypothesis without repeating the same search. A screen survivor is
still only a question: normal novelty, timing, data admission, engineering,
independent-review and sealed-OOS gates remain mandatory.

Production uses a code-only Bulletproof checkout and a separate persistent lake. The
service therefore pins both the exact code commit and an explicit read-only data root.
It never assumes that a Git worktree owns the lake.

Install after both merged checkouts are at the exact reviewed commits:

```bash
sudo bash worker/systemd/install-disc010-replenisher.sh \
  <exact-control-plane-commit> \
  <exact-bulletproof-commit>
```

The installer enables separate replenishment and publication timers. Mission Control
shows registered families, evaluated/invalid trials, candidate questions and their
closed-authority boundary under **Research -> Signal surveillance ledger**.

## Optional statistical follow-up pilot

Disabled by default. Requires Bulletproof's matching research checkout with
`scripts/disc010_followup.py`. Do not run inside the publication service.
The publisher's optional `--discovery-queue QUEUE` records pending handoffs
on **new registrations only** with nonempty question candidate digests.
No historical flood on enablement. Up to 32 tickets are emitted per pass;
inspect followup_errors and pending registrations after storage failures.
Ticket key = parent receipt digest. Use a dedicated private directory outside
the runs tree. The queue trusts the local publisher for the registration ID.

From the matching Bulletproof root, a single bounded pass is:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONPATH=.:src \
  python -m scripts.disc010_followup QUEUE RUNS DATA_ROOT PAUSE_FILE DRAIN_FILE
```

Use the existing autonomy pause marker and drain state. A stopped or missing
drain contract blocks admission. One local lock, one family per invocation;
the opt-in timer below checks capacity before starting a pass.

The worker validates the receipt, bindings and selected trial contracts.
At most eight log-return survivors and 100,000 exploration bars per family.
Reproduce the exact signed effect and support with predictor warmup, then
remove rolling 72-hour windows. A drop below half the effect flags episode
replication; a nonpositive or subminimum remainder stops forecast work.
Otherwise compare own-history, linear peer and binned peer forecasts on
four purged forward blocks, fitting tail cutoffs on training only. A model
must beat own history in every block to request independent review. These
are exploratory triage rules, not tests of significance or new frozen science.

Read individual trial dispositions in `QUEUE/assessments/<digest>.json`;
assessed means processing completed, not that the question passed. Negative
results are retained locally. Conflicts or malformed inputs go to blocked.
Repeated tickets reuse the completed assessment. No automatic episode
execution, institutional memory ingestion, downstream approval or promotion.

### Optional reasoning session

Use a private, operator-owned queue per commissioning batch. Keep the
publisher, deterministic assessment and reasoning processes separate.
Add `--queue-reasoning` to the Bulletproof follow-up invocation only for
approved batches. This emits source-bound tickets under `QUEUE/reasoning`
for assessed families, without changing their dispositions. The default
does not enqueue model work. Do not automatically replay historical queues.

Run a single ticket with the installed swarm worker Python from the control
plane checkout, passing absolute paths:

```bash
worker/.venv/bin/python worker/scripts/disc010_reason.py \
  "$QUEUE" "$RUNS" "$DATA_ROOT" "$PAUSE_FILE" "$DRAIN_FILE" \
  "$BULLETPROOF_CHECKOUT" "$BULLETPROOF_PYTHON"
```

Requires the discovery worker's SWARM_CODEX_HOME, SWARM_CODEX_MODEL,
SWARM_API_URL and SWARM_AGENT_TOKEN via its protected environment. Uses
the configured model billing lane and provider permit, never offline
permit fallback. Run only against a trusted matching Bulletproof checkout.
No agent token is passed to either child. The scheduled worker reports failures locally through systemd and its
private journal. It does not submit a task receipt on behalf of another worker.

One family shares four planner invocations, three native tool invocations
and 600 seconds from session creation (including pauses), with a 90-second
child timeout, 48,000-byte serialized context and 4,096-byte response bound.
These limits bound invocations. They do not guarantee a token count or spend.
The Linux worker requires `/usr/bin/prlimit` and gives each diagnostic 2 GiB
of virtual address space, at most 90 CPU seconds, an 8 KiB file limit and
single-threaded numerical library settings. Its wall timeout shrinks with the
remaining session budget. The planner and capacity checks remain separate.

The assessment controls eligibility. Within the eligible set the agent chooses
which trial to investigate, which measurement can distinguish competing
explanations, when to switch trials and when to stop early. No ranking or
fixed test order is imposed. Before each measurement the checkpoint records
the observable, prediction and distinct rival prediction. The worker derives
the native request from the selected action ID. Free text, paths and model
parameters cannot become diagnostic arguments. The native adapter revalidates
the parent and replays its baseline before measuring:

- Event sensitivity: exclude one, three or seven days ending at the
  influential timestamp. This is not independent replication.
- Overlap phases: separate the offsets of two-to-twelve-bar labels.
- Reverse pair: swap source and target as a directional control.
- Volatility split: compare trailing target volatility states descriptively.

Inspect `QUEUE/sessions/<parent>.json` for reservations, prospective plans,
observations and the final `conclusion`. Each subsequent choice must reference
the latest measurement in `basis`. Closing decisions must reference all
measured actions. The worker checks the method-specific output shape, finite
values and suppression of means below minimum support. It cannot validate
the scientific merit of a prediction or interpretation.

- `stopped` closes exploratory work without granting scientific acceptance.
- `method_requested` records a missing observation or prerequisite in the
  summary for a reviewer. It does not install a tool or schedule more work.
- `chosen` retains a paused decision. A resume validates its binding, counters,
  past decisions and measurements before using the reservation.
- `interrupted_reservation`, `invalid_checkpoint`, an invalid result or a failed
  child requires inspection. Keep the checkpoint and all negative evidence.
  A policy change invalidates the old binding. Do not delete or rebind a
  session to restore its budget.

No discovery question publication, approval, capital or execution is granted.

## Closure

The initial transparent cross-asset real-lake boundary is operationally complete.
Bulletproof PR 353 and control-plane PRs 400-402 are merged and deployed. Production
observed two concurrent six-worker screens with a third queued under the 12-worker
resource budget, automatic later-cycle replenishment and seven canonical family
receipts. Those receipts account for 56 evaluated, zero invalid trials and zero question
candidates across 5m, 15m and 1h representations; final OOS remained closed throughout.
This is an honest null ledger, not a strategy or alpha result. Serial, calendar,
change-point and other named family expansions remain separate implementation work.

### VM1 opt-in timer

The publisher drop-in disc010-investigation-publisher.conf enables handoff
only for newly registered candidate families. Install it alongside the
invariance-swarm-disc010-investigation service and timer from worker/systemd.
Create /var/lib/invariance-swarm/disc010-investigation and its pending
subdirectory as omenka with mode 0700. The publisher hands off private
tickets to the pending directory owner. Stage Bulletproof 92d0a7d under
/opt/invariance/disc010-92d0a7d with src, orchestrator and the diagnostic,
followup, replenishment and exploratory lake scan scripts. Use the pinned
CLI and protected environments specified in the unit.

Enable the timer with systemctl enable --now invariance-swarm-disc010-investigation.timer.
It checks every two minutes after completion. Check the service Result and
journal, blocked directory and sessions on VM1. Each pass needs an active
unpaused agent, fresh capacity and drain state under 120 seconds old, a free
slot and 11 GiB available for the 3 GiB service and host reserve. The service
has one CPU. Up to four distinct families enter reasoning per UTC day.
Planner failures pause further model sessions for six hours. Check
provider-failure.json and the affected session before resuming. A global
provider permit is still required for every model call.

To opt out, stop and disable the timer, remove the publisher drop-in and
reload systemd. Let an active pass finish or use the autonomy pause control.
Preserve the queue and daily reservations. This lane cannot approve a
strategy, alter campaign modes or dispatch a backtest.

### ASD-004: bounded allocation

Default selection remains filesystem order, not FIFO. For commissioning set
`SWARM_DISC010_ALLOCATION=decision-v1` in the investigation service only.
Remove it to revert selection. The unit uses the checkout; let active sessions
finish before changing source. Pending approved backtests have priority.
The approved_backtests queue also carries DISC-010 screens. Under decision-v1,
require a read-only queue check matching the capacity snapshot. Only a peer-only
backlog of up to three screens can coexist with investigation; reserve six
additional slots for the next screen. Missing queue access, a mixed queue or
disagreement blocks admission.

One tick runs at most one native assessment or one session. Compare up to
four oldest assessed families; finish reservations first. Stop waiting for
a full slate after 15 minutes. Prefer review-ready baselines over concentration
flags over inconsistent forecasts: current tools can challenge a review-ready
association but cannot supply independent episodes or fix forecast error.
This is an ordinal heuristic. Give the last daily slot or next slot after
24h to the oldest assessed ticket. Raw pending order remains native.

Inspect `queue-health.json` for age and counts, `allocation.json` for the
latest comparison and `allocations/` for 28 rotating selection slots. Check
timestamps; slots expire on reuse. Do not prune charges or original evidence.
Reservations bind the objective, context digest and evidence references; one
call remains for final synthesis, not independent review. Codex turn.completed
counters are not invoices. Null means unknown; cached input is not additive.
Paused choices resume without new inference. Interrupted calls or measurements
are held, not retried or refunded. Investigate the original session before
any successor; never rewrite bindings to force progress.

The ASD-003 offline replay uses observed session order as a FIFO proxy. At
equal diagnostic allowance the first pick passed both descriptive checks
versus zero for FIFO; at two picks both found one. The sample influenced
policy design. This is not blind validation, matched billing or grounds to
raise throughput.

### ASD-005: scientific investigation

Commission v1 only with a matched Bulletproof diagnostic release. Stage
1d55778 beside 92d0a7d under /opt/invariance/disc010-1d55778 and install
worker/systemd/disc010-investigation-science.conf as a drop-in for
invariance-swarm-disc010-investigation.service. Reload systemd between
passes. A full daily ledger permits prefetch up to four assessed families
but no new paid sessions. New assessments use 1d55778. Old reasoning tickets
remain on 92d0a7d and are not evidence of ASD-005. The new digest
must equal `disc010_science.NATIVE_SHA` and the new native reasoning ticket.
Unknown pins fail before reservation. Roll back by stopping admission and
draining current-source tickets first; never point new tickets at old code.
Never rewrite an existing ticket to follow a new diagnostic. The source
worktree is not the live installation. Keep the same four calls, three
observations (including lookups), verification reserve and daily ceiling.

#### ASD-005A: evidence delivery and terminal diagnostics

A trusted publisher may atomically install approved per-family exports at
`/etc/invariance-swarm/disc010-evidence.d/<parent>.json`. The two directories
and file must be root-owned, not symlinks and not writable by group or other.
Restrict read access to the worker (e.g. a dedicated reader group, directory
0750, file 0640). No agent credential, role change or global digest rotation
is needed. An explicit `SWARM_DISC010_CATALOG_SHA256` overrides this path
for single-family replay using `catalogs/<parent>.json` under the queue.
Do not set it across unrelated families. The worker only consumes exports;
it never receives the publisher credential or browses the web.

VM1 publisher rollout (ASD-005A): install worker/scripts/disc010_evidence.py
as root-owned 0644 /opt/invariance/disc010-evidence/publish.py under a
root-owned directory. Create /etc/invariance-swarm/disc010-evidence.d as
root:omenka 0750. Install worker/systemd/invariance-swarm-disc010-evidence.service
in /etc/systemd/system, reload systemd and run the publisher alone. Verify
trial bindings and preview counts through disc010_science.approved_catalog
and delivery. Install worker/systemd/disc010-investigation-evidence.conf as
invariance-swarm-disc010-investigation.service.d/60-evidence.conf and reload.
Check both units' journals in order on the existing timer. On failure hold
investigation and investigate publication; do not reset the daily ledger.

The isolated publisher uses systemd credentials to check canonical DISC-010
registrations and a fresh RI projection. Policy disc010-ri-context-v1 covers
log_return trials only. Two fixed hybrid queries select at most two distinct
public/internal systematic-research paragraphs for the entire slate. These
are shared literature context, not independent confirmations, primary event
reports or evidence of an asset-specific effect. Unsupported contracts,
registration mismatch or stale RI stop publication. An abstaining retrieval
can produce an empty catalog, which does not demonstrate delivery.

2026-12-26 UTC commissioning slate (before inference): 03d5924b (3 trials),
0b47c8fc (2), 48738311 (2), e827a2cc (1). No prior session or matching trial
digest at enrollment. Use the actual daily ledger for selection and the
session binding for the catalog digest. Check delivered hashes against that
catalog, terminal basis against action history, rejection codes, resource
usage and authority flags. Report missing or substituted families explicitly.
Do not count staging, admission waits or capacity holds as completed trials.

Commissioning result, VM1 release 4859c84: all four enrolled parents were
selected by the timer. In ledger order, returned calls / diagnostics were
03d5924b 3/3, 48738311 3/2, 0b47c8fc 2/1, e827a2cc 1/1. All nine returned
calls had usage and catalog-matched evidence references. All four sessions
expired without synthesis. The journal recorded three await_admission
ticks per family, interspersed with chosen or paused checkpoints. The
600-second wall clock includes that waiting time. The final-only response
path was not exercised live. Evidence transport passed; completion did not.
Before ASD-006, test reserving capacity through synthesis or separating
active work time from a bounded wait, keeping hard authority deadlines,
admission checks, daily charges and the existing call/tool limits intact.

The worker binds the catalog digest and assessment, filters by permission,
trial and route, and supplies up to four whole contrary-first excerpts within
the packet budget. Inspect `receipts[].delivered` for their source hashes.
The model sees remaining counts; empty routes are unavailable, not negative
evidence. Invalid or changed exports hold the original ticket in
`blocked/catalog_invalid` or `blocked/catalog_changed`. Preserve the
checkpoint and resolve authorization before any separately governed replay.

Export fields: schema `disc010-evidence-v1`, parent, assessment_hash and
records (at most 64, file at most 64,000 bytes). Each record carries trial
digest in trial, permission disc010_read, source, sha256 of the referenced
source, stance (support, contrary or context) and an approved excerpt up to
500 characters. Mechanism, reported event, availability and implementation
questions select approved_claim, public_primary, archive_coverage and
runtime_receipt respectively. Lookup returns four contrary-first records
and reports remaining count. A missing record or a restricted source cannot
verify a claim. Never include secrets or restricted excerpts.

The last planner schema permits only stop/request_method, null plan and
all observed action IDs exactly once. Terminal-only synthesis allows 2,000
characters; earlier calls keep 500. Inspect `receipts[].rejection.codes`
for validation failures and `failure_category` for provider/transport
failures. No raw rejected text or additional planner call is required.
Older invalid_choice sessions have no retroactive field diagnosis.

#### ASD-005B: capacity-aware continuity

For new sessions only, set `SWARM_DISC010_CLOCK=active-v1` in the
investigation service after approval of the longer elapsed window. Deploy
the matching cycle and reason scripts between sessions (source hashes
are pinned). No setting means the original 600-second wall policy. Remove
the setting for rollback; never migrate, restart or extend old checkpoints.

The new policy permits 600 seconds of admitted work within 2,400 seconds
of elapsed time. It does not extend external authority or grant admission.
Checks, model and tool time count; gaps between checkpoints consume wall
time. Inspect active_seconds, wait_seconds, deadline, expiry_reason, calls,
tools and receipts. At most four families per UTC day, four calls and
three tools per family. Once evidence exists and at most 270 seconds
remain, only synthesis is offered on a new call. Tool timeouts leave 90
seconds for synthesis. A pending choice without enough time is retained
as insufficient_synthesis_reserve, not a conclusion. The scheduler can
close overdue waiting checkpoints without admitting compute. An interrupted
reservation is not permission to repeat a call.

Offline: scripted pauses at calls/tools 3/3, 3/2, 2/1 and 1/1 followed
by 720 seconds off-worker all resumed through complete synthesis. These
are timing regressions, not scientific replays. Live proof requires a fresh
eligible cohort, observed pause/resume with no duplicate charges, verified
terminal references to every measurement and no authority violations.
Report non-completions; never reset the daily ledger or old expiries.

VM1 deployment 2026-12-26: d281a1f, worker/systemd/disc010-investigation-clock.conf
installed as 70-clock.conf on the investigation service. Verified active-v1,
decision-v1, science v1 and the automatic publisher prerequisite. At 02:02 UTC
the service returned daily_limit. Pre-inference slate: 381c2e17 (two trials),
5bd42725, 63933f8f, 98824130 (one each). All five trial IDs were unseen in
previous sessions and had bound catalogs. No new inference at enrollment.
First eligible ledger: 2026-12-27 UTC, subject to admission. Compare selected
parents with this roster, report substitutions, inspect session clock,
active_seconds, wait_seconds, receipts, history and conclusion.basis;
validate each delivered reference against the bound export. A successful
systemd exit or the passage of midnight is not proof of synthesis.

2026-12-26 commissioning amendment: operator requested one immediate
allowance reset for the four named parents above. VM1 runtime drop-in
80-commission.conf sets SWARM_DISC010_EXTRA_DAY (UTC) and
SWARM_DISC010_EXTRA_PARENTS (four comma-separated full parent digests).
Only after the first four charges may those parents use four extra slots;
resumption remains idempotent. The ledger retains every original charge.
Extra allocation traces have a commissioning- prefix. The exception expires
at UTC rollover and does not change admission, clocks, tools or model caps.
No earlier session is reopened. Remove the runtime drop-in and reload
systemd to revoke unspent extra slots.

Each measured action saves the trial contract, comparison, both predeclared
predictions and source identities before the native call. A verdict compares
observations to that contract, not to an invented threshold. Read the frozen
rule and all measurements, not just prose. The trigger comparison uses
30 days to fix predictor quantiles and the first four eligible nonoverlapping
seven-day pre/post pairs. It excludes boundary-crossing labels. A minimum
of two supported pairs is necessary; partial support never becomes zero.
Different descriptive tests answer different questions. Disjoint windows
do not establish statistical independence or replace a sealed holdout.

#### ASD-006: reviewed observation transfer

In worker/scripts/disc010_memory.py, reviewed_observation takes the original
checkpoint, assessment and review bytes. The independent review must pin the
exact checkpoint, trial and registered sample, prerequisites, limitation and
expiry. The caller must supply trusted reviewer receipt digests, authenticated
investigator identity, current catalog grants and UTC epoch seconds. Do not
accept these from the model. Replay uses the pinned science and planner versions.
Only a completed stop with measured evidence qualifies. A rival verdict is
evidence for a specific competing prediction, not proof of an unprofitable
strategy. An operational failure is never an inconclusive measurement.

recall requires a separately trusted memory digest, current catalog access,
matching frame, verified prerequisites and a registered sample digest. Use
the parent's complete prior look ledger. A changed sample is not proof of
independence. Only timing changes are supported as variants; changes to
support minima, symbols or other fields are not transferable here. Keep
the returned look ID even if a later test fails.

For durable offline use, open disc010_memory_store.ledger with a dedicated
SQLite path in a private directory. Never point this at a production database.
publish replays the original bytes and verifies that the review pins Sample.key.
The registry must supply population and snapshot digests and full UTC second
intervals [start,end), including feature warmup and forward outcomes. Keep the
population stable across archive refreshes. discover checks current grants and
all applicable parents and previous looks within the same population, frame
and invariant contract. A sample overlapping another eligible parent is not
a clean replication even if disjoint from the preferred parent. Timing variants
retain explicit overlap flags. Reading does not spend a look. record_look
rechecks and inserts under a single writer transaction; use it only for an
intended attempt. Failed attempts still count. Neither API authorizes work.

Release migration a506dc010001 before deploying the matched API, director
and discovery workers. Do not roll out between stages of a bound investigation.
Provision the dedicated disc010-observation-reviewer package and
disc010-observation-review capability only after governance approval. Do
not reuse the revoked M13 account. A fresh heartbeat is required at submission.
The statistical observation table is separate from backtest publications.

1. A trusted publisher calls disc010_memory_store.institutional_packet with
   the replay inputs, reviewed sample, venue, required columns and a clearance
   deadline no later than review expiry. The reviewer name must be the actual
   statistical reviewer agent slug. Record the exact identity(packet) separately.
   Only the publisher may attest replay, catalog rights and sample provenance;
   never auto-import arbitrary files from an investigator workspace.
2. With the existing publisher arguments, disc010_publish.py --observation
   PATH --expected-pin DIGEST sends only this packet. Repeating the identical
   submission returns the same pin and cannot change a decision. The server
   checks the registered DISC-010 parent and candidate trial. This is a pending
   review, not a reviewed finding.
3. The assigned authenticated statistical reviewer polls GET
   /v1/agent/research/statistical-observations and reads /{pin}. Independently
   verify the original measurement against the frozen rule, scope, alternative
   and limitations. Do not accept if source material cannot be verified. POST
   /{pin}/review with verdict accept or reject and a reason. No inferred approval.
   Revoke lost clearance via the orchestrator POST
   /v1/research/statistical-observations/{pin}/revoke with a reason.
4. New eligible discovery cycles select at most one current observation per
   outcome bucket through mandate expiry. The venue, admitted instruments and
   columns must match. "returns" requires close. Unknown prerequisites are
   unavailable. Hypotheses bind every delivered observation to a rationale and
   test implication. Review pins are checked again at lease and reconciliation.
   Revocation cannot recall a previously delivered prompt.

This does not schedule new reviewer model calls, issue sample or clearance
attestations, or prove sample independence. The offline look ledger is not a
global admission ledger. Live unseen-question commissioning remains outstanding.
Bridge regression: include backend, worker/src, backend/tests and worker/tests
on PYTHONPATH and run tests/test_statistical_memory_bridge.py. An optional
ASD006_TEST_SOCKET must point only to a disposable PostgreSQL instance.

Run worker/.venv/bin/python -m pytest -q worker/tests/test_disc010_memory.py
with PYTHONPATH=worker/src. Fixtures exercise actual session code with synthetic
measurements and simulated trust pins, not actual reviewer approval.

2026-12-24 retrospective integration replay of the four ASD-003 parents,
not live inference: 39712d89 missing_analogue, 7c946dc9 and 91475cf9 rival
(both prior and post-trigger windows met the original effect floor),
938bce03 indeterminate. No engineering, backtest or promotion authority.
