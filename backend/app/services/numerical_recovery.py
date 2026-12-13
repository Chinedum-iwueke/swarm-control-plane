"""Deadline-only investigation of a verified pre-review numerical deferral."""
from datetime import datetime, timezone
from uuid import UUID

from app.contracts import numerical_gate as gate
from app.contracts.evidence_processing import digest
from app.schemas.method_task import MethodTaskContract


VERSION = 'numerical-investigation-parent-v1'


def failed_check(parent, result):
    prior = parent.input_contract
    state = result['state']
    refs = [f['evidence_digest'] for f in state['findings'] if f['requirement_ref'] == gate.KEY]
    if (len(refs) != 1 or state['status'] != 'deferred'
            or state['reason'] != 'await_authority_or_capacity'
            or state['binding']['task_id'] != str(parent.id)
            or state['proposal'] != prior['proposal'] or state['repairs'] or state['model_calls']
            or prior['requirements'].get(gate.KEY) != gate.RULE
            or 'inspect_numerical_runtime' not in prior['policy']['investigation_tools']):
        raise ValueError('Expected an unedited numerical preflight deferral')
    check = state['evidence'].get(refs[0], {})
    spec = gate.obligations(prior['proposal'])
    if (digest(check) != refs[0] or check.get('schema_version') != gate.VERSION
            or check.get('source_commit') != prior['base_ref']
            or check.get('proposal_digest') != digest(prior['proposal'])
            or check.get('obligations') != spec or not check.get('issues')
            or check.get('execution_authority') is not False or check.get('scientific_approval') is not False
            or check['observation'].get('binding', {}).get('source_commit') != prior['base_ref']
            or gate.assess(spec, prior['evidence_catalog'], check['observation'], digest) != check['issues']):
        raise ValueError('Numerical discrepancy is not reproducible from the signed evidence')
    return check


def prepare(parent, result, mandate, until):
    prior = parent.input_contract
    check = failed_check(parent, result)
    if (mandate.status != 'active' or mandate.specification.get('deadline_recovery_parent') != str(parent.id)
            or mandate.specification.get('storage_replay_digest')
            or str(mandate.id) == str(prior['mandate_id'])
            or not mandate.valid_from <= datetime.now(timezone.utc) < until <= mandate.valid_until):
        raise ValueError('Distinct active numerical recovery authority required')
    # Historical checks cannot count as the fresh native observation.
    report = dict(schema_version=VERSION, parent_task_id=str(parent.id), result_digest=result['result_digest'],
                  previous_findings_digest=prior['findings_digest'], historical_check=check,
                  scientific_approval=False, execution_authority=False)
    policy = dict(prior['policy'], deadline_only=True, evidence_processing='staged',
                  max_model_calls=None, max_repairs=None, max_tool_calls=None, max_work_units=None)
    raw = dict(prior, policy=policy, findings_digest=digest(report),
               evidence_catalog={**prior['evidence_catalog'], digest(report): report},
               mandate_id=str(mandate.id), mandate_digest=mandate.mandate_digest, valid_until=until)
    raw.pop('reading_carry', None)
    return MethodTaskContract.model_validate(raw).model_dump(mode='json')


def verify(db, raw, report):
    from .alpha_method_tasks import AlphaResearchMandate, Task, verified_method_result
    parent = db.get(Task, UUID(report['parent_task_id']))
    mandate = db.get(AlphaResearchMandate, UUID(raw['mandate_id']))
    if (not parent or parent.task_type != 'alpha_method_design' or parent.status != 'succeeded'
            or not mandate or digest(raw) != digest(prepare(parent, verified_method_result(parent),
                                                          mandate, datetime.fromisoformat(raw['valid_until'])))):
        raise ValueError('Numerical recovery differs from verified deferral')
