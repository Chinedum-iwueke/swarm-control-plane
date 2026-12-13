"""Advance one explicitly commissioned, retrospective handoff up to activation."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from app.contracts.engineering_evidence import encode_engineering_evidence
from app.contracts.requirements_repair import diagnostic_payload, verify_ready
from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignEvent
from app.models.alpha_discovery import AlphaDiscoveryEvent, AlphaResearchMandate
from app.models.evaluator_routing import EvaluationRoute
from app.models.task import Task
from app.schemas.alpha_campaign import AlphaCampaignCreate, AlphaDatasetBinding, MethodEngineeringRequest
from app.schemas.alpha_discovery import AcceptedRequirementsSuccessor
from app.schemas.method_task import MethodTaskContract
from app.services.alpha_campaign import (STRATEGY_ENGINEERING_ALLOWED_PATHS,
    STRATEGY_ENGINEERING_CONTEXT_PATHS, register_campaign)
from app.services.alpha_data_prerequisites import bind_data_prerequisites, require_data_prerequisites
from app.services.alpha_discovery import _event
from app.services.alpha_method_tasks import verified_method_result
from app.services.alpha_requirements_feasibility import planning_task, verified_report
from app.services.alpha_requirements_handoff import build_package
from app.services.evaluator_routing import task_producer_identity, validated_alpha_strategy_reviews
from app.services.graph import digest_document as digest


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _history(db, request):
    # Historical verification must not re-enter the expired review route.
    task = db.get(Task, request.method_task_id)
    _require(task and task.task_type == 'alpha_method_design', 'Missing method task')
    raw = task.input_contract
    event = db.scalars(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.event_type == 'accepted_requirements_handoff_published',
        AlphaCampaignEvent.payload['method_task_id'].astext == str(task.id))).one()
    h = event.payload
    parent = db.get(AlphaCampaign, event.campaign_id)
    result = verified_method_result(task)
    packet = result['review_packet']
    inputs, lineage = diagnostic_payload(packet['proposal'], raw['evidence_catalog'],
                                         raw['dependencies'], raw['base_ref'], digest)
    _require(digest(h) == request.handoff_digest and h['method_review_accepted'] is True
        and event.created_at <= datetime.fromisoformat(raw['valid_until'])
        and parent.campaign_digest == h['campaign_digest'] == task.approval_policy['campaign_digest']
        and h['result_digest'] == result['result_digest'] and h['packet_digest'] == digest(packet)
        and h['inputs'] == inputs and lineage and h['lineage'] == lineage
        and h['parent_candidate_id'] == raw['candidate_id']
        and h['parent_candidate_digest'] == raw['candidate_digest'], 'Accepted handoff custody mismatch')
    route = db.get(EvaluationRoute, UUID(h['review_route_id']))
    _require(route and route.subject_id == 'method:'+str(task.id) and route.status == 'completed'
             and route.subject_digest == h['review_subject_digest'], 'Missing completed method route')
    reviews = validated_alpha_strategy_reviews(db, route, subject_digest=route.subject_digest,
        producer_agent_id=task_producer_identity(db, task)['agent_id'])
    _require(reviews and len(reviews) == 2 and all(r.verdict == 'approve' for r in reviews)
             and sorted(digest(r.model_dump(mode='json')) for r in reviews) == h['review_digests'],
             'Independent reviews differ from publication')
    return parent, task, h


def _coverage(mandate, h, producer):
    from app.services.alpha_coverage_policy import coverage_window
    source = mandate.specification['bulletproof_source_commit']
    inputs = h['inputs']
    _require(producer and producer.status == 'succeeded' and producer.task_type == 'alpha_data_admission'
             and producer.input_contract['base_ref'] == source == h['source_commit']
             and producer.input_contract['source_commit'] == source
             and producer.input_contract.get('representation_plan') == inputs['representation_plan'],
             'Missing source-bound panel coverage')
    batch = producer.result['summary']['alpha_data_admission']
    clock = batch['predictor_coverage_evidence']
    _require(clock['evidence_digest'] == h['lineage']['clock_digest'], 'Coverage clock changed')
    def bindings(items):
        return [{k:b[k] for k in AlphaDatasetBinding.model_fields} for b in items]
    _require(bindings(inputs['dataset_bindings']) == bindings(mandate.specification['dataset_bindings']),
             'Mandate changed dataset bindings')
    admission = dict(candidate_id=h['parent_candidate_id'], candidate_digest=h['parent_candidate_digest'])
    package = build_package(dict(inputs, selected_panel_admission=admission), batch,
        source_commit=source, allowed_window=coverage_window(mandate.specification))
    _require(package == inputs['validation_requirements'], 'Accepted coverage or minima changed')
    # These are archive-resolution checks, not historical universe membership.
    assets = {a['instrument']:a for a in producer.input_contract['assets']}
    checkpoints = []
    start, end = (datetime.fromisoformat(inputs['window'][k]) for k in ('start','end'))
    for binding in inputs['dataset_bindings']:
        symbol, = binding['instruments']
        asset = assets[symbol]
        _require(binding['partition_digests'] == [binding['dataset_digest']]
            and binding['dataset_digest'] == clock['assets'][symbol]['panel_digest'],
            'Archive identity differs')
        for instant in (start, end - timedelta(microseconds=1)):
            checkpoints.append(dict(dataset_key=binding['dataset_key'], layer='curated',
                venue_id=asset['venue'], symbol=symbol, timeframe=asset['timeframe'],
                effective_at=instant, known_at=mandate.approved_at, catalog_digest=binding['catalog_digest']))
    return checkpoints


def _review_seed(db, repair, proposal, notice, raw, catalog):
    from app.schemas.method_verdict import validate_method_review
    prior = db.get(Task, repair.rejected_method_task_id)
    _require(prior and prior.task_type == 'alpha_method_design' and prior.status == 'succeeded',
             'Completed handoff task required')
    old = prior.input_contract
    packet = verified_method_result(prior)['review_packet']
    _require(digest(packet) == repair.rejected_packet_digest and packet['proposal'] == proposal
             and all(old[k] == raw[k] for k in ('candidate_id', 'candidate_digest', 'base_ref'))
             and old['evidence_catalog'].get(digest(notice)) == notice
             and old['dependencies']['successor_plan'] == notice['plan_digest'],
             'Rejected packet differs from this exact handoff')
    route = db.scalars(select(EvaluationRoute).where(
        EvaluationRoute.subject_id == 'method:'+str(prior.id),
        EvaluationRoute.subject_type == 'alpha_strategy_qualification',
        EvaluationRoute.status == 'completed')).one()
    reviews = validated_alpha_strategy_reviews(db, route, subject_digest=route.subject_digest,
        producer_agent_id=task_producer_identity(db, prior)['agent_id'])
    _require(reviews and len(reviews) == 2 and any(r.verdict == 'reject' for r in reviews),
             'Independent handoff rejection required')
    for review in reviews:
        validate_method_review(review, packet, digest)
        record = review.model_dump(mode='json')
        catalog[digest(record)] = record
    # Keep the original receipt historical, never a second current diagnosis.
    for key, doc in packet['evidence'].items():
        if doc.get('schema_version') != 'native-diagnostic-receipt-v1':
            catalog[key] = doc
    findings = dict(schema_version='method-review-correction-v1', parent_task_id=str(prior.id),
        packet_digest=digest(packet), proposal_digest=digest(proposal),
        reviews=[r.model_dump(mode='json') for r in reviews if r.verdict == 'reject'],
        scientific_approval=False, execution_authority=False)
    catalog[digest(findings)] = findings
    return digest(findings)


def _bind_successor_data(db, successor, checkpoints, bindings):
    """Recheck today's catalog without moving the accepted knowledge cutoff."""
    from app.services.alpha_data_prerequisites import DataCheckpoint
    dependencies = successor["dependencies"]
    if "data_prerequisites" in dependencies:
        key = dependencies["data_prerequisites"]
        original = successor["evidence_catalog"][key]
        _require(digest(original) == key, "Frozen checkpoint custody mismatch")

        def identities(items):
            rows = [DataCheckpoint.model_validate(item) for item in items]
            return sorted((digest(row.model_dump(mode="json", exclude={"known_at"})), row.known_at)
                          for row in rows)

        frozen, current = identities(original["checkpoints"]), identities(checkpoints)
        _require(len(frozen) == len(current) and all(
            a == b and before <= after for (a, before), (b, after) in zip(frozen, current)
        ), "Successor checkpoint identity changed or knowledge time reversed")
        prospective = bind_data_prerequisites(dict(candidate_digest=successor["candidate_digest"],
            base_ref=successor["base_ref"]), checkpoints)
        require_data_prerequisites(db, dict(source_commit=successor["base_ref"],
            dependencies=prospective["dependencies"], evidence=prospective["evidence_catalog"]),
            successor["candidate_digest"], bindings)
        checkpoints = original["checkpoints"]
    bound = bind_data_prerequisites(successor, checkpoints)
    require_data_prerequisites(db, dict(source_commit=bound["base_ref"], dependencies=bound["dependencies"],
        evidence=bound["evidence_catalog"]), bound["candidate_digest"], bindings)
    return bound


