# Managed paper Risk Architect

ARM-RISK-001 through 006 and 009 extend the Arm A simulator. The founder
controls the outer limits for each account. An architect proposes tighter
limits, a separate reviewer challenges the evidence, and the founder decides.
Neither role can place orders or create mandates. Shared budgets and automatic
tightening require a new signed pool. Keep slot five isolated
from these roles. Existing generalist, research-first and self-managed
admission rules remain separate.

## Prepare the machines

* On VM2 apply Alembic revision ae009ace0009 after ae008ace0008. Configure
  ARM_RISK_REGISTRY_KEY_FILE with a dedicated server signing secret and
  ARM_A_ARCHITECT_PUBLIC_FILE and ARM_A_REVIEWER_PUBLIC_FILE with distinct
  raw Ed25519 public keys encoded as hex. Protect and retain the keys for
  replay. Missing or changed keys invalidate verification. Deploy the matching
  Mission Control backend and static assets to hosted and companion clients.
* On VM1 pin BT_ROOT and ARM_A_BULLETPROOF_COMMIT to the same clean
  Bulletproof revision used by VM2. Install the worker arm-risk extra in the Bulletproof runtime with its dependencies.
  Use two isolated service accounts with different SWARM_CODEX_HOME,
  SWARM_AGENT_TOKEN and owner-only ARM_RISK_ROLE_KEY_FILE files containing
  raw Ed25519 private seeds as hex. Each needs its assigned ARM_RISK_IDENTITY,
  ARM_RISK_ROLE (architect or reviewer), ARM_A_ARCHITECT_PUBLIC_FILE,
  ARM_A_SIGNING_KEY_FILE for public evidence verification, SWARM_CODEX_MODEL,
  ChatGPT subscription authentication and an HTTPS SWARM_API_URL with ordinary
  worker capacity admission. Keep founder credentials, trading access and
  the other role's private key out of each process. The named identities and
  key custody must be verified operationally.
* VPS1 continues to supply signed public ARM-A-002 frames and venue captures.
  Keep model calls, policy keys and founder authority off VPS1. Use fresh
  feed evidence after authorization. Replaying a fixture cannot qualify a venue.

## Q01 blind Architect examination

Use the same VM2 ae009ace0009 registry. Keep its database, the grading
module and the answer keys outside the VM1 model workspace. VM1 only needs
the trusted worker, Bulletproof runtime and architect role credentials.
Use a private persistent SWARM_CODEX_HOME for this role. Set
SWARM_OPENAI_BILLING_LANE to subscription and ARM_A_MODEL_REVISION to the
specific deployed release identifier. The operator verifies this pin against
the deployment. A signature attests to the configured runner and declared
identity. It cannot independently identify the model behind a provider alias.

1. As the VM1 architect run the following command without a challenge to
   produce a public candidate manifest. This makes no model call.

       python worker/scripts/arm_risk_exam.py

2. From the VM2 founder channel GET /v1/arm-a/risk/exams. POST to
   /v1/arm-a/risk/exams/issue with candidate set to the manifest object
   and previous set to null on first issue or the current receipt digest.
   Issuing a fresh attempt supersedes any prior pass under this signing key
   for future approvals. VM2 rejects overlapping open attempts. Transfer
   only the returned challenge JSON to VM1. The key and salt stay on VM2.
3. Run the following command once. The worker checks identity and capacity,
   creates an exclusive output file under risk-exams beside SWARM_CODEX_HOME,
   and uses one ephemeral structured call with tools disabled. Allow up to
   five minutes within the twenty-minute submission window.

       python worker/scripts/arm_risk_exam.py challenge.json

4. POST the signed file printed by the worker to /v1/arm-a/risk/exams/submit
   through the founder channel. Retry lost delivery using the identical file.
   A changed submission cannot replace a grade. If inference fails, preserve
   the spent path and request a fresh exam after expiry. Review the result
   in Mission Control under Arm A, Risk Architect. Only a current passed
   result can qualify new policies. Copy the grade digest into qualification
   and candidate.revision into architect_revision in the Authority object.
   The signing key, identity, model, release, author prompt and output schema
   must match. Repeat after a material change. In-flight unsigned policies
   without these fields require fresh authority. Existing confirmed books
   keep their original limits and protective monitoring.

