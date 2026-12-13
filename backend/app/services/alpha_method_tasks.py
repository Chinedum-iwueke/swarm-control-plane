"""Idempotent, source-bound method tasks under explicit commissioning authority."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignEvent
from app.models.alpha_discovery import AlphaResearchMandate
from app.models.task import Task
from app.schemas.method_task import MethodTaskContract
from app.schemas.task import TaskCreate
from app.services.graph import digest_document as digest
from app.services.tasks import build_task, persist_new_task


def require_current_method_authority(db, task):
    if (task.task_type == 'alpha_research_execution'
            and (task.approval_policy or {}).get('kind') in {
                'accepted_method_execution_preparation', 'accepted_method_execution_card_confirmation',
                'accepted_method_smoke_execution'}):
        from uuid import UUID
        from fastapi import HTTPException
        try:
            parent = db.get(Task, UUID(task.approval_policy['method_task_id']))
            if parent is None or parent.task_type != 'alpha_method_design':
                raise ValueError('missing method parent')
            require_current_method_authority(db, parent)
            packet = verified_method_result(parent)['review_packet']
            campaign = db.scalar(select(AlphaCampaign).where(
                AlphaCampaign.campaign_digest == task.approval_policy['campaign_digest']))
            request = campaign.specification['method_execution_preparation_requests'][parent.input_contract['candidate_id']]
            expected_stage = ('draft' if task.approval_policy['kind']=='accepted_method_execution_card_confirmation'
                              else 'execute' if task.approval_policy['kind']=='accepted_method_smoke_execution'
                              else 'prepare_execution')
            if (task.input_contract['stage'] != expected_stage
                    or task.input_contract['base_ref'] != packet['source_commit']
                    or digest(request) != task.approval_policy['request_digest']):
                raise ValueError('preparation authority changed')
            from app.services.evaluator_routing import task_producer_identity
            identity = task_producer_identity(db, parent)
            if identity is None:
                raise ValueError('method producer missing')
            _, reviews = route_method_review(db, campaign, parent, packet, identity)
            if reviews is None or any(review.verdict != 'approve' for review in reviews):
                raise ValueError('method no longer accepted')
            if expected_stage=='execute':
                from app.models.evaluator_routing import EvaluationRoute
                from app.services.evaluator_routing import require_independence, alpha_strategy_reviews_approved
                qualification=task.input_contract['qualification']
                governed=qualification['governed_review']
                subject=governed['subject']
                route=db.get(EvaluationRoute,UUID(governed['route_id']))
                if (request.get('allow_smoke_execution') is not True
                        or task.input_contract.get('execution_class')!='commissioning'
                        or route is None or route.subject_digest!=digest(subject)
                        or subject['source_commit']!=task.input_contract['base_ref']
                        or subject['card_digest']!=digest(qualification['card'])
                        or subject['artifact_bundle_digest']!=digest(qualification['artifact_bundle'])
                        or require_independence(db,route).receipt_digest!=governed['receipt_digest']
                        or not alpha_strategy_reviews_approved(db,route,subject_digest=digest(subject),
                            producer_agent_id=UUID(subject['qualifier_identity']['agent_id']),
                            excluded_agent_ids=[UUID(item) for item in subject['producer_agent_ids']],
                            excluded_identities=subject['producer_identities'],qualifier_identity=subject['qualifier_identity'])):
                    raise ValueError('Current independently reviewed smoke authority required')
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(409, 'Execution preparation authority is no longer current.') from exc
        return
    if (task.task_type == 'engineering_mission'
            and (task.approval_policy or {}).get('kind') == 'accepted_method_engineering'):
        from uuid import UUID
        from fastapi import HTTPException
        from app.contracts.engineering_evidence import decode_engineering_evidence
        try:
            parent = db.get(Task, UUID(task.approval_policy['method_task_id']))
            if parent is None or parent.task_type != 'alpha_method_design':
                raise ValueError('missing method parent')
            require_current_method_authority(db, parent)
            packet = verified_method_result(parent)['review_packet']
            handoff = decode_engineering_evidence(task.input_contract['evidence_context'])['accepted_method_handoff']
            if handoff['packet'] != packet or task.input_contract['base_ref'] != packet['source_commit']:
                raise ValueError('method handoff changed')
            from app.services.evaluator_routing import task_producer_identity
            from app.services.alpha_method_engineering import verified_plan_evidence, effective_engineering_request
            from app.schemas.alpha_campaign import MethodEngineeringRequest
            campaign = db.scalar(select(AlphaCampaign).where(
                AlphaCampaign.campaign_digest == parent.approval_policy['campaign_digest']))
            identity = task_producer_identity(db, parent)
            if campaign is None or identity is None:
                raise ValueError('method campaign or producer missing')
            route, reviews = route_method_review(db, campaign, parent, packet, identity)
            if (str(route.id) != handoff['registration_receipt']['route_id']
                    or reviews is None or any(review.verdict != 'approve' for review in reviews)):
                raise ValueError('method review no longer current')
            request = MethodEngineeringRequest.model_validate(
                campaign.specification['method_engineering_requests'][parent.input_contract['candidate_id']])
            request = effective_engineering_request(db, campaign, request, packet, parent)
            if handoff['plan_evidence_digest'] != request.plan_evidence_digest:
                raise ValueError('Engineering plan differs from current acceptance')
            verified_plan_evidence(db, request, packet, parent)
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(409, 'Accepted-method engineering authority is no longer current.') from exc
        return
    if (task.task_type == 'alpha_strategy_review'
            and task.input_contract.get('subject', {}).get('review_scope') in {'method_design', 'method_adjudication', 'method_escalation_assessment'}):
        from uuid import UUID
        from fastapi import HTTPException
        try:
            parent = db.get(Task, UUID(task.input_contract['subject']['producer_task_id']))
            if parent is None or parent.task_type != 'alpha_method_design':
                raise ValueError('missing method parent')
            if task.input_contract['subject']['review_scope'] == 'method_escalation_assessment':
                from app.services.method_escalation_assessment import require_assessment_authority
                subject = task.input_contract['subject']
                campaign = db.get(AlphaCampaign, UUID(subject['assessment_campaign_id']))
                if (campaign is None or campaign.campaign_digest != subject['assessment_campaign_digest']
                        or task.input_contract['review_kind'] != 'method_escalation_assessment'):
                    raise ValueError('Escalation assessment campaign changed')
                packet = require_assessment_authority(db, campaign, parent)
                if task.input_contract['qualification']['artifact_bundle']['method_escalation_packet'] != packet:
                    raise ValueError('Escalation assessment not authorized or packet changed')
                return
            require_current_method_authority(db, parent)
            packet = verified_method_result(parent)['review_packet']
            if task.input_contract['qualification']['artifact_bundle']['method_review_packet'] != packet:
                raise ValueError('method packet changed')
            if task.input_contract['subject']['review_scope'] == 'method_adjudication':
                campaign = db.scalar(select(AlphaCampaign).where(
                    AlphaCampaign.campaign_digest == parent.approval_policy['campaign_digest']))
                if campaign is None or campaign.specification.get('method_dispute_policy') != 'independent_once':
                    raise ValueError('adjudication not authorized')
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(409, 'Method review authority or packet is no longer current.') from exc
        return
    if task.task_type != 'alpha_method_design':
        return
    from fastapi import HTTPException
    contract = MethodTaskContract.model_validate(task.input_contract)
    mandate = db.get(AlphaResearchMandate, contract.mandate_id)
    now = datetime.now(timezone.utc)
    if (mandate is None or mandate.status != 'active'
            or mandate.mandate_digest != contract.mandate_digest
            or not mandate.valid_from <= now < min(mandate.valid_until, contract.valid_until)
            or mandate.specification['bulletproof_source_commit'] != contract.base_ref):
        raise HTTPException(409, 'Method episode authority expired, revoked or source changed.')
    campaign_digest = (task.approval_policy or {}).get('campaign_digest')
    campaign = db.scalar(select(AlphaCampaign).where(AlphaCampaign.campaign_digest == campaign_digest))
    from app.services.alpha_method_recovery import authorized_successor
    if (campaign is None or campaign.status != 'running'
            or campaign.activated_at is None
            or now >= campaign.activated_at + timedelta(seconds=campaign.budget['max_duration_seconds'])
            or not authorized_successor(db, campaign, task)):
        raise HTTPException(409, 'Method campaign authority is no longer current.')


def verify_reading_parent(db, raw):
    from uuid import UUID
    from app.contracts.evidence_processing import reading_carry, review_delta
    carry = raw.get('reading_carry')
    timed = raw['policy'].get('deadline_only') is True
    report = raw.get('evidence_catalog', {}).get(raw.get('findings_digest'), {})
    from . import numerical_recovery
    if report.get('schema_version') == numerical_recovery.VERSION:
        return numerical_recovery.verify(db, raw, report)
    if report.get('schema_version') == 'method-storage-replay-v1':
        from .method_storage_replay import verify_storage_replay
        return verify_storage_replay(db, raw, report)
    if timed and (not review_delta(carry) or 'interrupted' in carry):
        raise ValueError('Deadline recovery requires an independently reviewed parent')
    if carry is None:
        return
    parent_id = carry['parent_task_id'] if review_delta(carry) else carry['binding']['task_id']
    previous = db.get(Task, UUID(parent_id))
    if previous is None or raw['policy'].get('evidence_processing') != 'staged':
        raise ValueError('Missing staged reading parent')
    result = verified_method_result(previous)
    if review_delta(carry):
        if 'interrupted' in carry:
            from app.contracts.evidence_processing import digest as fingerprint, resumed_pages, plan, reading_units
            recovery = carry['interrupted']
            mandate = db.get(AlphaResearchMandate, UUID(raw['mandate_id']))
            failed = db.get(Task, UUID(recovery['binding']['task_id']))
            if (not mandate or mandate.status != 'active' or mandate.mandate_digest != raw['mandate_digest']
                    or mandate.specification.get('interrupted_reading_digest') != fingerprint(recovery)
                    or not failed or failed.task_type != 'alpha_method_design' or failed.status != 'failed'
                    or failed.failure.get('error_category') != 'executor_ConnectionError'):
                raise ValueError('Missing authorized interrupted reading')
            original = failed.input_contract
            base = {k:v for k,v in carry.items() if k != 'interrupted'}
            if (base != original['reading_carry'] or recovery['binding'] != dict(
                    task_id=str(failed.id), source_commit=original['base_ref'],
                    mandate_digest=original['mandate_digest'], findings_digest=original['findings_digest'],
                    contract_digest=fingerprint(original))):
                raise ValueError('Interrupted reading lineage mismatch')
            expected = dict(original, reading_carry=carry, mandate_id=raw['mandate_id'],
                            mandate_digest=raw['mandate_digest'], valid_until=raw['valid_until'],
                            policy=dict(original['policy']))
            for cap in ('max_model_calls', 'max_tool_calls', 'max_work_units', 'max_repairs'):
                used = recovery['charges'][cap]
                if type(used) is not int or used < 0:
                    raise ValueError('Invalid reading charge')
                expected['policy'][cap] -= used
            if (raw != expected or recovery['charges']['max_repairs'] or
                    recovery['charges']['max_model_calls'] < len(recovery['receipts'])):
                raise ValueError('Interrupted reading changed scope or charges')
            units = plan(raw['evidence_catalog'], recovery['binding'])[1]
            resumed_pages(carry, reading_units(units, carry, recovery['binding']))
            carry = base
        # Fresh commissioning must prove the same custody as a director-generated
        # correction. A caller-provided list of previously read hashes is not proof.
        from app.models.evaluator_routing import EvaluationRoute
        from app.services.alpha_method_recovery import _review_sources, review_reading_scope
        from app.services.evaluator_routing import validated_alpha_strategy_reviews, task_producer_identity
        # A signed pre-index request retained whole snapshots with retired children.
        # Require a complete match to one format, never a mixture or subset.
        def matches_sources(legacy):
            return all(raw['evidence_catalog'].get(ref) == doc
                       for ref, doc in _review_sources(previous, result, legacy=legacy).items())
        legacy = not matches_sources(False)
        if (digest(review_reading_scope(previous, result, raw)) != digest(carry)
                or (legacy and not matches_sources(True))):
            raise ValueError('Unverified parent reading coverage')
        route = db.scalar(select(EvaluationRoute).where(
            EvaluationRoute.subject_id == f'method:{previous.id}',
            EvaluationRoute.subject_type == 'alpha_strategy_qualification',
            EvaluationRoute.status == 'completed'))
        identity = task_producer_identity(db, previous)
        if route is None or not identity:
            raise ValueError('Missing original independent review route')
        reviews = validated_alpha_strategy_reviews(db, route, subject_digest=route.subject_digest,
            producer_agent_id=identity['agent_id'])
        report = raw['evidence_catalog'][raw['findings_digest']]
        rejected = [r.model_dump(mode='json') for r in reviews or [] if r.verdict == 'reject']
        if (not rejected or sorted(map(digest, rejected)) != sorted(map(digest, report['reviews']))
                or any(r['method_verdict']['packet_digest'] != report['packet_digest'] for r in rejected)):
            raise ValueError('Review recovery differs from registered rejections')
        if timed:
            from app.services.alpha_method_recovery import prepare_deadline_request
            mandate = db.get(AlphaResearchMandate, UUID(raw['mandate_id']))
            if (not mandate or mandate.status != 'active'
                    or mandate.mandate_digest != raw['mandate_digest']
                    or mandate.specification.get('deadline_recovery_parent') != parent_id
                    or not datetime.now(timezone.utc) < datetime.fromisoformat(raw['valid_until']) <= mandate.valid_until
                    or raw != prepare_deadline_request(previous, result, reviews, mandate_id=raw['mandate_id'],
                        mandate_digest=raw['mandate_digest'], valid_until=raw['valid_until'], legacy=legacy)):
                raise ValueError('Deadline recovery scope differs from authorized parent')
        return
    if (any(digest(raw.get(key)) != digest(previous.input_contract.get(key)) for key in (
            'candidate_id', 'candidate_digest', 'base_ref', 'proposal', 'requirements',
            'dependencies', 'findings_digest', 'diagnostic', 'evidence_catalog'))
            or digest(carry) != digest(reading_carry(result))):
        raise ValueError('Reading parent or scientific inputs changed')


def materialize_method_task(db, campaign, source, parent, request):
    contract = MethodTaskContract.model_validate(request)
    raw = contract.model_dump(mode='json')
    verify_reading_parent(db, raw)
    from app.services.method_initial_investigation import require_registered_initial_reviews
    require_registered_initial_reviews(db, raw)
    # Serialize duplicate delivery through the existing campaign ownership lock.
    db.execute(select(AlphaCampaign.id).where(AlphaCampaign.id == campaign.id).with_for_update())
    mandate = db.get(AlphaResearchMandate, contract.mandate_id)
    now = datetime.now(timezone.utc)
    if (campaign.status != 'running' or mandate is None or mandate.status != 'active'
            or not mandate.valid_from <= now < mandate.valid_until
            or not now < contract.valid_until <= mandate.valid_until
            or mandate.mandate_digest != contract.mandate_digest
            or str(contract.mandate_id) != str(campaign.specification.get('research_mandate_id'))
            or contract.mandate_digest != campaign.specification.get('research_mandate_digest')
            or contract.base_ref != campaign.specification['bulletproof_source_commit']
            or contract.base_ref != mandate.specification['bulletproof_source_commit']):
        raise ValueError('Current source-bound method authority unavailable')
    candidate_id = str(source.get('discovery_candidate_id', source['source_candidate_id']))
    candidate_digest = source.get('discovery_candidate_digest', source['source_candidate_digest'])
    if (str(contract.candidate_id) != candidate_id or contract.candidate_digest != candidate_digest
            or (campaign.specification.get('method_design_requests') or {}).get(candidate_id) != raw
            or parent.status != 'succeeded'):
        raise ValueError('Method candidate or approved request differs')
    if 'design_choice_revision' in contract.dependencies:
        from app.models.alpha_discovery import AlphaDiscoveryCandidate
        from app.contracts.design_choice_revision import validate_revision
        permission = validate_revision(raw)
        candidate = db.get(AlphaDiscoveryCandidate, contract.candidate_id)
        record = (candidate.document.get('scientific_design_evidence', {}).get('design_decision_record')
                  if candidate is not None else None)
        if (candidate is None or candidate.candidate_digest != contract.candidate_digest
                or not isinstance(record, dict) or digest(record) != permission['decision_record_digest']):
            raise ValueError('Model-choice provenance is not the canonical candidate decision record')
    # Until controlled commissioning qualifies automatic selection, only an
    # explicit founder activation of this exact campaign may select this path.
    activation = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type == 'campaign_activated',
        AlphaCampaignEvent.actor == 'founder-operator',
    ))
    if activation is None or activation.payload.get('campaign_digest') != campaign.campaign_digest:
        raise ValueError('Method commissioning requires exact campaign activation')
    number = 'AM-' + digest({'campaign': str(campaign.id), 'parent': str(parent.id), 'contract': raw})[:40]
    existing = db.scalar(select(Task).where(Task.task_number == number))
    if existing is not None:
        if (existing.input_contract != raw or existing.parent_task_id != parent.id
                or existing.task_type != 'alpha_method_design'):
            raise ValueError('Method task immutable identity conflict')
        return existing
    from app.services.method_dependency_handoff import require_dependency_closure
    require_dependency_closure(raw)
    if (candidate_id in (campaign.specification.get('method_engineering_requests') or {})
            or candidate_id in (campaign.specification.get('method_execution_preparation_requests') or {})):
        from app.services.alpha_data_prerequisites import require_data_prerequisites
        from app.services.alpha_campaign import _source_bindings
        require_data_prerequisites(db, {
            'source_commit': contract.base_ref, 'dependencies': contract.dependencies,
            'evidence': contract.evidence_catalog,
        }, contract.candidate_digest, _source_bindings(campaign, source))
    task = build_task(TaskCreate(task_number=number, project='bulletproof_bt',
        task_type='alpha_method_design', title='Diagnose and repair a bounded scientific method',
        objective='Retain scientific identity and support minima; publish evidence for independent review, never approval.',
        parent_task_id=parent.id, created_by='alpha-campaign-director', risk_level=0,
        max_attempts=2, input_contract=raw, required_capabilities=['alpha-method-design'],
        allowed_machines=['vm1-developer'],
        expected_outputs=['method episode state', 'native diagnostic receipts', 'exact review packet or explicit deferral'],
        acceptance_criteria=['Source and mandate bound', 'No self approval', 'Immutable repair budgets'],
        approval_policy={'kind': 'bounded_method_design', 'campaign_digest': campaign.campaign_digest,
                         'mandate_digest': contract.mandate_digest}))
    persist_new_task(db, task)
    return task


def verified_method_result(task):
    """Validate readiness custody, not the method's scientific correctness."""
    contract = MethodTaskContract.model_validate(task.input_contract)
    result = (task.result or {}).get('summary', {}).get('method_episode', {})
    from app.contracts.method_result_transport import decode, EXPANDED_LIMIT
    result = decode(result)
    if (task.status != 'succeeded' or result.get('schema_version') not in {'method-task-result-v1', 'method-task-result-v2'}
            or result.get('contract_digest') != digest(contract.model_dump(mode='json'))
            or result.get('result_digest') != digest({k: v for k, v in result.items() if k != 'result_digest'})
            or result.get('scientific_approval') is not False or result.get('execution_authority') is not False):
        raise ValueError('Method result custody mismatch')
    if result['schema_version'] == 'method-task-result-v2':
        from copy import deepcopy
        import json
        result = deepcopy(result)
        # Transport and individual documents stay bounded. Expanded history
        # repeats the same immutable catalog once per authorized tool call.
        if len(json.dumps(result['state'], sort_keys=True, separators=(',', ':')).encode()) > EXPANDED_LIMIT:
            raise ValueError('Compact method state exceeds bound')
        evidence = result['state']['evidence']
        if 'inherited_evidence_refs' in result:
            refs = result['inherited_evidence_refs']
            if (not isinstance(refs, list) or not refs or len(refs) > len(contract.evidence_catalog)
                    or any(not isinstance(k, str) or k not in contract.evidence_catalog
                           or k in evidence or digest(contract.evidence_catalog[k]) != k for k in refs)
                    or refs != sorted(set(refs))):
                raise ValueError('Invalid inherited method evidence references')
            evidence.update({k: deepcopy(contract.evidence_catalog[k]) for k in refs})
        if 'review_proposal_digest' in result:
            packet = result.get('review_packet')
            if (not isinstance(packet, dict) or 'proposal' in packet
                    or 'review_evidence_refs' not in result
                    or digest(result['state'].get('proposal')) != result['review_proposal_digest']):
                raise ValueError('Invalid method review proposal reference')
            packet['proposal'] = deepcopy(result['state']['proposal'])
        if 'review_evidence_refs' in result:
            refs = result['review_evidence_refs']
            packet = result.get('review_packet')
            if (not isinstance(refs, list) or not refs or len(refs) > len(evidence)
                    or any(not isinstance(ref, str) or ref not in evidence for ref in refs)
                    or len(set(refs)) != len(refs)
                    or not isinstance(packet, dict) or 'evidence' in packet):
                raise ValueError('Invalid method review evidence references')
            packet['evidence'] = {ref: evidence[ref] for ref in refs}
            if digest(packet) != result.get('review_packet_digest'):
                raise ValueError('Method review packet digest mismatch')
        envelopes = result.get('state_evidence_envelopes', {})
        charged_tools = result['state'].get('tool_calls')
        if (not isinstance(envelopes, dict)
                or not envelopes
                or type(charged_tools) is not int or charged_tools < 0
                or len(set(envelopes) - set(contract.evidence_catalog)) > (
                    charged_tools if contract.policy.deadline_only else contract.policy.max_tool_calls)):
            raise ValueError('Invalid method evidence envelope table')
        # Approved ancestor evidence is not a new tool invocation. Its content
        # must still reconstruct to the exact contract-bound hash below.
        inherited_envelopes = set(envelopes) & set(contract.evidence_catalog)
        from app.contracts.evidence_processing import audit_bytes
        audit_limit = audit_bytes(contract.policy.max_tool_calls, len(inherited_envelopes))
        for key, envelope in envelopes.items():
            if (key in evidence or not isinstance(envelope, dict)
                    or set(envelope) not in ({'disposition', 'evidence', 'findings', 'work_units'},
                                            {'evidence', 'work_units'})
                    or not isinstance(envelope['evidence'], list)
                    or len(envelope['evidence']) > len(evidence) + len(envelopes)
                    or any(not isinstance(ref, str) or ref not in evidence and ref not in envelopes
                           for ref in envelope['evidence'])
                    or len(set(envelope['evidence'])) != len(envelope['evidence'])):
                raise ValueError('Invalid method evidence envelope references')
        pending = dict(envelopes)
        evidence_sizes = {key: len(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())
                          for key, value in evidence.items()}
        while pending:
            ready = [key for key, envelope in pending.items()
                     if all(ref in evidence for ref in envelope['evidence'])]
            if not ready:
                raise ValueError('Cyclic method evidence envelope references')
            key = ready[0]
            envelope = pending.pop(key)
            if sum(evidence_sizes[ref] for ref in envelope['evidence']) > EXPANDED_LIMIT:
                raise ValueError('Reconstructed method diagnostic envelope exceeds bound')
            restored = envelope | {'evidence': {ref: evidence[ref] for ref in envelope['evidence']}}
            # Match the producer's retained stage-result byte bound. Repeated
            # catalog references do not create additional scientific evidence.
            envelope_limit = EXPANDED_LIMIT
            restored_size = len(json.dumps(restored, sort_keys=True, separators=(',', ':')).encode())
            if restored_size > envelope_limit:
                raise ValueError('Reconstructed method diagnostic envelope exceeds bound')
            if digest(restored) != key:
                raise ValueError('Method evidence envelope digest mismatch')
            if key in inherited_envelopes and restored != contract.evidence_catalog[key]:
                raise ValueError('Inherited method evidence envelope differs from contract')
            evidence[key] = restored
            evidence_sizes[key] = restored_size
            if len(json.dumps(result['state'], sort_keys=True, separators=(',', ':')).encode()) > audit_limit:
                raise ValueError('Reconstructed method state exceeds bound')
        if digest(result['state']) != result.get('audit_state_digest'):
            raise ValueError('Method audit state digest mismatch')
    state = result.get('state', {})
    expected_binding = dict(task_id=str(task.id), source_commit=contract.base_ref,
        mandate_digest=contract.mandate_digest, findings_digest=contract.findings_digest,
        contract_digest=result['contract_digest'], kind='method-episode-v1',
        initial_digest=digest(contract.proposal), policy=contract.policy.model_dump())
    if contract.policy.investigation_tools:
        from app.contracts.recovery_investigation import catalog
        expected_binding['investigation_catalog'] = catalog(contract.policy.investigation_tools)
    if (state.get('binding') != expected_binding
            or state.get('scientific_approval') is not False or state.get('execution_authority') is not False):
        raise ValueError('Method state binding mismatch')
    reconsideration = state.get('escalation_reconsideration')
    if reconsideration is not None:
        retained = state.get('evidence', {})
        if (not contract.policy.reconsider_escalation or not contract.policy.investigation_tools
                or not isinstance(reconsideration, dict)
                or set(reconsideration) != {'proposed_escalation', 'result_ref', 'instruction'}
                or not isinstance(reconsideration['instruction'], str)
                or not 1 <= len(reconsideration['instruction']) <= 4000
                or not isinstance(reconsideration['proposed_escalation'], dict)
                or digest(reconsideration['proposed_escalation']) != reconsideration['result_ref']
                or retained.get(reconsideration['result_ref']) != reconsideration['proposed_escalation']
                or reconsideration['proposed_escalation'].get('action') != 'escalate'
                or reconsideration['proposed_escalation'].get('disposition') not in {
                    'await_authority_or_capacity', 'requirements_conflict',
                    'scientifically_infeasible', 'requires_new_question'}):
            raise ValueError('Invalid evidence-bound escalation reconsideration')
    escalation = state.get('escalation')
    if escalation is not None:
        retained = state.get('evidence', {})
        if (not contract.policy.investigation_tools or not isinstance(escalation, dict)
                or set(escalation) != {'action', 'disposition', 'owner', 'recovery_condition', 'evidence_refs', 'rationale'}
                or escalation.get('action') != 'escalate'
                or escalation.get('disposition') not in {'await_data', 'scientifically_infeasible',
                    'requirements_conflict', 'requires_new_question', 'await_authority_or_capacity', 'infrastructure_repair'}
                or state.get('status') != 'deferred' or state.get('reason') != escalation.get('disposition')
                or any(not isinstance(escalation.get(k), str) or not 1 <= len(escalation[k]) <= limit
                    for k, limit in [('owner', 200), ('recovery_condition', 4000), ('rationale', 4000)])
                or not isinstance(escalation.get('evidence_refs'), list)
                or not 1 <= len(escalation['evidence_refs']) <= 32
                or any(not isinstance(ref, str) or ref not in retained for ref in escalation['evidence_refs'])
                or any(digest(v) != k for k, v in retained.items())):
            raise ValueError('Invalid evidence-bound recovery escalation')
    proposal = state.get('proposal', {})
    if (proposal.get('scientific_identity') != contract.proposal['scientific_identity']
            or proposal.get('support_minima') != contract.proposal['support_minima']):
        raise ValueError('Method result changed frozen scientific identity')
    allowed = set(contract.policy.allowed_method_fields)
    initial_method = contract.proposal['method']
    if initial_method.get('schema_version') == 'design-adequacy-contract-v2':
        old = initial_method['assurance']
        new = proposal.get('method', {}).get('assurance')
        if (not isinstance(new, dict) or new.get('required_outputs') != old['required_outputs']
                or not isinstance(new.get('workload'), dict)
                or digest(new['workload'].get('caps')) != digest(old['workload']['caps'])
                or not isinstance(proposal['method'].get('calibration'), dict)
                or type(proposal['method']['calibration'].get('max_work_units')) is not int
                or proposal['method']['calibration'].get('max_work_units') != initial_method['calibration']['max_work_units']):
            raise ValueError('Method result changed frozen assurance outputs or resource caps')
    if ({k: v for k, v in proposal.get('method', {}).items() if k not in allowed}
            != {k: v for k, v in contract.proposal['method'].items() if k not in allowed}):
        raise ValueError('Method result changed fields outside repair scope')
    for key, limit in (('model_calls', contract.policy.max_model_calls),
                       ('repairs', contract.policy.max_repairs),
                       ('tool_calls', contract.policy.max_tool_calls),
                       ('reserved_work', contract.policy.max_work_units)):
        if type(state.get(key)) is not int or state[key] < 0 or (limit is not None and state[key] > limit):
            raise ValueError('Method result exceeds frozen budgets')
    from app.contracts.evidence_processing import validate_state_progress
    validate_state_progress(state, contract.model_dump(mode='json'))
    if state.get('status') == 'ready_for_independent_review':
        from app.contracts.scientific_obligations import KEY, check_ready
        if KEY in contract.requirements:
            receipt = dict(schema_version=KEY, proposal_digest=digest(state['proposal']),
                           obligations=check_ready(state['proposal']), issues=[], scientific_approval=False)
            if state['evidence'].get(digest(receipt)) != receipt:
                raise ValueError('Missing current scientific inventory receipt')
        packet = result.get('review_packet', {})
        from app.contracts import numerical_gate
        if numerical_gate.KEY in contract.requirements:
            from app.services.engineering_feedback import verify_resolution
            verify_resolution(contract, packet)
            numerical_gate.validate(packet, digest)
        retained = state.get('evidence', {})
        review_evidence = {k: v for k, v in retained.items()
            if not (set(v) == {'disposition', 'evidence', 'findings', 'work_units'}
                and isinstance(v['evidence'], dict)
                and all(retained.get(ref) == doc for ref, doc in v['evidence'].items()))}
        investigation_compact_evidence = {k: v for k, v in review_evidence.items()
            if not (set(v) == {'evidence', 'work_units'}
                and isinstance(v['evidence'], dict)
                and all(retained.get(ref) == doc for ref, doc in v['evidence'].items()))}
        if (packet.get('method_episode_digest') != digest(state)
                or packet.get('source_commit') != contract.base_ref
                or packet.get('proposal') != state.get('proposal')
                or packet.get('requirements') != contract.requirements
                or packet.get('dependencies') != contract.dependencies
                or packet.get('evidence') not in (retained, review_evidence, investigation_compact_evidence)
                or any(digest(v) != k for k, v in retained.items())
                or not packet.get('evidence')
                or any(digest(v) != k for k, v in packet['evidence'].items())):
            raise ValueError('Method review packet differs from retained state')
        from app.services.native_diagnostics import verify_diagnostic
        payload = proposal['method']
        requirements_lineage = None
        if contract.diagnostic == 'requirements_feasibility_v1':
            from app.contracts.requirements_repair import diagnostic_payload
            payload, requirements_lineage = diagnostic_payload(proposal, contract.evidence_catalog,
                contract.dependencies, contract.base_ref, digest)
            if (requirements_lineage is not None
                    and packet['evidence'].get(digest(requirements_lineage)) != requirements_lineage):
                raise ValueError('Missing exact requirements successor lineage')
        request = dict(schema_version='native-diagnostic-request-v1', tool=contract.diagnostic,
                       source_commit=contract.base_ref, subject_digest=digest(proposal), payload=payload)
        from app.contracts.diagnostic_evidence import referenced_catalog
        from app.contracts.recovery_investigation import diagnostic_catalog
        current_catalog = diagnostic_catalog(contract.evidence_catalog, state,
                                            contract.policy.investigation_tools, digest)
        catalogs = {digest(current_catalog): current_catalog}
        projected = referenced_catalog(payload, current_catalog, digest)
        catalogs[digest(projected)] = projected
        if projected == referenced_catalog(proposal['method'], contract.evidence_catalog, digest):
            # Older workers used the initial full catalog. Keep those receipts
            # valid only when no newly observed evidence is needed by the method.
            catalogs[digest(contract.evidence_catalog)] = contract.evidence_catalog
        receipts = [v for v in packet['evidence'].values()
                    if v.get('schema_version') == 'native-diagnostic-receipt-v1'
                    and v.get('subject_digest') == digest(proposal)
                    and v.get('source_commit') == contract.base_ref
                    and v.get('request_digest') == digest(request)
                    and v.get('evidence_catalog_digest') in catalogs]
        if len(receipts) != 1:
            raise ValueError('Ready method requires exact current native diagnosis')
        verify_diagnostic(receipts[0], request, catalogs[receipts[0]['evidence_catalog_digest']], contract.base_ref, digest(proposal))
        assessment = receipts[0]['result']
        if contract.diagnostic == 'requirements_feasibility_v1':
            from app.contracts.requirements_repair import verify_ready
            verify_ready(assessment, payload, contract.base_ref, digest)
            return result
        if 'experiment' in proposal['method']:
            consistency = assessment.get('consistency', {})
            if (consistency.get('status') != 'structurally_consistent'
                    or consistency.get('finding_count') != 0 or consistency.get('findings') != []):
                raise ValueError('Structured method lacks native consistency readiness')
        if (assessment.get('status') != 'requires_independent_review_and_native_calibration'
                or assessment.get('contract_digest') != digest(proposal['method'])):
            raise ValueError('Native diagnosis does not establish exact design readiness')
    return result


