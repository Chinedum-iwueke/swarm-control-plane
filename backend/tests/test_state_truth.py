from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from app.services.agents import calculate_presence
from app.services.fleet import resolve_machine_presence
from app.services.operations import _task_state
from app.services.task_observation import execution_observation
from app.services.campaign_observation import campaign_observation, record_reconciliation_outcome

NOW = datetime(2026, 12, 10, 8, tzinfo=UTC)


def task(**changes):
    return NS(**dict(dict(status='running', last_execution_heartbeat_at=NOW,
                         lease_expires_at=NOW + timedelta(seconds=120)), **changes))


@pytest.mark.parametrize('changes,state,reason', [
    ({}, 'running', 'valid_lease_and_execution_heartbeat'),
    ({'status': 'leased'}, 'awaiting_start', 'valid_lease_not_started'),
    ({'lease_expires_at': NOW}, 'stalled', 'lease_expired'),
    ({'lease_expires_at': None}, 'unknown', 'missing_or_invalid_lease'),
    ({'last_execution_heartbeat_at': None}, 'unknown', 'missing_or_invalid_execution_heartbeat'),
    ({'last_execution_heartbeat_at': NOW + timedelta(seconds=1)}, 'unknown', 'future_execution_heartbeat'),
    ({'last_execution_heartbeat_at': NOW - timedelta(seconds=181)}, 'stalled', 'execution_heartbeat_stale'),
    ({'status': 'superseded'}, 'terminal', 'recorded_terminal_state'),
    ({'status': 'succeeded', 'lease_expires_at': None}, 'terminal', 'recorded_terminal_state'),
])
def test_execution_claim_requires_current_evidence(changes, state, reason):
    record = task(**changes)
    before = vars(record).copy()
    observed = execution_observation(record, now=NOW)
    assert (observed['state'], observed['reason']) == (state, reason)
    assert vars(record) == before
    if state != 'running':
        assert _task_state(record, NOW, 180)[0] != 'running'


def test_worker_recovery_needs_both_new_lease_and_heartbeat():
    record = task(lease_expires_at=NOW - timedelta(seconds=1),
                  last_execution_heartbeat_at=NOW - timedelta(seconds=181))
    assert execution_observation(record, now=NOW)['state'] == 'stalled'
    record.lease_expires_at = NOW + timedelta(seconds=120)
    assert execution_observation(record, now=NOW)['state'] == 'stalled'
    record.last_execution_heartbeat_at = NOW
    assert execution_observation(record, now=NOW)['state'] == 'running'


def test_future_presence_is_not_current():
    future = NOW + timedelta(seconds=1)
    assert calculate_presence(NS(is_enabled=True, last_heartbeat_at=future), NOW) == 'unknown'
    assert resolve_machine_presence(future, [], NOW)[1] != 'current'
    assert calculate_presence(NS(is_enabled=False, last_heartbeat_at=NOW), NOW) == 'revoked'


def test_reconciliation_failure_is_durable_idempotent_and_recovers(monkeypatch):
    from app.services import alpha_campaign
    campaign = NS(id='test', phase='method_handoff', next_action='restore_requirements_clock_lineage',
                  status='running', heartbeat_at=NOW)
    db = MagicMock()
    db.scalar.return_value = None
    events = []

    def append(db, campaign, kind, actor, payload):
        event = NS(event_type=kind, payload=payload, event_digest=str(len(events)))
        events.append(event)
        db.scalar.return_value = event

    monkeypatch.setattr(alpha_campaign, '_append_event', append)
    record_reconciliation_outcome(db, campaign, ValueError('private diagnostic'))
    assert 'private diagnostic' not in str(events[0].payload)
    record_reconciliation_outcome(db, campaign, ValueError('private diagnostic'))
    assert len(events) == 1
    assert campaign_observation(campaign, events, now=NOW)['reason'] == 'reconciliation_failed'
    assert campaign_observation(campaign, events, now=NOW)['next_action'] == 'restore_campaign_reconciliation'
    assert campaign.status == 'running'  # Eligible for automatic recovery, not abandoned.
    record_reconciliation_outcome(db, campaign)
    record_reconciliation_outcome(db, campaign)
    assert len(events) == 2
    assert events[1].payload['failure_event_digest'] == events[0].event_digest
    assert campaign_observation(campaign, events, now=NOW)['state'] == 'blocked'
    assert campaign_observation(campaign, events, now=NOW+timedelta(seconds=121))['state'] == 'unknown'
    from app.services.campaign_observation import EngineeringHandoffBlocked
    campaign.next_action = 'await_independent_method_review'
    record_reconciliation_outcome(db, campaign, EngineeringHandoffBlocked('private evidence'))
    blocked = campaign_observation(campaign, events, now=NOW)
    assert (blocked['state'], blocked['phase'], blocked['next_action']) == (
        'blocked', 'engineering_handoff', 'restore_accepted_method_handoff')
    assert blocked['recorded_next_action'] == 'await_independent_method_review'
    assert 'private evidence' not in str(blocked)
    campaign.next_action = 'founder_strategy_engineering_approval'
    record_reconciliation_outcome(db, campaign)
    assert campaign_observation(campaign, events, now=NOW)['state'] == 'unknown'
    task = NS(task_type='engineering_mission', status='pending_approval')
    recovered = campaign_observation(campaign, events, now=NOW, execution_task=task)
    assert recovered['state'] == 'pending_approval'
    assert recovered['next_action'] == campaign.next_action
    task.status = 'queued'
    assert campaign_observation(campaign, events, now=NOW, execution_task=task)['state'] == 'unknown'


def test_operation_summary_reconciles_before_counting(monkeypatch):
    from app.api.routes import operations
    calls = []
    monkeypatch.setattr(operations, 'reconcile_task_operations', lambda db: calls.append('reconcile'))
    monkeypatch.setattr(operations, 'mark_stalled_operations', lambda db: calls.append('staleness'))
    monkeypatch.setattr(operations, 'operation_summary', lambda db: calls.append('count'))
    operations.read_operation_summary(MagicMock())
    assert calls == ['reconcile', 'staleness', 'count']
