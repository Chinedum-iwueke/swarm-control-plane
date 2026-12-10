from datetime import datetime, timezone, timedelta

import pytest

from hermes_mission_control.state_observation import current_execution, campaign_state
from hermes_mission_control.workflow_projection import project_workflows

NOW = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)


@pytest.mark.parametrize('defect', ['missing', 'expired', 'future', 'cached', 'leased', 'terminal'])
def test_unverified_or_cached_claim_cannot_be_running(defect):
    obs = dict(state='running', observed_at=NOW.isoformat(),
               execution_heartbeat_at=NOW.isoformat(),
               lease_expires_at=(NOW+timedelta(seconds=60)).isoformat())
    record = dict(status='running', execution_observation=obs)
    assert current_execution(record, NOW)
    if defect == 'missing': record.pop('execution_observation')
    if defect == 'expired': obs['lease_expires_at'] = NOW.isoformat()
    if defect == 'future': obs['execution_heartbeat_at'] = (NOW+timedelta(seconds=1)).isoformat()
    if defect == 'cached': obs['observed_at'] = (NOW-timedelta(seconds=181)).isoformat()
    if defect == 'leased': obs['state'] = 'awaiting_start'; record['status'] = 'leased'
    if defect == 'terminal': record['status'] = 'succeeded'
    assert not current_execution(record, NOW)


def test_campaign_observation_and_recovery_are_consumed():
    record = dict(id='campaign', status='running', phase='method_handoff',
                  observation=dict(state='blocked', reason='missing_requirements_clock_lineage',
                                   freshness='current', last_reconciled_at=NOW.isoformat()))
    item = project_workflows({'alpha_campaigns': [record]}, now=NOW)['items'][0]
    assert item['state'] == 'blocked' and not item['stale']
    assert item['blockers'] == ['missing_requirements_clock_lineage']
    record['observation']['state'] = 'recorded'
    assert campaign_state(record, NOW) == ('active', False)
    assert campaign_state(record, NOW+timedelta(seconds=121)) == ('unknown', True)