def _method(db, mandate, task, h, checkpoints, report):
    raw = task.input_contract
    catalog = dict(raw['evidence_catalog'])
    notice = dict(schema_version='accepted-requirements-successor-v1', handoff_digest=digest(h),
                  parent_result=h['result_digest'], plan_digest=digest(report), execution_authority=False)
    catalog.update({digest(notice):notice, digest(report):report})
    policy = dict(raw['policy'], max_model_calls=0, max_repairs=0, max_tool_calls=1,
                  max_work_units=raw['policy']['tool_work_limit'], max_duration_seconds=7200)
    policy.pop('deadline_only', None)
    successor = dict(raw, mandate_id=str(mandate.id), mandate_digest=mandate.mandate_digest,
                     valid_until=mandate.valid_until, policy=policy, findings_digest=digest(notice),
                     evidence_catalog=catalog, dependencies=dict(raw['dependencies'], successor_plan=digest(report)))
    successor.pop('reading_carry', None)
    successor['proposal'] = verified_method_result(task)['review_packet']['proposal']
    scope = mandate.specification.get('accepted_requirements_successor')
    if scope and (repair := AcceptedRequirementsSuccessor.model_validate(scope).review_repair):
        from app.contracts.scientific_obligations import KEY, RULE
        successor['requirements'] = {**raw['requirements'], KEY: RULE}
        if repair.engineering_feedback:
            from app.contracts import numerical_gate
            successor['requirements'][numerical_gate.KEY] = numerical_gate.RULE
        from app.contracts.evidence_processing import plan, pending_pages
        policy.update(repair.model_dump(include={'max_model_calls','max_repairs','max_tool_calls','max_work_units'}),
                      evidence_processing='staged')
        policy['allowed_method_fields'] = [f for f in policy['allowed_method_fields']
            if f in {'estimator','event_support_rationale','falsification_rule','uncertainty_procedure'}]
        if repair.rejected_method_task_id:
            successor['findings_digest'] = _review_seed(db, repair, successor['proposal'], notice, raw, catalog)
        boundary = dict(schema_version='handoff-review-repair-v1', authority=repair.model_dump(mode='json'),
            handoff_digest=digest(h), original_plan=digest(report), original_proposal=digest(successor['proposal']),
            instruction='Clarify reviewed ambiguities only in permitted definitions. Preserve frozen semantics, controls, support and partitions. Escalate incompatible changes. Review the native plan matching the current proposal; the original plan is a baseline only.')
        catalog[digest(boundary)] = boundary
        successor['dependencies']['handoff_review_repair'] = digest(boundary)
    bound = _bind_successor_data(db, successor, checkpoints, h['inputs']['dataset_bindings'])
    if scope and repair and repair.rejected_method_task_id:
        pages = pending_pages(plan(bound['evidence_catalog'], {})[1], [], {})
        _require(len(pages) + repair.max_repairs <= repair.max_model_calls, 'Handoff reading exceeds repair budget')
    return MethodTaskContract.model_validate(bound)


