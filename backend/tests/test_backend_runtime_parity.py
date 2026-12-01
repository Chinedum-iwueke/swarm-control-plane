import importlib.util
from pathlib import Path
import subprocess

import pytest

spec = importlib.util.spec_from_file_location('runtime_parity',
    Path(__file__).resolve().parents[2] / 'scripts/check_backend_runtime_parity.py')
parity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parity)


@pytest.mark.parametrize('image,status,ready,error', [
    ('sha256:new', 'running', True, None),
    ('sha256:old', 'running', False, 'image_mismatch'),
    ('sha256:new', 'exited', False, 'not_running'),
])
def test_runtime_parity_checks_immutable_image_and_running_state(image, status, ready, error):
    def inspect(name):
        return {'container': name, 'image': 'sha256:new' if name == 'api' else image,
                'status': 'running' if name == 'api' else status}
    result = parity.check('api', ['director'], inspect)
    assert result['ready'] is ready
    assert [entry['error'] for entry in result['errors']] == ([error] if error else [])


@pytest.mark.parametrize('missing', ['api', 'director'])
def test_inspection_failure_fails_closed_without_echoing_environment(missing):
    def inspect(name):
        if name == missing:
            raise subprocess.CalledProcessError(1, 'docker', stderr='sensitive details')
        return {'container': name, 'image': 'sha256:new', 'status': 'running'}
    result = parity.check('api', ['director'], inspect)
    assert not result['ready']
    assert 'sensitive details' not in str(result)
