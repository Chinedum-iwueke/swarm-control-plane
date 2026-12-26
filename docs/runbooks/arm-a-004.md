# ARM-A-004 direct paper decisions

Source implementation and offline replay, 2026-12-26. Pilot disabled. No model,
scheduler, portfolio, capital or venue activation accompanies this migration.

## Machine ownership

| Host | Responsibility |
| --- | --- |
| VPS1 | Remains the sole exchange path under [002](arm-a-002.md). This change adds no venue connection. |
| VM1 | A trusted local producer supplies rules and reconciled paper state. The worker signs inputs, checks provider capacity, calls the pinned Codex subscription lane once and buffers the signed answer. Bulletproof owns all subsequent order construction and quantitative checks. |
| VM2 | Hermes owns the mandate, wake, budget reservation, canonical journal, evidence checks, risk parent check and transactional Mission Control outbox. |
| Founder Mac | Read the hosted Home decision summary. Founder-channel journal access is separate. No model secrets or signing key belong here. |

## Handoff after review

1. Verify the MC-LIVE outbox and Alembic merge ae004ace0004 on VM2 before
   applying ae005ace0005. Check the append-only triggers, outbox consumer
   and hosted projection credentials from [003](arm-a-003.md). Configure
   a dedicated random text key of at least 32 bytes through
   ARM_A_DECISION_KEY_FILE on VM1 and VM2. Keep it separate from feed,
   authority, risk, projection and provider credentials. Restrict the
   session endpoints to VM1 over authenticated HTTPS.
2. Set ARM_A_CALL_CEILING_CENTS on VM2 to the reviewed conservative per-call
   budget charge. Unset or zero blocks reservation. Every reserved call uses
   the full charge, even on failure. This is an accounting ceiling, not a
   measured provider bill. ARM-A-002 counts wakes against max_calls.
3. Approve one linear perpetual under the 003 policy with model codex, a
   pinned version and exactly snapshot, own_account and own_journal. Retain
   the roster session UUID and the review wake. VM1 needs SWARM_API_URL,
   SWARM_AGENT_TOKEN for the provider circuit, SWARM_CODEX_MODEL matching
   the mandate, an isolated auth-only SWARM_CODEX_HOME, subscription billing
   and a persistent private ARM_A_DECISION_SPOOL. Keep filesystem and clock
   health under supervision. No provider token enters the model context.
4. The trusted VM1 service invokes worker/scripts/arm_a_decide.py with the
   agent UUID and one Reserve object on stdin. The schema is in
   backend/app/schemas/arm_a_decision.py. Supply the exact episode, wake,
   session, mandate, environment fingerprint, portfolio, timestamp, current
   positions, open orders, remaining limits and listing rules. Absence of
   reconciled state must block the producer. Never substitute an empty
   portfolio or accept model-supplied account data. The VM1 signature
   attests the numeric venue and account fields. VM2 checks scope and
   freshness and relies on the trusted producer for their accuracy.
5. VM2 signs off on no orders. A successful reserve returns the immutable
   context and answer schema. Only first delivery permits a call. The
   prompt includes up to three prior accepted decisions for this agent
   and mandate. The CLI disables web, shell, plugins and delegation. The
   same response must give a counter-observation and a credible alternative
   opportunity even on abstention. Exact quote checks and required fields
   enforce structure. Reviewers still need to assess economic plausibility.
6. The VM2 finish transaction closes the matching wake and writes a decision
   or failure plus outbox event. Read /v1/arm-a/{agent_id}/journal?after=0
   with founder authorization and advance by sequence in pages of 100.
   Hosted Home displays the last result with its commit time. An expired or
   invalid response has no actionable answer. The journal retains the
   original snapshot digest and links to the reservation by parent ID.
7. Pass decision_id to the 003 paper-risk/input endpoint for a Codex mandate.
   Only a current journaled enter, resize or exit qualifies. Propagate the
   returned parent, episode, intent ID and deadline through native evaluation.
   Receipt registration checks those bindings and the frame. The target
   is signed USDT cents, never an executable quantity. The native order
   digest, target conversion, fill and reconciliation require separate
   verification before any execution path is connected. No endpoint here
   grants dispatch. Cancel and hold remain journal entries.

