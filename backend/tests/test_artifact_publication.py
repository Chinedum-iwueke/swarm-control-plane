from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from app.api.routes.governance import register_artifact, read_artifact_manifest
from app.schemas.governance import ArtifactCreate


def payload():
    return ArtifactCreate(lease_token='lease', artifact_type='evidence', name='result.json',
        size_bytes=3, sha256='a' * 64, location='workspace://artifacts/result.json',
        storage_backend='workspace', workflow='workflow', workflow_version='1', source_commit='b' * 40,
        metadata={'purpose': 'executor_evidence'})


def test_registration_replay_returns_same_record_without_insert():
    request = payload()
    db = MagicMock()
    existing = SimpleNamespace(**request.model_dump(exclude={'metadata'}), metadata_json=request.metadata)
    db.scalar.return_value = existing
    with patch('app.api.routes.governance.lock_task', return_value=SimpleNamespace(id=uuid4(), attempt_count=1)), \
         patch('app.api.routes.governance.verify_task_lease') as lease, \
         patch('app.api.routes.governance.ArtifactResponse.model_validate', return_value='same-record'):
        assert register_artifact(uuid4(), request, SimpleNamespace(id=uuid4()), db) == 'same-record'
        lease.assert_called_once()
        db.add.assert_not_called()


def test_registration_rejects_changed_bytes_at_same_identity():
    request = payload()
    db = MagicMock()
    db.scalar.return_value = SimpleNamespace(sha256='c' * 64)
    with patch('app.api.routes.governance.lock_task', return_value=SimpleNamespace(id=uuid4(), attempt_count=1)), \
         patch('app.api.routes.governance.verify_task_lease'):
        with pytest.raises(HTTPException) as error:
            register_artifact(uuid4(), request, SimpleNamespace(id=uuid4()), db)
        assert error.value.status_code == 409
        db.add.assert_not_called()


def test_manifest_pages_require_completed_publication_and_preserve_inventory_identity():
    db = MagicMock()
    publication = dict(manifest_sha256='a' * 64, artifact_count=23,
                       inventory_sha256='b' * 64, schema_version='execution-artifact-manifest-v1')
    manifest = SimpleNamespace(id=uuid4(), sha256='a' * 64, metadata_json={'publication': publication})
    db.scalar.side_effect = [manifest, 23]
    rows = [SimpleNamespace(location=f'workspace://artifacts/{n}.json', sha256='c' * 64,
                size_bytes=3, metadata_json={'purpose': 'executor_evidence'}) for n in range(20)]
    db.scalars.return_value.all.return_value = rows
    result = read_artifact_manifest(uuid4(), db, attempt_number=1, offset=0, limit=20)
    assert result['total'] == 23 and result['next_offset'] == 20
    assert result['inventory_sha256'] == 'b' * 64
    assert len(result['artifacts']) == 20
    db.scalar.side_effect = [manifest, 22]
    with pytest.raises(HTTPException) as error:
        read_artifact_manifest(uuid4(), db, attempt_number=1, offset=0, limit=20)
    assert error.value.status_code == 409


def test_manifest_unavailable_before_commit_marker():
    db = MagicMock()
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as error:
        read_artifact_manifest(uuid4(), db, attempt_number=1, offset=0, limit=20)
    assert error.value.status_code == 409


def test_worker_request_is_accepted_by_backend_contract():
    from swarm_worker.models import ArtifactCreateRequest
    worker = ArtifactCreateRequest.model_validate(payload().model_dump(exclude={'expires_at'}))
    assert ArtifactCreate.model_validate(worker.model_dump()).sha256 == worker.sha256


def test_shared_contract_cannot_drift():
    from app.api.routes.governance import artifact_transport_contract
    from swarm_worker.artifact_publication import check_transport_contract
    contract = artifact_transport_contract(None)
    assert check_transport_contract(contract) == contract
    with pytest.raises(ValueError, match='mismatch'):
        check_transport_contract(contract | {'completion_reference_limit': 19})


def test_expiry_artifacts_use_cleanup_identity_not_execution_lease():
    request = payload()
    request.metadata['authority_expired_cleanup'] = True
    db = MagicMock()
    db.scalar.return_value = SimpleNamespace(**request.model_dump(exclude={'metadata'}), metadata_json=request.metadata)
    with patch('app.api.routes.governance.lock_task', return_value=SimpleNamespace(id=uuid4(), attempt_count=1)), \
         patch('app.api.routes.governance.verify_task_lease') as lease, \
         patch('app.services.task_expiry.verify_expiry_cleanup') as cleanup, \
         patch('app.api.routes.governance.ArtifactResponse.model_validate', return_value='receipt'):
        assert register_artifact(uuid4(), request, SimpleNamespace(id=uuid4()), db) == 'receipt'
        cleanup.assert_called_once()
        lease.assert_not_called()
