"""Immutable, budget-conserving successors for independently rejected methods."""
from copy import deepcopy
from datetime import datetime, timezone
import math
import re

from sqlalchemy import select

from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignEvent
from app.models.task import Task
from app.schemas.method_task import MethodTaskContract
from app.schemas.task import TaskCreate
from app.services.graph import digest_document as digest
from app.services.tasks import build_task, persist_new_task


class RecoveryDeferred(ValueError):
    pass


def accepted_handoff_catalog(parent, result):
    """Index unreferenced correction history; never replace active evidence.

    Only for a new accepted-method handoff, not a rejection correction: the
    immutable parent result remains the lossless source of prior author outputs.
    The caller separately verifies independent acceptance and new authority.
    """
    packet = result['review_packet']
    catalog = deepcopy(packet['evidence'])
    protected = set(parent.input_contract['dependencies'].values())
    def references(value):
        if isinstance(value, str):
            protected.update(ref for ref in re.findall(r'(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])', value)
                             if ref in catalog)
        elif isinstance(value, dict):
            for child in value.values():
                references(child)
        elif isinstance(value, list):
            for child in value:
                references(child)
    references(packet['proposal'])
    references(packet['requirements'])
    corrections = {key: value for key, value in catalog.items()
                   if set(value) == {'addressed_findings', 'changes', 'rationale'}}
    historical_schemas = {'method-historical-commissioning-archive-v1',
                          'method-review-correction-v1', 'native-diagnostic-receipt-v1',
                          'method-prior-corrections-index-v1'}
    # Scientific evidence may itself refer to a correction document.
    for key, value in catalog.items():
        if key not in corrections and value.get('schema_version') not in historical_schemas:
            references(value)
    pending = set(protected)
    visited = set()
    while pending:
        key = pending.pop()
        visited.add(key)
        if key in catalog:
            references(catalog[key])
        pending.update(protected - visited)
    historical = {key: value for key, value in catalog.items()
                  if key not in protected and (key in corrections
                      or value.get('schema_version') in {
                          'method-historical-commissioning-archive-v1',
                          'method-prior-corrections-index-v1'})}
    if not historical:
        return catalog
    retained = result['state']['evidence']
    if any(digest(value) != key or retained.get(key) != value for key, value in historical.items()):
        raise ValueError('Historical correction custody mismatch')
    index = dict(schema_version='method-prior-corrections-index-v1',
        parent_task_id=str(parent.id), parent_result_digest=result['result_digest'],
        parent_packet_digest=digest(packet),
        documents=[{'digest':key, 'location':'review_packet/evidence/' + key}
                   for key in sorted(historical)],
        purpose='Historical author outputs only; current accepted proposal and scientific evidence remain inline. Resolve against the verified immutable parent method result.',
        scientific_approval=False, execution_authority=False)
    return {key:value for key,value in catalog.items() if key not in historical} | {digest(index):index}


def compact_historical_catalog(catalog, *, protected=()):
    """Pack only historical commissioning metadata; retain every document hash."""
    if len(catalog) <= 16:
        return catalog
    if any(digest(value) != key for key, value in catalog.items()):
        raise ValueError('Historical catalog digest mismatch')
    historical = {'method-explicit-commissioning-successor-v1',
                  'method-commissioning-scope-v1',
                  'method-historical-commissioning-archive-v1'}
    documents = {key: value for key, value in catalog.items()
                 if key not in protected and value.get('schema_version') in historical}
    if len(documents) < 2:
        return catalog  # Scientific evidence cannot be dropped to fit a limit.
    archive = dict(schema_version='method-historical-commissioning-archive-v1',
                   documents=documents, scientific_approval=False, execution_authority=False)
    return {key: value for key, value in catalog.items() if key not in documents} | {digest(archive): archive}


def require_recovery_capacity(parent, result, *, now):
    """Do not pay for adjudication when even an unchanged recheck is impossible."""
    contract = MethodTaskContract.model_validate(parent.input_contract)
    state = result['state']
    deadline = float(state['deadline'])
    if not math.isfinite(deadline) or parent.started_at is None:
        raise ValueError('Observed original execution deadline required')
    deadline = min(deadline, contract.valid_until.timestamp(),
                   parent.started_at.timestamp() + contract.policy.max_duration_seconds)
    if deadline - now.timestamp() < 1:
        raise RecoveryDeferred('deadline_exhausted')
    if not contract.policy.deadline_only and (contract.policy.max_tool_calls - state['tool_calls'] < 1
            or contract.policy.max_work_units - state['reserved_work'] < contract.policy.tool_work_limit):
        raise RecoveryDeferred('native_recheck_budget_exhausted')


