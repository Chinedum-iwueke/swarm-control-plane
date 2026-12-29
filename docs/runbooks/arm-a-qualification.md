# Arm A experimental paper qualification

Use these three checks for every newly confirmed experimental paper
mandate, including the self-managed comparator. Existing signed mandates
retain their original expiry checks. Research-first admission and the
separate venue-demo review are unchanged.

## Installation and onboarding

1. Install the paired VM2 API, Mission Control and private Caddyfile.
   Preserve ARM_A_PILOT_STORE across restarts. It records exam call
   reservations and signed pass digests alongside control state.
   The private POST /v1/arm-a/pilot/onboarding accepts fresh VM1 requests
   authenticated with the risk key in a separate signing domain. It
   checks the registered identity and Codex capacity before an exam call.
   It grants no session, order, Start or founder authority.
2. On VM1 pin the matching clean Bulletproof revision, copy the worker
   scripts including arm_a_onboard.py, and install the shared collector
   and per-agent services from [ARM-A-007](arm-a-007.md). Use the VM1
   subscription lane, private Codex home and private agent UUID directory.
   Before onboarding set SWARM_API_URL to the private TLS origin, set
   SSL_CERT_FILE and ARM_A_RISK_KEY_FILE, and load the same SWARM_CODEX_HOME,
   SWARM_CODEX_MODEL and SWARM_OPENAI_BILLING_LANE as the decision runner.
   Pin ARM_A_MODEL_REVISION in both environments. Change it on a material
   model or inference configuration change, including a release behind
   an unchanged alias. Silent provider changes cannot be detected locally.
3. After registering the standby, use its service account and working
   directory with the normal worker and Bulletproof Python paths. Each
   explicit fresh attempt can consume one subscription call outside the
   trading mandate. No decision or exchange credentials go to the model.

   ```sh
   "$BT_ROOT/.venv/bin/python" "$HOME/.local/share/arm-a/ops/arm_a_onboard.py" "$AGENT_UUID"
   ```

   Codex receives 19 paper mechanics questions in a tool-disabled session.
   All must pass deterministic grading within the 120-second call budget.
   Incorrect answers cannot create a pass. Preserve private attempt records
   and investigate failures before explicitly retrying. A cached pass
   resubmits its receipt idempotently without another inference. The
   cache is bound to agent, model, release, base decision prompt and exam
   version. Preserve the signed certificate and its VM2 reservation.
4. Put the returned competency_revision in experiment.competency_revision
   and exam digest in paper_risk.exam. Freeze the approved public rule
   baseline and simulated fee in paper_risk.environment by digest.
   Compile and confirm the exact mandate per [005E](arm-a-experiment.md).
   VM2 rejects missing or foreign pass records. Revision changes need a
   matching pass and newly approved terms. Slot five remains single-use.
   A model change cannot restart a spent or liquidated endowment.

## Continuous public validation

The fleet collector polls the complete public instrument and risk-tier
responses through VPS1 every five minutes and writes a signed .specs
file next to the shared frame. Give each worker read-only access to
these two inputs. Only the collector needs the VPS1 transport in fleet
mode. A standalone VM1 runner uses the same public transport itself.
There is no direct exchange fallback.

VM1 verifies the capture signature, acquisition clocks, active listing,
settlement, quantity and price increments, minimums, funding bounds,
interval and every margin bracket for every approved symbol. The
simulated fee remains a mandate assumption. No private fee API is used.
Matching evidence renews a mandate-specific validation for at most
15 minutes from acquisition. Re-reading a file cannot extend that time.
VM1 archives signed validations in evidence and reports competency and
validity to Mission Control even before Start. A failed refresh invalidates
the current pass. A stalled collector cannot renew it. Changed rules
require matching approved terms before further exposure. Never edit
the pinned environment or reset the book to clear a halt.

## Order and protection checks

VM1 checks the signed competency and current specifications before the
call and again during deterministic order review. Timed decisions also
require fresh post-decision quotes. VM2 verifies signed preflight and
risk evidence. Each successful reservation records the validation digest
and expires within both the quote and rule windows. The independent
watchdog checks validation during open risk, cancels unfilled increases
on failure and retains protective reduction on fresh depth. Confirm
flatness and reconciliation before closing an incident.

Slot five retains control of allocation, sizing, discretionary risk and
abstention. No exam answer selects a strategy. Paper limits, expiry,
venue mechanics, emergency protection, journaling and liquidation persist.
