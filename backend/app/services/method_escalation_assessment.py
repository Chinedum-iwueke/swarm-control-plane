"""Evidence preparation and governed independent assessment of author claims."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select

from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignEvent
from app.models.evaluator_routing import EvaluationRoute
from app.models.alpha_discovery import AlphaResearchMandate
from app.models.task import Task
from app.schemas.evaluator_routing import EvaluationRouteCreate, ProducerIdentity, MethodEscalationReview
from app.schemas.method_escalation_assessment import validate_escalation_assessment

from app.services.alpha_method_tasks import verified_method_result
from app.services.graph import digest_document as digest


def build_assessment_packet(task):
    result = verified_method_result(task)
    state = result['state']
    if state['status'] != 'deferred' or not state.get('escalation'):
        raise ValueError('Assessment requires a verified terminal author escalation')
    accounting = {key: state[key] for key in
                  ('model_calls', 'tool_calls', 'repairs', 'reserved_work')}
    # Retain the complete input catalog, including original reviewer findings and
    # dependencies, plus all directly cited observations. Do not turn search hits
    # into independent findings or discard an inconvenient historical rejection.
    evidence = deepcopy(task.input_contract['evidence_catalog'])
    refs = set(state['escalation']['evidence_refs'])
    refs.update(finding['evidence_digest'] for finding in state['findings'])
    # Repair proposals cite earlier observations. Review the actual observations,
    # not only the author's description of what its tools returned.
    for observation in state.get('observations', []):
        refs.update(observation['evidence_refs'])
    for reference in refs:
        document = state['evidence'][reference]
        if digest(document) != reference:
            raise ValueError('Assessment source evidence changed')
        if reference in evidence and evidence[reference] != document:
            raise ValueError('Assessment evidence identity collision')
        evidence[reference] = deepcopy(document)
    if any(digest(document) != reference for reference, document in evidence.items()):
        raise ValueError('Assessment input catalog changed')
    scope = dict(schema_version='method-escalation-assessment-source-v1',
        task_id=str(task.id), result_digest=result['result_digest'],
        source_commit=task.input_contract['base_ref'],
        policy=deepcopy(task.input_contract['policy']), accounting=accounting,
        mandate_id=task.input_contract['mandate_id'], mandate_digest=task.input_contract['mandate_digest'],
        valid_until=task.input_contract['valid_until'],
        scientific_approval=False, execution_authority=False)
    evidence[digest(scope)] = scope
    if task.input_contract.get('infrastructure_diagnosis') is not None:
        infrastructure = dict(schema_version='infrastructure-assessment-scope-v1',
            task_id=str(task.id), scope=deepcopy(task.input_contract['infrastructure_diagnosis']),
            scientific_approval=False, execution_authority=False)
        evidence[digest(infrastructure)] = infrastructure
    return dict(schema_version='method-escalation-assessment-packet-v1',
        task_id=str(task.id), result_digest=result['result_digest'],
        source_commit=task.input_contract['base_ref'],
        proposal=deepcopy(state['proposal']), escalation=deepcopy(state['escalation']),
        requirements=deepcopy(task.input_contract['requirements']),
        dependencies=deepcopy(task.input_contract['dependencies']),
        findings=deepcopy(state['findings']), policy=deepcopy(task.input_contract['policy']),
        accounting=accounting, evidence=evidence,
        scientific_approval=False, execution_authority=False)


def require_assessment_authority(db, campaign, task):
    """New assessment authority may read history, never extend its old authority."""
    from app.services.alpha_method_tasks import require_current_method_authority
    from app.schemas.alpha_campaign import MethodEscalationAssessmentRequest
    from fastapi import HTTPException
    if campaign.specification.get('method_escalation_policy') != 'independent_once':
        raise HTTPException(409, 'Independent escalation assessment is not authorized.')
    request = (campaign.specification.get('method_escalation_assessment_requests') or {}).get(
        str(task.input_contract['candidate_id']))
    if request is None:
        if (task.approval_policy or {}).get('campaign_digest') != campaign.campaign_digest:
            raise HTTPException(409, 'Escalation assessment belongs to a different campaign.')
        require_current_method_authority(db, task)
        return build_assessment_packet(task)
    request = MethodEscalationAssessmentRequest.model_validate(request)
    now = datetime.now(timezone.utc)
    mandate = db.get(AlphaResearchMandate, campaign.specification['research_mandate_id'])
    if (campaign.status != 'running' or campaign.activated_at is None
            or now >= campaign.activated_at + timedelta(seconds=campaign.budget['max_duration_seconds'])
            or now >= request.valid_until or mandate is None or mandate.status != 'active'
            or not mandate.valid_from <= now < request.valid_until <= mandate.valid_until
            or mandate.mandate_digest != campaign.specification['research_mandate_digest']
            or task.input_contract['base_ref'] != campaign.specification['bulletproof_source_commit']
            or task.input_contract['base_ref'] != mandate.specification['bulletproof_source_commit']
            or str(task.id) != str(request.task_id)):
        raise HTTPException(409, 'Historical assessment authority is expired, changed or unavailable.')
    packet = build_assessment_packet(task)
    if packet['result_digest'] != request.result_digest or digest(packet) != request.packet_digest:
        raise HTTPException(409, 'Historical assessment evidence differs from approved digests.')
    return packet


def assess_escalation(db, campaign, task):
    """One explicitly opted-in assessment per candidate in an active campaign.

    The campaign lock serializes route publication. This records advice only; it does
    not convert a deferred author result into an accepted method or a retry.
    """
    from app.services.alpha_campaign import _append_event, _materialize_strategy_review_tasks
    from app.services.alpha_method_tasks import current_review_identities
    from app.services.evaluator_routing import create_route, task_producer_identity, validated_alpha_strategy_reviews

    if campaign.specification.get('method_escalation_policy') != 'independent_once':
        return None
    db.execute(select(AlphaCampaign.id).where(AlphaCampaign.id == campaign.id).with_for_update())
    packet = require_assessment_authority(db, campaign, task)
    candidate_id = str(task.input_contract['candidate_id'])
    previous = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type == 'method_escalation_assessment_routed',
        AlphaCampaignEvent.payload['candidate_id'].astext == candidate_id))
    if previous is not None and previous.payload['task_id'] != str(task.id):
        return None  # The candidate's one assessment allowance is already spent.
    identity = task_producer_identity(db, task)
    if identity is None:
        campaign.next_action = 'restore_method_producer_identity'
        return {'pending': True}
    bundle = {'method_escalation_packet': packet}
    qualification = {'card': packet['proposal'], 'artifact_bundle': bundle}
    subject = {'review_scope': 'method_escalation_assessment',
        'source_commit': packet['source_commit'], 'producer_task_id': str(task.id),
        'assessment_campaign_id': str(campaign.id), 'assessment_campaign_digest': campaign.campaign_digest,
        'packet_digest': digest(packet), 'card_digest': digest(qualification['card']),
        'artifact_bundle_digest': digest(bundle), 'producer_agent_ids': [str(identity['agent_id'])]}
    if previous is None:
        route = create_route(db, EvaluationRouteCreate(
            subject_type='alpha_strategy_qualification', subject_id=f'method-escalation:{task.id}',
            subject_digest=digest(subject),
            producer=ProducerIdentity.model_validate(identity | {'actor': str(identity['agent_id'])}),
            required_review_kinds=['method_escalation_assessment'], requested_by='alpha-campaign-director'))
        _append_event(db, campaign, 'method_escalation_assessment_routed', 'alpha-campaign-director',
            {'task_id': str(task.id), 'candidate_id': candidate_id, 'subject': subject,
             'qualification': qualification, 'route_id': str(route.id)})
    else:
        if previous.payload['subject'] != subject or previous.payload['qualification'] != qualification:
            raise ValueError('Published escalation assessment changed')
        route = db.get(EvaluationRoute, previous.payload['route_id'])
        if route is None:
            raise ValueError('Escalation assessment route missing')
    if route.status == 'blocked':
        from app.services.evaluator_routing import retry_blocked_route
        route = retry_blocked_route(db, route)
    _materialize_strategy_review_tasks(db, route, subject, qualification)
    reviews = validated_alpha_strategy_reviews(db, route, subject_digest=digest(subject),
        producer_agent_id=identity['agent_id'], required_review_kinds=('method_escalation_assessment',))
    if reviews is None:
        failed = db.scalars(select(Task).where(
            Task.task_type == 'alpha_strategy_review',
            Task.input_contract['route_id'].astext == str(route.id),
            Task.input_contract['subject_digest'].astext == digest(subject),
            Task.status.in_(['failed', 'cancelled', 'succeeded']),
        )).all()
        if failed or route.status == 'completed':
            # A terminal task without a validated receipt is not a live wait and
            # is not an independent opinion on the author's scientific claim.
            detail = {'route_id': str(route.id), 'source_task_id': str(task.id),
                'packet_digest': digest(packet), 'owner': 'independent_method_reviewer',
                'terminal_tasks': [{'task_id': str(item.id), 'status': item.status,
                    'failure_digest': digest(item.failure or {})} for item in sorted(failed, key=lambda item: str(item.id))],
                'recovery_condition': 'Restore a valid retained review receipt or obtain fresh bounded retry authority.',
                'scientific_approval': False, 'execution_authority': False}
            campaign.status = 'needs_attention'
            campaign.next_action = 'repair_method_escalation_assessment'
            campaign.terminal_reason = {'category': 'method_escalation_assessment_failed', 'detail': detail}
            prior = db.scalar(select(AlphaCampaignEvent).where(
                AlphaCampaignEvent.campaign_id == campaign.id,
                AlphaCampaignEvent.event_type == 'method_escalation_assessment_blocked',
                AlphaCampaignEvent.payload['route_id'].astext == str(route.id)))
            if prior is None:
                _append_event(db, campaign, 'method_escalation_assessment_blocked', 'alpha-campaign-director', detail)
            elif prior.payload != detail:
                raise ValueError('Recorded assessment failure changed')
            return {'pending': True}
        campaign.phase = 'independent_method_review'
        campaign.next_action = ('restore_independent_reviewer_capacity' if route.blocked_reason.get('category') == 'evaluator_dispatch_stalled'
                                else 'restore_method_escalation_routing' if route.status == 'blocked'
                                else 'await_independent_method_escalation_assessment')
        return {'pending': True}
    if len(reviews) != 1 or not isinstance(reviews[0], MethodEscalationReview):
        raise ValueError('Exact independent escalation assessment required')
    validate_escalation_assessment(reviews[0].method_escalation_assessment, packet, digest)
    judges = current_review_identities(db, route, expected_count=1)
    return {'schema_version': 'method-escalation-assessment-receipt-v1',
        'route_id': str(route.id), 'identity': judges[0], 'packet_digest': digest(packet),
        'result_digest': packet['result_digest'], 'review': reviews[0].model_dump(mode='json'),
        'scientific_approval': False, 'execution_authority': False}


def advance_assessment_request(db, campaign, candidate_id):
    from app.services.alpha_campaign import _append_event
    from app.services.alpha_requirements_handoff import RequirementsPending
    request = campaign.specification['method_escalation_assessment_requests'][candidate_id]
    task = db.get(Task, UUID(request['task_id']))
    if (task is None or task.task_type != 'alpha_method_design'
            or str(task.input_contract['candidate_id']) != candidate_id):
        raise ValueError('Exact historical method task required')
    assessment = assess_escalation(db, campaign, task)
    if assessment and assessment.get('pending'):
        return None
    if not assessment:
        raise ValueError('Historical assessment allowance unavailable')
    prior = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type == 'method_escalation_assessed',
        AlphaCampaignEvent.payload['task_id'].astext == str(task.id)))
    payload = {'task_id': str(task.id), 'receipt': assessment}
    if prior is None:
        _append_event(db, campaign, 'method_escalation_assessed', 'alpha-campaign-director', payload)
    elif prior.payload != payload:
        raise ValueError('Recorded historical assessment changed')
    result = verified_method_result(task)
    campaign.status = 'needs_attention'
    campaign.next_action = 'method_design_deferred'
    campaign.terminal_reason = {'category': 'method_design_deferred', 'detail': {
        'task_id': str(task.id), 'result_digest': result['result_digest'],
        'reason': result['state']['reason'], 'escalation': result['state']['escalation'],
        'independent_assessment': assessment}}
    raise RequirementsPending()
