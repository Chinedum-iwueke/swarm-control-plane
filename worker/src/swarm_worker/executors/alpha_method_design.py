"""Registered-task adapter for the bounded method episode and native diagnosis."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import time
from pathlib import Path

from swarm_worker.engineering_episode import canonical_digest as digest
from swarm_worker.executors.code_validation import RootExecutionError, LeaseLost
from swarm_worker.api_client import ConflictError, ConnectionError as APIConnectionError, ServerError
from swarm_worker.executors.method_episode import correction_proposer
from swarm_worker.method_episode import MethodEpisode
from swarm_worker.method_storage import compact_method_result
from swarm_worker.method_review import method_review_packet
from swarm_worker.method_task import MethodTaskContract
from swarm_worker.model_lane import model_capacity_permit, provider_key
from swarm_worker.models import WorkflowExecutionResult
from swarm_worker.native_diagnostic_client import NativeDiagnosticClient, NativeDiagnosticProcessFailure
from swarm_worker.native_design_shape import defects, SHAPE
from swarm_worker.diagnostic_resources import DiagnosticCapacityError


def method_heartbeat(send, valid_until, lease_until):
    """Serialize the episode and subprocess timers. Never retry an effect."""
    lock = asyncio.Lock()
    confirmed = float('-inf')
    stopped = False

    async def pulse(progress):
        nonlocal confirmed, lease_until, stopped
        async with lock:
            if stopped:
                raise LeaseLost('Method heartbeat stopped')
            periodic = progress.get('stage') == 'method_episode' or 'current_step' in progress
            for delay in (0, 0.5, 1.5):
                deadline = min(valid_until, lease_until or valid_until)
                remaining = (deadline - datetime.now(timezone.utc)).total_seconds()
                if remaining <= delay:
                    break
                if periodic and time.monotonic() - confirmed < min(10, remaining / 2):
                    return
                try:
                    async with asyncio.timeout(remaining):
                        if delay:
                            await asyncio.sleep(delay)
                        renewed = await send(progress)
                except (APIConnectionError, ServerError):
                    continue
                except TimeoutError:
                    break
                except BaseException:
                    stopped = True
                    raise
                if isinstance(renewed, datetime):
                    lease_until = renewed
                if datetime.now(timezone.utc) >= min(valid_until, lease_until or valid_until):
                    break
                confirmed = time.monotonic()
                return
            stopped = True
            raise LeaseLost('Could not confirm method lease within heartbeat budget')

    return pulse


def resource_capacity_result(exc, proposal, *, investigate=False):
    report = dict(schema_version='native-diagnostic-capacity-v1',
        proposal_digest=digest(proposal), reason=str(exc), owner='native-diagnostic-runtime',
        recovery_condition='Source-bound continuation with compatible resource capacity; preserve all evidence',
        scientific_approval=False, execution_authority=False)
    ref = digest(report)
    return dict(disposition='repair' if investigate else 'await_authority_or_capacity', work_units=1,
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
            return False
    else:
        payload = proposal['method']
    client.check_resources(tool=contract.diagnostic, subject_digest=digest(proposal),
        payload=payload, catalog=referenced_catalog(payload, catalog))
    return True


def diagnostic_evidence_delta(result, retained):
    """Keep finding custody and native receipts without repeating retained catalogs."""
    required = {finding['evidence_digest'] for finding in result['findings']}
    return {**result, 'evidence': {
        ref: document for ref, document in result['evidence'].items()
        if ref in required or retained.get(ref) != document
        or document.get('schema_version') == 'native-diagnostic-receipt-v1'}}


class AlphaMethodDesignExecutor:
    def __init__(self, engineering, *, python, effective_uid=os.geteuid):
        self.engineering, self.python, self.uid = engineering, python, effective_uid

    async def execute(self, *, task, workflow, workspace, heartbeat):
        if self.uid() == 0:
            raise RootExecutionError('Method design must not run as root')
        if self.python is None:
            raise ValueError('Method design requires the configured native validation environment')
        contract = MethodTaskContract.model_validate(task.input_contract)
        heartbeat = method_heartbeat(heartbeat, contract.valid_until, getattr(task, 'lease_expires_at', None))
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
            if datetime.now(timezone.utc) >= contract.valid_until:
                raise TimeoutError('Method authority expired')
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
            from swarm_worker.engineering_findings import unresolved
            pending = unresolved(contract.evidence_catalog, proposal, digest)
            if pending:
                review_findings = (review_findings or []) + pending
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
                review_findings = findings + pending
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
                                      **({digest(report): report} if 'handoff_review_repair' in contract.dependencies else {}),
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
            diagnostic_started = time.monotonic()
            try:
                result = await diagnostic_result(proposal, operation, work, remaining)
                from swarm_worker import numerical_gate
                if (result["disposition"] == "ready" and
                        contract.requirements.get(numerical_gate.KEY) == numerical_gate.RULE):
                    from swarm_worker.numerical_runtime import inspect_runtime
                    spec = numerical_gate.obligations(proposal)
                    if spec != numerical_gate.obligations(contract.proposal):
                        result.update(disposition="repair", findings=[dict(
                            requirement_ref=numerical_gate.KEY, evidence_digest=contract.findings_digest,
                            message="Correction changed frozen numerical obligations.",
                            verification="Restore the original numerical obligations or escalate.")])
                    elif any(spec.values()):
                        try:
                            await check_lease("numerical_preflight")
                            observation = await inspect_runtime(self.python, {**binding, "operation_id": operation},
                                timeout=remaining - (time.monotonic()-diagnostic_started), dimensions=spec["identity_qr"])
                            issues = numerical_gate.assess(spec, contract.evidence_catalog, observation, digest)
                        except (ValueError, OSError, TimeoutError):
                            observation, issues = {}, ["Native runtime verification unavailable"]
                        check = dict(schema_version=numerical_gate.VERSION, proposal_digest=digest(proposal),
                            source_commit=contract.base_ref, obligations=spec, observation=observation,
                            issues=issues, scientific_approval=False, execution_authority=False)
                        ref = digest(check)
                        result["evidence"][ref] = check
                        if issues:
                            investigate = (contract.policy.deadline_only and
                                "inspect_numerical_runtime" in contract.policy.investigation_tools)
                            result.update(disposition="repair" if investigate else "await_authority_or_capacity", findings=[dict(
                                requirement_ref=numerical_gate.KEY, evidence_digest=ref, message="; ".join(issues),
                                verification="Investigate each mismatch against its pinned evidence. Separate "
                                "fixture impact from contract compliance. Inspect and escalate only, citing "
                                "the check, observations, proposed resolution and regression test. No edits "
                                "or local rebasing; require restoration or independent reauthorization.")])
                from swarm_worker.scientific_obligations import KEY, inventory, RULE
                # Data and authority deferrals take priority over editable ambiguities.
                if KEY in contract.requirements and result['disposition'] in ('ready', 'repair'):
                    nodes, issues = inventory(proposal)
                    record = dict(schema_version=KEY, proposal_digest=digest(proposal),
                                  obligations=nodes, issues=issues, scientific_approval=False)
                    ref = digest(record)
                    result['evidence'] = {**result['evidence'], ref: record}
                    if issues:
                        if len(nodes) > 64 or len(result['findings']) >= 32:
                            result.update(disposition='await_authority_or_capacity',
                                findings=[dict(requirement_ref=KEY, evidence_digest=ref,
                                    message='Review capacity exceeded; retain all findings and definitions.',
                                    verification='Repartition under separately authorized review capacity.')])
                        else:
                            result['disposition'] = 'repair'
                            result['findings'].append(dict(requirement_ref=KEY, evidence_digest=ref,
                                    message='Resolve every issue in the current scientific inventory receipt.',
                                    verification=RULE))
            except DiagnosticCapacityError as exc:
                result = resource_capacity_result(exc, proposal,
                    investigate=contract.infrastructure_diagnosis is not None)
            except NativeDiagnosticProcessFailure as exc:
                if contract.infrastructure_diagnosis is None:
                    raise
                report = {**exc.receipt, 'binding': binding, 'operation_id': operation}
                ref = digest(report)
                result = dict(disposition='repair', work_units=1, evidence={ref: report},
                    findings=[dict(requirement_ref='native_diagnostic_process', evidence_digest=ref,
                        message='Native diagnostic process failed; this does not establish scientific infeasibility',
                        verification='Inspect approved source and retained failure; propose shared-code repair or evidence-bound escalation')])
            retained = episode.store.load().get('evidence', {})
            return diagnostic_evidence_delta(result, retained)

        async def propose(context, operation, remaining):
            await check_lease('method_correction')
            from swarm_worker.investigation_capabilities import SOURCES
            try:
                resources = client.resource_contract()
            except DiagnosticCapacityError as exc:
                if contract.infrastructure_diagnosis is None:
                    raise
                resources = {'status': 'unavailable', 'reason': str(exc)}
            infrastructure_context = {} if contract.infrastructure_diagnosis is None else {
                'infrastructure_diagnosis': contract.infrastructure_diagnosis.model_dump(mode='json'),
                'infrastructure_guidance': 'For shared-code or tool-boundary failures, inspect authorized '
                    'source and reproduce static boundary checks before proposing a repair. '
                    'Use retained failure receipts, not literature, for local infrastructure facts. '
                    'A repair proposal must describe a regression test and independent verification. '
                    'It is not an applied patch or scientific acceptance. Escalate infrastructure_repair '
                    'after recording it. Never weaken scientific requirements to bypass a tool failure. '
                    'Only registered diagnostics and fixtures can execute; there is no arbitrary shell, '
                    'test runner, live-log access, service control or deployment authority.'}
            context = {**context, **infrastructure_context,
                'native_diagnostic_resources': resources,
                'investigation_only': contract.policy.investigation_only,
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
            from swarm_worker.infrastructure_diagnosis import TOOLS, InfrastructureRepairProposal
            if tool in TOOLS:
                scope = contract.infrastructure_diagnosis
                if scope is None:
                    raise ValueError('Infrastructure diagnosis lacks approved scope')
                if tool == 'inspect_infrastructure_source' and set(arguments) == {'component', 'path'}:
                    component, path = arguments['component'], arguments['path']
                    if path not in scope.source_files.get(component, []):
                        raise ValueError('Infrastructure source is outside approved scope')
                    source = contract.base_ref if component == 'bulletproof' else scope.control_plane_commit
                    repository = (workspace.repository if component == 'bulletproof'
                                  else Path(__file__).resolve().parents[4])
                    from swarm_worker.recovery_tools import read_pinned_source
                    document = await read_pinned_source(repository, source, path,
                        timeout=min(remaining, 30), component=component)
                    document = {**document, 'component': component, 'binding': binding,
                        'operation_id': operation, 'scientific_approval': False}
                elif tool == 'inspect_diagnostic_boundary' and not arguments:
                    evidence = episode.diagnostic_catalog(contract.evidence_catalog)
                    document = {'schema_version': 'infrastructure-boundary-inspection-v1',
                        'binding': binding, 'operation_id': operation,
                        'proposal_digest': digest(proposal), 'catalog_digest': digest(evidence),
                        'catalog_documents': len(evidence),
                        'scientific_approval': False, 'execution_authority': False}
                    try:
                        document['resource_contract'] = client.resource_contract()
                        checked = preflight_diagnostic_resources(client, contract, proposal, evidence)
                        document['status'] = ('capacity_preflight_completed_not_scientific_acceptance'
                            if checked else 'dependency_closure_unavailable_due_to_payload_shape')
                    except DiagnosticCapacityError as exc:
                        document.update(status='capacity_blocked', reason=str(exc))
                elif tool == 'propose_infrastructure_repair':
                    proposal_record = InfrastructureRepairProposal.model_validate(arguments)
                    retained_state = episode.store.load()
                    evidence = retained_state.get('evidence', {})
                    observed = {ref for observation in retained_state.get('observations', [])
                        if observation.get('request', {}).get('tool') not in {
                            'read_evidence', 'propose_infrastructure_repair'}
                        for ref in observation.get('evidence_refs', [])}
                    if not observed.intersection(proposal_record.evidence_refs):
                        raise ValueError('Infrastructure repair needs a recorded investigative observation')
                    document = {'schema_version': 'infrastructure-repair-proposal-v1',
                        'binding': binding, 'operation_id': operation,
                        'source_scope': scope.model_dump(mode='json'),
                        'proposal': proposal_record.check(scope, evidence),
                        'status': 'proposed_unverified', 'applied': False,
                        'required_next_step': 'Independent repair verification and separate source-release authority',
                        'scientific_approval': False, 'execution_authority': False}
                else:
                    raise ValueError('Infrastructure arguments exceed approved tool contract')
                return {'evidence': {digest(document): document}, 'work_units': 1}
            if tool == 'inspect_numerical_runtime' and not arguments:
                from swarm_worker.numerical_runtime import inspect_runtime
                from swarm_worker import numerical_gate
                dimensions = ()
                if contract.requirements.get(numerical_gate.KEY) == numerical_gate.RULE:
                    dimensions = numerical_gate.obligations(contract.proposal)['identity_qr']
                document = await inspect_runtime(self.python, {**binding, 'operation_id': operation},
                                                 timeout=remaining, dimensions=dimensions)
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
                    'infrastructure_diagnosis': contract_document.get('infrastructure_diagnosis'),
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
            requirements=contract.requirements, reading_carry=contract.reading_carry)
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
                    done, _ = await asyncio.wait({pending}, timeout=20)
                    if not done:
                        await check_lease('method_episode')
                return await pending
            finally:
                if not pending.done():
                    pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)

        # Revalidate the lease even when a completed checkpoint is reused.
        expired = False
        try:
            await heartbeat({'phase': 'method_design', 'stage': 'authorization'})
            state = await asyncio.wait_for(run_with_lease(), timeout=max(0, min(
                workflow.timeout_seconds, contract.policy.max_duration_seconds,
                (contract.valid_until - datetime.now(timezone.utc)).total_seconds())))
        except (TimeoutError, LeaseLost, ConflictError, APIConnectionError, ServerError):
            episode.recover_reading_checkpoint()
            if datetime.now(timezone.utc) < contract.valid_until:
                raise
            expired = True
            # The cancelled run has drained before taking the store lock. No callbacks.
            with episode.store.locked():
                state = episode.store.load()
                state.setdefault('proposal', contract.proposal)
                state.setdefault('evidence', contract.evidence_catalog)
                state.setdefault('repairs', 0)
                state.setdefault('model_calls', 0)
                state.setdefault('tool_calls', 0)
                state.setdefault('reserved_work', 0)
                state.update(status='deferred', reason='authority_expired', stage='terminal_cleanup')
                episode.store.save(state)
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
        document = compact_method_result(document, contract.evidence_catalog)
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
        if not expired:
            await heartbeat({'phase': 'method_design', 'stage': state['stage'],
                'status': state['status'], 'blocker': state.get('reason'),
                'repairs': state['repairs'], 'model_calls': state['model_calls'],
                'max_model_calls': contract.policy.max_model_calls, 'usage_known': False})
        from swarm_worker.downstream_contract import trace_artifacts
        return WorkflowExecutionResult(workflow=workflow.name, repository=contract.repository,
            base_commit=contract.base_ref, task_attempt=task.attempt_count,
            total_duration_seconds=time.monotonic()-started, steps=[],
            success=not capacity and not expired,
            termination_reason='authority_expired' if expired else 'provider_capacity' if capacity else None,
            retryable=False, summary=summary, artifacts=['artifacts/method-episode-result.json'] + trace_artifacts(workspace))
