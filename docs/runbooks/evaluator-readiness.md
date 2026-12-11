# Independent evaluator readiness

## Review execution progress

Reviewer Codex calls emit JSON events. The worker streams these through an
allowlist into `logs/review-progress.jsonl`: startup, response activity, tool
activity, completion and provider-error markers. It does not persist reasoning,
message contents, tool arguments or tool outputs in this telemetry. Oversized or
malformed event records are skipped; absence of telemetry is not proof of no
provider computation. Heartbeats and terminal summaries include first observed
response time, last progress time and tool/error counts.

Timeouts distinguish `review_timeout_no_observable_response`,
`review_timeout_after_progress` and `review_timeout_after_provider_error`.
Known provider-capacity errors retain precedence and the existing circuit path.
A zero process exit code after termination is not successful review: a validated
verdict is still required. These categories describe observations, not a claim
about the provider's internal cause.

Before an operator-authorized retry after a silent timeout, the bounded
`worker/scripts/review_runtime_probe.py` can verify one read-only response under
the reviewer's runtime/authentication/resource configuration. It requires an
explicit `REVIEW_PROBE_DIRECTORY`, makes one call capped at 120 seconds and saves
a receipt. It is not a scientific test or authority to retry a campaign.
Attach the receipt and its digest to the ordinary task-resume diagnostic context;
preserve old attempts and check campaign expiry before resuming.

Evaluator registration is not evidence that a worker is available. New routes
require the registered agent to be enabled, online under the shared 90-second
heartbeat threshold, and consistent with its evaluator profile's machine,
runtime and capabilities. Existing independence exclusions still apply.

When no eligible evaluator exists, routing remains blocked with an owner and
recovery condition. A fresh heartbeat changes the eligible catalog and allows
blocked routing to retry, including method adjudication and escalation assessment.

Existing assigned identities are never silently replaced. On each review-task
materialization/reconciliation pass, `evaluator_readiness.reconcile_dispatch`
checks the assigned evaluator and task. Offline/unknown identity, an unclaimed
task older than 120 seconds, expired/stale execution, failed tasks, and successful
tasks whose review receipt remains unconsumed are explicit operational blockers.
A valid task lease and execution heartbeat count as active execution even if the
agent's idle-loop presence heartbeat is old. This does not prove scientific success.

Changed blockers emit durable `evaluator_dispatch_stalled` events; recovery emits
`evaluator_dispatch_recovered`. Repeated unchanged observations do not emit events.
The route retains its assigned identities and records the blocker in
`blocked_reason`. Campaigns expose `restore_independent_reviewer_capacity` and a
blocked observation, rather than claiming an active review. No scientific verdict,
task approval, elapsed budget or campaign expiry is overridden.

## Restore the VM1 adjudicator

The dedicated instance is `invariance-swarm-alpha-reviewer@method.service`, using
the existing `/etc/invariance-swarm/alpha-method-reviewer.env` and isolated Codex
runtime. It is separate from `@spec` and `@causality`. Do not copy their credentials
or assign their agents to adjudicate their own reviews.

```bash
sudo systemctl enable --now invariance-swarm-alpha-reviewer@method.service
systemctl is-enabled invariance-swarm-alpha-reviewer@method.service
systemctl is-active invariance-swarm-alpha-reviewer@method.service
```

Then verify the authenticated agent API reports a fresh heartbeat and the exact
queued task has a lease/start event. A service being active alone is insufficient.
On December 11, 2026, the existing adjudicator was restored and enabled at boot;
task `5c4b94a9-7be5-4c67-9d39-7f0c60a6721c` started at 14:37:18 UTC.

These checks depend on healthy reconciliation. Director failure remains separately
visible through campaign freshness/reconciliation observations. There is no claim
of automatic infrastructure repair, unbounded retries, or guaranteed notification
delivery; operator-visible blockers and durable events provide the recovery trail.