The v1 rubric is fixed before issue. Each of 13 synthetic cases scores
three points for the decision, two for the exact integer, two for the
diagnosis and one for the remedy. Require at least 90% of 104 points and
80% in each field. Every action must be correct. Any error on a required
abstention or on authority, margin, liquidity, combined loss or portfolio
capacity fails the entire attempt. The choices test recognition of specific
causes and corrective actions. They cannot establish open-ended investigative
skill, real-world performance or permission to trade. Passing never changes
the independent policy reviewer, trading-agent competency or venue checks.

## Q02 autonomous investigation

Use Linux VM1 with libseccomp.so.2. Set SWARM_OPENAI_BILLING_LANE to
subscription and ARM_RISK_WORKSPACE to a persistent 0700 directory owned
by the architect. Use one workspace root per identity. Requalify with Q01
after this upgrade because its candidate now binds the lab protocol, prompts
and tool schema. No previous authority can be silently upgraded.

Include an investigation object in each new authority. An example is
`{"max_calls":5,"seconds":300,"call_cents":25,"budget_cents":100}`.
This funds four calls, including the final assessment. Internal cents are
bookkeeping limits. Actual subscription charges cannot be inferred from
them. Retain token counters where provided. Fund at least three calls, at
most eight and at most ten minutes. The earlier of the window opening and
venue evidence expiry can shorten the deadline further.

Each ephemeral Codex call receives the authority, public evidence summaries
and prior public steps. Shell, plugins and web search are disabled. The
architect can select a chronological window and a bounded arithmetic
expression on paired returns, compare two candidate limits under base and
increased stress, revise and repeat, or abstain. The arithmetic child has an
empty environment, syscall filter and resource limits. No general code
execution or external data retrieval is available. Repeated testing can
overfit these rows. Review the full sequence for weaker retests and require
separate prospective validation.

The workspace directory is named by authority digest. Archive it alongside
inputs.json, authority.json and the software pins. Each invocation creates a
reservation before inference and a completed record afterwards. Preserve
incomplete attempts. Never delete a reservation to retry. Recover signed.json
if available, otherwise investigate and obtain a new authority. The reviewer
replays each experiment with original evidence and checks the final report
before requesting an independent opinion. Mission Control shows the public
steps and internal cost reservations under the proposal.

## Issue and review one version

Use the authenticated VM2 founder channel under /v1/arm-a/risk. Retain
the full original evidence and returned JSON in protected storage.

1. Prepare the Authority object defined in backend/app/api/routes/arm_risk.py.
   Specify registered agent UUIDs in slots 1 to 4, objective, virtual endowment
   per agent, gross, loss, daily and total caps and buffer in USDT cents,
   products, future UTC millisecond window, hold seconds, quote age, shock
   assumptions, margin mode, venue leverage setting and independent effective
   ceiling in basis points. Pin the source commit, rule version and canonical
   environment, history and source digests using institutional.receipt.digest.
   Use null previous on first issue, then the latest event digest for that
   contract and roster. POST /authority-preview, inspect the exact record,
   and POST the unchanged object to /authority/{digest} upon founder approval.
   Save the returned event as authority.json.
2. Assemble inputs.json using the shape in backend/tests/fixtures/arm_risk.json.
   Include environment, frame, capture, account and history. Each row contains
   the outcome availability timestamp, net outcome and paired benchmark in
   integer basis points, in increasing time order. The source manifest binds
   the original artifact digest, history digest, benchmark name, horizon_seconds,
   available_ms and unit net_bps. The operator and reviewer must check the
   upstream artifact, costs, selection process and applicability. Digest
   checks alone cannot establish these. Paper proposals require flat accounts
   at the approved initial equity. Study mode can model encumbered balances.
