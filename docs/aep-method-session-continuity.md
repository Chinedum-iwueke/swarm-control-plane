# Method session continuity: local opt-in increment

Status: deployed December 8, 2026; disabled by default and not commissioned.

## Audit

The existing machinery already retains method proposals, investigation evidence,
budgets and checkpoints (`method_episode.py`). Review-driven successors carry the
current proposal and rejection receipts with remaining allowances
(`alpha_method_recovery.py`). Accepted methods pass to engineering through a
source-bound packet and two independent reviews (`alpha_method_engineering.py`,
`accepted_method_handoff.py`). Engineering can already resume its exact author
session with `author_continuity=session` (`author_session.py`).

The missing connection addressed here is within a method task: previously every
author call used `--ephemeral`, including the call after an investigative tool
returned. Durable reconstructed context existed, but provider-session continuity
did not.

## Optional path

A new approved method task may explicitly set `policy.author_continuity=session`.
The default is `reconstructed` and is omitted from serialization, preserving old
contract digests. This is independent of definition-preserving edits: those work
with either mode and should be commissioned first under the default mode.

The existing author-session runner is reused with a read-only sandbox and typed
output schema. Its exact thread ID is saved in the method checkpoint after a
validated author response, passed through investigation, and used for the next
call. It never selects the latest session. Current evidence and constraints are
supplied on every call; conversation history is not authority or acceptance.

Bindings include contract, source, workspace, model, provider/billing home and
read-only scope. Mismatches fail closed. A crash before session identity is retained
does not silently start another session on the next charged call: it requires an
explicit successor. Capacity gates prevent launching when unavailable. Failed
calls remain charged. Unknown outcome/identity after interruption is not refunded
or represented as a successful resume.

This does not transfer sessions between task successors, reviewers, billing lanes
or write-enabled engineering. Those authority/workspace boundaries remain intact.
The existing accepted-method evidence handoff remains the engineering connection.
Independent reviews are separate and readiness is not scientific acceptance.

## Verification scope

Mocked runner and episode tests cover exact read-only thread resume, typed output,
default-mode compatibility, durable investigation continuity, changed session ID,
authority/provider/workspace/model binding rejection, missing identity after
interruption, capacity-before-launch and unchanged review requirements. API and
worker policy serialization are checked together. No paid model comparison or
live effectiveness claim is implied by these tests.

Release `37c1d95` was pushed to main and deployed to the VM2 API and VM1 method
worker on December 8, 2026. The worker restarted at 01:59:55 UTC; the API passed
its container health check. Both runtime policy imports verified the default is
`reconstructed` and omitted from serialization. No task policy or campaign was
activated; the campaign director was not restarted. Verification before rollout:
216 worker tests and 202 backend task/recovery tests passed. This does not prove
live session effectiveness or candidate completion.

Resume definition-preserving commissioning with reconstructed
author context; separately authorize a comparison only if evidence warrants it.