def _index_diagnostic_history(parent, result, catalog, protected, *, legacy=False):
    """Keep each document once; retain the complete reversible envelope table."""
    envelopes = dict(result.get('state_evidence_envelopes', {}))
    from app.services.method_dependency_handoff import _scientific_references
    protected = protected | _scientific_references({
        'proposal': result['state']['proposal'], 'requirements': parent.input_contract['requirements'],
        'evidence_catalog': catalog})
    # Older diagnostic snapshots can contain children removed from the active
    # catalog. Preserve these inside the reversible index, not as current facts.
    embedded = {}
    for key, doc in catalog.items():
        if (key in protected or key in envelopes or not isinstance(doc, dict)
                or set(doc) != {'disposition', 'evidence', 'findings', 'work_units'}
                or not isinstance(doc['evidence'], dict)):
            continue
        if legacy and not doc['evidence'].keys() <= catalog.keys():
            continue
        for ref, child in doc['evidence'].items():
            if digest(child) != ref:
                raise ValueError('Invalid historical diagnostic child')
            if ref not in catalog:
                embedded[ref] = child
        envelopes[key] = doc | {'evidence': sorted(doc['evidence'])}
    index = {}
    for key in sorted((catalog.keys() & envelopes.keys()) - protected):
        original = catalog[key]
        if (original != result['state']['evidence'][key] or digest(original) != key
                or original | {'evidence': sorted(original['evidence'])} != envelopes[key]
                or any(catalog.get(ref, embedded.get(ref)) != doc for ref, doc in original['evidence'].items())):
            raise ValueError('Unresolved diagnostic envelope or source mismatch')
        index[key] = envelopes[key]
    if not index:
        return catalog
    table = dict(schema_version='method-diagnostic-history-index-v1',
                 parent_task_id=str(parent.id), parent_result_digest=result['result_digest'],
                 envelopes=index, scientific_approval=False, execution_authority=False)
    if embedded:
        table['embedded_documents'] = embedded
    return {k:v for k,v in catalog.items() if k not in index} | {digest(table):table}


def _review_sources(parent, result, *, legacy=False):
    catalog = parent.input_contract['evidence_catalog'] | result['review_packet']['evidence']
    return _index_diagnostic_history(parent, result, catalog,
                                     set(parent.input_contract['dependencies'].values()), legacy=legacy)


def review_reading_scope(parent, result, raw):
    """Authorize document coverage, never previous judgments or model charges."""
    from app.contracts.evidence_processing import REVIEW_DELTA, validate_state_progress, plan
    state = result['state']
    prior = parent.input_contract
    validate_state_progress(state, prior)
    progress = state['evidence_processing']
    report = raw['evidence_catalog'][raw['findings_digest']]
    if (state['status'] != 'ready_for_independent_review' or not progress['corrections']
            or raw['proposal'] != state['proposal']
            or any(raw[k] != prior[k] for k in ('base_ref', 'candidate_id', 'candidate_digest',
                                                 'requirements', 'dependencies', 'diagnostic'))
            or report.get('schema_version') not in {'method-review-correction-v1', 'engineering-feedback-v1'}
            or report.get('execution_authority') is not False or report.get('scientific_approval') is not False
            or report.get('parent_task_id') != str(parent.id)
            or report.get('packet_digest') != digest(result['review_packet'])
            or report.get('proposal_digest') != digest(state['proposal'])):
        raise ValueError('Review successor lacks exact parent or proposal custody')
    manifest, _ = plan(raw['evidence_catalog'], {})
    old_edges = progress['manifest']['dependencies']
    reusable = sorted(ref for ref in progress['corrections'][-1]['documents']
                      if ref != raw['findings_digest'] and ref in old_edges
                      and manifest['dependencies'].get(ref) == old_edges[ref]
                      and raw['evidence_catalog'][ref] == state['evidence'][ref])
    return dict(schema_version=REVIEW_DELTA, parent_task_id=str(parent.id),
                parent_result=result['result_digest'], progress_digest=digest(progress),
                findings_digest=raw['findings_digest'], source_commit=raw['base_ref'],
                documents=reusable)


