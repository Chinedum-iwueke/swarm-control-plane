from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from swarm_worker.service import WorkerService, FailedOutcome


@pytest.mark.asyncio
async def test_review_expiry_publishes_retained_files_without_completion(tmp_path):
    (tmp_path/'artifacts').mkdir()
    (tmp_path/'logs').mkdir()
    (tmp_path/'artifacts/evidence.json').write_text('{"retained":true}')
    workspace = SimpleNamespace(artifacts=tmp_path/'artifacts', logs=tmp_path/'logs',
        plan=SimpleNamespace(attempt_directory=tmp_path),
        metadata=SimpleNamespace(resolved_base_commit='a'*40))
    task = SimpleNamespace(id=uuid4(), task_number='expired-review', attempt_count=1,
        input_contract={'repository':'bulletproof_bt'})
    artifacts, failures = [], []

    class API:
        async def register_artifact(self, task_id, payload):
            artifacts.append(payload)

        async def fail_task(self, task_id, payload):
            failures.append(payload)

        async def complete_task(self, *_):
            pytest.fail('Expiry cannot complete work')

    service = object.__new__(WorkerService)
    result = await service._publish_expiry_cleanup(API(), task, 'old-token', workspace,
        'alpha-strategy-review', {'task_id':str(task.id), 'attempt':1}, 'test')
    assert isinstance(result, FailedOutcome)
    assert artifacts and all(p.metadata['authority_expired_cleanup'] for p in artifacts)
    assert len(failures) == 1 and not failures[0].retryable
    assert failures[0].failure['error_category'] == 'authority_expired'
    assert (tmp_path/'publication-checkpoint.json').is_file()
    assert (tmp_path/'artifacts/evidence.json').read_text() == '{"retained":true}'
