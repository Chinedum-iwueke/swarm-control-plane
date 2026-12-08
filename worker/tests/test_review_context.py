import hashlib
import importlib.util
from pathlib import Path

import pytest

from swarm_worker.review_context import canonical, review_context


def restore(document):
    def expand(value):
        if isinstance(value, dict) and set(value) == {'$review_ref'}:
            key = value['$review_ref']
            result = expand(document['objects'][key])
            assert hashlib.sha256(canonical(result).encode()).hexdigest() == key
            return result
        if isinstance(value, dict):
            return {k: expand(v) for k, v in value.items()}
        if isinstance(value, list):
            return [expand(v) for v in value]
        return value
    return expand(document['root'])


def payload():
    evidence = {'text': 'evidence' * 6000, 'unicode': '\u03b1'}
    return {'subject': {'review_scope': 'method_design'},
            'card': evidence, 'packet': {'proposal': evidence, 'evidence': [evidence]}}


def test_lossless_nested_context_and_digest():
    value = payload()
    compact = review_context(value)
    assert len(canonical(value).encode()) > 100000
    assert len(canonical(compact).encode()) < 100000
    assert restore(compact) == value
    assert compact['original_digest'] == hashlib.sha256(canonical(value).encode()).hexdigest()
    assert review_context(value) == compact


def test_producer_consumer_contracts_remain_identical():
    root = Path(__file__).resolve().parents[2]
    backend = root / 'backend/app/services/review_context.py'
    worker = root / 'worker/src/swarm_worker/review_context.py'
    assert backend.read_bytes() == worker.read_bytes()
    spec = importlib.util.spec_from_file_location('api_review_context', backend)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.review_context(payload()) == review_context(payload())


def test_rejects_unique_oversize_and_unbounded_raw():
    with pytest.raises(ValueError, match='after lossless'):
        review_context({'subject': {'review_scope': 'method_design'}, 'text': 'x' * 101000})
    with pytest.raises(ValueError, match='evidence exceeds'):
        review_context({'subject': {'review_scope': 'method_design'}, 'text': 'x' * (3 * 1048576 + 1)})
    value = payload()
    value['subject']['review_scope'] = 'scientific_requirements'
    with pytest.raises(ValueError, match='evidence exceeds'):
        review_context(value)


def test_reserved_reference_cannot_masquerade_as_evidence():
    value = payload()
    value['untrusted'] = {'$review_ref': 'fake'}
    with pytest.raises(ValueError, match='Reserved'):
        review_context(value)


def test_small_legacy_context_is_unchanged():
    value = {'subject': {}, 'text': 'original'}
    assert review_context(value) == value


def test_retained_history_requires_bounded_inline_deduplication():
    value = payload()
    value['history'] = [value['card']] * 25
    assert restore(review_context(value)) == value
    packed = review_context(value, retained_history=True)
    assert restore(packed) == value
    assert len(canonical(packed).encode()) <= 100000
    value['history'] = [value['card']] * 70
    with pytest.raises(ValueError):
        review_context(value, retained_history=True)
    with pytest.raises(ValueError):
        review_context({'subject': {}, 'text': 'fixture'}, retained_history=True)
    with pytest.raises(ValueError):
        review_context({'subject': {'review_scope': 'method_design'},
                        'text': 'x' * 530000}, retained_history=True)


def test_method_file_handoff_above_old_bound_retains_exact_evidence():
    from swarm_worker.method_result_transport import EXPANDED_LIMIT
    from swarm_worker.review_context import METHOD_CONTEXT_LIMIT
    assert METHOD_CONTEXT_LIMIT == EXPANDED_LIMIT
    evidence = {'text': 'x' * 600000}
    key = hashlib.sha256(canonical(evidence).encode()).hexdigest()
    value = {'subject': {'review_scope': 'method_design'}, 'qualification': {
        'artifact_bundle': {'method_review_packet': {
            'requirements': {'scope': 'exact evidence'}, 'evidence': {key: evidence}}}}}
    result = review_context(value)
    assert result['schema_version'] == 'review-context-file-v1'
    assert result['evidence_digests'] == [key]
    assert result['byte_count'] == len(canonical(value).encode())
    assert result['original_digest'] == hashlib.sha256(canonical(value).encode()).hexdigest()


def test_ordinary_review_partitions_only_exact_routed_artifacts(tmp_path):
    from swarm_worker.review_evidence import prepare_evidence, verify_evidence
    card = {'complete_definitions': 'Definition with dependencies. ' * 12000}
    bundle = {'provenance': 'retained receipt'}
    subject = dict(review_scope='scientific_requirements',
        card_digest=hashlib.sha256(canonical(card).encode()).hexdigest(),
        artifact_bundle_digest=hashlib.sha256(canonical(bundle).encode()).hexdigest())
    value = dict(subject=subject, qualification=dict(card=card, artifact_bundle=bundle))
    manifest = review_context(value)
    assert manifest['schema_version'] == 'review-context-file-v1'
    assert manifest['requirements'] == ['complete_card', 'complete_artifact_bundle']
    path = prepare_evidence(tmp_path, value, manifest)
    verify_evidence(path, manifest)
    value['qualification']['card']['complete_definitions'] += 'altered'
    with pytest.raises(ValueError):
        review_context(value)