def advance_method_task(db, campaign, source, parent, request):
    from app.services.alpha_campaign import _append_event
    from app.services.alpha_requirements_handoff import RequirementsPending
    from app.services.evaluator_routing import task_producer_identity

    task = materialize_method_task(db, campaign, source, parent, request)
    from app.services.alpha_method_recovery import recorded_successor, materialize_correction, RecoveryDeferred
    visited = set()
    timed = task.input_contract.get('policy', {}).get('deadline_only') is True
    while True:
        if task.id in visited or (not timed and len(visited) > 4):
            raise ValueError('Method correction lineage is cyclic or exceeds bounded repairs')
        visited.add(task.id)
        successor = recorded_successor(db, campaign, task)
        if successor is None:
            break
        task = successor
    campaign.phase = 'method_design'
    campaign.next_action = 'await_bounded_method_design'
    if task.status in {'queued', 'leased', 'running', 'pending_approval'}:
        return task
    if task.status != 'succeeded':
        return task  # Existing campaign task-failure handling retains the cause.
    result = verified_method_result(task)
    state = result['state']
    if state['status'] != 'ready_for_independent_review':
        from app.contracts.native_design_shape import defects
        if (task.input_contract.get('diagnostic') == 'design_adequacy_v1'
                and state['status'] == 'blocked' and state.get('reason') == 'invalid_stage_result'
                and defects(state['proposal']['method'])):
            try:
                correction = materialize_correction(db, campaign, task, result, [], diagnostic_recovery=True)
            except RecoveryDeferred:
                pass  # Preserve the original result and explicit deferral below.
            else:
                campaign.next_action = 'await_bounded_native_shape_correction'
                return correction
        assessment = None
        if state['status'] == 'deferred' and state.get('escalation'):
            from app.services.method_escalation_assessment import assess_escalation
            assessment = assess_escalation(db, campaign, task)
            if assessment and assessment.get('pending'):
                return task
        campaign.status = 'needs_attention'
        campaign.next_action = 'method_design_deferred'
        campaign.terminal_reason = {'category': 'method_design_deferred',
            'detail': {'task_id': str(task.id), 'reason': state.get('reason'),
                       'result_digest': result['result_digest']}}
        if state.get('escalation'):
            campaign.terminal_reason['detail']['escalation'] = state['escalation']
        if assessment:
            campaign.terminal_reason['detail']['independent_assessment'] = assessment
            prior = db.scalar(select(AlphaCampaignEvent).where(
                AlphaCampaignEvent.campaign_id == campaign.id,
                AlphaCampaignEvent.event_type == 'method_escalation_assessed',
                AlphaCampaignEvent.payload['task_id'].astext == str(task.id)))
            payload = {'task_id': str(task.id), 'receipt': assessment}
            if prior is None:
                _append_event(db, campaign, 'method_escalation_assessed', 'alpha-campaign-director', payload)
            elif prior.payload != payload:
                raise ValueError('Recorded escalation assessment changed')
        raise RequirementsPending()
    identity = task_producer_identity(db, task)
    if identity is None:
        campaign.next_action = 'restore_method_producer_identity'
        return None
    packet = result['review_packet']
    payload = {'task_id': str(task.id), 'plan_digest': task.plan_digest,
               'producer_identity': identity, 'packet_digest': digest(packet),
               'packet': packet, 'result_digest': result['result_digest'],
               'execution_authority': False, 'scientific_approval': False}
    previous = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type == 'method_packet_published',
        AlphaCampaignEvent.payload['task_id'].astext == str(task.id)))
    if previous is None:
        _append_event(db, campaign, 'method_packet_published', 'alpha-campaign-director', payload)
    elif previous.payload != payload:
        raise ValueError('Published method packet changed')
    campaign.phase = 'independent_method_review'
    campaign.next_action = 'await_independent_method_review'
    engineering_request = (campaign.specification.get('method_engineering_requests') or {}).get(
        str(task.input_contract['candidate_id']))
    preparation_request = (campaign.specification.get('method_execution_preparation_requests') or {}).get(
        str(task.input_contract['candidate_id']))
    if engineering_request is not None or preparation_request is not None:
        from app.services.alpha_method_engineering import verified_plan_evidence, MethodPlanUnavailable
        from app.services.alpha_data_prerequisites import DataPrerequisiteUnavailable, require_data_prerequisites
        from app.schemas.alpha_campaign import MethodEngineeringRequest
        try:
            if engineering_request is not None:
                from app.services.alpha_method_engineering import effective_engineering_request
                effective = effective_engineering_request(db, campaign,
                    MethodEngineeringRequest.model_validate(engineering_request), packet, task)
                verified_plan_evidence(db, effective, packet, task)
            else:
                from app.services.alpha_campaign import _source_bindings
                require_data_prerequisites(db, packet, task.input_contract['candidate_digest'],
                                           _source_bindings(campaign, source))
        except DataPrerequisiteUnavailable as exc:
            campaign.status = 'needs_attention'
            campaign.next_action = exc.reason_code
            campaign.terminal_reason = {'category': exc.reason_code, 'detail': {
                'task_id': str(task.id), 'packet_digest': digest(packet), **exc.detail}}
            raise RequirementsPending() from exc
        except MethodPlanUnavailable as exc:
            campaign.status = 'needs_attention'
            campaign.next_action = 'method_dependency_deferred'
            campaign.terminal_reason = {'category': 'method_dependency_deferred', 'detail': {
                'task_id': str(task.id), 'reason': str(exc),
                'owner': 'native_feasibility_planner',
                'feasibility_task_id': engineering_request['feasibility_task_id'],
                'packet_digest': digest(packet), 'execution_authority': False}}
            raise RequirementsPending() from exc
    route, reviews = route_method_review(db, campaign, task, packet, identity)
    if reviews is not None:
        campaign.next_action = ('materialize_accepted_method_handoff'
                                if all(review.verdict == 'approve' for review in reviews)
                                else 'adjudicate_method_review_findings')
        if any(review.verdict != 'approve' for review in reviews):
            from app.services.alpha_method_adjudication import adjudicate_method
            try:
                from datetime import datetime, timezone
                from app.services.alpha_method_recovery import require_recovery_capacity
                require_recovery_capacity(task, result, now=datetime.now(timezone.utc))
                adjudication = adjudicate_method(db, campaign, task, packet, identity, route, reviews)
                if adjudication is not None and adjudication.get('pending'):
                    return None
                correction = materialize_correction(db, campaign, task, result, reviews,
                                                   adjudication=adjudication)
            except RecoveryDeferred as exc:
                campaign.status = 'needs_attention'
                campaign.next_action = 'method_design_deferred'
                campaign.terminal_reason = {'category': 'method_design_deferred',
                    'detail': {'task_id': str(task.id), 'reason': str(exc),
                               'route_id': str(route.id), 'result_digest': result['result_digest']}}
                raise RequirementsPending()
            campaign.phase = 'method_design'
            campaign.next_action = 'await_bounded_method_correction'
            return correction
        if task.input_contract.get('diagnostic') == 'requirements_feasibility_v1':
            campaign.phase = 'method_handoff'
            from app.services.alpha_method_handoff import (
                RequirementsClockPending, publish_requirements_handoff,
            )
            try:
                publish_requirements_handoff(db, campaign, task)
            except RequirementsClockPending:
                campaign.next_action = 'restore_requirements_clock_lineage'
                return None
            if engineering_request is None and preparation_request is None:
                campaign.next_action = 'authorize_accepted_requirements_successor'
                return None
        preparation_request = (campaign.specification.get('method_execution_preparation_requests') or {}).get(
            str(task.input_contract['candidate_id']))
        if preparation_request is not None:
            from app.services.alpha_execution_preparation import materialize_execution_preparation
            preparation = materialize_execution_preparation(
                db, campaign, source, task, packet, identity, route, preparation_request)
            campaign.phase = 'execution_preparation'
            campaign.next_action = {
                'pending_approval': 'approve_execution_preparation',
                'succeeded': 'approve_prepared_execution_card',
                'failed': 'execution_preparation_failed',
                'cancelled': 'execution_preparation_cancelled',
            }.get(preparation.status, 'await_execution_preparation')
            if preparation.status == 'succeeded':
                from app.services.alpha_execution_preparation import publish_execution_preparation, advance_prepared_card
                prepared = publish_execution_preparation(db, campaign, preparation, preparation_request['released_template'])
                compiled = advance_prepared_card(db, campaign, task, preparation, prepared)
                if compiled.status == 'succeeded':
                    from app.services.alpha_execution_preparation import route_execution_review, materialize_reviewed_smoke
                    reviewed=route_execution_review(db,campaign,task,preparation,compiled,prepared,preparation_request)
                    if reviewed is not None:
                        smoke=materialize_reviewed_smoke(db,campaign,compiled,reviewed,preparation_request)
                        if smoke is not None:
                            if smoke.status=='succeeded':
                                from app.services.alpha_execution_preparation import consume_reviewed_smoke
                                consume_reviewed_smoke(db,campaign,smoke)
                            return smoke
                return compiled
            return preparation
        if all(review.verdict == 'approve' for review in reviews) and engineering_request is not None:
            from app.services.alpha_method_engineering import materialize_method_engineering
            from app.services.campaign_observation import EngineeringHandoffBlocked
            try:
                engineering = materialize_method_engineering(
                    db, campaign, task, packet, identity, route, engineering_request)
            except (ValueError, KeyError, TypeError) as exc:
                raise EngineeringHandoffBlocked(str(exc)) from exc
            if (engineering.status == 'failed' and
                    (engineering.failure or {}).get('error_category', '').startswith('engineering_episode_upstream_')):
                from app.services.engineering_feedback import route_failure
                return route_failure(db, campaign, task, result, engineering)
            campaign.phase = 'strategy_engineering'
            campaign.next_action = {
                'pending_approval': 'founder_strategy_engineering_approval',
                'succeeded': 'founder_merge_strategy_and_rebind_source_commit',
                'failed': 'strategy_engineering_failed',
                'cancelled': 'strategy_engineering_cancelled',
            }.get(engineering.status, 'await_bounded_strategy_engineering')
            if engineering.status in {'succeeded', 'failed', 'cancelled'}:
                campaign.status = 'needs_attention'
                campaign.terminal_reason = {'category': campaign.next_action, 'task_id': str(engineering.id)}
            return engineering
    elif route.blocked_reason.get('category') == 'evaluator_dispatch_stalled':
        campaign.next_action = ('recover_review_contract' if any(
            a.get('reason') == 'review_dependency_contract_failed'
            for a in route.blocked_reason.get('assignments', [])) else 'restore_independent_reviewer_capacity')
    elif route.status == 'blocked':
        campaign.next_action = 'restore_independent_method_review_routing'
    # Accepted review still needs native-plan custody before engineering.
    return None


