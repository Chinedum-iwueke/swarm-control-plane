from copy import deepcopy
from pathlib import Path
import json
import pytest

from swarm_worker.scientific_definitions import (
    ARTIFACT_BYTES, definition_artifact, digest, partition_artifact, hydrate_artifact,
    resolve_artifact,
)
from swarm_worker.method_draft_check import inspect_draft
from swarm_worker.method_definitions import definition_catalog


def test_complete_definitions_roundtrip_and_dependency_closure():
    method = {'estimator': 'Equation and boundary conditions. '*1500,
              'uncertainty': 'Dependent definition: \u03b1 and \u03b2.', 'parameters': {'lag': 4}}
    artifact = definition_artifact(method)
    manifest, segments = partition_artifact(artifact, payload_bytes=256)
    assert len(segments) > 100
    assert hydrate_artifact(manifest, segments) == artifact
    assert resolve_artifact(artifact, digest(artifact)) == method
    assert artifact['scientific_approval'] is artifact['execution_authority'] is False
    incomplete = deepcopy(manifest)
    incomplete['fields'].pop()
    with pytest.raises(ValueError, match='dependency closure'):
        hydrate_artifact(incomplete, segments)


@pytest.mark.parametrize('defect', ['missing', 'tampered', 'reordered', 'duplicate'])
def test_segment_integrity(defect):
    manifest, segments = partition_artifact(definition_artifact({'equation': 'x'*600}), payload_bytes=256)
    key = manifest['fields'][0]['segments'][0]
    if defect == 'missing': segments.pop(key)
    if defect == 'tampered': segments[key]['content'] = 'tampered'
    if defect == 'reordered': manifest['fields'][0]['segments'].reverse()
    if defect == 'duplicate': manifest['fields'] *= 2
    with pytest.raises(ValueError):
        hydrate_artifact(manifest, segments)


def test_resource_failure_is_not_silent_truncation():
    method = {'estimator': 'x'*ARTIFACT_BYTES}
    before = deepcopy(method)
    with pytest.raises(ValueError, match='partition or retrieve'):
        definition_artifact(method)
    assert method == before


def test_read_only_segment_delivery_checks_custody(tmp_path):
    from swarm_worker.definition_delivery import write_delivery, verify_delivery
    fields = {'complete_definition': 'All retained clauses. '*10000, 'dependencies': ['complete_definition']}
    descriptor = write_delivery(tmp_path/'delivery', fields)
    assert verify_delivery(descriptor) == fields
    assert not descriptor['scientific_approval']
    manifest = json.loads(Path(descriptor['manifest_file']).read_bytes())
    segment = tmp_path/'delivery'/(manifest['fields'][0]['segments'][0]+'.json')
    segment.chmod(0o600)
    segment.write_text('{}')
    with pytest.raises(ValueError):
        verify_delivery(descriptor)


def test_checker_uses_bound_artifact_without_retyping_base():
    method = {'estimator': 'old equation', 'control': 'retain '*2000}
    artifact = definition_artifact(method)
    catalog = definition_catalog(method, ['estimator'])
    edited = next(d for d in catalog['definitions'] if d['editable'])
    request = {'schema_version': 'definition-reconstruction-request-v2',
        'artifact_digest': digest(artifact), 'allowed_method_fields': ['estimator'],
        'definition_edits': {'base_digest': catalog['proposal_method_digest'],
            'edits': [{'id': edited['id'], 'expected_digest': edited['digest'], 'text': 'complete '*1000}],
            'rechecked_dependencies': [d['id'] for d in catalog['definitions'] if d['id'] != edited['id']]}}
    report = inspect_draft(json.dumps(request).encode(), artifact=artifact, artifact_digest=digest(artifact))
    assert report['text_limits_satisfied']
    assert report['scientific_approval'] is False
    with pytest.raises(ValueError):
        inspect_draft(json.dumps(request).encode(), artifact=artifact, artifact_digest='0'*64)


@pytest.mark.parametrize('module', ['scientific_definitions', 'research_availability', 'design_decisions'])
def test_api_worker_contracts_identical(module):
    root = Path(__file__).resolve().parents[2]
    assert (root/'backend/app/contracts'/f'{module}.py').read_bytes() == (
        root/'worker/src/swarm_worker'/f'{module}.py').read_bytes()
