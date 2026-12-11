# Task authority expiry

Execution permission and terminal evidence custody are separate boundaries.
For method tasks, leases are capped by the earliest method, mandate or campaign
deadline. Independent method reviews inherit the producer's deadline. Other
campaign-bound tasks use their registered campaign deadline. Ordinary tasks
without such bindings retain their existing lease behavior.

The heartbeat endpoint, lease reaper and campaign terminal reconciliation fence
expired tasks as `failed / authority_expired`, with retries disabled. Execution
heartbeats cannot extend expired authority. Campaign duration closure, failure
limit closure and cancellation reconcile method/review tasks without waiting for
the old heartbeat lease. Closure never means a candidate passed scientific review.

Method workers bound in-flight work by the absolute authority deadline. They
cancel and drain pending work, retain the complete episode and charged counters,
and publish a deferred checkpoint without further model or diagnostic calls.
No review packet is created for that expiry result. Review executors receiving
the typed expiry response retain files as cleanup evidence, not accepted output.

For 24 hours after terminalization, the same agent and expired attempt token may
register cleanup artifacts and an idempotent non-retryable failure receipt.
This does not permit lease renewal, task completion, new model work or scientific
acceptance. A new attempt's token invalidates the old cleanup credential; different
bytes at an existing artifact identity and changed failure evidence are rejected.
Checkpoint publication retains the existing manifest/archive transport. A local
saved checkpoint survives publication failure for operator-controlled recovery.

This mechanism is implemented for the typed method/review and campaign bindings
above; it is not a claim that every external process has an authority deadline.
Resuming scientific work still requires valid bounded authority. Never renew a
campaign merely to repair a stale status or publish an expiry receipt.
