"""Source-bound engineering publication from independently accepted methods."""
from copy import deepcopy

from sqlalchemy import select

from app.contracts.engineering_evidence import decode_engineering_evidence, encode_engineering_evidence
from app.models.task import Task
from app.schemas.alpha_campaign import MethodEngineeringRequest
from app.schemas.task import TaskCreate
from app.services.graph import digest_document as digest
from app.services.tasks import build_task, persist_new_task
from app.services.scaffold_preflight import campaign_authority, verify_scaffold


class MethodPlanUnavailable(ValueError):
    """Recorded dependency failure; new evidence and authority are required."""


def recover_scaffold(db, campaign, failed):
    """Called under campaign lock; rollback unless only the missing boundary changed."""
    from app.services.alpha_method_tasks import verified_method_result, route_method_review
    from app.services.evaluator_routing import task_producer_identity

    failure = failed.failure or {}
    summary = failure.get("execution_evidence", {}).get("summary", {}).get("engineering_episode", {})
    policy = failed.approval_policy
    if (failed.status != "failed" or failed.task_type != "engineering_mission"
            or failed.attempt_count != 1 or policy.get("kind") != "accepted_method_engineering"
            or policy.get("campaign_digest") != campaign.campaign_digest
            or failure.get("failed_step") != "strategy-feasibility-scaffold"
            or failure.get("error_category") != "engineering_episode_prepare_blocked"
            or summary.get("stage") != "prepare" or summary.get("status") != "blocked"
            or summary.get("model_calls") != 0 or summary.get("repairs") != 0
            or not summary.get("terminal_receipt_id")
            or campaign.consecutive_failures >= campaign.budget["max_consecutive_failures"]):
        raise ValueError("Not an unused, blocked engineering preparation")
    prior = decode_engineering_evidence(failed.input_contract["evidence_context"])
    if "authority" in prior:
        raise ValueError("Prior contract already had an authority boundary")
    parent = db.get(Task, failed.parent_task_id)
    if (not parent or str(parent.id) != policy["method_task_id"]
            or parent.approval_policy["campaign_digest"] != campaign.campaign_digest):
        raise ValueError("Engineering lineage mismatch")
    packet = verified_method_result(parent)["review_packet"]
    identity = task_producer_identity(db, parent)
    request = campaign.specification["method_engineering_requests"][parent.input_contract["candidate_id"]]
    campaign.status = "running"
    route, _ = route_method_review(db, campaign, parent, packet, identity)
    successor = materialize_method_engineering(db, campaign, parent, packet, identity, route, request)
    current = decode_engineering_evidence(successor.input_contract["evidence_context"])
    if (successor.status != "pending_approval" or not successor.approval_required
            or successor.approval_policy != policy
            or failed.input_contract | {"evidence_context": successor.input_contract["evidence_context"]}
            != successor.input_contract):
        raise ValueError("Unexpected successor scope")
    current.pop("authority")
    for document in (prior, current):
        for key in ("contract_basis_digest", "handoff_digest"):
            document["accepted_method_handoff"].pop(key)
    if digest(prior) != digest(current):
        raise ValueError("Reviewed engineering evidence changed")
    return successor


def effective_engineering_request(db, campaign, request, packet, task):
    """Derive the same prospective template at review, publication and lease."""
    from uuid import UUID
    from app.models.alpha_discovery import AlphaResearchMandate
    from app.schemas.alpha_discovery import AcceptedRequirementsSuccessor
    raw = task.input_contract
    baseline = (campaign.specification.get('method_design_requests') or {}).get(str(raw['candidate_id']))
    if not baseline or 'handoff_review_repair' not in baseline['dependencies']:
        return request
    try:
        mandate = db.get(AlphaResearchMandate, UUID(raw['mandate_id']))
        scope = AcceptedRequirementsSuccessor.model_validate(mandate.specification['accepted_requirements_successor'])
        key = baseline['dependencies']['handoff_review_repair']
        notice = baseline['evidence_catalog'][key]
        if (not scope.review_repair or scope.handoff_digest != notice['handoff_digest']
                or mandate.mandate_digest != raw['mandate_digest']
                or notice['authority'] != scope.review_repair.model_dump(mode='json')
                or digest(notice) != key or raw['dependencies']['handoff_review_repair'] != key
                or packet['evidence'][key] != notice or notice['original_plan'] != request.plan_evidence_digest
                or notice['original_proposal'] != digest(baseline['proposal'])):
            raise ValueError('Handoff repair authority mismatch')
        if packet['proposal'] == baseline['proposal']:
            return request
        return _rebind_plan(request, packet, task, baseline)
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise MethodPlanUnavailable('Cannot bind corrected native plan: ' + str(exc)[:160]) from exc