def correction_contract(parent, result, reviews, *, now, adjudication=None):
    contract = MethodTaskContract.model_validate(parent.input_contract)
    state = result['state']
    if state['status'] != 'ready_for_independent_review' or not reviews or all(r.verdict == 'approve' for r in reviews):
        raise ValueError('Independent rejected method required')
    packet = result['review_packet']
    from app.schemas.method_verdict import validate_method_review
    for review in reviews:
        validate_method_review(review, packet, digest)
    recheck = False
    if adjudication is not None:
        from app.schemas.evaluator_routing import MethodAdjudicationReview
        from app.schemas.method_adjudication import validate_adjudication
        decision = MethodAdjudicationReview.model_validate(adjudication['review'])
        validate_adjudication(decision, {'method_review_packet': packet,
            'rejected_reviews': [r.model_dump(mode='json') for r in reviews if r.verdict == 'reject']}, digest)
        if decision.method_adjudication.decision == 'disputed':
            raise RecoveryDeferred('independent_method_dispute_unresolved')
        recheck = decision.method_adjudication.decision == 'recheck'
    # A review-driven successor needs at least one correction and two diagnoses.
    policy = _remaining_policy(contract, state, recheck)
    deadline = float(state['deadline'])
    if not math.isfinite(deadline) or parent.started_at is None:
        raise ValueError('Observed original execution deadline required')
    deadline = min(deadline, contract.valid_until.timestamp(),
                   parent.started_at.timestamp() + contract.policy.max_duration_seconds)
    remaining = int(deadline - now.timestamp())
    if remaining < 1:
        raise RecoveryDeferred('deadline_exhausted')
    policy['max_duration_seconds'] = min(policy['max_duration_seconds'], remaining)
    return _review_packet_contract(parent, result, reviews, contract, policy, deadline, recheck, adjudication)


def _remaining_policy(contract, state, recheck=False):
    policy = contract.policy.model_dump()
    if contract.policy.deadline_only:
        return policy
    for name, used in (('max_repairs', 'repairs'), ('max_model_calls', 'model_calls'),
                      ('max_tool_calls', 'tool_calls'), ('max_work_units', 'reserved_work')):
        policy[name] -= state[used]
    tools_needed = 1 if recheck else 2
    if ((not recheck and (policy['max_repairs'] < 1 or policy['max_model_calls'] < 1))
            or policy['max_tool_calls'] < tools_needed
            or policy['max_work_units'] < tools_needed * policy['tool_work_limit']):
        raise RecoveryDeferred('repair_or_model_budget_exhausted')
    return policy


def prepare_deadline_request(parent, result, reviews, *, mandate_id, mandate_digest, valid_until, legacy=False):
    """Prepare a new commissioning request only. Never renew an existing task."""
    contract = MethodTaskContract.model_validate(parent.input_contract)
    from app.schemas.method_verdict import validate_method_review
    if (result['state']['status'] != 'ready_for_independent_review'
            or not any(r.verdict == 'reject' for r in reviews)
            or not result['state']['evidence_processing']['corrections']):
        raise ValueError('Reviewed staged correction required')
    for review in reviews:
        validate_method_review(review, result['review_packet'], digest)
    policy = contract.policy.model_dump() | dict(deadline_only=True, max_repairs=None,
        max_model_calls=None, max_tool_calls=None, max_work_units=None, max_duration_seconds=7200)
    contract = MethodTaskContract.model_validate(contract.model_dump(mode='json') | dict(
        mandate_id=mandate_id, mandate_digest=mandate_digest, valid_until=valid_until, policy=policy))
    return _review_packet_contract(parent, result, reviews, contract, policy,
                                   contract.valid_until.timestamp(), False, None, legacy=legacy)


