import json
import subprocess
import sys

import pytest

from swarm_worker import method_draft_check as checker
from swarm_worker.method_definitions import definition_catalog, apply_definition_edits
from swarm_worker.engineering_episode import EpisodeIntegrityError


def reconstruction_request(length=2100):
    method = {'estimator': 'Old covariance.\n\n' + 'd'*2000,
              'control': 'Frozen control definition.'}
    catalog = definition_catalog(method, ['estimator'])
    first, *others = catalog['definitions']
    request = {'base_digest': catalog['proposal_method_digest'], 'edits': [{
        'id': first['id'], 'expected_digest': first['digest'], 'text': 'n'*length}],
        'rechecked_dependencies': [x['id'] for x in others]}
    return dict(schema_version='definition-reconstruction-request-v1', method=method,
                allowed_method_fields=['estimator'], definition_edits=request)


@pytest.mark.parametrize('length', [1997, 1998, 1999, 2100])
def test_reconstructed_field_includes_untouched_definitions_and_separators(length):
    value = reconstruction_request(length)
    before = json.dumps(value)
    report = checker.inspect_draft(before.encode())
    assert json.dumps(value) == before
    assert report['schema_version'] == 'definition-reconstruction-check-v1'
    assert report['fields'][0]['characters'] == length+2002
    assert report['fields'][0]['remaining'] == 4000-length-2002
    assert report['text_limits_satisfied'] == (length <= 1998)
    assert report['scientific_approval'] is report['execution_authority'] is False
    assert 'successor_method_digest' not in report
    if length > 1998:
        with pytest.raises(EpisodeIntegrityError, match='Native field limit'):
            apply_definition_edits(value['method'], value['allowed_method_fields'], value['definition_edits'])
    else:
        changes, _ = apply_definition_edits(value['method'], value['allowed_method_fields'], value['definition_edits'])
        assert len(changes['estimator']) == report['fields'][0]['characters']


@pytest.mark.parametrize('defect', ['base', 'dependency', 'duplicate', 'scope', 'delete'])
def test_reconstruction_and_application_reject_same_invalid_edits(defect):
    value = reconstruction_request(10)
    request = value['definition_edits']
    if defect == 'base': request['base_digest'] = '0'*64
    elif defect == 'dependency': request['rechecked_dependencies'].pop()
    elif defect == 'duplicate': request['edits'] *= 2
    elif defect == 'scope': value['allowed_method_fields'] = []
    elif defect == 'delete': request['edits'][0]['text'] = ''
    with pytest.raises(ValueError):
        checker.inspect_draft(json.dumps(value).encode())
    with pytest.raises(EpisodeIntegrityError):
        apply_definition_edits(value['method'], value['allowed_method_fields'], request)


def test_reconstruction_cli_exits_nonzero_for_combined_overflow():
    value = reconstruction_request()
    assert all(len(x['text']) < 4000 for x in value['definition_edits']['edits'])
    result = subprocess.run([sys.executable, checker.__file__],
        input=json.dumps(value), text=True, capture_output=True)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report['fields'][0]['characters'] == 4102
    assert not report['text_limits_satisfied']


@pytest.mark.parametrize('length', [3999, 4000, 4001])
def test_exact_text_budget_and_endings_without_scientific_claim(length):
    value = 'x' * (length-3) + 'end'
    report = checker.inspect_draft(json.dumps({'correction': {'changes': {'field': value}}}).encode())
    field = report['fields'][0]
    assert field['path'] == ['correction', 'changes', 'field']
    assert field['characters'] == length
    assert field['remaining'] == 4000-length
    assert field['ending'] == value[-120:]
    assert field['at_limit'] is (length == 4000)
    assert report['text_limits_satisfied'] is (length <= 4000)
    assert report['scientific_approval'] is report['execution_authority'] is False


@pytest.mark.parametrize('raw', [b'{"a":1,"a":2}', b'{"a":NaN}', b'[]',
                                b'x' * (checker.MAX_BYTES+1), b'{bad'])
def test_invalid_or_oversized_input_rejected(raw):
    with pytest.raises(ValueError):
        checker.inspect_draft(raw)


def test_checker_does_not_execute_input(tmp_path):
    target = tmp_path/'must-not-exist'
    value = f'__import__("pathlib").Path({str(target)!r}).touch()'
    result = subprocess.run([sys.executable, checker.__file__],
        input=json.dumps({'field': value}), text=True, capture_output=True, check=True)
    assert not target.exists()
    assert json.loads(result.stdout)['fields'][0]['ending'] == value[-120:]


def test_cli_rejects_overlength_text():
    result = subprocess.run([sys.executable, checker.__file__],
        input=json.dumps({'field': 'x'*4001}), text=True, capture_output=True)
    assert result.returncode == 1
    assert not json.loads(result.stdout)['text_limits_satisfied']
