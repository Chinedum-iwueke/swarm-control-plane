# Research pipeline producer/consumer alignment

Audit date: 2026-12-11 UTC. This is a bounded code, contract-test and live-publication audit, not certification that every scientific question or promotion path completes autonomously.

## Contract and instruction delivery

`worker/src/swarm_worker/downstream_contract.py:deliver` records the source, stage, task binding, downstream obligations and prompt hashes. Version 2 also records the exact structured output schema, its digest and consuming validator identity. The model receives the orientation and the provider receives the output schema. This proves delivery, not comprehension or scientific correctness.

Discovery, representation, method sessions, engineering and independent review use this orientation through their existing context builders. Deterministic stages instead enforce typed inputs and evidence bindings directly. Approval, source identity and scientific requirements take precedence over orientation text.

## Boundary map

| Boundary | Expected exchange and enforcement | Audit evidence / limitation |
| --- | --- | --- |
| Corpus, public evidence and statistical discovery inputs | Evidence identities, provenance and admitted data constraints enter discovery context, not unsupported claims of available data. | Static inspection of `backend/app/services/alpha_discovery.py`; no new ingestion/channel commissioning in this audit. |
| Intelligence to hypothesis generation | Grounded brief and citation pairs; candidate budget and explicit abstention. | `executors/alpha_discovery.py:_schema`, `_normalize_output`; citation identity validation and generation bounds. |
| Hypothesis to representation | Candidate identities, frozen question, causal timing, basket, fields, history and transformations. | Provider scalar/nested limits compared with `app.schemas.alpha_discovery`; candidate count and supplied identities now bound before generation. Cross-field semantics still need validation. |
| Representation to selected-panel admission | Concrete selected fields/panels and availability evidence; no inference that OHLCV proves other fields exist. | `alpha_discovery.py:_apply_representation_plans` and typed representation intake inspected; no fresh data-admission run. |
| Admission to native feasibility | Source-bound coverage, smoke/scientific windows and history requirements. | Native diagnostic-resource and scientific-packet codecs compared with pinned Bulletproof 82f9557. Availability and adequacy are different gates. |
| Feasibility to method design/recovery | Complete definitions, evidence dependencies, permitted changes and explicit episode budgets. | `MethodTaskContract`, `MethodEpisodePolicy`, scientific packet/definition codecs; backend/worker equality tests. |
| Method session to independent review | Exact current proposal, complete review obligations, retained findings and bound evidence. | `alpha_method_tasks.py:verified_method_result`, `route_method_review`; review schema equality and dependency-handoff tests. Review delivery does not guarantee a correct reviewer judgment. |
| Accepted method to engineering | Accepted method/requirements and native plans must match the candidate and source. | `alpha_method_handoff.py`, `alpha_requirements_handoff.py:build_package`, `ensure_reviewed_requirements`; handoff regressions. |
| Engineering to independent code review | Runnable YAML/Python, focused tests, per-variant and terminal artifacts within the authorized patch. | `engineering_mission.py:_run_codex`, strategy contract probes and engineering policy tests; no new engineering episode commissioned here. |
| Code review to full validation/release | Independent acceptance and native tests before governed source transition. | Existing engineering contracts inspected; this audit does not execute a new native full suite or release Bulletproof. |
| Released artifacts to execution preparation | Exact card, source, compiled artifacts, execution review and explicit authority. | `alpha_execution_preparation.py`; package/handoff tests. Method approval alone cannot authorize a backtest. |
| Smoke/scientific execution to publication | Bound terminal result and immutable artifacts, including unsuccessful outcomes. | `alpha_publication.py:publish_execution`, `laboratory.py`; publication regression tests. No market-data run under the current review-only authority. |
| Worker completion to evidence consumers | Complete manifest with hashes, sizes, purposes and paginated entries; bounded completion references. | `artifact_publication.py`, transport handshake, checkpoint retry and live manifest read. Evidence cardinality is not the completion-message cardinality. |
| BT-009 to memory and promotion | Verified receipt and evidence lineage; promotion must independently satisfy risk and authority gates. | Laboratory publication tests; `candidate_lifecycle_gate.py:require_risk004_evidence` inspected. |
| Demo to live | Separate operational/risk evidence and explicit authorization, never inferred from method or backtest success. | `demo_certification_schema.py` registration is not operational certification. Neither demo nor live execution tested or authorized here. |

## Repairs found by this audit

- Representation generation advertised looser instrument, history, liquidity, field-count and rationale bounds than backend admission. The provider schema now reflects those existing consumer constraints.
- Hypothesis generation did not advertise the authorized candidate count. It now does. Representation generation also receives the supplied candidate identifiers and exact count; duplicate/over-budget input identities fail before paid generation.
- Delivery traces did not bind the actual structured-output schema and consumer identity. Version 2 now does so for the shared call paths, without duplicating the entire schema into the prompt.
- `backend/tests/test_pipeline_contract_alignment.py` checks mirrored evidence codecs, nine episode/review schemas, completion-envelope compatibility, publication negotiation and selected generation/intake bounds. These are drift alarms, not an exhaustive formal proof of all constraints.

The existing limits were not reduced and no evidence was truncated. Matching limits does not make every limit ideal: further changes must preserve complete scientific artifacts and use staged transport where necessary.

## Live activation outcome

The founder-approved campaign `AEP-DISTINCT-PUBLICATION-REVIEW-20261211` (`77400fdb-f941-4fa7-ac04-70d24f27e450`, digest `6c298d6b0daa9c4d457f5bfdfd9a7d086cfbdd3cc59f8cbf21b354ceb2c2e1ae`) activated at 13:14:35 UTC.

- Static refresh and publication succeeded: task `8a932807-16a6-4fda-832f-70c91c483e34`.
- Its paginated manifest endpoint returned HTTP 200 with the published method-result inventory. The earlier 23-artifact failed attempt remains historical evidence; it was not rewritten as a successful task.
- Causality review approved. Specification review rejected a missing explicit scalar square-root invocation/replay definition. That finding has not been independently adjudicated by this audit; mathematical uniqueness and implementation requirements must be distinguished before correcting science.
- Campaign reached `completed_no_candidate / founder_closeout_review`, with `await_authority_or_capacity` and native recheck budget exhausted. It had zero correction calls. No engineering or backtest ran.

## Remaining assurance work

There is no claim that every producer understands every future consumer requirement. Runtime negotiation exists for publication and bounded native resource contracts, not a universal handshake for all stages. Schema equality cannot detect omitted scientific reasoning, contradictory definitions or an unsupported review rejection.

Before the next correction, check the square-root finding against the complete current definitions. If substantiated, obtain fresh bounded authority and preserve the accepted science and historical charges. Then verify automatic correction, independent review, accepted-method handoff, engineering and separately authorized execution. Repeat on materially different candidates before claiming general autonomy.