def _review_packet_contract(parent, result, reviews, contract, policy, deadline, recheck, adjudication, *, legacy=False, feedback=None):
    state, packet = result['state'], result['review_packet']
    rejected = [review.model_dump(mode='json') for review in reviews if review.verdict == 'reject']
    if sum(len(review['method_verdict']['findings']) for review in rejected) > 32:
        raise RecoveryDeferred('review_finding_count_exceeds_contract')
    report = dict(schema_version='method-review-recheck-v1' if recheck else 'method-review-correction-v1', parent_task_id=str(parent.id),
                  packet_digest=digest(packet), proposal_digest=digest(state['proposal']),
                  reviews=rejected, scientific_approval=False, execution_authority=False)
    if feedback is not None:
        report.update(schema_version='engineering-feedback-v1', feedback=feedback)
    protected = set(contract.dependencies.values()) | set(
        state['proposal']['method'].get('meaningful_effect', {}).get('evidence_digests', []))
    if state['proposal']['method'].get('schema_version') == 'design-adequacy-contract-v2':
        protected.update(node['evidence_digest'] for node in
            state['proposal']['method']['assurance'].get('definitions', [])
            if isinstance(node, dict) and isinstance(node.get('evidence_digest'), str))
    catalog = contract.evidence_catalog | packet['evidence']
    incremental = (not recheck and adjudication is None
                   and contract.policy.evidence_processing == 'staged'
                   and state.get('evidence_processing', {}).get('corrections'))
    if incremental:
        catalog = _review_sources(parent, result, legacy=legacy)
    else:
        catalog = {key: value for key, value in catalog.items()
                   if key in protected or value.get('schema_version') != 'method-review-correction-v1'}
    if adjudication is not None:
        # The prior packet remains in the adjudication receipt, not as a second
        # current native diagnosis of the same proposal in a recheck packet.
        catalog = {k: v for k, v in catalog.items() if k in protected or not (
            v.get('schema_version') == 'native-diagnostic-receipt-v1'
            and v.get('subject_digest') == digest(state['proposal']))}
        retained = deepcopy(adjudication)
        if 'prior_packet' in retained:
            if retained['prior_packet'] != packet:
                raise ValueError('Adjudication prior packet custody mismatch')
            retained.pop('prior_packet')
            retained['prior_packet_reference'] = {
                'parent_task_id': str(parent.id),
                'parent_result_digest': result['result_digest'],
                'packet_digest': digest(packet),
                'location': 'review_packet',
                'receipt_digest': digest(adjudication),
            }
        catalog[digest(retained)] = retained
    catalog[digest(report)] = report
    if not incremental:
        catalog = compact_historical_catalog(catalog, protected=protected)
    # A new review report changes the reading scope; the prior carry belongs
    # only to the original storage-recovery task.
    raw = contract.model_dump(mode='json', exclude={'reading_carry'}) | dict(
        proposal=deepcopy(state['proposal']), policy=policy, findings_digest=digest(report),
        evidence_catalog=catalog, valid_until=datetime.fromtimestamp(deadline, timezone.utc).isoformat())
    if incremental:
        from app.contracts.evidence_processing import plan, reading_units, pending_pages
        carry = review_reading_scope(parent, result, raw)
        raw['reading_carry'] = carry
        _, units = plan(catalog, {})
        pending = reading_units(units, carry, dict(source_commit=raw['base_ref'],
                                                   findings_digest=raw['findings_digest']))
        if not contract.policy.deadline_only and len(pending_pages(pending, [], {})) + 1 > policy['max_model_calls']:
            raise RecoveryDeferred('review_reading_call_budget_exhausted')
    try:
        return MethodTaskContract.model_validate(raw).model_dump(mode='json')
    except ValueError as exc:
        from app.contracts.evidence_processing import encoded
        from app.contracts.method_evidence import CATALOG_BYTES
        from app.contracts.method_result_transport import EXPANDED_LIMIT
        for name, value, limit in [('catalog', catalog, CATALOG_BYTES), ('contract', raw, EXPANDED_LIMIT)]:
            size = len(encoded(value))
            if size > limit:
                raise RecoveryDeferred(f'review_{name}_bytes_exceeded:{size}/{limit}') from exc
        raise RecoveryDeferred('review_correction_contract_invalid') from exc


def recorded_successor(db, campaign, parent):
    event = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type == 'method_correction_created',
        AlphaCampaignEvent.payload['parent_task_id'].astext == str(parent.id)))
    if event is None:
        return None
    successor = db.get(Task, event.payload['task_id'])
    if (successor is None or successor.parent_task_id != parent.id
            or successor.task_type != 'alpha_method_design'
            or successor.input_contract != event.payload['contract']
            or digest(successor.input_contract) != event.payload['contract_digest']):
        raise ValueError('Method correction lineage changed')
    return successor