def _rebind_plan(request, packet, task, baseline):
    from app.contracts.requirements_repair import diagnostic_payload, verify_ready
    proposal = packet['proposal']
    original = baseline['proposal']
    editable = set(baseline['policy']['allowed_method_fields'])
    if (proposal.keys() != original.keys() or proposal['method'].keys() != original['method'].keys()
            or any(proposal[k] != original[k] for k in original if k != 'method')
            or any(proposal['method'][k] != original['method'][k] for k in original['method'].keys() - editable)):
        raise ValueError('Frozen proposal changed')
    inputs, lineage = diagnostic_payload(proposal, baseline['evidence_catalog'],
        baseline['dependencies'], packet['source_commit'], digest)
    receipts = [v for v in packet['evidence'].values()
                if v.get('schema_version') == 'native-diagnostic-receipt-v1'
                and v.get('subject_digest') == digest(proposal)
                and v['result']['input_digest'] == digest(inputs)]
    if not lineage or len(receipts) != 1:
        raise ValueError('Unique corrected diagnosis and clock lineage required')
    report = verify_ready(receipts[0]['result'], inputs, packet['source_commit'], digest)
    previous = baseline['evidence_catalog'][request.plan_evidence_digest]
    if (digest(previous) != request.plan_evidence_digest or packet['evidence'][digest(report)] != report
            or any(previous['validation_plans'][mode]['partitions'] != report['validation_plans'][mode]['partitions']
                   for mode in ('smoke', 'scientific'))):
        raise ValueError('Plan custody or frozen partitions changed')
    evidence = decode_engineering_evidence(request.contract.evidence_context)
    evidence.update(inputs, candidate_document_digest=digest(inputs['discovery_candidate']))
    template = request.contract.model_copy(update={'evidence_context':encode_engineering_evidence(evidence)})
    return MethodEngineeringRequest(contract=template, feasibility_task_id=task.id, plan_evidence_digest=digest(report))