3. Run the first command as architect and POST the resulting signed JSON to
   /submit. Continue only on a proposed result. Use the original signed file
   and identical inputs for the second command as reviewer. POST its output
   to /submit. Use a new output path per invocation. Each architect call has
   at most 120 seconds within the investigation budget. The separate reviewer
   gets one call of up to 120 seconds before the window opens. Only explicitly authorized revisions allow automatic
   resubmission.

       python worker/scripts/arm_risk_policy.py authority.json inputs.json proposal.json
       python worker/scripts/arm_risk_policy.py authority.json inputs.json review.json --proposal proposal.json

4. Inspect findings and proposal in Mission Control. Rejection, stale rules,
   missing signatures or a failed reproduction block approval. For changed assumptions use a fresh
   authority revision to retry. POST /decision/{review_digest}/approved or
   /decision/{review_digest}/declined before start. Approval requires the
   original specification proof to remain current. For paper only, copy
   record.policy verbatim into the architect experiment, obtain both final
   signatures over the experiment compilation scopes and confirm the exact
   mandate under [the experimental runbook](arm-a-experiment.md). Use the
   review digest as the prospective comparison policy. Normal competency,
   quote freshness, watchdog and reservation gates still apply.

## Interpret the replay

The simulator requires 30 to 10,000 paired observations with wins, losses
and defined correlation. Insufficient evidence leads to abstention. Check
the fixed fractional and volatility-target ceilings against the observed
payoff, volatility, correlation and mean worst 5% net loss rounded up to
whole observations. Drawdown paths use consecutive complete ten-observation
blocks, reset to initial equity, and count actual depletion as ruin. Wilson
intervals for wins and ruin are descriptive. Dependence, overlapping horizons
and selection bias can make them too narrow.

The simulator searches executable lot increments within depth and limits.
It charges round-trip fees, adverse funding, existing and pending exposure,
and the most conservative maintenance rate with no deduction or hedge credit.
It checks gaps through stops, simultaneous losses, lost depth, partial fills
and an outage with double gap and slippage, triple funding and a 50 bp
collateral haircut. Liquidation distance is a stress bound. A stop cannot
guarantee exit. At 1×, 1,200 cents of notional requires 1,200 cents initial
margin before costs. At 3× the same exposure requires 400 cents. Tripling
notional at 3× restores the original margin and increases loss exposure.
Only 1× cross paper can enter the mandate flow. Higher settings up to 10×
and isolated mode are offline study contracts.

Use the Arm A policy view for the latest 50 authorities, signatures, review
state and scenario results. Follow the linked mandate and episode receipts
for requested and permitted quantity, binding rule, vetoes, remaining limits,
margin and reflections. Check observation times before interpreting any
balance. Missing or old data cannot establish current headroom. A failed
margin check freezes new risk and invokes the existing protective path on
eligible fresh depth. Inspect the journal and reconcile any outstanding
reservation before restarting. Never edit signed event history.

## Shared paper portfolios and reassessment

ARM-RISK-007 and 008 are opt-in on a new founder authority. Use the
existing ae009ace0009 immutable journal and paired VM1 and VM2 releases.
The first version of the operator must have provisioned the separate
registry signing key. Never reuse an existing mandate, comparison or VM1
book with different limits. Use one unique private book per account.

Add an optional pool to the authority before preview. The following
illustration uses cents, basis points and seconds. Replace both placeholders
with the exact agent UUIDs in the authority. VM2 rejects missing, additional
or self-managed accounts, study mode and limits beyond founder authority.
The policy and both final role signatures bind the complete configuration.

```json
{
  "pool": {
    "gross_cents": 2500,
    "loss_cents": 150,
    "sleeves": {
      "<agent-1-uuid>": {"gross_cents": 1500, "loss_cents": 80},
      "<agent-2-uuid>": {"gross_cents": 1500, "loss_cents": 80}
    },
    "tighten_cents": 50,
    "suspend_cents": 100,
    "tightened_bps": 5000,
    "cooldown_seconds": 60
  }
}
```

