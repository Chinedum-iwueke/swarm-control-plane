"""Durable reconciliation outcomes without changing campaign execution authority."""
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select

from app.models.alpha_campaign import AlphaCampaignEvent

OUTCOMES = ('campaign_reconciliation_failed', 'campaign_reconciliation_recovered')


def record_reconciliation_outcome(db, campaign, error=None):
    from app.services.alpha_campaign import _append_event
    previous = db.scalar(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id == campaign.id,
        AlphaCampaignEvent.event_type.in_(OUTCOMES),
    ).order_by(AlphaCampaignEvent.sequence.desc()).limit(1))
    if error is None:
        if previous is None or previous.event_type != OUTCOMES[0]:
            return
        payload = {'failure_event_digest': previous.event_digest,
                   'phase': campaign.phase, 'next_action': campaign.next_action}
        kind = OUTCOMES[1]
    else:
        payload = {'error_type': type(error).__name__,
                   'error_digest': sha256(str(error).encode()).hexdigest(),
                   'last_recorded_phase': campaign.phase,
                   'last_recorded_next_action': campaign.next_action,
                   'owner': 'alpha_campaign_director',
                   'recovery_condition': 'Successful reconciliation of the same campaign'}
        kind = OUTCOMES[0]
        if previous is not None and previous.event_type == kind and previous.payload == payload:
            return
    _append_event(db, campaign, kind, 'alpha-campaign-director', payload)


def campaign_observation(campaign, events, *, now=None):
    current = now or datetime.now(UTC)
    last = next((e for e in reversed(events) if e.event_type in OUTCOMES), None)
    heartbeat = campaign.heartbeat_at
    freshness = ('unknown' if heartbeat is None or heartbeat.tzinfo is None or heartbeat > current
                 else 'current' if (current-heartbeat).total_seconds() <= 120 else 'stale')
    if last is not None and last.event_type == OUTCOMES[0]:
        state, reason = 'unknown', 'reconciliation_failed'
    elif campaign.status == 'running' and freshness != 'current':
        state, reason = 'unknown', 'reconciliation_' + freshness
    elif campaign.next_action == 'restore_requirements_clock_lineage':
        state, reason = 'blocked', 'missing_requirements_clock_lineage'
    elif campaign.next_action == 'restore_independent_reviewer_capacity':
        state, reason = 'blocked', 'evaluator_dispatch_stalled'
    else:
        state, reason = 'recorded', 'lifecycle_not_execution_activity'
    return {'state': state, 'reason': reason, 'observed_at': current.isoformat(),
            'recorded_status': campaign.status, 'recorded_phase': campaign.phase,
            'next_action': campaign.next_action, 'freshness': freshness,
            'last_reconciled_at': heartbeat.isoformat() if heartbeat else None,
            'reconciliation_event_digest': last.event_digest if last else None,
            'claim_boundary': 'A campaign lifecycle and reconciliation heartbeat do not prove active worker execution.'}