def verified_plan_evidence(db, request, packet, method_task):
    from app.services.alpha_requirements_feasibility import verified_report
    from app.models.alpha_discovery import AlphaDiscoveryCandidate

    planning = db.get(Task, request.feasibility_task_id)
    if (planning is None or planning.status != 'succeeded'
            or planning.task_type not in {'alpha_data_admission', 'alpha_method_design'}
            or planning.input_contract.get('base_ref') != packet['source_commit']):
        raise MethodPlanUnavailable('Current successful native planning task required')
    method_native = planning.task_type == 'alpha_method_design'
    if method_native:
        from app.services.alpha_method_tasks import verified_method_result
        from app.contracts.requirements_repair import diagnostic_payload, verify_ready
        if (planning.input_contract.get('diagnostic') != 'requirements_feasibility_v1'
                or any(planning.input_contract.get(key) != method_task.input_contract.get(key)
                       for key in ('candidate_id', 'candidate_digest'))):
            raise MethodPlanUnavailable('Native method plan candidate binding differs')
        result = verified_method_result(planning)
        prior = result.get('review_packet', {})
        if (result['state']['status'] != 'ready_for_independent_review'
                or prior.get('proposal') != packet.get('proposal')):
            raise MethodPlanUnavailable('Native method plan belongs to another proposal')
        evidence, _ = diagnostic_payload(prior['proposal'], planning.input_contract['evidence_catalog'],
            planning.input_contract['dependencies'], packet['source_commit'], digest)
        receipts = [v for v in prior['evidence'].values()
            if v.get('schema_version') == 'native-diagnostic-receipt-v1'
            and v.get('subject_digest') == digest(prior['proposal'])
            and v.get('result', {}).get('input_digest') == digest(evidence)]
        if len(receipts) != 1:
            raise MethodPlanUnavailable('Unique verified native method plan required')
        report = verify_ready(receipts[0]['result'], evidence, packet['source_commit'], digest)
    else:
        evidence = planning.input_contract.get('feasibility_evidence')
    if not isinstance(evidence, dict):
        raise MethodPlanUnavailable('Native planning inputs missing')
    candidate = db.get(AlphaDiscoveryCandidate, method_task.input_contract['candidate_id'])
    if candidate is None or candidate.candidate_digest != method_task.input_contract['candidate_digest']:
        raise MethodPlanUnavailable('Native plans belong to another candidate')
    if not method_native and evidence.get('discovery_candidate') != candidate.document:
        # An accepted correction changes the specification, never the registered parent.
        from app.contracts.requirements_repair import diagnostic_payload
        raw = method_task.input_contract
        if (raw.get('diagnostic') != 'requirements_feasibility_v1'
                or planning.input_contract.get('candidate_id') != str(raw['candidate_id'])
                or planning.input_contract.get('candidate_digest') != candidate.candidate_digest):
            raise MethodPlanUnavailable('Native plans belong to another candidate')
        expected, lineage = diagnostic_payload(packet['proposal'], raw['evidence_catalog'],
            raw['dependencies'], packet['source_commit'], digest)
        if not lineage or evidence != expected:
            raise MethodPlanUnavailable('Planning inputs differ from reviewed method')
    try:
        if not method_native:
            report = verified_report(planning, evidence, packet['source_commit'])
    except (ValueError, KeyError, TypeError) as exc:
        raise MethodPlanUnavailable('Native planning receipt failed custody verification') from exc
    if (report['status'] != 'ready' or digest(report) != request.plan_evidence_digest
            or packet['evidence'].get(request.plan_evidence_digest) != report):
        raise MethodPlanUnavailable('Reviewed evidence does not contain the exact ready native plans')
    plans = report.get('validation_plans')
    if not isinstance(plans, dict) or set(plans) != {'smoke', 'scientific'}:
        raise MethodPlanUnavailable('Both smoke and scientific native plans required')
    for mode, plan in plans.items():
        if (plan.get('schema_version') != 'requirements-aware-validation-plan-v1'
                or plan.get('status') != 'ready' or plan.get('reasons')
                or plan.get('source_commit') != packet['source_commit']
                or not plan.get('partitions') or plan.get('mode') != mode):
            raise MethodPlanUnavailable('Native plans are not ready for both validation modes')
    template_evidence = decode_engineering_evidence(request.contract.evidence_context)
    for key in ('discovery_candidate', 'dataset_bindings', 'representation_plan', 'window'):
        if key not in evidence or template_evidence.get(key) != evidence[key]:
            raise MethodPlanUnavailable('Engineering template differs from native planning inputs: ' + key)
    from app.services.alpha_data_prerequisites import require_data_prerequisites
    require_data_prerequisites(db, packet, method_task.input_contract['candidate_digest'], evidence['dataset_bindings'])
    return report


def bound_engineering_contract(template, *, packet, reviews, identities, producers,
                               registration_receipt, plan_evidence_digest):
    """Caller must first verify registered review and native plan custody."""
    raw = template.model_dump(mode='json')
    evidence = decode_engineering_evidence(raw['evidence_context'])
    if 'accepted_method_handoff' in evidence:
        raise ValueError('Cannot rebind an existing accepted-method handoff')
    raw['evidence_context'] = encode_engineering_evidence(evidence)
    state = dict(status='review_complete', packet=deepcopy(packet), reviews=deepcopy(reviews),
                 binding={'reviewers': identities, 'producers': producers}, execution_authority=False)
    handoff = dict(schema_version='accepted-method-engineering-handoff-v1',
        review_state_digest=digest(state), packet=deepcopy(packet), reviews=deepcopy(reviews),
        registration_receipt=deepcopy(registration_receipt), review_identity_bindings=state['binding'],
        plan_evidence_digest=plan_evidence_digest, contract_basis_digest=digest(raw),
        execution_authority=False)
    handoff['handoff_digest'] = digest(handoff)
    evidence['accepted_method_handoff'] = handoff
    raw['evidence_context'] = encode_engineering_evidence(evidence)
    return type(template).model_validate(raw)