def _engineering(parent, h, planner, report):
    inputs = h['inputs']
    candidate = inputs['discovery_candidate']
    source, = parent.specification['research_queue']
    _require(source['discovery_candidate_id'] == h['parent_candidate_id'], 'Portfolio differs')
    name = 'accepted_' + h['parent_candidate_id'].replace('-', '')
    evidence = dict(inputs, schema_version='method-engineering-template-v1',
        candidate_document_digest=digest(candidate), execution_authority=False,
        question=candidate['question'], question_digest=digest({'question':candidate['question']}),
        research_timeframe=source['research_timeframe'], instruments=source['instruments'],
        resampling_policy=source['resampling_policy'], maximum_variants=parent.budget['max_variants_per_hypothesis'],
        source_candidate_id=source['source_candidate_id'], source_candidate_digest=source['source_candidate_digest'])
    contract = dict(repository='bulletproof_bt', workflow='engineering-mission', base_ref=h['source_commit'],
        milestone_id='ALPHA-003', work_item_id=name,
        objective='Implement the accepted native hypothesis card, YAML and Python strategy: '+candidate['question'],
        context_paths=STRATEGY_ENGINEERING_CONTEXT_PATHS, allowed_paths=list(STRATEGY_ENGINEERING_ALLOWED_PATHS),
        evidence_context=encode_engineering_evidence(evidence),
        acceptance_criteria=['Preserve exact reviewed definitions, causal timing, controls, minima and archive identity.',
            'Prove native runner and evaluator parity, variant order, logging and per-variant terminal artifacts.',
            'Use separate synthetic fixture identities and cover positive, negative, failed and invalid outcomes.',
            'Add focused integration tests in tests/test_'+name+'.py. No market data or calibration execution.'],
        stop_conditions=['Missing evidence, unimplementable method, or any change to frozen science or scope.'],
        max_files_changed=12, max_diff_lines=3200, max_duration_seconds=7200,
        engineering_episode=dict(max_repairs=2, max_model_calls=8, max_adjudications=0,
                                 focused_tests=['tests/test_'+name+'.py']))
    return MethodEngineeringRequest(contract=contract, feasibility_task_id=planner.id,
                                    plan_evidence_digest=digest(report))