A sleeve is an agent's maximum share of the common exposure and loss
budget. These are fixed founder-approved limits over separate virtual
accounts. There is no cash transfer or automatic optimizer. A shared
constraint can couple agents' outcomes. Omit the pool for isolated performance
comparisons. A one-member pool can use the same monitoring controls.

VM1 applies the sleeve to lot sizing and rechecks on repricing. The first
working event enters VM2 under the common PostgreSQL review lock. VM2
charges the entire sleeve before acknowledging the order. A competing order
may be denied even when a smaller order could have fit. Opposite directions
and different assets receive no diversification credit. All agents in the
pool count as one correlated cluster. Denied ordinary entries get a signed
veto. A protective exit remains available during a journal outage.

VM2 commits its portfolio receipt and the canonical execution together.
VM1 must persist and verify an event-bound portfolio acknowledgement before
an ordinary fill. Retries return the same decision. Reservations survive
partial fills, process loss and elapsed deadlines. Only the canonical flat
event with no pending quantity releases the sleeve. Inspect unresolved
receipts and replay the journal before restarting. Never clear reservations
by editing SQLite or PostgreSQL. A reservation interrupted before submission
blocks the shutdown seal and requires reconciliation.

VM2 reassesses on every execution update and on the first supervisor
heartbeat of each UTC day. Offline services cannot run the daily check
until heartbeat resumes. Drawdown sums each member's nonnegative decline
from its own peak using available marks. A threshold breach lowers the
gross and loss ceilings to the approved fraction. Severe drawdown, expiry
or a protective shock such as disconnect, journal loss or margin breach
suspends entries. VM1 also enforces the watchdog locally. Stale control
health blocks pooled increases and the existing protection path requires
fresh depth for a simulated exit. Reserved amounts stay visible even when
they exceed newly tightened limits.

Review the trigger, change, earliest review time, remaining exposure and
latest portfolio digest in Mission Control. Cooldown never restores limits.
For recovery, resolve the cause, reconcile all accounts and check that
aggregate drawdown is below the first threshold. Only the authenticated
founder can POST /v1/arm-a/risk/pool/{review}/restore/{portfolio_digest}
before expiry after cooldown. This restores the original ceiling only.
A local emergency stop or halted book remains latched.

## Paper shutdown and interruption evidence

ARM-RISK-010 checks an existing registered comparison trio of baseline
Architect, challenged Architect and independent self-managed control.
Run the following in a clean pinned Bulletproof checkout with test dependencies
to exercise synthetic partial fills, restart before acknowledgement,
disconnect, stale quotes, quota loss, missing journal and manual stop.

    PYTHONPATH=src:. python scripts/arm_risk_drills.py

For operating evidence, retain all three private journals. Drain each agent,
wait for protection and journal synchronization, and check flat balances
and zero pending decisions and orders. After expiry, use Emergency Stop,
verify the STOP latch and stop the runner, watcher and feed for the account.
Never interrupt monitoring of an open position to obtain a seal.

From each private working directory, with the supervisor's environment,
an installed Bulletproof test runtime and a clean pinned BT_ROOT, run the
absolute path to worker/scripts/arm_risk_certify.py. The command takes
exclusive service locks, checks the stopped and expired book, runs offline
fault injection in temporary directories and emits a signed VM1 shutdown
record. Preserve the JSON for each account. Synthetic drills establish
simulator behavior only. Host-level outage and service-manager behavior
still require operational verification.

POST the JSON array of all three records to the authenticated founder endpoint
/v1/arm-a/risk/certify/{self_managed_comparison_digest}. An empty array
records an assessment of outstanding blockers. VM2 checks registered peers,
source pins, VM1 seals, decision and risk completeness, execution chains,
net balances, closures and any shared portfolio. A managed book without a
closed episode leaves the assessment inconclusive. Never force a trade to
pass the gate. The control may abstain. Mission Control displays the evidence
and blockers. Even paper_reconciled provides no broker, funding, demo or live
rights. VPS1 qualification, demo authorization and LIVE-001 are separate.
The self-managed control is permanently excluded from promotion.