def materialize_method_engineering(db, campaign, method_task, packet, identity, route, request):
    from app.services.alpha_method_tasks import require_current_method_authority, route_method_review
    from app.services.evaluator_routing import require_independence, _profile_identity
    from app.models.evaluator_routing import EvaluatorAssignment, EvaluatorProfile, EvaluationRouteEvent
    from app.services.alpha_campaign import STRATEGY_ENGINEERING_ALLOWED_PATHS

    require_current_method_authority(db, method_task)
    request = MethodEngineeringRequest.model_validate(request)
    if (campaign.specification.get('method_engineering_requests') or {}).get(
            str(method_task.input_contract['candidate_id'])) != request.model_dump(mode='json'):
        raise ValueError('Engineering request differs from frozen campaign authority')
    if (request.contract.base_ref != packet['source_commit']
            or not set(request.contract.allowed_paths) <= set(STRATEGY_ENGINEERING_ALLOWED_PATHS)):
        raise ValueError('Engineering source or scope exceeds approved native strategy boundary')
    request = effective_engineering_request(db, campaign, request, packet, method_task)
    verified_plan_evidence(db, request, packet, method_task)
    current_route, accepted = route_method_review(db, campaign, method_task, packet, identity)
    if current_route.id != route.id or accepted is None or any(r.verdict != 'approve' for r in accepted):
        raise ValueError('Current independent method acceptance required')
    receipt = require_independence(db, route)
    assignments = db.scalars(select(EvaluatorAssignment).where(EvaluatorAssignment.route_id == route.id)).all()
    events = db.scalars(select(EvaluationRouteEvent).where(EvaluationRouteEvent.route_id == route.id)).all()
    reviews, identities = {}, {}
    for assignment in assignments:
        profile = db.get(EvaluatorProfile, assignment.evaluator_profile_id)
        recorded = [event.payload['alpha_strategy_review'] for event in events
                    if event.payload.get('assignment_digest') == assignment.assignment_digest
                    and event.payload.get('review_digest') == assignment.review_digest
                    and 'alpha_strategy_review' in event.payload]
        if len(recorded) != 1:
            raise ValueError('Exact method review event missing')
        actor = _profile_identity(profile)
        compact = {key: actor[key] for key in ('agent_id', 'profile_digest', 'context_group')}
        identities[assignment.review_kind] = compact
        reviews[assignment.review_kind] = {'identity': compact, 'verdict': recorded[0]['method_verdict']}
    producers = [{key: identity[key] for key in ('agent_id', 'profile_digest', 'context_group')}]
    from app.services.evaluator_routing import task_producer_identity
    native_identity = task_producer_identity(db, db.get(Task, request.feasibility_task_id))
    if native_identity is None:
        raise ValueError('Native plan producer identity missing')
    native_compact = {key: native_identity[key] for key in ('agent_id', 'profile_digest', 'context_group')}
    if native_compact not in producers:
        producers.append(native_compact)
    template = request.contract
    evidence = decode_engineering_evidence(template.evidence_context)
    boundary = campaign_authority(campaign.specification)
    if (evidence.get("execution_authority") is not False
            or digest(evidence.get("authority", boundary)) != digest(boundary)):
        raise ValueError("Engineering template conflicts with research-only authority")
    evidence["authority"] = boundary
    template = template.model_copy(update={"evidence_context": encode_engineering_evidence(evidence)})
    contract = bound_engineering_contract(template, packet=packet, reviews=reviews,
        identities=identities, producers=producers,
        registration_receipt={'route_id': str(route.id), 'receipt_digest': receipt.receipt_digest},
        plan_evidence_digest=request.plan_evidence_digest).model_dump(mode='json')
    number = 'AME-' + digest({'campaign': str(campaign.id), 'method_task': str(method_task.id),
                             'contract': contract})[:40]
    existing = db.scalar(select(Task).where(Task.task_number == number))
    if existing is not None:
        if existing.input_contract != contract or existing.parent_task_id != method_task.id:
            raise ValueError('Accepted-method engineering identity conflict')
        return existing
    verify_scaffold(contract, campaign.specification)
    task = build_task(TaskCreate(task_number=number, project='bulletproof_bt',
        task_type='engineering_mission', title='Engineer independently accepted method',
        objective=contract['objective'], parent_task_id=method_task.id, created_by='alpha-campaign-director',
        risk_level=1, max_attempts=2, approval_required=True, input_contract=contract,
        required_capabilities=['alpha-strategy-engineering', 'git', 'python', 'testing'],
        allowed_machines=['vm1-developer'], expected_outputs=['patch', 'validation', 'review', 'pr_bundle'],
        acceptance_criteria=contract['acceptance_criteria'],
        approval_policy={'kind': 'accepted_method_engineering', 'campaign_digest': campaign.campaign_digest,
                         'method_task_id': str(method_task.id), 'method_packet_digest': digest(packet)}))
    persist_new_task(db, task)
    return task
