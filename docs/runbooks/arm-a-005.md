# ARM-A-005 prospective paper execution

Offline release candidate. Hermes and Bulletproof must be reviewed and
installed together. This changes the Codex grant signature. Do not enable
legacy Codex risk clients with the new signer. Keep the pilot disabled
until the independent reviews and supervised feed checks below pass.

## Scope and admission

- VPS1 is the only public Bybit egress. Retain the [bounded capture and
  storage policy](arm-a-004.md). No private venue session or order route
  exists in the simulation adapter.
- VM1 runs one prospective paper book per isolated portfolio, with one
  working intent at a time. Use one clean pinned Bulletproof checkout.
  Record its full revision in ARM_A_BULLETPROOF_COMMIT on both hosts.
- For direct Arm A follow [experimental admission](arm-a-experiment.md) in place of the research nomination below. Retain the same simulator, watchdog and replay procedure.
- Research-first admission follows the existing nomination process.
- Build the policy with bt.institutional.arm_a_execution.candidate using
  the reviewed objective, model version, environment, commit, simulated
  latency, impact and protection rule. Nominate its digest through PORT-001.
  Require the same candidate in the founder-approved Codex paper mandate.
  Registration records a versioned experimental candidate in the private
  database. It never issues an admission receipt, strategy test or BT-009.
  RISK-004 and RISK-005 checks from [003](arm-a-003.md) still apply.
- VM2 owns approvals, decisions, risk receipts, signed execution replay and
  the transactional outbox. Use the existing ae005ace0005 schema. The
  founder journal records all events. The hosted summary shows the last
  observed inventory and twenty recent non-mark events in that episode.
  The Mac has no producer credential.

## VM1 procedure after approval

Configure a private directory containing experiment.json with contract,
policy, dossier and environment. ARM_A_RESERVATION_DB names the absolute
SQLite path in that directory shared with 003. Use distinct protected
ARM_A_SIGNING_KEY_FILE, ARM_A_RISK_KEY_FILE, ARM_A_AUTHORITY_KEY_FILE and
ARM_A_EXECUTION_KEY_FILE. Share the execution key only with the VM2 sink.
Set PYTHONPATH to the pinned Bulletproof src directory. Use
scripts/arm_a_execution.py for the following commands.

1. Run register once. Start watch as a supervised process independent of
   Codex, the feed and publication. It polls every 100 ms. Atomically
   replace frame.json with each signed 002 observation. A trusted supervisor
   must separately replace health.json with as_of_ms and boolean connected,
   quota_ok and journal_ok. Missing, malformed or expired status fails
   closed. Creating STOP blocks new fills and cancels outstanding quantity.
   Keep monitoring after stopping entries. Neither missing depth nor an
   expired mandate counts as a fill.
2. For enter, resize or exit, obtain the exact 004 decision-bound approval
   from VM2. Place approval and trusted context in ARM_A_TRUSTED_INPUT.
   Use the same contract, frame, parent, episode and deadline. Use a flat
   reconciled version 1 initially. Later require the last reconciled
   sequence plus one, matching quantity and a current account observation.
   Run submit. Preserve the trusted input through delivery. On interruption
   replay that exact input to recover the same reservation and intent.
   A changed request with the same ID conflicts. A failed check never
   permits an entry.
3. Publish signed 002 frames and the 003 envelope before dependent execution
   events using worker/scripts/arm_a_publish.py over the trusted VM2
   connection. Preserve evidence locally during outages. Relay pending
   JSON lines through the same publisher and feed the returned proof
   lines to ack. Repeat until drained. The ordered local buffer is bounded
   to 100 records per read. A failed proof or gap leaves entries blocked.
   Ensure journal_ok reflects confirmed VM2 connectivity. Never wait on
   this pipeline before acting on a protective rule.
4. Run reconcile after working quantity is zero. Replay verifies the chain,
   acknowledgements, signed fills, entry, inventory, fees and realized net
   figures. Only then can a new check use the reconciled version. A stop is
   latched. There is no automatic rearm. Reconcile before any independently
   reviewed replacement experiment, with a new isolated portfolio only
   after the prior position is accounted for. Seal a flat book through
   PaperBook.seal with its retained dataset digest. SHADOW-001 accepts the
   versioned policy as the strategy binding and preserves prospective fills.

## Simulation conventions and failure handling