def method_review_qualification(packet):
    import json
    qualification = {'card': packet['proposal'],
                     'artifact_bundle': {'method_review_packet': packet}}
    if len(json.dumps(qualification, sort_keys=True, separators=(',', ':')).encode()) > 250000:
        qualification['card'] = {
            'schema_version': 'method-review-proposal-reference-v1',
            'proposal_digest': digest(packet['proposal']),
            'proposal_location': 'qualification.artifact_bundle.method_review_packet.proposal',
            'scientific_approval': False, 'execution_authority': False,
        }
    return qualification


def route_method_review(db, campaign, task, packet, identity):
    """Publish a separate review route without converting readiness to authority."""
    from app.models.evaluator_routing import EvaluationRoute
    from app.schemas.evaluator_routing import EvaluationRouteCreate, ProducerIdentity, MethodStrategyReview
    from app.schemas.method_verdict import validate_method_review
    from app.services.evaluator_routing import create_route, validated_alpha_strategy_reviews
    from app.services.alpha_campaign import _append_event, _materialize_strategy_review_tasks

    require_current_method_authority(db, task)
    from app.contracts import numerical_gate
    if numerical_gate.KEY in packet.get("requirements", {}):
        numerical_gate.validate(packet, digest)
    qualification = method_review_qualification(packet)
    excluded = []
    handoff_request = (campaign.specification.get('method_engineering_requests') or {}).get(
        str(task.input_contract['candidate_id']))
    if handoff_request is not None:
        from uuid import UUID
        from app.services.evaluator_routing import task_producer_identity
        planning = db.get(Task, UUID(handoff_request['feasibility_task_id']))
        native_identity = task_producer_identity(db, planning) if planning is not None else None
        if native_identity is None:
            raise ValueError('Native planning producer custody missing')
        if native_identity != identity:
            excluded.append(native_identity)
    subject = {'review_scope': 'method_design', 'source_commit': packet['source_commit'],
               'card_digest': digest(qualification['card']),
               'artifact_bundle_digest': digest(qualification['artifact_bundle']),
               'packet_digest': digest(packet), 'producer_task_id': str(task.id),
               'producer_agent_ids': sorted({str(identity['agent_id']),
                                            *(str(item['agent_id']) for item in excluded)})}
    previous = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type == 'method_review_routed',
        AlphaCampaignEvent.payload['subject_digest'].astext == digest(subject)))
    if previous is None:
        if numerical_gate.KEY not in packet.get("requirements", {}) and any(
                numerical_gate.obligations(packet["proposal"]).values()):
            from app.services.alpha_requirements_handoff import RequirementsPending
            campaign.status = "needs_attention"
            campaign.next_action = "authorize_numerical_preflight"
            campaign.terminal_reason = dict(category="numerical_preflight_required", task_id=str(task.id))
            raise RequirementsPending()
        route = create_route(db, EvaluationRouteCreate(
            subject_type='alpha_strategy_qualification', subject_id=f'method:{task.id}',
            subject_digest=digest(subject),
            producer=ProducerIdentity.model_validate(identity | {'actor': str(identity['agent_id'])}),
            excluded_producers=[ProducerIdentity.model_validate(item | {'actor': str(item['agent_id'])})
                                for item in excluded],
            required_review_kinds=['strategy_spec', 'causality_leakage'],
            requested_by='alpha-campaign-director'))
        _append_event(db, campaign, 'method_review_routed', 'alpha-campaign-director',
                      {'subject_digest': digest(subject), 'subject': subject,
                       'qualification': qualification, 'route_id': str(route.id)})
    else:
        if previous.payload['qualification'] != qualification or previous.payload['subject'] != subject:
            raise ValueError('Method review publication changed')
        route = db.get(EvaluationRoute, previous.payload['route_id'])
        if route is None:
            raise ValueError('Method review route missing')
    _materialize_strategy_review_tasks(db, route, subject, qualification)
    reviews = validated_alpha_strategy_reviews(db, route, subject_digest=digest(subject),
        producer_agent_id=identity['agent_id'],
        excluded_agent_ids=[item['agent_id'] for item in excluded], excluded_identities=excluded)
    if reviews is None:
        return route, None
    current_review_identities(db, route, expected_count=2)
    for review in reviews:
        if not isinstance(review, MethodStrategyReview):
            raise ValueError('Legacy strategy approval is not method evidence')
        validate_method_review(review, packet, digest)
    return route, reviews