def _advance(db, mandate, request):
    if request.review_repair:
        _require(mandate.specification.get('accepted_requirements_successor') == request.model_dump(mode='json'),
                 'Repair requires exact mandate authority')
    parent, task, h = _history(db, request)
    producer = db.get(Task, request.coverage_task_id)
    checkpoints = _coverage(mandate, h, producer)
    inputs = h['inputs']
    previous = verified_method_result(task)['review_packet']['evidence'][h['native_receipt_digest']]['result']
    verify_ready(previous, inputs, h['source_commit'], digest)
    method = _method(db, mandate, task, h, checkpoints, previous)
    planner = planning_task(db, mandate, producer, inputs)
    if planner.status in ('queued','leased','running'):
        return 'planning', {'task_id':str(planner.id)}
    _require(planner.status == 'succeeded', 'Native planning did not succeed')
    report = verified_report(planner, inputs, h['source_commit'])
    verify_ready(report, inputs, h['source_commit'], digest)
    _require(report == previous, 'Native plans differ from accepted diagnostic')
    engineering = _engineering(parent, h, planner, report)
    from app.services.alpha_method_engineering import verified_plan_evidence
    from types import SimpleNamespace
    raw = method.model_dump(mode='json')
    verified_plan_evidence(db, engineering, dict(source_commit=method.base_ref, proposal=method.proposal,
        dependencies=method.dependencies, evidence=method.evidence_catalog), SimpleNamespace(input_contract=raw))
    budget = parent.budget
    _require(budget['max_hypotheses'] == 1 and budget['max_total_trials'] <= mandate.budget['maximum_total_trials']
        and budget['max_variants_per_hypothesis'] <= mandate.budget['maximum_variants_per_hypothesis'],
        'Campaign budget exceeds mandate')
    payload = AlphaCampaignCreate(campaign_key='AEP-HANDOFF-'+str(mandate.id), version='1.0.0',
        project='bulletproof-bt', objective=mandate.objective, created_by='alpha-continuous-director',
        discovery_portfolio_id=parent.specification['discovery_portfolio_id'],
        dataset_bindings=[{k:b[k] for k in AlphaDatasetBinding.model_fields} for b in inputs['dataset_bindings']],
        bulletproof_source_commit=method.base_ref, allowed_venues=mandate.specification['allowed_venues'],
        allowed_instruments=mandate.specification['allowed_instruments'], budget=budget,
        execution_protocol='alpha004-delegated-v1', research_mandate_id=mandate.id,
        research_mandate_digest=mandate.mandate_digest,
        execution_window_start=parent.specification['execution_window_start'],
        execution_window_end=parent.specification['execution_window_end'],
        method_design_requests={str(method.candidate_id):method},
        method_engineering_requests={str(method.candidate_id):engineering})
    campaign = register_campaign(db, payload)
    return 'prepared', dict(campaign_id=str(campaign.id), campaign_digest=campaign.campaign_digest,
        plan_task_id=str(planner.id), plan_digest=digest(report), handoff_digest=digest(h))


