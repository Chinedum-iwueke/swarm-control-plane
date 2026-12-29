# ARM-A-008B retrospective paper audit

The audit is a separate, deterministic replay on VM1 followed by a
credentialed independent review on VM2. It consumes the existing VPS1
observations, ARM-A-005 ledger and ARM-A-006 journal. It has no model,
order, risk, strategy, lesson-adoption or promotion interface.

## Freeze the history gate

Deploy the matching Bulletproof, worker, API, private Caddy routes and
Mission Control assets together. VM2 uses the immutable ARM-A-008 registry
through migration ae008ace0008 with separate audit records. No new migration.

After confirming a future experimental mandate and before its start, use
the founder channel to POST /v1/arm-a/audits/{mandate}/register. Example
only, with no default thresholds or authority to begin collection:

    {
      "minimum": {
        "tight": {"closed": 20, "span_seconds": 604800, "coverage_pct": 90},
        "wide": {"closed": 20, "span_seconds": 604800, "coverage_pct": 90}
      },
      "spread_bps": 1,
      "abstention_bps": 1000,
      "benchmark": "bybit:linear:BTCUSDT"
    }

Use an approved basket member as the benchmark. Select a meaningful
spread threshold for this venue, basket and horizon before seeing results.
The regime uses bid-ask spread divided by midpoint at the original decision.
Tight includes equality. Register each mandate separately. The digest
pins the agent, portfolio, window, universe, virtual equity and source
commit. Replacement thresholds require a new mandate. No pooling or
retrospective enrollment of earlier trading.

Both regimes must independently reach their minima. The span runs from
the first to last usable closed episode's decision cutoff. Coverage is
the fraction of distinct closed episodes and sampled flat abstentions with
current, undisputed, terminal-backed reflections. A closed episode needs
both close and horizon assessments. Abstentions never count as closes.
The deterministic sample uses the canonical SHA256 digest of the version,
mandate and episode ID modulo 10,000. Count forced exits including a halt or
protecting event. Duplicate episodes, missing forced-exit evidence, pending
corrections, an unmatched close, open exposure, unfinished horizons and
an unexpired mandate block the audit. No threshold implies statistical
significance. Do not encourage trades to fill the sample.

## Run the independent observer

VM2 ARM_A_AUDIT_FLEET_FILE is a JSON map of mandate digests to absolute
auditor key file paths. Use unique random keys at least 32 characters long.
Keep ARM_A_AUDIT_REVIEWER_FILE on VM2 and with the separate reviewer only.
Never give the auditor the reviewer, decision, execution or trading keys.
Keep authentication files private and rotate through controlled deployment.

Install worker/scripts/arm_a_audit.py beside arm_a_reflect.py on VM1.
Reuse the agent directory's reflection.env for SSL_CERT_FILE,
ARM_A_REFLECTION_MANDATE, ARM_A_REFLECTION_DB, ARM_A_RESERVATION_DB,
ARM_A_SIGNING_KEY_FILE and ARM_A_BULLETPROOF_COMMIT. The service unsets
the reflection writer credential. Set ARM_A_AUDIT_URL to the private
VM2 HTTPS origin and ARM_A_AUDIT_KEY_FILE to the mandate's auditor key
in audit.env. Preserve the signed quote cache and acknowledged ledger.
Install ops/arm-a/arm-a-audit@.service and .timer as user units. After
authorization enable arm-a-audit@AGENT.timer for daily checks at 00:35 UTC.
Run the service once for an immediate check or after a correction.

Only signed inputs and reports cross the private pilot transport. Insufficient
history returns aggregate progress without episode data or verdict. For
eligible history, VM1 matches ordered portfolio events in both directions,
requires acknowledgments, checks the ledger chain and replays corrected
fills and signed market points. VM2 checks the input digest, episode set,
references and recurrence membership. Unchanged retries are idempotent.
Changed journal inputs hide earlier reports and reviews. Finish outstanding
ARM-A-006 reassessments and rerun the service. Never edit prior evidence.

## Read the report

Open Arm A → Retrospective audits in Mission Control. Follow each episode
link to compare the original decision, any critic objection, the final
forecast, execution and later reflection. Numerical predicates use the
ARM-A-006 grammar. Free text remains unknown for human judgment. A price
invalidation is a distinct observation from the truth of an objection.
Outcome-bias checks signal a mismatch between forecast support and realized
gain or loss. They cannot establish that the trader used hindsight.
A reflection conflict calls for manual reconciliation.

Calibration uses explicit midpoint-up probabilities grouped by decile.
Beta regresses corrected net return on initial virtual equity against the
benchmark midpoint return during each holding window. Directional exposure
correlations use the signed return of the held instrument against each
available basket return. Pair correlations use underlying returns over the
same windows. These estimates exclude missing or stale endpoint pairs and
require three matches and sufficient variation. They describe one account,
without inferring another agent's positions. Abstention moves are
hypothetical, per unit and before costs.

Repeated flags on at least two distinct episodes produce proposed tests.
Lesson checks compare error rates in scorable cases on the same instrument,
regime and execution class before and strictly after a current accepted
review. Overlapping cases are excluded. A negative change is a lower
observed error rate. Exposure to the lesson and causal benefit are unverified.

## Review and withdrawal

Founder GET /v1/arm-a/audits/{mandate}/history retains every version.
The independently signed report is a pending review submission. The
reviewer checks the replay, unsupported objections, hindsight risks,
selection bias and proposed tests in the supporting episodes. Record a
protected active RI-010 episode for project arm-a when referring tests.
Include the proposals and a protected reference formatted as
arm-a:<audit report event digest>:<canonical report JSON SHA256>.

POST /v1/arm-a/audits/{mandate}/review through the founder channel with
report (report event digest), verdict (reject or refer_for_testing),
reason (public explanation of 20–240 characters), evidence (review artifact
digest), and ri_object (null on rejection or protected episode UUID).
X-Audit-Signature is hex HMAC-SHA256 of the ASCII SHA256 hex digest of
compact sorted ASCII JSON [version, mandate, kind, body]. Version is
arm-a-008b/v1. Kind is inputs, reports or review. GET inputs signs {}.
One immutable disposition per report. Referral authorizes no policy change.
To withdraw, disable the audit timer, revoke audit credentials and retain
all records. Leave the watchdog and journal synchronization running.