def diagnostic_correction_contract(parent, result, *, now):
    from app.contracts.native_design_shape import defects, SHAPE
    contract = MethodTaskContract.model_validate(parent.input_contract)
    state = result['state']
    invalid = defects(state['proposal']['method'])
    if state['status'] != 'blocked' or state.get('reason') != 'invalid_stage_result' or not invalid:
        raise ValueError('Only a reproducible wire-shape defect permits diagnostic recovery')
    if not set(invalid) <= set(contract.policy.allowed_method_fields):
        raise RecoveryDeferred('shape_defect_outside_approved_repair_scope')
    require_recovery_capacity(parent, result, now=now)
    policy = _remaining_policy(contract, state)
    deadline = min(float(state['deadline']), contract.valid_until.timestamp(),
                   parent.started_at.timestamp() + contract.policy.max_duration_seconds)
    policy['max_duration_seconds'] = int(deadline - now.timestamp())
    report = dict(schema_version='method-shape-recovery-v1', parent_task_id=str(parent.id),
                  result_digest=result['result_digest'], defects=invalid, required_shape=SHAPE,
                  scientific_approval=False, execution_authority=False)
    catalog = dict(contract.evidence_catalog)
    catalog[digest(report)] = report
    try:
        return MethodTaskContract.model_validate(contract.model_dump(mode='json', exclude={'reading_carry'}) | dict(
            proposal=deepcopy(state['proposal']), policy=policy, evidence_catalog=catalog,
            findings_digest=digest(report), valid_until=datetime.fromtimestamp(deadline, timezone.utc).isoformat()
        )).model_dump(mode='json')
    except ValueError as exc:
        raise RecoveryDeferred('context_requires_compaction') from exc


def materialize_correction(db, campaign, parent, result, reviews, *, adjudication=None,
                           diagnostic_recovery=False, engineering=None):
    from app.services.alpha_campaign import _append_event
    from app.services.alpha_method_tasks import require_current_method_authority
    # Serialize the receipt lookup and task creation even outside reconciliation.
    db.execute(select(AlphaCampaign.id).where(AlphaCampaign.id == campaign.id).with_for_update())
    require_current_method_authority(db, parent)
    existing = recorded_successor(db, campaign, parent)
    if existing is not None:
        return existing
    if engineering is not None:
        from app.services.engineering_feedback import feedback_contract
        raw = feedback_contract(db, campaign, parent, result, engineering, datetime.now(timezone.utc))
    else:
        raw = (diagnostic_correction_contract(parent, result, now=datetime.now(timezone.utc))
               if diagnostic_recovery else correction_contract(parent, result, reviews,
                    now=datetime.now(timezone.utc), adjudication=adjudication))
    task = build_task(TaskCreate(
        task_number='AMC-' + digest({'parent': str(parent.id), 'reviews': [r.model_dump(mode='json') for r in reviews]})[:40],
        project='bulletproof_bt', task_type='alpha_method_design',
        title='Correct native method shape' if diagnostic_recovery else 'Correct independently reviewed method findings',
        objective='Repair only approved method fields within remaining original budgets; obtain fresh independent review.',
        parent_task_id=parent.id, created_by='alpha-campaign-director', risk_level=0,
        max_attempts=1, input_contract=raw, required_capabilities=['alpha-method-design'],
        allowed_machines=['vm1-developer'], expected_outputs=['method episode state', 'exact review packet or deferral'],
        acceptance_criteria=['Frozen scientific identity', 'No budget or deadline reset', 'No self approval'],
        approval_policy={'kind': 'bounded_method_correction', 'campaign_digest': campaign.campaign_digest,
                         'mandate_digest': raw['mandate_digest']}))
    persist_new_task(db, task)
    db.flush()
    _append_event(db, campaign, 'method_correction_created', 'alpha-campaign-director',
                  {'parent_task_id': str(parent.id), 'task_id': str(task.id), 'contract': raw,
                   'contract_digest': digest(raw), 'result_digest': result['result_digest'],
                   'reviews_digest': digest([r.model_dump(mode='json') for r in reviews]),
                   'execution_authority': False})
    return task


def authorized_successor(db, campaign, task):
    """Follow only recorded server-created successors back to the frozen request."""
    seen = set()
    timed = task.input_contract.get('policy', {}).get('deadline_only') is True
    while True:
        if task.id in seen or (not timed and len(seen) > 4):
            return False
        seen.add(task.id)
        expected = (campaign.specification.get('method_design_requests') or {}).get(
            str(task.input_contract.get('candidate_id')))
        if task.input_contract == expected:
            return True
        parent = db.get(Task, task.parent_task_id)
        if parent is None or parent.task_type != 'alpha_method_design':
            return False
        try:
            successor = recorded_successor(db, campaign, parent)
        except (KeyError, TypeError, ValueError):
            return False
        if successor is None or successor.id != task.id:
            return False
        task = parent
