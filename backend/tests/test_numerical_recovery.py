from types import SimpleNamespace

import pytest

from app.contracts import numerical_gate as gate
from app.contracts.evidence_processing import digest
from app.services.numerical_recovery import failed_check


@pytest.mark.parametrize('mutation', ['none', 'receipt', 'source', 'resolved', 'edited', 'issue', 'identity'])
def test_only_bound_unedited_numerical_deferral_can_enter_investigation(mutation):
    source = 'a' * 40
    proposal = {'method': {'estimator': 'X=I_2 then Q=I_2 bitwise'}}
    spec = gate.obligations(proposal)
    assert spec['identity_qr'] == [2]
    row = dict(dimension=2, q_bytes_equal=False, r_bytes_equal=True, solutions_equal=True,
               q_sha256='b'*64, r_sha256=gate.identity_digest(2))
    observation = dict(binding={'source_commit': source}, identity_qr=[row])
    check = dict(schema_version=gate.VERSION, source_commit=source, proposal_digest=digest(proposal),
                 obligations=spec, observation=observation, scientific_approval=False, execution_authority=False,
                 issues=gate.assess(spec, {}, observation, digest))
    parent = SimpleNamespace(id='t', input_contract=dict(base_ref=source, proposal=proposal, evidence_catalog={},
        requirements={gate.KEY: gate.RULE}, policy={'investigation_tools': ['inspect_numerical_runtime']}))
    if mutation == 'source':
        check['source_commit'] = 'c'*40
    if mutation == 'issue':
        check['issues'] = ['unsubstantiated']
    if mutation == 'resolved':
        row.update(q_bytes_equal=True, q_sha256=gate.identity_digest(2))
        check['issues'] = []
    ref = digest(check)
    state = dict(status='deferred', reason='await_authority_or_capacity', proposal=proposal,
        repairs=0, model_calls=0, binding={'task_id': 't'}, evidence={ref: check},
        findings=[dict(requirement_ref=gate.KEY, evidence_digest=ref)])
    if mutation == 'receipt':
        check['issues'].append('modified')
    if mutation == 'edited':
        state['proposal'] = {}
    if mutation == 'identity':
        state['binding']['task_id'] = 'other'
    if mutation == 'none':
        assert failed_check(parent, dict(state=state)) == check
    else:
        with pytest.raises(ValueError):
            failed_check(parent, dict(state=state))
