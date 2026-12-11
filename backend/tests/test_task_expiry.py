from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.security import digest_task_lease_token
from app.services import task_expiry as service


@pytest.fixture(autouse=True)
def test_secret(tmp_path, monkeypatch):
    from app.core.config import get_settings
    secret = tmp_path / 'secret'
    secret.write_text('test-only-expiry-cleanup-secret')
    monkeypatch.setenv('AGENT_TOKEN_SECRET_FILE', str(secret))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def task():
    now = datetime.now(timezone.utc)
    return SimpleNamespace(id=uuid4(), task_type='alpha_method_design', status='running',
        input_contract={'valid_until': (now-timedelta(seconds=1)).isoformat()},
        approval_policy={}, assigned_agent_id=uuid4(), lease_token_digest=digest_task_lease_token('token'),
        lease_expires_at=now+timedelta(minutes=30), attempt_count=1, completed_at=None, failure={})


def test_expiry_is_idempotent_and_retains_only_cleanup_identity(monkeypatch):
    append = MagicMock()
    monkeypatch.setattr('app.services.tasks.append_task_event', append)
    t = task()
    assert service.expire_task(MagicMock(), t)
    assert not service.expire_task(MagicMock(), t)
    assert append.call_count == 1
    assert t.status == 'failed' and not t.failure['retryable']
    assert t.lease_expires_at <= datetime.now(timezone.utc)
    assert t.lease_token_digest
    assert t.failure['error_category'] == 'authority_expired'


@pytest.mark.parametrize('fault', ['wrong_agent', 'wrong_token', 'reassigned', 'too_late', 'not_expired'])
def test_cleanup_cannot_renew_or_impersonate_attempt(monkeypatch, fault):
    monkeypatch.setattr('app.services.tasks.append_task_event', MagicMock())
    t = task()
    db = MagicMock()
    service.expire_task(db, t)
    agent = SimpleNamespace(id=t.assigned_agent_id)
    token = 'token'
    if fault == 'wrong_agent': agent.id = uuid4()
    if fault == 'wrong_token': token = 'other'
    if fault == 'reassigned': t.lease_token_digest = digest_task_lease_token('new-attempt')
    if fault == 'too_late': t.completed_at -= timedelta(hours=25)
    if fault == 'not_expired': t.failure = {'error_category': 'another_failure'}
    with pytest.raises(HTTPException):
        service.verify_expiry_cleanup(db, t, agent, token)


def test_cleanup_allows_evidence_without_reopening_task(monkeypatch):
    monkeypatch.setattr('app.services.tasks.append_task_event', MagicMock())
    t = task()
    service.verify_expiry_cleanup(MagicMock(), t, SimpleNamespace(id=t.assigned_agent_id), 'token')
    assert t.status == 'failed'


def test_earliest_mandate_and_campaign_deadline_wins():
    t = task()
    now = datetime.now(timezone.utc)
    t.input_contract.update(valid_until=(now+timedelta(hours=2)).isoformat(), mandate_id=str(uuid4()))
    t.approval_policy = {'campaign_digest': 'a'*64}
    db = MagicMock()
    db.get.return_value = SimpleNamespace(valid_until=now+timedelta(hours=1))
    db.scalar.return_value = SimpleNamespace(activated_at=now, budget={'max_duration_seconds': 30},
        status='running', completed_at=None)
    assert service.authority_deadline(db, t) == now+timedelta(seconds=30)
    db.scalar.return_value.status = 'completed_no_candidate'
    db.scalar.return_value.completed_at = now
    assert service.authority_deadline(db, t) == now