## Controlled paper revisions (011–016)

New paper authorities require a controls object. Studies omit it. Deploy the
matching Bulletproof engine, worker, VM2 API and console together. The changed
Q01 revision needs a new blind pass. The following shape illustrates the fields
for a hypothetical draft. It confers no permission.

    {"loss_bps":100,"extra_gap_bps":200,"budget_reason":"Limit one loss to one quarter of a 4% drawdown budget.","acknowledgment":"virtual only, uncertain edge and unbounded gaps, no promotion","retries":1,"cooldown_seconds":300}

POST /reconcile with the draft to resolve the current passing Q01 for its
exact architect and model revision. Check the returned change, full record and
new digest before authorization. VM2 validates the signed Q01 chain. The two
VM1 roles independently verify the VPS1 evidence, and VM2 recomputes its
binding to the authority, environment and public rules. The model grade,
rule capture digest and composite qualification have different meanings.
A mismatch or expiry blocks approval. No process rewrites an issued authority.

The loss fraction and gap sensitivity are frozen across comparisons and
revisions. Use a new authority for any change. Each proposal records the
method rationale, exit plan, limitations and objection response. Each
review names a blocking category or accepts, and clears each prior objection
individually. No unresolved item can pass. Missing reproduction stays vetoed.
The investigation allowance applies per attempt. Budget the initial attempt
plus up to three approved retries and one independent review per positive
proposal. At five author calls and one reviewer call per attempt, a single
retry allows at most twelve calls. Displayed internal costs cover author
reservations. Review calls are separate. Do not reuse a spent directory.

The common two-sided ceiling must survive a 100% down move and a 130% up
move, each with four times slippage, stressed turnover and funding charges,
and a 50 bp collateral haircut. These are finite scenarios. Greater losses
are possible. The tighter sleeve limits apply before computing the ceiling
and executable lots. The tail floor remains active at dispatch and while
monitoring. Uncertainty about expected returns can be acknowledged for
virtual experiments. Insufficient observations, missing prices, failed
stress or a veto cannot be waived. No effect on independent generalist,
self-managed or RISK-004 admission.

### Bounded timer operation

Use only after founder authorization with a nonzero retry count. Submit the
initial signed proposal once. Use one private durable directory per role,
and a separate directory on VM2. Schedule these single-pass commands with
non-overlapping timers until the start time. No credentials are shared.

    # VM2, in the API environment
    python -m app.services.arm_risk_reconsider AUTHORITY_DIGEST VM2_SPOOL
    # VM1, separately under the architect and reviewer service identities
    python worker/scripts/arm_risk_cycle.py authority.json ROLE_SPOOL

The operator's authenticated transfer process must preserve the relative
AUTHORITY_DIGEST subdirectory and atomically deliver proposal-*.job only
to the architect and review-*.job only to the reviewer. For the first,
place newly assembled VPS1 and account inputs in the corresponding .inputs
file. For the second, deliver the exact original proposal inputs under that
job's .inputs name. Return only .signed replies to VM2. Never import keys
or author workspaces into the other role. The timers do not configure
network transport or acquire quotes. Keep output files and reservations
for idempotence. An interrupted reservation requires investigation.
GET /reconsider/{authority} returns the next cycle and readiness. The
manual equivalent passes the cycle object via --cycle to arm_risk_policy.py.
An abstention or rejection remains cash throughout cooldown. Stale data,
supersession, authority expiry or exhausted attempts prevent authorization.
A cleared review always waits for the founder and separate mandates.

## Q04 reproduction

Set PYTHONPATH to worker/scripts and backend/app/services. Use the private
daily archive and the public signed Q03 evidence to replay the stress sample.

    python backend/app/services/arm_risk_competition.py ARM-RISK-Q02D-Q03.json archive.json

