# Supervised Arm A paper controls

Command → Arm A shows the active operator configuration. Start enables
the approved paper decision loop. Pause prevents new decisions and keeps
the watchdog and journal alive. Pending orders trigger a safety halt on
pause. Emergency Stop is irreversible for the mandate. It cancels pending
exposure and requests protective reduction on subsequent fresh depth.
Verify a flat acknowledged ledger before retiring services. An offline
display cannot confirm an exit.

VM2 accepts operator commands only with orchestrator authentication and a
separate control secret. The Mac reads ~/.config/hermes-mission-control/arm-a-control.
Hosted Mission Control reads /run/secrets/arm_a_control. VM2 API uses
ARM_A_CONTROL_FILE and a distinct ARM_A_SUPERVISOR_FILE. Set
ARM_A_PILOT_DIGEST to the exact confirmed digest. Put ARM_A_PILOT_STORE
on a persistent private writable directory for commands and heartbeat.
No command changes an approval, creates a model budget or grants real
orders. Stop is durable even if VM1 is offline. A stale heartbeat blocks
new risk. Check the requested state against VM1 acknowledgement.

VM2 runs the separate ops/arm-a/arm-a-transport.service with the scoped
Caddyfile on the private overlay. Pin the certificate on VM1 and renew it
before expiry. The supervisor key authorizes restricted pilot operations
only. Keep the control and founder keys off the worker. Install the API
and hosted and Mac Mission Control changes together. Retain the original
images, overrides and companion files for rollback.

VM1 runs arm-a@watch, arm-a@runner and arm-a@feed under the persistent
user manager. The working directory is private. Use the signed registration,
book.env and decision.env from the experimental runbook. runtime.env pins
the native checkout BT_ROOT, script and dependency PYTHONPATH, approved
ARM_A_PILOT_DIGEST, HTTPS SWARM_API_URL and SSL_CERT_FILE. Use supervisor.key
and the subscription-only Codex home linked to the credential watcher.
No API fallback. Keep VPS1 as the only venue egress.

The feed replaces one local frame. Only frames selected for a decision or
referenced by paper events need durable storage and publication. The runner
requires 20 GiB free on both hosts and limits new decisions to 512 MiB of
local pilot evidence. Six wakes, one order and the approved expiry bound the
first run. Essential monitoring continues until reconciled. Never delete
evidence to rearm a pilot. The controller retries signed journal delivery
without reissuing a model call. On a host outage inspect the ledger, pending
envelopes and VM2 acknowledgements before recovery. A local STOP file next
to the paper book is an independent emergency override.

Rollback starts with Emergency Stop, a verified flat ledger and drained
journal. Stop the three VM1 units only after reconciliation. Restore the
previous VM2 compose override, hosted image and Mac files. Preserve the
control database, VM1 paper book, evidence and all confirmed decisions.
