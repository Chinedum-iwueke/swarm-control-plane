import json
import subprocess
import sys

import pytest

from swarm_worker import method_draft_check as checker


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
