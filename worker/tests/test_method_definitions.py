from copy import deepcopy

import pytest

from swarm_worker.engineering_episode import EpisodeIntegrityError
from swarm_worker.method_definitions import definition_catalog, apply_definition_edits


METHOD = {'estimator': 'Covariance uses training rows.\n\nRetain first pair; next anchor >=24h after last.',
          'uncertainty': 'Use held-out simultaneous intervals.', 'calibration': {'seed': 1}}
FIELDS = ['estimator', 'uncertainty']


def request(method=METHOD):
    catalog = definition_catalog(method, FIELDS)
    first, *others = catalog['definitions']
    return {'base_digest': catalog['proposal_method_digest'], 'edits': [{
        'id': first['id'], 'expected_digest': first['digest'],
        'text': 'Covariance uses ordered training rows with ddof=0.'}],
        'rechecked_dependencies': [x['id'] for x in others]}


def test_targeted_covariance_repair_preserves_support_definition_and_other_fields():
    original = deepcopy(METHOD)
    changes, receipt = apply_definition_edits(METHOD, FIELDS, request())
    assert changes == {'estimator': 'Covariance uses ordered training rows with ddof=0.\n\n'
                       'Retain first pair; next anchor >=24h after last.'}
    assert METHOD == original
    assert receipt['scientific_approval'] is False
    assert receipt['execution_authority'] is False


@pytest.mark.parametrize('defect', ['base', 'digest', 'unknown', 'duplicate', 'delete',
                                   'dependency', 'fake_dependency', 'scope'])
def test_fail_closed(defect):
    data = request()
    fields = FIELDS
    if defect == 'base': data['base_digest'] = '0'*64
    if defect == 'digest': data['edits'][0]['expected_digest'] = '0'*64
    if defect == 'unknown': data['edits'][0]['id'] = '0'*64
    if defect == 'duplicate': data['edits'] *= 2
    if defect == 'delete': data['edits'][0]['text'] = ' '
    if defect == 'dependency': data['rechecked_dependencies'].pop()
    if defect == 'fake_dependency': data['rechecked_dependencies'].append('0'*64)
    if defect == 'scope': fields = ['uncertainty']
    with pytest.raises(EpisodeIntegrityError):
        apply_definition_edits(METHOD, fields, data)


def test_whitespace_and_identical_blocks_have_distinct_addresses():
    method = {'estimator': 'Same\n \nSame\n\nTail'}
    catalog = definition_catalog(method, ['estimator'])
    assert len({x['id'] for x in catalog['definitions']}) == 3
    first, *others = catalog['definitions']
    changes, _ = apply_definition_edits(method, ['estimator'], {
        'base_digest': catalog['proposal_method_digest'],
        'edits': [{'id': first['id'], 'expected_digest': first['digest'], 'text': 'Changed'}],
        'rechecked_dependencies': [x['id'] for x in others]})
    assert changes['estimator'] == 'Changed\n \nSame\n\nTail'


def test_read_only_prose_is_a_dependency_not_an_edit_permission():
    catalog = definition_catalog(METHOD, ['estimator'])
    readonly = next(x for x in catalog['definitions'] if x['field'] == 'uncertainty')
    assert readonly['editable'] is False
    data = request()
    changes, _ = apply_definition_edits(METHOD, ['estimator'], data)
    assert 'uncertainty' not in changes
    data['edits'] = [{'id': readonly['id'], 'expected_digest': readonly['digest'], 'text': 'Altered'}]
    with pytest.raises(EpisodeIntegrityError, match='outside allowed'):
        apply_definition_edits(METHOD, ['estimator'], data)


def test_large_definition_uses_bounded_edit_units_without_content_loss():
    from swarm_worker.method_definitions import definition_parts
    text = ('Equation and justification; ' * 1800) + '\n \nFinal obligation.'
    method = {'estimator': text, 'target': 'Protected target'}
    assert ''.join(definition_parts(text)) == text
    catalog = definition_catalog(method, ['estimator'])
    assert all(len(item['text']) <= 8192 for item in catalog['definitions'])
    selected = catalog['definitions'][1]
    replacement = 'Explicit replacement retaining the scientific obligation.'
    changes, receipt = apply_definition_edits(method, ['estimator'], {
        'base_digest': catalog['proposal_method_digest'],
        'edits': [{'id': selected['id'], 'expected_digest': selected['digest'], 'text': replacement}],
        'rechecked_dependencies': [item['id'] for item in catalog['definitions'] if item is not selected]})
    parts = definition_parts(text)
    parts[selected['index']] = replacement
    assert changes == {'estimator': ''.join(parts)}
    assert method['estimator'] == text
    assert receipt['scientific_approval'] is False
