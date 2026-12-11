from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
import uuid

import pytest
from app.services.evaluator_readiness import profile_readiness, assignment_blocker, reconcile_dispatch
from app.services.evaluator_routing import _active_profiles

NOW = datetime(2026,12,11,14,tzinfo=UTC)


def fixtures():
    profile = NS(status='active', machine='vm1', runtime='hermes/1', capabilities=['review'], agent_id=uuid.uuid4())
    agent = NS(is_enabled=True, last_heartbeat_at=NOW, machine='vm1', runtime='hermes', runtime_version='1', capabilities=['review'])
    task = NS(id=uuid.uuid4(),status='queued',created_at=NOW,assigned_agent_id=profile.agent_id)
    return profile,agent,task


@pytest.mark.parametrize('age,expected', [(0,None),(90,None),(91,'agent_degraded'),(301,'agent_offline')])
def test_presence_required(age,expected):
    p,a,_=fixtures();a.last_heartbeat_at=NOW-timedelta(seconds=age)
    assert profile_readiness(p,a,now=NOW)==expected


@pytest.mark.parametrize('heartbeat,expected', [(None,'agent_offline'),(NOW+timedelta(seconds=1),'agent_unknown'),(NOW.replace(tzinfo=None),'agent_unknown')])
def test_missing_or_invalid_heartbeat(heartbeat,expected):
    p,a,_=fixtures();a.last_heartbeat_at=heartbeat
    assert profile_readiness(p,a,now=NOW)==expected


def test_profile_selection_recovers_without_catalog_change():
    p,a,_=fixtures();db=MagicMock();db.execute.return_value.all.return_value=[(p,a)]
    a.last_heartbeat_at=None
    assert _active_profiles(db)==[]
    a.last_heartbeat_at=datetime.now(UTC)
    assert _active_profiles(db)==[p]
    a.capabilities=[]
    assert _active_profiles(db)==[]


def test_unclaimed_task_and_recovery():
    p,a,t=fixtures();t.created_at=NOW-timedelta(seconds=121)
    assert assignment_blocker(p,a,t,now=NOW)=='review_task_unclaimed'
    t.status='running';t.lease_expires_at=NOW+timedelta(seconds=60);t.last_execution_heartbeat_at=NOW
    assert assignment_blocker(p,a,t,now=NOW) is None
    a.last_heartbeat_at=NOW-timedelta(seconds=500)
    assert assignment_blocker(p,a,t,now=NOW) is None
    a.last_heartbeat_at=NOW
    t.lease_expires_at=NOW
    assert assignment_blocker(p,a,t,now=NOW)=='lease_expired'


def test_stall_and_recovery_events_are_idempotent_without_reassignment(monkeypatch):
    p,a,t=fixtures();a.last_heartbeat_at=None
    assignment=NS(id=uuid.uuid4(),evaluator_profile_id=uuid.uuid4(),review_kind='method_adjudication')
    route=NS(id=uuid.uuid4(),status='assigned',subject_type='alpha_strategy_qualification',blocked_reason={})
    db=MagicMock();db.scalars.return_value.all.return_value=[assignment]
    db.get.side_effect=lambda cls,key: p if key==assignment.evaluator_profile_id else a
    db.scalar.return_value=t
    events=[]
    monkeypatch.setattr('app.services.evaluator_routing.append_event',lambda db,r,kind,actor,payload:events.append(kind))
    reconcile_dispatch(db,route,now=NOW);reconcile_dispatch(db,route,now=NOW)
    assert events==['evaluator_dispatch_stalled']
    assert route.blocked_reason['assignments'][0]['reason']=='agent_offline'
    a.last_heartbeat_at=NOW
    reconcile_dispatch(db,route,now=NOW);reconcile_dispatch(db,route,now=NOW)
    assert events==['evaluator_dispatch_stalled','evaluator_dispatch_recovered']
    assert route.status=='assigned' and route.blocked_reason=={}
    assert db.add.call_count==0


def test_terminal_task_without_consumed_receipt_is_not_a_live_wait():
    p,a,t=fixtures();t.status='succeeded';t.completed_at=NOW-timedelta(seconds=121)
    assert assignment_blocker(p,a,t,now=NOW)=='review_receipt_unreconciled'
    t.status='failed'
    assert assignment_blocker(p,a,t,now=NOW)=='review_task_failed'


def test_campaign_reports_dispatch_blocker_without_claiming_execution():
    from app.services.campaign_observation import campaign_observation
    campaign=NS(heartbeat_at=NOW,status='running',phase='independent_method_review',
        next_action='restore_independent_reviewer_capacity')
    result=campaign_observation(campaign,[],now=NOW)
    assert result['state']=='blocked' and result['reason']=='evaluator_dispatch_stalled'