## Failure and recovery

Keep the original 002 deadline, at most five seconds and often shorter.
An answer arriving after expiry or a newer frame cannot initiate exposure.
Measure end-to-end latency and rejection rates before considering a pilot.
Do not extend a stale quote or increase limits to make a test pass.

When delivery fails, retry the identical trusted input against the same VM1
spool. The spent marker precedes model invocation. A process interruption
replays as interrupted. Lost acknowledgement replays the signed result.
Changed content for a used key conflicts. Missing original storage after
reservation blocks a fresh invocation. Restore the spool or leave the wake
to expire. Serialize recovery with the original writer. Never edit packets.
Protect locally first. The local protection handler can call buffer_protection
after acting and flush the returned path when VM2 is available. Neither
provider capacity nor journal availability gates emergency protection.

For rollback, stop new wake consumers, drain signed records, preserve the
journal and outbox, remove the session key and return services to the
previous reviewed release. Downgrade only disposable databases. The
migration downgrade drops evidence.

## Verification

The offline tests use an isolated PostgreSQL socket and signed Bulletproof
fixtures from the 002 and 003 runbooks. Set ARM_A_TEST_SOCKET, ARM_A_REPLAY,
ARM_A_RISK_REPLAY and ARM_A_OBSERVATION to those inputs. Run the backend
ARM-A tests with founder contracts, quantitative receipts, venue identity
registry and execution telemetry. Run worker tests test_arm_a_decide,
test_disc010_reason and test_model_lane plus Mission Control tests
test_arm_a_projection and test_live_projection.

The replay covers all six actions, invalid evidence, missing objections,
ignored opportunities, future and unreconciled inputs, conflicting retries,
interruption, expired answers, blocked capacity, outbox rollback, immutable
history, protected actions and redacted rendering. All provider responses
were simulated. The actual model schema, latency, trusted account producer,
hosted stream and machine deployment still require pilot review.

## Service rollout and retention decision · 2026-12-26

The service rollout used Hermes b65205a5006d7c696f26f10a7936c61a2c699266
and Bulletproof e98f3b45f52bb6f107cbecb1a1793c83466a62f0. VM2 migrated from
d73eab670007 to ae005ace0005. The API and hosted dashboard passed their
health checks, and the Mac companion returned HTTP 200 after restart.
VM1 registered a single signed observation via VPS1 with 2,242 listings,
840 linear USDT perpetuals and one subscribed BTCUSDT stream. VM2 retained
receipt 5973fdbb6878489572ab65b3d3a4781e3939b3841577b4fe6cf74f4b8cfd10c2.
The projection degraded on expiry. The roster, approvals, decisions and
risk tables were empty. This verifies deployment and the public feed path.
Live Codex latency, account reconciliation and pilot approval remain open.

The root volume on VM2 had 59 GiB free at closeout. At 1.4 MiB per second
the uncompressed frame payload alone would exceed 118 GiB per day.
Keep sustained publication disabled. For supervised diagnostics, allow
one snapshot per run, at most six attempts, 90 seconds and 16 MiB of
retained payload per run. Stop before capture when either host has less
than 20 GiB free or its Arm A diagnostic spool reaches 1 GiB. These are
operator limits for the bounded diagnostic, with no background collector.
Check available space and spool size before each run. Never delete
unacknowledged envelopes or referenced evidence to recover space.

Retain canonical journals, mandate and risk evidence and referenced frames
for the lifetime of the experiment and its review. Keep a protected copy
of each local envelope until acknowledgement, verified archive and restore
test. No automatic deletion is authorized. Before continuous publishing,
require measured disk and WAL growth, automated limits, a separately sized
archive, digest-verified restore, and approved retention and pruning rules.
Restore mc007 using the saved VM2 Compose override and companion backup if
needed. Keep the migrated database intact.
