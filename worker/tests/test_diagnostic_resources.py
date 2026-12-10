import copy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from swarm_worker import diagnostic_resources as resources
from swarm_worker.engineering_episode import canonical_digest as digest
from swarm_worker.native_diagnostic_client import NativeDiagnosticClient, referenced_catalog


def chain(count):
    catalog = {}
    ref = None
    for i in range(count):
        document = {'index': i, 'parent': ref}
        ref = digest(document)
        catalog[ref] = document
    return {'reference': ref}, catalog


@pytest.mark.parametrize('count', [19, 300, 1024])
def test_complete_dependency_closure_is_preserved(count):
    request, catalog = chain(count)
    before = copy.deepcopy(catalog)
    selected = referenced_catalog(request, catalog)
    report = resources.validate_resources(request, selected)
    assert selected == catalog == before
    assert report['measurements']['documents'] == count
    assert report['evidence_catalog_digest'] == digest(catalog)


@pytest.mark.parametrize('boundary', ['count', 'document', 'envelope'])
def test_overflow_preserves_input_and_explicitly_defers(boundary):
    request, catalog = chain(1025 if boundary == 'count' else 1)
    if boundary == 'document':
        document = {'text': 'x' * resources.CONTRACT['max_document_bytes']}
        catalog = {digest(document): document}
    if boundary == 'envelope':
        request['text'] = 'x' * resources.CONTRACT['max_envelope_bytes']
    before = copy.deepcopy((request, catalog))
    with pytest.raises(resources.DiagnosticCapacityError, match='preserve complete evidence'):
        resources.validate_resources(request, catalog)
    assert (request, catalog) == before


def test_capacity_does_not_hide_corrupt_custody():
    request, catalog = chain(19)
    catalog[next(iter(catalog))]['changed'] = True
    with pytest.raises(ValueError, match='digest mismatch'):
        resources.validate_resources(request, catalog)


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.PIPE).decode().strip()


def test_pinned_manifest_parity_legacy_and_unknown_versions(tmp_path):
    git(tmp_path, 'init')
    git(tmp_path, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
        'commit', '--allow-empty', '-m', 'legacy')
    legacy = git(tmp_path, 'rev-parse', 'HEAD')
    old = NativeDiagnosticClient(tmp_path, Path(sys.executable), legacy)
    assert old.resource_contract()['max_documents'] == 16
    path = tmp_path/'src/bt/governance/diagnostic_resources.py'
    path.parent.mkdir(parents=True)
    path.write_bytes(Path(resources.__file__).read_bytes())
    git(tmp_path, 'add', '.')
    git(tmp_path, '-c', 'user.name=Test', '-c', 'user.email=test@example.test', 'commit', '-m', 'contract')
    source = git(tmp_path, 'rev-parse', 'HEAD')
    path.write_text('dirty working tree must not change the pinned contract')
    assert NativeDiagnosticClient(tmp_path, Path(sys.executable), source).resource_contract() == resources.CONTRACT
    git(tmp_path, 'add', '.')
    git(tmp_path, '-c', 'user.name=Test', '-c', 'user.email=test@example.test', 'commit', '-m', 'unknown')
    with pytest.raises(resources.DiagnosticCapacityError, match='differs'):
        NativeDiagnosticClient(tmp_path, Path(sys.executable), git(tmp_path, 'rev-parse', 'HEAD')).resource_contract()


def test_preflight_checks_known_closure_before_paid_repair():
    from swarm_worker.executors.alpha_method_design import preflight_diagnostic_resources, resource_capacity_result
    request, catalog = chain(19)
    client = NativeDiagnosticClient(Path('.'), Path(sys.executable), 'a'*40)
    client._resources = {**resources.CONTRACT, 'max_documents': 16}
    with pytest.raises(resources.DiagnosticCapacityError) as failure:
        preflight_diagnostic_resources(client, SimpleNamespace(diagnostic='design_adequacy_v1'),
                                       {'method': request}, catalog)
    result = resource_capacity_result(failure.value, {'method': request})
    assert result['disposition'] == 'await_authority_or_capacity'
    assert result['findings'][0]['evidence_digest'] in result['evidence']