Size toward zero in venue lots from the decision-side quote. Use a later
subscribed quote after local submission plus simulated latency. Execute
buys against ask depth and sells against bid depth. Apply adverse impact,
round away from the trader to the price tick and respect limit prices.
A repeated exchange timestamp cannot supply more liquidity. Reserve taker
fees and charge the configured funding cap at UTC interval boundaries,
using at least entry notional when data is missing. This is a conservative
simulation convention. It does not reproduce actual venue funding or queue
priority. Net realized P&L excludes open-position mark changes.

On manual stop, stale data, loss, quota, connectivity, journal failure,
holding limit or expiry, cancel pending quantity and latch a halt.
freeze_monitor keeps monitoring residual exposure. reduce_at_touch allows
only a simulated reduction of existing inventory on a fresh later quote,
subject to available depth. An unconfirmed protective exit remains open.
Never restart into an empty book to clear a halt.

Rollback blocks new decisions and submissions, keeps the watchdog,
receipt relay and reconciliation running, and retains both journals.
Do not remove a running protective process or downgrade evidence tables.

## Reproduction and open gates

Bulletproof 918c51b passed 117 focused tests. Run its
tests/test_arm_a_execution.py as a script with PYTHONPATH=src:. to emit
the synthetic cross-repository replay. Set ARM_A_EXECUTION_REPLAY to that
file alongside the isolated PostgreSQL and signed fixtures from 004.
Run the backend Arm A, founder-channel, quantitative receipt, venue
identity and execution telemetry tests. Worker tests cover the isolated
Codex call and lane. Mission Control tests cover rendering and live replay.

The replay exercised the signed decision, working order, partial fill,
full fill, manual stop and protective close. Negative tests covered
missing or invalid evidence, mismatched target, delayed and duplicate
quotes, acknowledgement gaps, disconnects, quota, losses, expiry and
restart. Verify actual provider latency, trusted account and health
producers, archive capacity, supervised watchdog uptime, VM2 publication
latency and reconciliation against the VPS1 feed before a timed pilot.
No operational candidate, actual model call or live-feed paper episode
was created by these tests.

## ARM-A-005F through 005H and ARM-A-007A

Run the standalone synthetic certificate from the control-plane checkout.
Use the matching Bulletproof checkout, both project virtual environments,
Docker and a cached postgres:16-bookworm image. Set BT_PYTHON and
BACKEND_PYTHON to absolute interpreter paths for worktrees without local
virtual environments.

```bash
BT_ROOT="$HOME/Projects/bulletproof_bt" ops/arm-a/certify-paper.sh
```

The script makes a temporary virtual book and a disposable PostgreSQL
container with networking disabled. It uses synthetic credentials, local
FastAPI test clients, a simulated clock and a controlled model response.
It fails on missing or skipped certification cases. A pass covers a short
entry in two fills, emergency protection, close, fees, replay, idempotent
delivery and a flat reconciled account. Seven adverse cases exercise
pre-grant drift, stale observations, VM2 denial, timeout, pause, account
change and drift after acknowledgement. The duration on the simulated
clock is unsuitable for latency benchmarking.

Deploy VM2 first, then the matched VM1 scripts and engine, then hosted
and companion Mission Control. Include disc010_reason.py for the
context-local launch hook. Keep VM1 and VM2 engine pins identical.
Preserve the existing grant and session proxy paths. Keep old mandates
stopped and use newly approved contracts for any prospective window.
The existing decision table and outbox carry signed attempt records.
VM1 creates the immutable paper_anchor table on opening the book.
Rollback while flat, after reconciling pending events. Preserve the
database and spool. Older readers cannot validate new watchdog gate fields.

A timed grant POST carries the signed observation in a bounded gzip
envelope. It can retry once on a superseded frame within the same deadline.
A timeout never grants permission to submit. VM1 checks the latest local
frame again and the watchdog measures drift from the original observation
before increasing exposure. Reductions retain their independent path.
VM2 validates fill drift against its own reserved context.

Mission Control shows the most recent attempt, journal gaps, launch
coverage and stage medians and p95 by mandate. A launch means the local
Codex process started. A reservation consumes budget independently.
A start does not establish provider acceptance, billing or completion.
Three consecutive infrastructure failures trigger a diagnostic label.
A market rejection alone does not indicate a service outage. An interrupted
attempt requires examination of the signed execution journal before any
manual recovery. Never rerun the original intent or backfill missing
launch counts from reservations.