For a separately approved 24-slot trial, use new private directories and run
arm_risk_contest.py init on VM2 and arm_risk_benchmark.py init on VM1.
Exchange identity.json as peer.json. Keep private.key local. Put archive.json
only on VM2. Run arm_risk_contest.py freeze and record the printed pin before
inference. Send only batch.json and that pin to the isolated worker using
the Q02D subscription sandbox. Run arm_risk_benchmark.py run PIN. For an
interruption inspect the ledger and check capacity first. The separate
arm_risk_benchmark_resume.py PIN command verifies prior signed results and
runs unspent slots once. Never delete a reservation. Send only ledger to
VM2 and run arm_risk_contest.py grade PIN. Preserve the signed result,
identities and exact source revisions. Each failed or invalid response
remains cash. No scores grant authority. The 12 quarterly dates used in
this pilot are public after grading and cannot serve as new blind evidence.

## Q05 prospective shadow evaluation

This fixed pilot measures six one-minute BTCUSDT perpetual long sleeves.
No account, allocation, order or trading mandate is involved. Obtain a
separate call allowance and use a fresh directory for each authorized study.
Keep the host clocks synchronized. VM2 time governs all forecast deadlines.

1. Use the passing current Q01 response as grade.json in a private VM1
   study directory. Verify the release pin and architect public key against
   the enrolled key. Start the public collector in the pinned Bulletproof
   environment with ARM_A_SIGNING_KEY_FILE set. The only network path is
   the approved SSH relay to VPS1. Precreate the candles subdirectory and
   allow at least three confirmed one-minute bars before running the bridge.

       python worker/scripts/arm_risk_live.py STUDY/candles 1200

2. Prepare an operator-owned executable wrapper under the isolated Q01
   service configuration. The wrapper receives one basename job-N.json
   with N in 0 through 5. Mount that single job read-only in the service.
   Use a persistent private state directory, a separate temporary Codex
   home per call, the enrolled ARM_RISK_ROLE_KEY_FILE, capacity token and
   systemd auth credential. Run the exact pinned arm_risk_forecast.py with
   the mounted file path. Its stdout is one JSON response. Keep founder
   credentials, market signing keys and the SSH client outside this process.
   Limit wrapper access to the approved operator. No automatic retries.

3. The operator bridge uses the existing trusted vm2 SSH alias to run the
   scorer inside swarm-api over stdin. The plan hashes the worker source and
   VM2 scorer. The model sees only the specified completed changes, menu and
   fixed instructions. The current minute is reserved for reasoning. VM2
   checks the Q01 grade, collector signatures, cutoff, target, model signature
   and replay uniqueness before recording each forecast in its own policy
   event stream. The scorer reads entry and exit prices only after the last
   target minute has closed. Keep the application image stable until settlement.

       python ops/arm-a/forward.py STUDY worker/scripts/arm_risk_forecast.py WRAPPER
       python ops/arm-a/verify_forward.py STUDY ARCHITECT_PUBLIC_FILE

4. Preserve private inputs, reservations, model signatures and receipt chain.
   If interrupted, inspect the study stream on VM2 and retain every spent
   call. Never replace an expired forecast. A missing answer with locked
   inputs counts as cash. A missing input or outcome remains unscored.
   A later settlement can use only signed bars for those same targets and
   the original scorer. Do not start another study to replace missing data.
   The VM2 command accepts JSON on stdin inside the authorized API environment.

       python -m app.services.arm_risk_forward settle

   Supply plan (the original digest) and bars (a map keyed by target epoch
   milliseconds). VM2 allows incomplete outcomes only after one extra minute.
   The operator can read the latest five completed studies in Mission Control
   under Arm A risk policies. No outcome can change policy or promote a model.

For each arm report mean net bp per scored minute, cumulative peak drawdown,
mean exposure, net bp per unit exposure and adverse excursions beyond 200 bp
of equity. The score deducts excess adverse bp from net bp. Fixed fractional,
volatility targeting, stress, cash and the capped hybrid all use the same
15 bp round trip, grid and hypothetical entry and exit. This cost is a
simulation assumption. There is no order book simulation, funding or fill.
The short history makes volatility estimates unstable. Forecast quality is
reported separately using empirical coverage, descriptive Wilson bounds,
mean absolute error and 90th percentile quantile loss. Serial dependence
limits interpretation. Report sample size and missing windows alongside
every comparison. Six minutes test instrumentation, not long-run skill.

