"""Registered-task adapter for the bounded method episode and native diagnosis."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import time

from swarm_worker.engineering_episode import canonical_digest as digest
from swarm_worker.executors.code_validation import RootExecutionError
from swarm_worker.executors.method_episode import correction_proposer
from swarm_worker.method_episode import MethodEpisode
from swarm_worker.method_review import method_review_packet
from swarm_worker.method_task import MethodTaskContract
from swarm_worker.model_lane import model_capacity_permit, provider_key
from swarm_worker.models import WorkflowExecutionResult
from swarm_worker.native_diagnostic_client import NativeDiagnosticClient
from swarm_worker.native_design_shape import defects, SHAPE
from swarm_worker.diagnostic_resources import DiagnosticCapacityError


def resource_capacity_result(exc, proposal):
    report = dict(schema_version='native-diagnostic-capacity-v1',
        proposal_digest=digest(proposal), reason=str(exc), owner='native-diagnostic-runtime',
        recovery_condition='Source-bound continuation with compatible resource capacity; preserve all evidence',
        scientific_approval=False, execution_authority=False)
    ref = digest(report)
    return dict(disposition='await_authority_or_capacity', work_units=1,
        evidence={ref: report}, findings=[dict(requirement_ref='diagnostic_resources',
        evidence_digest=ref, message=str(exc), verification=report['recovery_condition'])])


def preflight_diagnostic_resources(client, contract, proposal, catalog):
    """Check the computable dependency closure before a review-driven paid repair."""
    from swarm_worker.native_diagnostic_client import referenced_catalog
    client.resource_contract()
    if contract.diagnostic == 'requirements_feasibility_v1':
        from swarm_worker.requirements_repair import diagnostic_payload
        try:
            payload, _ = diagnostic_payload(proposal, catalog, contract.dependencies, contract.base_ref, digest)
        except ValueError:
            # Shape defects may require authoring; the final native call rechecks capacity.
            return
    else:
        payload = proposal['method']
    client.check_resources(tool=contract.diagnostic, subject_digest=digest(proposal),
        payload=payload, catalog=referenced_catalog(payload, catalog))


def diagnostic_evidence_delta(result, retained):
    """Keep finding custody and native receipts without repeating retained catalogs."""
    required = {finding['evidence_digest'] for finding in result['findings']}
    return {**result, 'evidence': {
        ref: document for ref, document in result['evidence'].items()
        if ref in required or retained.get(ref) != document
        or document.get('schema_version') == 'native-diagnostic-receipt-v1'}}


def compact_method_result(document):
    """Transport catalog envelopes by hash; keep the durable episode unchanged."""
    result = deepcopy(document)
    state = result['state']
    evidence = state['evidence']
    envelopes = {key: value for key, value in evidence.items()
        if set(value) in ({'disposition', 'evidence', 'findings', 'work_units'},
                          {'evidence', 'work_units'})
        and isinstance(value['evidence'], dict)
        and all(evidence.get(ref) == doc for ref, doc in value['evidence'].items())}
    # Flatten the acyclic diagnostic history, including envelopes from ancestors.
    pending = dict(envelopes)
    envelopes = {}
    while pending:
        ready = {key: value for key, value in pending.items()
                 if not set(value['evidence']) & set(pending)}
        if not ready:
            raise ValueError('Cyclic method evidence envelopes')
        envelopes.update(ready)
        for key in ready:
            del pending[key]
    if envelopes:
        result['schema_version'] = 'method-task-result-v2'
        result['audit_state_digest'] = digest(state)
        result['state_evidence_envelopes'] = {
            key: value | {'evidence': sorted(value['evidence'])}
            for key, value in envelopes.items()}
        state['evidence'] = {key: value for key, value in evidence.items() if key not in envelopes}
        packet = result.get('review_packet')
        if packet and all(state['evidence'].get(key) == value
                          for key, value in packet['evidence'].items()):
            result['review_packet_digest'] = digest(packet)
            result['review_evidence_refs'] = sorted(packet.pop('evidence'))
            if (len(json.dumps(result, sort_keys=True).encode()) > 250000
                    and packet.get('proposal') == state.get('proposal')):
                result['review_proposal_digest'] = digest(packet.pop('proposal'))
    return result


class AlphaMethodDesignExecutor:
    def __init__(self, engineering, *, python, effective_uid=os.geteuid):
        self.engineering, self.python, self.uid = engineering, python, effective_uid

    async def execute(self, *, task, workflow, workspace, heartbeat):
        if self.uid() == 0:
            raise RootExecutionError('Method design must not run as root')
        if self.python is None:
            raise ValueError('Method design requires the configured native validation environment')
        contract = MethodTaskContract.model_validate(task.input_contract)
        if (workflow.name != contract.workflow or workflow.steps
                or workflow.task_type != 'alpha_method_design'
                or workspace.metadata.resolved_base_commit != contract.base_ref):
            raise ValueError('Method workflow/source binding mismatch')
        started = time.monotonic()
        client = NativeDiagnosticClient(workspace.repository, self.python, contract.base_ref)
        contract_document = contract.model_dump(mode='json')
        if not contract.policy.investigation_tools:
            contract_document['policy'].pop('investigation_tools', None)
        binding = dict(task_id=str(task.id), source_commit=contract.base_ref,
            mandate_digest=contract.mandate_digest, findings_digest=contract.findings_digest,
            contract_digest=digest(contract_document))
        root = workspace.plan.attempt_directory.parent / 'method-episode'

        async def check_lease(stage):
            await heartbeat({'phase': 'method_design', 'stage': stage,
                             'candidate_id': str(contract.candidate_id)})
            if datetime.now(timezone.utc) >= contract.valid_until:
                raise ValueError('Method authority expired')

        async def diagnostic_result(proposal, operation, work, remaining):
            await check_lease('native_diagnosis')
            from swarm_worker.investigation_capabilities import preflight
            capability_report = preflight(contract_document)
            if capability_report['gaps']:
                capability_report['binding'] = binding
                ref = digest(capability_report)
                return dict(disposition='await_authority_or_capacity', work_units=1,
                    evidence={ref: capability_report}, findings=[dict(
                        requirement_ref=item['requirement'], evidence_digest=ref,
                        message='Missing permitted capability: '+item['tool']+'; owner: '+item['owner'],
                        verification=item['recovery_condition']) for item in capability_report['gaps']])
            evidence_catalog = episode.diagnostic_catalog(contract.evidence_catalog)
            preflight_diagnostic_resources(client, contract, proposal, evidence_catalog)
            retained = contract.evidence_catalog.get(contract.findings_digest, {})
            from swarm_worker.method_initial_investigation import initial_findings
            review_findings = initial_findings(contract_document, digest, proposal) or None
            if review_findings and contract.diagnostic != 'requirements_feasibility_v1':
                return dict(disposition='repair', work_units=1,
                            findings=review_findings, evidence=contract.evidence_catalog)
            if (retained.get('schema_version') == 'method-amendment-consistency-v1'
                    and retained.get('proposal_digest') == digest(proposal)):
                amendment_digest = contract.dependencies.get('prospective_budget_amendment')
                if retained.get('amendment_digest') != amendment_digest or amendment_digest not in contract.evidence_catalog:
                    raise ValueError('Consistency correction lacks its bound budget amendment')
                return dict(disposition='repair', work_units=1,
                    evidence=contract.evidence_catalog,
                    findings=[dict(requirement_ref='amendment_consistency',
                        evidence_digest=contract.findings_digest,
                        message=retained['instruction'],
                        verification='Reconcile every invalidated definition with the exact frozen prospective caps, then native diagnosis and independent review.')])
            if (retained.get('schema_version') == 'method-review-correction-v1'
                    and retained.get('proposal_digest') == digest(proposal)):
                findings = [dict(requirement_ref=finding['criterion'], evidence_digest=contract.findings_digest,
                                 message=finding['violation'], verification=finding['verification'])
                            for review in retained['reviews'] for finding in review['method_verdict']['findings']]
                if not findings:
                    raise ValueError('Review correction has no retained findings')
                if contract.diagnostic != 'requirements_feasibility_v1':
                    return dict(disposition='repair', work_units=1, findings=findings,
                                evidence=contract.evidence_catalog)
                review_findings = findings
            # Missing fields are cheap, attributable preflight findings. Invalid
            # native values fail closed, never become invented passing receipts.
            if contract.diagnostic == 'requirements_feasibility_v1':
                from swarm_worker.requirements_repair import diagnostic_payload, verify_ready, verify_report
                from swarm_worker.native_diagnostic_client import referenced_catalog
                try:
                    payload, lineage = diagnostic_payload(proposal, evidence_catalog, contract.dependencies, contract.base_ref, digest)
                except ValueError as exc:
                    report = dict(schema_version='requirements-repair-preflight-v1',
                                  proposal_digest=digest(proposal), defect=str(exc))
                    return dict(disposition='repair', work_units=1, evidence={digest(report): report},
                        findings=[dict(requirement_ref='requirements_contract', evidence_digest=digest(report),
                            message=str(exc), verification='Preserve frozen planning inputs and satisfy specification field constraints')])
                receipt = await client.run(tool=contract.diagnostic, subject_digest=digest(proposal),
                    payload=payload, catalog=referenced_catalog(payload, evidence_catalog),
                    work_limit=work, timeout=remaining)
                report = receipt['result']
                verify_report(report, payload, contract.base_ref, digest)
                if report.get('status') == 'deferred' and report.get('reasons'):
                    coverage_failure = any(reason in {
                        'smoke:insufficient_contiguous_eligible_basket_history',
                        'scientific:insufficient_contiguous_eligible_basket_history',
                    } for reason in report['reasons'])
                    # Method text cannot repair frozen coverage or authorize a new window.
                    return dict(disposition='await_data' if coverage_failure else 'repair',
                        work_units=1, evidence={digest(receipt): receipt},
                        findings=[dict(requirement_ref='native_requirements', evidence_digest=digest(receipt),
                            message=str(reason), verification='Resolve within approved fields or escalate with evidence; do not change data, support or experiment')
                            for reason in report['reasons']])
                verify_ready(report, payload, contract.base_ref, digest)
                return dict(disposition='repair' if review_findings else 'ready',
                            work_units=1, findings=review_findings or [],
                            evidence={**evidence_catalog, digest(receipt): receipt,
                                      **({digest(lineage): lineage} if lineage is not None else {})})
            invalid = defects(proposal['method'])
            if 'meaningful_effect' not in invalid:
                if any(ref not in evidence_catalog
                       for ref in proposal['method']['meaningful_effect']['evidence_digests']):
                    invalid['meaningful_effect'] = 'Justification must reference initial evidence or a retained authorized observation'
            if invalid:
                report = {'schema_version': 'method-fields-preflight-v1',
                          'proposal_digest': digest(proposal), 'defects': invalid,
                          'required_shape': SHAPE}
                key = digest(report)
                return dict(disposition='repair', work_units=1,
                    evidence={**contract.evidence_catalog, key: report},
                    findings=[dict(requirement_ref='native_design.' + field, evidence_digest=key,
                        message=message,
                        verification='Exact native design-adequacy field shape') for field, message in invalid.items()])
            receipt = await client.run(tool=contract.diagnostic, subject_digest=digest(proposal),
                payload=proposal['method'], catalog=evidence_catalog,
                work_limit=work, timeout=remaining)
            if receipt['result'].get('status') == 'requires_method_correction':
                findings = receipt['result'].get('consistency', {}).get('findings', [])
                if not findings:
                    raise ValueError('Native correction requires concrete consistency findings')
                dispositions = {f.get('disposition') for f in findings}
                if dispositions == {'await_authority_or_capacity'}:
                    return dict(disposition='await_authority_or_capacity', work_units=1, findings=[],
                                evidence={**contract.evidence_catalog, digest(receipt): receipt})
                if not dispositions <= {'repair', 'await_authority_or_capacity'}:
                    return dict(disposition='requires_new_question', work_units=1, findings=[],
                                evidence={**contract.evidence_catalog, digest(receipt): receipt})
                return dict(disposition='repair', work_units=1,
                    evidence={**contract.evidence_catalog, digest(receipt): receipt},
                    findings=[dict(requirement_ref='calibration_consistency.'+f['code'],
                        evidence_digest=digest(receipt), message=f['path']+': '+f['message'],
                        verification='Native experiment-to-calibration consistency check') for f in findings])
            if receipt['result'].get('status') != 'requires_independent_review_and_native_calibration':
                raise ValueError('Unexpected native design diagnostic status')
            if 'experiment' in proposal['method']:
                consistency = receipt['result'].get('consistency', {})
                if (consistency.get('status') != 'structurally_consistent'
                        or consistency.get('finding_count') != 0 or consistency.get('findings') != []):
                    raise ValueError('Structured method lacks native consistency readiness')
            return dict(disposition='ready', findings=[], work_units=1,
                evidence={**contract.evidence_catalog, digest(receipt): receipt})

        async def diagnose(proposal, operation, work, remaining):
            try:
                result = await diagnostic_result(proposal, operation, work, remaining)
            except DiagnosticCapacityError as exc:
                result = resource_capacity_result(exc, proposal)
            retained = episode.store.load().get('evidence', {})
            return diagnostic_evidence_delta(result, retained)

        async def propose(context, operation, remaining):
            await check_lease('method_correction')
            from swarm_worker.investigation_capabilities import SOURCES
            context = {**context,
                'native_diagnostic_resources': client.resource_contract(),
                'resource_guidance': 'Preserve all scientific definitions and evidence dependencies. '
                    'The controller checks the complete transitive diagnostic envelope before execution. '
                    'If capacity is exceeded, report it for source-bound recovery; never omit evidence to fit.',
                'investigation_obligations': contract_document.get('investigation_obligations', []),
                'evidence_source_routing': {key: sorted(value) for key, value in SOURCES.items()},
                'investigation_planning': (
                    'Before each inspection, provide a plan stating the precise claim, the observation '
                    'needed to establish or falsify it, the evidence source and component holding it, '
                    'why the selected permitted tool can obtain it, how possible results will be '
                    'interpreted, and what uncertainty will remain. This is a concise auditable plan, '
                    'not scientific acceptance. An obligation may need multiple sources: investigate '
                    'them sequentially within budget. After each observation, compare it with the '
                    'previous plan and update the next plan or correction; do not equate retrieval '
                    'with proof. Source categories are guidance, not an exhaustive list of possible '
                    'obligations. For an unfamiliar obligation explain the evidence needed; never '
                    'invent a tool or use an unrelated tool as a substitute. Escalate a missing '
                    'capability with owner and recovery condition. Distinguish method definitions '
                    'from engineering tests and execution evidence. Do not repeat an unchanged '
                    'inspection merely by rewording its plan.'),
                'capability_guidance': 'Use the correct evidence source. Literature cannot identify an installed runtime. If a needed capability is absent, identify the missing tool, evidence, owner and recovery condition; do not invent a tool or infer unavailable evidence. Later-stage verification is not current acceptance.'}
            # The server validates active mandate and exact campaign activation
            # on the lease heartbeat. Expose that scope, not a stale draft flag.
            context = {**context, 'current_authority': {
                'status': 'active_method_only_lease',
                'campaign_digest': task.approval_policy.get('campaign_digest'),
                'mandate_digest': contract.mandate_digest,
                'contract_digest': binding['contract_digest'],
                'valid_until': contract.valid_until.isoformat(),
                'approved_dependencies': contract.dependencies,
                'engineering_authority': False, 'calibration_execution_authority': False,
                'backtest_authority': False, 'scientific_approval': False}}
            return await adapter(context, operation, remaining)

        async def model_permitted():
            await check_lease('method_correction_permit')
            return (await model_capacity_permit()).get('allowed') is True

        from swarm_worker.recovery_investigation import catalog as tool_catalog
        catalog = tool_catalog(contract.policy.investigation_tools)

        async def investigate(request, proposal, operation, work, remaining):
            await check_lease('method_investigation')
            tool, arguments = request['tool'], request['arguments']
            if tool == 'inspect_numerical_runtime' and not arguments:
                from swarm_worker.numerical_runtime import inspect_runtime
                document = await inspect_runtime(self.python, {**binding, 'operation_id': operation}, timeout=remaining)
                return {'evidence': {digest(document): document}, 'work_units': 1}
            if tool == 'compute_reproducibility_fixtures' and set(arguments) == {'cases'}:
                receipt = await client.run(tool='reproducibility_fixtures_v1',
                    subject_digest=digest(proposal),
                    payload={'cases': arguments['cases'], 'max_work_units': work},
                    catalog={}, work_limit=work, timeout=min(remaining, 60))
                used = receipt.get('result', {}).get('work_units', 1)
                if type(used) is not int or not 0 <= used <= work:
                    raise ValueError('Fixture computation exceeded its reservation')
                return {'evidence': {digest(receipt): receipt}, 'work_units': used}
            if tool == 'search_evidence' and set(arguments) == {'query'}:
                from swarm_worker.recovery_tools import search_evidence
                if contract.retrieval_scope is None:
                    raise ValueError('Evidence search lacks approved scope')
                document = await search_evidence(arguments['query'], operation)
                if (document.get('schema_version') != 'recovery-evidence-search-v1'
                        or document.get('task_id') != str(task.id)
                        or document.get('operation_id') != operation
                        or document.get('request', {}).get('query') != arguments['query']
                        or document.get('scope') != contract.retrieval_scope.model_dump(mode='json')
                        or document.get('scientific_approval') is not False
                        or document.get('execution_authority') is not False):
                    raise ValueError('Evidence search response binding mismatch')
                return {'evidence': {digest(document): document}, 'work_units': 1}
            if tool == 'inspect_native_source' and set(arguments) == {'path'}:
                from swarm_worker.recovery_tools import read_pinned_source
                document = await read_pinned_source(workspace.repository, contract.base_ref,
                    arguments['path'], timeout=remaining)
                return {'evidence': {digest(document): document}, 'work_units': 1}
            if tool == 'read_evidence' and set(arguments) == {'digest'}:
                ref = arguments['digest']
                document = (deepcopy(contract.evidence_catalog[ref]) if ref in contract.evidence_catalog
                            else episode.read_evidence(ref, report_unavailable=True))
                return {'evidence': {digest(document): document}, 'work_units': 1}
            if arguments:
                raise ValueError('Investigation arguments exceed the approved tool contract')
            if tool == 'inspect_contract':
                document = {'schema_version': 'recovery-contract-inspection-v1',
                    'binding': binding, 'requirements': contract.requirements,
                    'policy': contract_document['policy'], 'dependencies': contract.dependencies,
                    'investigation_obligations': contract_document.get('investigation_obligations', []),
                    'scientific_identity': proposal['scientific_identity'],
                    'support_minima': proposal['support_minima'], 'execution_authority': False}
                return {'evidence': {digest(document): document}, 'work_units': 1}
            if tool == 'reproduce_diagnostic':
                result = await diagnose(proposal, operation, work, remaining)
                return {'evidence': {digest(result): result}, 'work_units': result['work_units']}
            raise ValueError('Investigation action is not available')

        episode = MethodEpisode(root, binding=binding, proposal=contract.proposal,
            policy=contract.policy, diagnose=diagnose, propose=propose,
            authorized=lambda _: datetime.now(timezone.utc) < contract.valid_until,
            model_permitted=model_permitted, investigate=investigate if catalog else None,
            investigation_catalog=catalog, initial_evidence=contract.evidence_catalog,
            requirements=contract.requirements)
        from swarm_worker.design_choice_revision import validate_revision
        revision_permission = validate_revision(contract_document)
        adapter = correction_proposer(self.engineering, workspace, heartbeat,
            read_evidence=episode.read_evidence, max_context_bytes=contract.policy.max_context_bytes,
            context_evidence=contract.evidence_catalog, requirements=contract.requirements,
            reasoning_effort=contract.reasoning_effort,
            choice_revision=revision_permission,
            retrieval_scope=(contract.retrieval_scope.model_dump(mode='json')
                             if contract.retrieval_scope is not None else None))
        permit = await model_capacity_permit()
        async def run_with_lease():
            pending = asyncio.create_task(episode.run(recovery_token=(permit.get('recovery_token')
                                  if permit.get('allowed') is True else None)))
            try:
                while not pending.done():
                    try:
                        return await asyncio.wait_for(asyncio.shield(pending), timeout=20)
                    except TimeoutError:
                        await check_lease('method_episode')
                return await pending
            finally:
                if not pending.done():
                    pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)

        # Revalidate the lease even when a completed checkpoint is reused.
        await heartbeat({'phase': 'method_design', 'stage': 'authorization'})
        state = await asyncio.wait_for(run_with_lease(), timeout=min(
            workflow.timeout_seconds, contract.policy.max_duration_seconds))
        document = {'schema_version': 'method-task-result-v1',
                    'contract_digest': binding['contract_digest'], 'state': state,
                    'scientific_approval': False, 'execution_authority': False}
        if state['status'] == 'ready_for_independent_review':
            if revision_permission is not None:
                validate_revision({**contract_document, 'proposal': state['proposal']})
            # Diagnostic return envelopes duplicate the catalog. Retain them in
            # the audit state, but give reviewers each underlying document once.
            evidence = {k: v for k, v in state['evidence'].items()
                if not (set(v) in ({'disposition', 'evidence', 'findings', 'work_units'},
                                  {'evidence', 'work_units'})
                    and isinstance(v['evidence'], dict)
                    and all(state['evidence'].get(ref) == doc
                            for ref, doc in v['evidence'].items()))}
            document['review_packet'] = method_review_packet(state,
                requirements=contract.requirements, evidence=evidence,
                dependencies=contract.dependencies)
        document = compact_method_result(document)
        document['result_digest'] = digest(document)
        from swarm_worker.method_result_transport import encode
        document = encode(document)
        path = workspace.artifacts / 'method-episode-result.json'
        path.write_text(json.dumps(document, sort_keys=True))
        path.chmod(0o600)
        capacity = state['status'] == 'deferred' and state.get('reason') == 'capacity'
        summary = {'method_episode': document}
        if contract.reasoning_effort is not None:
            summary['method_inference_request'] = {
                'model': self.engineering._codex_model,
                'reasoning_effort': contract.reasoning_effort,
                'contract_digest': binding['contract_digest'],
                'provider_execution_verified': False}
        if capacity:
            summary['provider_capacity'] = {'provider': provider_key(),
                'failure_summary': 'Method episode awaits provider recovery', 'retry_after_seconds': 21600}
        await heartbeat({'phase': 'method_design', 'stage': state['stage'],
            'status': state['status'], 'blocker': state.get('reason'),
            'repairs': state['repairs'], 'model_calls': state['model_calls'],
            'max_model_calls': contract.policy.max_model_calls, 'usage_known': False})
        from swarm_worker.downstream_contract import trace_artifacts
        return WorkflowExecutionResult(workflow=workflow.name, repository=contract.repository,
            base_commit=contract.base_ref, task_attempt=task.attempt_count,
            total_duration_seconds=time.monotonic()-started, steps=[],
            success=not capacity, termination_reason='provider_capacity' if capacity else None,
            retryable=False, summary=summary, artifacts=['artifacts/method-episode-result.json'] + trace_artifacts(workspace))
