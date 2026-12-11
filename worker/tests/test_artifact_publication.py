import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from swarm_worker.artifact_publication import (
    MANIFEST_PATH, MANIFEST_PAGE_SIZE, COMPLETION_REFERENCE_LIMIT,
    publish_inventory, publication_records, read_manifest_page,
    save_publication_checkpoint, load_publication_checkpoint, atomic_write,
)
from swarm_worker.models import WorkflowCompletionResult, WorkflowExecutionResult
from swarm_worker.method_episode import MethodEpisodePolicy


def artifacts(root, count):
    paths = []
    for n in range(count):
        name = f'artifacts/call-{n:04d}.downstream-delivery.json'
        atomic_write(root / name, json.dumps({'call': n}).encode())
        paths.append(name)
    return paths


@pytest.mark.parametrize('count', [0, 1, 20, 23, 33, 513])
def test_lossless_paged_inventory_and_bounded_completion(tmp_path, count):
    paths = artifacts(tmp_path, count)
    references = publish_inventory(tmp_path, paths, primary=paths[0] if paths else None)
    assert len(references) <= COMPLETION_REFERENCE_LIMIT
    first = (tmp_path / MANIFEST_PATH).read_bytes()
    manifest = json.loads(first)
    assert manifest['artifact_count'] == count
    entries = []
    for index in range(len(manifest['pages'])):
        page = read_manifest_page(tmp_path, page=index, expected_sha256=hashlib.sha256(first).hexdigest())
        assert len(page['artifacts']) <= MANIFEST_PAGE_SIZE
        entries.extend(page['artifacts'])
    assert [entry['path'] for entry in entries] == paths
    assert all(entry['purpose'] == 'downstream_contract_delivery_trace' for entry in entries)
    registered = list(publication_records(tmp_path))
    assert set(paths) <= {entry['path'] for entry in registered}
    with zipfile.ZipFile(tmp_path / manifest['archive']['path']) as archive:
        for entry in entries:
            content = archive.read(entry['path'])
            assert content == (tmp_path / entry['path']).read_bytes()
            assert hashlib.sha256(content).hexdigest() == entry['sha256']
            assert len(content) == entry['size_bytes']
    assert publish_inventory(tmp_path, paths + paths, primary=paths[0] if paths else None) == references
    assert (tmp_path / MANIFEST_PATH).read_bytes() == first


def test_maximum_authorized_model_session_is_not_transport_capacity(tmp_path):
    maximum = MethodEpisodePolicy.model_fields['max_model_calls'].metadata[1].le
    paths = artifacts(tmp_path, maximum)
    atomic_write(tmp_path / 'artifacts/method-episode-result.json', b'{}')
    paths.append('artifacts/method-episode-result.json')
    result = WorkflowExecutionResult(workflow='test', repository='test', base_commit='a' * 40,
        task_attempt=1, total_duration_seconds=1, steps=[], success=True, artifacts=paths)
    with pytest.raises(ValueError):
        WorkflowCompletionResult.model_validate(result.model_dump())
    completion = WorkflowCompletionResult.model_validate(result.model_dump() | {
        'artifacts': publish_inventory(tmp_path, paths, primary=paths[-1])})
    assert len(completion.artifacts) == 3


@pytest.mark.parametrize('relative', ['../outside', '/tmp/outside', 'artifacts/../outside', 'artifacts//x', 'artifacts\\x'])
def test_unsafe_paths_fail_without_dropping_evidence(tmp_path, relative):
    with pytest.raises(ValueError):
        publish_inventory(tmp_path, [relative])


def test_symlink_directory_rejected(tmp_path):
    (tmp_path / 'real').mkdir()
    (tmp_path / 'real' / 'file').write_text('evidence')
    (tmp_path / 'link').symlink_to(tmp_path / 'real', target_is_directory=True)
    with pytest.raises(ValueError, match='symlink'):
        publish_inventory(tmp_path, ['link/file'])


def test_checkpoint_replay_preserves_result_and_rejects_tampering(tmp_path):
    paths = artifacts(tmp_path, 23)
    result = {'artifacts': publish_inventory(tmp_path, paths), 'summary': {'ready_for_review': True}}
    binding = {'task_id': 'task', 'source': 'a' * 40, 'contract_digest': 'b' * 64}
    save_publication_checkpoint(tmp_path, binding, result)
    assert load_publication_checkpoint(tmp_path, binding) == result
    with pytest.raises(ValueError, match='binding'):
        load_publication_checkpoint(tmp_path, binding | {'source': 'c' * 40})
    (tmp_path / paths[0]).write_text('changed')
    with pytest.raises(ValueError, match='differs'):
        load_publication_checkpoint(tmp_path, binding)


def test_pending_publication_survives_new_lease_workspace_without_model_work(tmp_path):
    first, second = tmp_path / 'attempt-1-lease-a', tmp_path / 'attempt-2-lease-b'
    paths = artifacts(first, 23)
    binding = dict(task_id='task', attempt=1, source='a' * 40, contract_digest='b' * 64)
    result = dict(task_attempt=1, artifacts=publish_inventory(first, paths), summary={'retained': True})
    save_publication_checkpoint(first, binding, result)
    replay = load_publication_checkpoint(second, binding | {'attempt': 2})
    assert replay['task_attempt'] == 2 and replay['publication_replay']['original_attempt'] == 1
    assert replay['summary'] == result['summary']
    assert len(list(publication_records(second))) == 26
    for name in paths:
        assert (second / name).read_bytes() == (first / name).read_bytes()


def test_corrupt_page_and_missing_artifacts_fail_closed(tmp_path):
    paths = artifacts(tmp_path, 101)
    publish_inventory(tmp_path, paths)
    manifest = json.loads((tmp_path / MANIFEST_PATH).read_bytes())
    (tmp_path / manifest['pages'][1]['path']).write_text('{}')
    with pytest.raises(ValueError, match='differs'):
        read_manifest_page(tmp_path, page=1)
    (tmp_path / paths[0]).unlink()
    with pytest.raises(FileNotFoundError):
        publish_inventory(tmp_path, paths)


@pytest.mark.asyncio
async def test_transport_retry_does_not_invoke_executor(monkeypatch):
    from swarm_worker.service import WorkerService
    from swarm_worker.api_client import ConnectionError
    calls, heartbeats = [], []
    async def operation():
        calls.append('publish')
        if len(calls) == 1:
            raise ConnectionError('response lost after registration')
        return 'published'
    async def heartbeat(message):
        heartbeats.append(message)
    async def sleep(_):
        pass
    monkeypatch.setattr('swarm_worker.service.asyncio.sleep', sleep)
    assert await WorkerService._retry_publication(operation, heartbeat) == 'published'
    assert calls == ['publish', 'publish'] and len(heartbeats) == 1