## Q06 independent validation and requalification

VM2 requires a current signed validation for new Architect authority.
The Q01 blind score and Q06 judgement are separate gates. Neither permits
an order. The gate is evaluated at each new authority preview, authorization,
proposal, reconsideration, review acceptance, policy approval and managed
mandate admission. It never disables protection on an existing book.
Q05 shadow research can continue without a positive Q06 verdict.

### Trust and release configuration

Install the validator under a separate service account on VM1. Initialize
once using arm_risk_validator.py init in its private durable state directory.
Keep private.key local to that account. Register identity.json as the public
validator key. Do not give the validator the Architect or policy reviewer
key, trading data credentials, grading keys or founder access.

On VM2 bind a read-only JSON file as ARM_RISK_VALIDATION_FILE. The Release
contract in app/api/routes/arm_risk_validation.py requires the deployed
candidate manifest, validator public hex, validator identity, runner digest
and engine commit. Compute runner with arm_risk_trial.digest over the exact
validator Python source text. Historical context is optional. Reproduce it
from independently verified source reports and include their digests and
limitations. The registry binds the supplied summary. It does not verify
the origin of that summary. Q01 and Q05 evidence come from the VM2 ledger.
Use a new pinned manifest for material changes. A hidden provider revision
behind an unchanged model alias cannot be identified by this mechanism.
A separate session of Astra shares model-family limitations. This is not
an external audit or independent institutional certification.

### Issuing and recording an opinion

Use the authenticated founder channel under /v1/arm-a/risk/validation.

1. GET the current state. Confirm the grade, signer and evidence. POST
   /issue with grade and previous from that state. A new challenge requires
   changed evidence, a new grade or an expired unanswered assignment.
   Keep the full returned event. The deadline is the earlier of 20 minutes
   and the original Q01 expiry.
2. After explicit call approval, give only this job to the isolated validator
   with its own durable private directory and one temporary subscription home.
   Use the established provider permit and capacity check. Run
   arm_risk_validator.py JOB.json. The reservation is exclusive. Preserve
   failures. Never rerun a spent assignment.
3. POST the signed .review JSON to /submit. VM2 independently rebuilds
   evidence, checks all three role keys and authenticates the judgement.
   An identical delivery is safe to replay. A changed verdict is rejected.
4. Only eligible allows consideration of a paper policy. Bind the returned
   previous digest as validation and the Q01 grade as qualification. The
   existing /risk/reconcile endpoint prepares a new draft with both pins.
   research_only allows new evidence collection. reject requires another
   blind exam. Neither can be overturned by resubmitting the same evidence.
   A new matched Q05 result invalidates the earlier evidence snapshot.

### Periodic checks

Install the system timer and service in ops/arm-a on VM2. Set User to the
local deployment account. The timer checks hourly, and after missed runs,
recording signed status transitions only. Check the latest digest in the
service journal. Mission Control also evaluates status when refreshed.
Expiry is enforced on admission even if the timer is offline.

For this initial protocol a grade expires 30 days after grading and renewal
is due seven days earlier. A managed window must start before expiry.
On up to 30 recent Q05 cohorts for the grade, report missing observations,
limited support below 30 scored forecasts, coverage and guided breaches.
A guided budget breach or coverage below 80% after at least 30 forecasts
requires a fresh exam. These are engineering defaults, not validated
statistical thresholds. Small and dependent samples require caution.

When renewal is due, POST /requalify with the pinned candidate and the
current Q01 predecessor. This deliberately issues a new blind challenge
and supersedes the earlier grade for future admissions. Follow the Q01
procedure for the approved model call and submission, then seek a new Q06
review. Key changes, stale evidence, revision drift and missing configuration
must be resolved before relying on the result. No timer issues an exam,
spends model budget or grants authority automatically.
