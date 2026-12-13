from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Record
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.services import alpha_accepted_successor as service


def test_repair_budget_requires_new_exact_authority(monkeypatch):
    db, mandate, _ = fixture(monkeypatch)
    original = mandate.specification['accepted_requirements_successor']
    assert 'review_repair' not in original
    limits = dict(max_model_calls=32, max_repairs=2, max_tool_calls=8, max_work_units=2000000)
    for invalid in (dict(max_repairs=3), dict(rejected_method_task_id=uuid4())):
        with pytest.raises(ValueError):
            service.AcceptedRequirementsSuccessor(**original, review_repair=limits | invalid)
    request = service.AcceptedRequirementsSuccessor(**original, review_repair=limits)
    with pytest.raises(ValueError, match='exact mandate'):
        service._advance(db, mandate, request)


def fixture(monkeypatch):
    now = datetime.now(UTC)
    request = service.AcceptedRequirementsSuccessor(method_task_id=uuid4(), coverage_task_id=uuid4(),
                                                     handoff_digest='1'*64)
    mandate = Record(id=uuid4(), valid_from=now-timedelta(hours=1), valid_until=now+timedelta(hours=1),
        status='active', approved_by='founder-operator', mandate_digest='a'*64,
        budget={'maximum_parallel_campaigns':1}, specification=dict(discovery_enabled=False,
        campaign_activation_policy='explicit_founder', accepted_requirements_successor=request.model_dump(mode='json')))
    db, events = MagicMock(), []
    db.scalar.return_value = None
    db.scalars.return_value.all.return_value = events
    monkeypatch.setattr(service, '_event', lambda db,m,k,p: events.append(Record(event_type=k,payload=p)))
    return db, mandate, events


def test_planning_then_registration_is_idempotent(monkeypatch):
    db, m, events = fixture(monkeypatch)
    planner = Record(status='running')
    db.get.return_value = planner
    advance = MagicMock(side_effect=[('planning',dict(task_id=str(uuid4()))),('prepared',dict(campaign_id=str(uuid4())))])
    monkeypatch.setattr(service, '_advance', advance)
    for _ in range(2):
        service.reconcile_successor(db,m)
    assert advance.call_count == 1
    planner.status = 'succeeded'
    for _ in range(2):
        service.reconcile_successor(db,m)
    assert advance.call_count == 2
    assert [e.event_type for e in events] == ['requirements_successor_planning','requirements_successor_prepared']


@pytest.mark.parametrize('fault',['expired','unbound','used','discovery','delegated'])
def test_uncommissioned_work_never_starts(monkeypatch, fault):
    db, m, events = fixture(monkeypatch)
    if fault == 'expired':
        m.valid_until = datetime.now(UTC)
    elif fault == 'unbound':
        m.specification.pop('accepted_requirements_successor')
    elif fault == 'used':
        db.scalar.return_value = uuid4()
    elif fault == 'discovery':
        m.specification['discovery_enabled'] = True
    else:
        m.specification['campaign_activation_policy'] = 'mandate_delegated'
    advance = MagicMock()
    monkeypatch.setattr(service, '_advance', advance)
    service.reconcile_successor(db,m)
    advance.assert_not_called()
    assert not events or events[-1].event_type == 'requirements_successor_blocked'


def test_coverage_requires_exact_source_and_clock():
    m = Record(specification={'bulletproof_source_commit':'a'*40})
    h = dict(inputs={'representation_plan':{}}, source_commit='a'*40, lineage={'clock_digest':'b'*64})
    a = Record(status='succeeded', task_type='alpha_data_admission',
        input_contract=dict(base_ref='f'*40, source_commit='a'*40, representation_plan={}),
        result={'summary':{'alpha_data_admission':{'predictor_coverage_evidence':{'evidence_digest':'c'*64}}}})
    with pytest.raises(ValueError, match='source-bound'):
        service._coverage(m,h,a)
    a.input_contract['base_ref'] = 'a'*40
    with pytest.raises(ValueError, match='clock changed'):
        service._coverage(m,h,a)


def test_expired_accepted_handoff_never_reenters_review():
    from app.services.alpha_campaign import _advance_governed_pipeline_ready
    db = MagicMock()
    key = str(uuid4())
    campaign = Record(phase='method_handoff', next_action='authorize_accepted_requirements_successor',
        hypothesis_count=0, specification=dict(research_queue=[{'source_candidate_id':key}],
            method_design_requests={key:{'valid_until':'2020-01-01T00:00:00Z'}}))
    assert _advance_governed_pipeline_ready(db,campaign) is None
    assert campaign.status == 'needs_attention'
    assert campaign.next_action == 'prepare_authorized_successor'
    db.scalar.assert_not_called()
