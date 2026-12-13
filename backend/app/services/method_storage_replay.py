"""Operations-only replay of a charged definition edit, never a new authorization."""
from copy import deepcopy
from datetime import datetime, timezone

from app.contracts.evidence_processing import digest, pending_pages, plan, reading_units
from app.contracts.method_definition_replay import apply_definition_edits
from app.contracts.scientific_definitions import definition_artifact
from app.schemas.method_task import MethodTaskContract


def replay_contract(parent, result, retained, *, now, mandate_id, mandate_digest, valid_until):
    from .alpha_method_recovery import _index_diagnostic_history
    from .method_dependency_handoff import require_dependency_closure
    state = result['state']
    prior = parent.input_contract
    policy = prior['policy']
    event = state['events'][-1]
    op = digest([state['binding'], len(state['events']) - 1, 'propose', digest(state['proposal'])])
    if (not policy.get('deadline_only') or prior['diagnostic'] != 'requirements_feasibility_v1'
            or state['status'] != 'deferred' or state.get('reason') != 'evidence_capacity'
            or state['repairs'] or state['proposal'] != prior['proposal']
            or state['binding']['task_id'] != str(parent.id)
            or event.get('stage') != 'propose' or event.get('status') != 'await_capacity'
            or not event.get('boundary', '').startswith('compact_result bytes=')
            or event.get('operation') != op or retained['operation'] != op
            or digest(state) != retained['checkpoint'] or state['model_calls'] < 1):
        raise ValueError('Unverified storage replay checkpoint')
    deadline = min(state['deadline'], datetime.fromisoformat(prior['valid_until']).timestamp(),
                   parent.started_at.timestamp() + policy['max_duration_seconds'])
    if (not now.timestamp() < valid_until.timestamp() <= deadline
            or str(mandate_id) == str(prior['mandate_id']) or mandate_digest == prior['mandate_digest']):
        raise ValueError('Storage replay requires distinct authority within original deadline')
    progress = state['evidence_processing']
    docs = {k: state['evidence'][k] for k in progress['documents']}
    binding = progress['binding']
    _, units = plan(docs, binding)
    if pending_pages(reading_units(units, prior['reading_carry'], binding), progress['receipts'], binding):
        raise ValueError('Storage replay lacks complete reading coverage')
    response = retained['output']
    edit = response['correction']
    if (response['action'] != 'correct' or response['inspection'] is not None
            or response['escalation'] is not None or any(v is not None for v in edit['changes'].values())
            or not edit['rationale'] or set(edit['addressed_findings']) != {digest(f) for f in state['findings']}):
        raise ValueError('Only targeted corrections addressing the original findings can be replayed')
    proposal = deepcopy(state['proposal'])
    changes, receipt = apply_definition_edits(proposal['method'], policy['allowed_method_fields'],
                                               edit['definition_edits'])
    proposal['method'].update(changes)
    if not changes or digest(proposal) in state['seen_proposals']:
        raise ValueError('Repeated correction')
    report = dict(schema_version='method-storage-replay-v1', parent_task_id=str(parent.id),
        parent_result=result['result_digest'], prior_findings=prior['findings_digest'],
        proposal_digest=digest(proposal), operation=op, checkpoint=digest(state),
        output_digest=digest(response), prompt_digest=retained['prompt_digest'],
        receipt_digest=digest(receipt), retained_digest=digest(retained), rationale=edit['rationale'],
        addressed_findings=edit['addressed_findings'], scientific_approval=False, execution_authority=False)
    catalog = _index_diagnostic_history(parent, result, dict(state['evidence']),
        set(prior['dependencies'].values()) | {prior['findings_digest']})
    for doc in (report, receipt, retained, definition_artifact(proposal['method'])):
        catalog[digest(doc)] = doc
    raw = dict(prior, proposal=proposal, evidence_catalog=catalog, findings_digest=digest(report),
               mandate_id=mandate_id, mandate_digest=mandate_digest, valid_until=valid_until)
    raw.pop('reading_carry', None)
    require_dependency_closure(raw)
    return MethodTaskContract.model_validate(raw).model_dump(mode='json')


def verify_storage_replay(db, raw, report):
    from uuid import UUID
    from .alpha_method_tasks import AlphaResearchMandate, Task, verified_method_result
    parent = db.get(Task, UUID(report['parent_task_id']))
    mandate = db.get(AlphaResearchMandate, UUID(raw['mandate_id']))
    now = datetime.now(timezone.utc)
    until = datetime.fromisoformat(raw['valid_until'])
    retained = raw['evidence_catalog'].get(report['retained_digest'])
    if (not parent or parent.task_type != 'alpha_method_design' or not mandate
            or mandate.status != 'active' or mandate.mandate_digest != raw['mandate_digest']
            or not mandate.valid_from <= now < until <= mandate.valid_until
            or mandate.specification.get('deadline_recovery_parent') != str(parent.id)
            or not retained or mandate.specification.get('storage_replay_digest') != digest(retained)):
        raise ValueError('Missing exact storage replay authority')
    expected = replay_contract(parent, verified_method_result(parent), retained, now=now,
        mandate_id=raw['mandate_id'], mandate_digest=raw['mandate_digest'], valid_until=until)
    if digest(expected) != digest(raw):
        raise ValueError('Storage replay differs from retained correction')