def current_review_identities(db, route, *, expected_count):
    from app.models.evaluator_routing import EvaluatorAssignment, EvaluatorProfile
    from app.models.agent import Agent
    from app.services.evaluator_routing import producer_identity_for_lease, _profile_identity
    assignments = db.scalars(select(EvaluatorAssignment).where(
        EvaluatorAssignment.route_id == route.id)).all()
    if len(assignments) != expected_count:
        raise ValueError('Method review assignment count differs')
    identities = []
    for assignment in assignments:
        profile = db.get(EvaluatorProfile, assignment.evaluator_profile_id)
        agent = db.get(Agent, profile.agent_id) if profile is not None else None
        from app.models import PackageDeployment, RolePackage
        deployed = db.scalar(select(RolePackage.manifest_digest).join(
            PackageDeployment, PackageDeployment.package_id == RolePackage.id).where(
                PackageDeployment.agent_id == profile.agent_id,
                PackageDeployment.package_id == profile.package_id,
                PackageDeployment.is_active.is_(True))) if profile is not None else None
        if (profile is None or profile.status != 'active' or agent is None or not agent.is_enabled
                or deployed != profile.package_digest
                or producer_identity_for_lease(db, agent, [profile.package_digest]) != _profile_identity(profile)):
            raise ValueError('Method reviewer registration is no longer current')
        identities.append(_profile_identity(profile))
    return identities