def attach_legacy_request(db, mandate_id, expected_digest, request):
    """Operator migration for a pre-schema mandate naming the exact handoff."""
    mandate = db.scalars(select(AlphaResearchMandate).where(
        AlphaResearchMandate.id == mandate_id).with_for_update()).one()
    _require(request.review_repair is None and mandate.mandate_digest == expected_digest and mandate.status == 'active'
        and mandate.valid_from <= datetime.now(timezone.utc) < mandate.valid_until
        and mandate.approved_by == 'founder-operator'
        and mandate.specification.get('campaign_activation_policy') == 'explicit_founder'
        and mandate.specification.get('discovery_enabled') is False
        and not mandate.specification.get('accepted_requirements_successor')
        and request.handoff_digest in mandate.objective.split()
        and str(request.method_task_id) in mandate.objective.split(), 'Missing exact mandate binding')
    kind = 'requirements_successor_requested'
    prior = db.scalar(select(AlphaDiscoveryEvent).where(
        AlphaDiscoveryEvent.mandate_id == mandate.id, AlphaDiscoveryEvent.event_type == kind))
    payload = dict(request=request.model_dump(mode='json'), mandate_digest=expected_digest)
    if prior:
        _require(prior.payload == payload, 'Successor request already bound')
        return
    _event(db, mandate, kind, payload)


def reconcile_successor(db, mandate):
    """Called under the mandate lock. Never activate or auto-approve engineering."""
    if mandate.status != 'active' or not mandate.valid_from <= datetime.now(timezone.utc) < mandate.valid_until:
        return
    request = mandate.specification.get('accepted_requirements_successor')
    prefix = 'requirements_successor_'
    events = db.scalars(select(AlphaDiscoveryEvent).where(AlphaDiscoveryEvent.mandate_id == mandate.id,
        AlphaDiscoveryEvent.event_type.startswith(prefix, autoescape=True)).order_by(AlphaDiscoveryEvent.sequence)).all()
    if events and events[0].event_type == prefix+'requested':
        request = events[0].payload['request']
    if not request or (events and events[-1].event_type == prefix+'prepared'):
        return
    if events and events[-1].event_type == prefix+'planning':
        pending = db.get(Task, UUID(events[-1].payload['task_id']))
        if pending and pending.status in ('queued','leased','running'):
            return
    try:
        with db.begin_nested():
            _require(mandate.specification['campaign_activation_policy'] == 'explicit_founder'
                and not mandate.specification['discovery_enabled'] and mandate.approved_by == 'founder-operator'
                and mandate.budget['maximum_parallel_campaigns'] == 1, 'Incompatible successor authority')
            _require(not db.scalar(select(AlphaCampaign.id).where(
                AlphaCampaign.specification['research_mandate_id'].astext == str(mandate.id)).limit(1)),
                'Mandate already has a campaign')
            state, payload = _advance(db, mandate, AcceptedRequirementsSuccessor.model_validate(request))
    except (ValueError, KeyError, TypeError, HTTPException) as exc:
        state = 'blocked'
        payload = dict(owner='alpha-requirements-director', reason=(str(exc) or type(exc).__name__).splitlines()[0][:180],
                       execution_authority=False)
    if not events or events[-1].event_type != prefix+state or events[-1].payload != payload:
        _event(db, mandate, prefix+state, payload)
