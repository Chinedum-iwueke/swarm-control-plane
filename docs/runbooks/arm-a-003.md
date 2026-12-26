# ARM-A-003 paper risk and venue qualification

2026-12-26. GitHub source release. No agent activation, deployment,
private adapter, leverage change, venue order, promotion or capital authority.

## Ownership audit

The Research Bible machine contract and backlog matrix govern this packet.
The table describes implementation destinations. Deployment is unverified.

| Host | Implementation | Outstanding handoff |
|---|---|---|
| VPS1 | Sole public venue egress via the [002 transport](arm-a-002.md). Destination allowlist, host verification, TLS and no direct retry. | Private final checks and protective handling stay gated until separately authorized. |
| VM1 | Bulletproof exam, native rule and portfolio checks, shared paper reservation database, signed risk receipts and worker relay. | Independent risk review of the exact dated venue evidence. Real reconciled account input is required before use. |
| VM2 | Hermes founder mandates, risk input binding, signed receipt registry, append-only risk history, transactional outbox and hosted read-only summary. | Verify VM2 migrations, credentials, dispatcher and the canonical decision parent from 004. |
| Founder Mac | Display the hosted projection. No exchange or model connection. | The 001 founder API exists. The Mac objective editor and Mac-offline replay demonstration remain open. |

For direct Arm A prospective experiments follow [experimental admission](arm-a-experiment.md). The procedure below covers the research-first path.

## Procedure after review

1. Keep ARM-A-001 and 002 approvals immutable. To opt in, preview and confirm
   a new mandate with one bybit_linear_perpetual listing, snapshot permission
   and a paper_risk object. Its version is arm-a-003/v1. This packet only
   accepts 1×, USDT settlement, one-way cross margin and a limit intent.
   No model controls margin, collateral, policy or qualification. Use integer
   USDT cents and basis points. The signed proposal includes portfolio UUID,
   PORT-001 candidate digest, environment and exam digests, rule version,
   gross, net and correlated caps, loss, headroom, gap, slippage, divergence
   and open-order limits. A different leverage regime needs a new version.
2. On VM1 retain the exact public listing, versioned tiers, fee and funding
   assumptions, acquisition time and expiry. Capture only through VPS1.
   The independent examiner must record agent-specific answers against the
   fingerprint. Do not use the deterministic test key as live evidence.
   Unknown rules or an expired exam fail closed. Qualification is bounded
   to at most 24 hours. Sample parameters are synthetic, not exchange rules.
3. Pin the same reviewed Bulletproof commit for feed and risk. Provision
   independent protected text keys of at least 32 bytes on VM1 and VM2 via
   ARM_A_SIGNING_KEY_FILE, ARM_A_AUTHORITY_KEY_FILE and ARM_A_RISK_KEY_FILE.
   On VM2 the founder-only GET /v1/arm-a/{agent_id}/paper-risk/input binds
   the exact current proposal and signed frame. Do not send the founder
   credential to VM1. Deliver the binding via the trusted task context.
4. On VM1 use scripts/arm_a_paper_risk.py with ARM_A_BULLETPROOF_COMMIT,
   ARM_A_TRUSTED_INPUT and ARM_A_RESERVATION_DB. The latter is one absolute
   persistent path in a private directory shared by all paper agents.
   Only the five Intent fields arrive on stdin. Supply approval and context
   from trusted sources. The test fixture in tests/test_arm_a_risk.py shows
   the shape. The account snapshot is the reconciled baseline excluding
   reservations already held in this database. An unresolved version change
   freezes further reservation. Never reset the file to make a retry pass.
5. Bulletproof validates PORT-001, uses the native listing parser, RISK-002
   and RISK-005 and retains their digests. No automatic RISK-004 admission.
   Other exposures are treated as fully correlated. No offset credit is
   assumed for pending fills. Stress includes adverse moves, fees, slippage,
   funding and a conservative maintenance bound. Protective stops never
   reduce the stress estimate. A rejected exit retains the exposure.
6. Relay signed output through worker/scripts/arm_a_publish.py. Retry the
   exact envelope after outages. The VM1 database retains the envelope by
   intent UUID. A retry cannot create another reservation. Never interpret
   a historic acceptance as fresh authority. No automatic release or fill
   exists in this packet. ARM-A-005 must reconcile before release.
7. VM2 requires MC-LIVE's mission_control_outbox and migrations through
   ae004ace0004. This joins ae003ace0003 and MC-LIVE-007 d73eab670007.
   Risk events and notifications commit together. Founder history is
   GET /v1/arm-a/{agent_id}/paper-risk?after=0 with a per-agent sequence.
   The VM2 hosted client requires /run/secrets/arm_a_projection matching
   ARM_A_PROJECTION_TOKEN_FILE in the API alongside orchestrator auth.
   Mission Control displays a redacted Home summary. A missing or revoked
   token gives unknown coverage. The summary cannot approve an order.
   Risk event notifications refresh the execution telemetry projection.
   Check real commit-to-visible latency, access revocation and restart
   replay before commissioning. No alert delivery or production UI claim.

## Verification and rollback

Bulletproof a853155c69d89149a809635453d552a4e97d27d0. Offline synthetic
dependencies, one reservation and one veto, same shared book. First receipt
53c5ddbfb092078a9c2311b407570c5d0a852d4bac4d73d9ffa8fcf96050b0c1.
Second receipt 824937cb71acb23a82a22c656a7c374c110ae00dca3bbe9a8b5ea04c4274c4dc.
These are synthetic replay identities. No genuine venue qualification.

Run Bulletproof pytest for test_arm_a*, test_risk00*, test_portfolio_candidate_service,
test_exec003*, test_exec004*, test_exec011*, test_institutional_producers and
exec/test_bybit_adapter_phase5. Run tests/test_arm_a_risk.py from the clean
checkout with repository root and src on PYTHONPATH to emit a new synthetic
ARM_A_RISK_REPLAY. UUIDs differ per new scenario. Use the [002 test settings](arm-a-002.md)
with the included MC-LIVE b6a482ef0901 migration.
Only the shared table is installed in the isolated test, without unrelated
source triggers. Include test_venue_identity_registry and test_execution_telemetry.

The release replays the same Arm A changes on current main. Bulletproof
e98f3b45f52bb6f107cbecb1a1793c83466a62f0 passed 134 tests. Hermes passed
82 backend and 41 targeted Mission Control tests. A separate disposable
PostgreSQL 16 database upgraded to d73eab670007 and then ae004ace0004.
Publishing a frame, reservation, veto and duplicate veto produced three
quantitative receipts and two distinct risk events in the shared outbox.

Earlier branch checks also passed. The temporary merge with hosted
Mission Control passed 39 targeted checks. The Mission Control suite had
214 passes and one pre-existing static asset budget failure. No production
soak, private data, actual decision, reconciled paper episode, or independent
risk owner sign-off. Keep new exposure disabled until all relevant gates pass.

Rollback stops new paper reviews and publication. Preserve VM1 reservations,
signed envelopes, journal and outbox. Return to the previous application
without dropping evidence. Only downgrade to ae002ace0002 on disposable
or verified archived databases. No rollback should disable protection.
