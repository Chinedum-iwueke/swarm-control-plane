# MC-ALIVE-002 · Decision journal

Open **Agents → Decision journal** for the institution or **Agents → select an agent → Journal** for one author. The newest completion opens automatically. Expand a choice, inspect a revision or open the current task. The source and receipt panel preserves the original attempt even if the task has since moved on. Refresh explicitly. Shared timeline synchronization belongs to MC-ALIVE-003.

## Record and authority

The authenticated completion handler stores a versioned binding in the same PostgreSQL task event as the successful worker result. The receipt covers the task, authenticated agent, attempt, task type, stage, supplied revision index and original result. The SHA-256 checksum detects inconsistent records. It is neither a signature nor independent scientific verification. No additional commit, background writer, database migration or worker change is required.

The journal projects declared worker output only. It omits logs, prompts, working memory and private reasoning. An evaluator verdict carries no new authorization. Existing independent review, mandate, activation and promotion controls apply. The operator API requires the existing orchestrator credential. The browser uses Mission Control's read-only proxy.

| Source | What is visible | Evidence boundary |
| --- | --- | --- |
| Discovery brief | Gap plan, disposition, limitations, assessments of prior results | Brief citations require the supplied object and revision. A lesson must match the supplied publication digest. |
| Hypothesis | Proposal, mechanism, alternatives, test criteria, design choices, observation use or abstention | Design references must also occur in the candidate's own citations. A reviewed observation requires its supplied pin. Free-text abstention evidence remains a reported observation. |
| Representation | Transformation rationale, rejected alternatives, classified choices and affected fields | A digest alone needs a unique supplied object. Ambiguity remains visible. |
| Strategy review | Evaluator verdict, stated rationale, checks and blockers | The review digest and assigned subject revision must match. A subject identifies what was reviewed. |

A choice is identified by the decimal completion event ID and its path in the authored output. Missing fields stay explicit. The next step is shown only when the source declares a recommendation, test implication or recovery condition. The journal does not infer action from workflow order. A supplied revision alone establishes neither a read nor scientific support. Unattributed retrievals stay unattributed. Inspection requires an exact object ID and digest match before showing an excerpt.

## API and limits

- GET `/api/decision-journal` accepts agent_id, task_id, before (exclusive event ID) and limit (1–25, default 12). The upstream path is `/v1/tasks/decision-journal`. The index reads completion metadata only. Titles reflect current task labels. Some completions contain no structured choice.
- GET `/api/decision-journal/{event_id}` opens one source. An attempt mismatch, altered binding or inconsistent review withholds decisions. Historical completions without the versioned binding use the archived result, never the current result or current assignee. Their input revisions remain unverified. No history is rewritten.
- The index captures up to 512 supplied citations, 128 observations and 128 lessons. Detail shows up to 128 decisions with 32 references per choice and 30 alternatives or checks. Partial lists are marked. Long text ends with an ellipsis. The original event remains intact.
- Coverage excludes failed attempts, operator actions, raw heartbeats, recovered result events and unrelated task types. A missing entry cannot establish inactivity.

## Local verification

Run the backend pytest suites for decision_journal, method_review_contract, live_inspection and alpha_discovery. Run Mission Control pytest, then Node scripts/check-decision-journal.cjs and scripts/check-lazy-views.cjs from mission-control. The browser test uses local synthetic responses. Run bash mission-control/operations/test-disposable.sh with a local postgres:16-alpine image for the authenticated completion, retry, cursor and rollback checks.

Release the backend before Mission Control. Verify a newly completed discovery and a review against their original event IDs after deployment. Older events cannot provide a new receipt. No live scientific work needs to be launched for this check.
