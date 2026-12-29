# Arm A paper reflection and independent review

## Deployment boundary

The observer requires no model budget, broker, risk, execution or approval credentials. It consumes the existing VPS1 public feed through VM1. It does not start that feed. Keep observation coverage through the last forecast deadline where separately authorized. A missing quote remains unknown. Never extend authority to trade to collect observations.

1. On VM2 install the API and Mission Control release after the ARM-A-004 journal and transactional outbox migration. Keep the existing private transport. The session routes are available on the VM1 overlay. Review and retrieval stay on the founder channel. Mount separate random secrets of at least 32 characters in ARM_A_REFLECTION_KEY_FILE and ARM_A_REVIEW_KEY_FILE. Pin ARM_A_REFLECTION_MANDATE to one approved digest. Only the reviewer and VM2 receive the review secret.
2. On VM1 install the matching Bulletproof module, worker/scripts/arm_a_reflect.py under ~/.local/share/arm-a/ops and ops/arm-a/arm-a-reflect@.service under the user manager. Create a private reflection.env in the experiment directory. Set PYTHONPATH to the Bulletproof source, SSL_CERT_FILE to the pinned transport certificate, ARM_A_REFLECTION_URL to the private HTTPS origin, ARM_A_REFLECTION_MANDATE, ARM_A_AGENT_ID (UUID), ARM_A_REFLECTION_KEY_FILE, ARM_A_SIGNING_KEY_FILE for the existing feed, ARM_A_BULLETPROOF_COMMIT for that feed, ARM_A_PAPER_ROOT for the pilot directory and ARM_A_RESERVATION_DB for the existing book. ARM_A_REFLECTION_DB must be a separate private persistent SQLite file unique to this mandate. Keep reflection.env separate from decision and execution environments.
3. Reload user units and start arm-a-reflect@EXPERIMENT.service with the directory name substituted. Check the VM2 queue and Mission Control counts. Check VM1 logs for rejected observations, storage reserve or reconciliation failures. Preserve the private cache and spool during restart. An unacknowledged book event stays pending until the original journal publisher catches up. Never replay a trade to repair a reflection.
4. For rollback stop only the observer and revoke its key. Retain the append-only journal, pending spool, cache and source book. Restore previous API and UI builds together. Keep protective services running.

## Measurement contract v1

Use the full census of journaled decisions, including holds, abstentions, vetoes and expiries. Every first-fill-to-flat interval belongs to its original decision through all partial fills, scale-ins and forced exits. Close attribution is preliminary. A separate horizon job tests the frozen forecast at observation cutoff plus stated horizon. A later close can revise outcome attribution without moving that cutoff. The latest subscribed, fresh, matching listing revision must be observed by the deadline and fit the mandate age limit. The observer verifies the signed frame before storing a MAC-bound quote extract. Gaps remain explicit. Excursions are sampled per unit against prevailing average entry while exposed. Invalidation time means the first observed breach. Counterfactual moves exclude costs and carry no execution claim.

The optional machine-readable prefix precedes a public explanation separated by ` | `. An example is `mid > 100 | midpoint remains above prior support`. Supported fields are mid, bid, ask and markPrice with <, >, <= or >= and a nonnegative decimal. Separate assumptions with semicolons. `P(mid up)=0.60 | demand persists above previous midpoint` scores a strictly higher terminal midpoint using Brier loss. Free prose stays unknown. No model interprets a past forecast with hindsight. Daily realized net uses reporting timezone boundaries clipped to the approval window, including zero-trade days. Open exposure is disclosed separately. Daily, close and horizon reports reference the same fills. Never add those reports together.

## Review protocol

Use the authenticated founder channel under /v1/arm-a/{agent_id}. Read GET /reflections?mandate=DIGEST and follow the assessment UUID into GET /journal?after=SEQUENCE. Pending turns missing when due and late after 60 seconds. Failed work retries every 15 seconds. Read the original decision, referenced prices and position path before signing. Correct software or data failures at their source.

POST /reflections/review?mandate=DIGEST with the Review schema. Include assessment UUID, report_digest, previous review UUID or null, verdict accept or dispute, reason, lesson, ri_object and execution_replay. Include null for unused optional fields. Only resolved horizon and daily assessments qualify for acceptance. Dispute with no lesson withdraws a prior acceptance. POST /reflections/correct?mandate=DIGEST accepts the exact fill event digest, previous correction UUID or null, decimal strings fill_price and fee, evidence digest and reason. Corrections affect analysis only. They revoke stale reviews without editing any order or account record.

Supply X-Arm-Signature as lowercase HMAC-SHA256 using the reviewer key over the ASCII SHA-256 hex digest of the canonical JSON array [version,agent UUID,mandate,kind,body]. Use arm-a-006/v1 and assess_review or assess_fix. Canonical JSON uses sorted keys, ASCII escaping, compact separators and the normalized schema including defaults. Sign the exact object after independent review. Retry an identical request after a lost response.

Only current accepted lessons appear in founder retrieval. Optional RI-010 links require an active protected arm-a episode containing arm-a:ASSESSMENT_UUID:REPORT_DIGEST in protected_references. Optional EXEC-011 links require an existing shadow or demo replay with explicit paper mode and matching arm_a_event_id in the event payload. Never register a paper fill as a venue transaction. Missing links stay absent. The rq_008 field is a pull queue for assisted intake, grouped by anomaly and distinct episode within the mandate. It has no admission authority. No background process edits the baseline, submits a research campaign or promotes lessons into model context.

## Fleet observation readiness

For matched runs set ARM_A_SHARED_FRAME in reflection.env to the same absolute
read-only path used by the runner. The feed must span the final forecast horizon
even after entries expire. Keep the collector and observer running under public
observation authority until that deadline and verify the final queue. Include
Bulletproof src and the worker runtime dependencies (including httpx) on
PYTHONPATH. Check imports with the exact interpreter from arm-a-reflect@.
Do not give the observer the agent environment or the independent review key.

Before Start inspect observer-feed.json for all signed symbols inside the
mandate age limit and observer-sync.json for a successful queue cycle in the
past 45 seconds. Both must reference the current mandate. The runner waits
while flat if either check fails. Position management, emergency controls
and the watchdog remain independent. A healthy sync alone does not guarantee
complete historical coverage. Verify path continuity and scoreability after
the first horizon. Requalify the trader prompt before starting a new run.

For historical recovery, use the original feed commit and signing key. Check
both compressed decision archives and the final signed frame. Reconcile the
read-only paper ledger before publishing. Do not infer intervening observations
or parse historical free text retrospectively. Verify the VM2 queue after
replay and keep disputed forecasts separate from accepted lessons.
