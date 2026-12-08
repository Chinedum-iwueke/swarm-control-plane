from copy import deepcopy
import pytest
from swarm_worker.design_choice_revision import prepare_revision, validate_revision
from swarm_worker.design_decisions import bind_decisions


def fixture():
    method = {'estimator': 'Initial explicit estimator', 'target_equation': 'Frozen target'}
    record = bind_decisions({'scientific_specification': method}, [{
        'paths': ['scientific_specification.estimator', 'scientific_specification.target_equation'],
        'classification': 'proposed_design_choice', 'justification': 'Prospective scientific rationale, subject to review.',
        'alternatives': ['Alternative estimator with different tradeoffs'], 'evidence_digests': [],
        'limitations': 'No empirical observation or scientific acceptance is claimed.'}], [])
    contract = dict(mandate_digest='a'*64, base_ref='b'*40, candidate_digest='c'*64,
        proposal={'method': method, 'scientific_identity': {'question': 'Frozen question'},
                  'support_minima': {'events': 40}},
        evidence_catalog={}, dependencies={}, requirements={}, policy={'allowed_method_fields': ['estimator']})
    return prepare_revision(contract, record, ['estimator'])


def test_permission_is_bound_and_corrections_do_not_grant_acceptance():
    value = fixture()
    before = deepcopy(value)
    permission = validate_revision(value)
    assert permission['scientific_approval'] is permission['execution_authority'] is False
    value['proposal']['method']['estimator'] = 'Revised estimator requiring fresh review'
    assert validate_revision(value) == permission
    assert before['proposal']['method']['estimator'] != value['proposal']['method']['estimator']


@pytest.mark.parametrize('defect', ['question', 'minima', 'target', 'mandate', 'source', 'review', 'provenance', 'scope'])
def test_revision_cannot_cross_scientific_or_authority_boundary(defect):
    value = fixture()
    if defect == 'question': value['proposal']['scientific_identity']['question'] = 'Changed'
    if defect == 'minima': value['proposal']['support_minima']['events'] = 1
    if defect == 'target': value['proposal']['method']['target_equation'] = 'Changed'
    if defect == 'mandate': value['mandate_digest'] = 'd'*64
    if defect == 'source': value['base_ref'] = 'd'*40
    if defect == 'review': value['requirements'].clear()
    if defect == 'provenance': value['evidence_catalog'].pop(next(iter(value['evidence_catalog'])))
    if defect == 'scope': value['policy']['allowed_method_fields'].append('target_equation')
    with pytest.raises(ValueError):
        validate_revision(value)
