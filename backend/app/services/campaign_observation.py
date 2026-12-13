"""Durable reconciliation outcomes without changing campaign execution authority."""
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select

from app.models.alpha_campaign import AlphaCampaignEvent

OUTCOMES = ('campaign_reconciliation_failed', 'campaign_reconciliation_recovered')


class EngineeringHandoffBlocked(ValueError):
    """Independent acceptance exists, but no engineering task was committed."""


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
        if isinstance(error, EngineeringHandoffBlocked):
            payload.update(failed_phase='engineering_handoff', owner='alpha_method_engineering',
                           recovery_action='restore_accepted_method_handoff')
        if previous is not None and previous.event_type == kind and previous.payload == payload:
            return
    _append_event(db, campaign, kind, 'alpha-campaign-director', payload)


def campaign_observation(campaign, events, *, now=None, execution_task=None):
    current = now or datetime.now(UTC)
    last = next((e for e in reversed(events) if e.event_type in OUTCOMES), None)
    heartbeat = campaign.heartbeat_at
    freshness = ('unknown' if heartbeat is None or heartbeat.tzinfo is None or heartbeat > current
                 else 'current' if (current-heartbeat).total_seconds() <= 120 else 'stale')
    phase, action = campaign.phase, campaign.next_action
    if last is not None and last.event_type == OUTCOMES[0] and campaign.status in {'running','needs_attention'}:
        state, reason = 'unknown', 'reconciliation_failed'
        phase = last.payload.get('failed_phase', 'reconciliation')
        action = last.payload.get('recovery_action', 'restore_campaign_reconciliation')
        if phase == 'engineering_handoff':
            state, reason = 'blocked', 'engineering_handoff_failed'
    elif campaign.status == 'running' and freshness != 'current':
        state, reason = 'unknown', 'reconciliation_' + freshness
        phase, action = 'reconciliation', 'verify_campaign_freshness'
    elif campaign.status == 'running' and campaign.next_action == 'founder_strategy_engineering_approval':
        if (execution_task is not None and execution_task.task_type == 'engineering_mission'
                and execution_task.status == 'pending_approval'):
            state, reason = 'pending_approval', 'engineering_task_approval_required'
        else:
            state, reason = 'unknown', 'approval_gate_not_confirmed'
            action = 'verify_campaign_approval_state'
    elif campaign.next_action == 'restore_requirements_clock_lineage':
        state, reason = 'blocked', 'missing_requirements_clock_lineage'
    elif campaign.next_action == 'recover_review_contract':
        state, reason = 'blocked', 'review_dependency_contract_failed'
    elif campaign.next_action == 'restore_independent_reviewer_capacity':
        state, reason = 'blocked', 'evaluator_dispatch_stalled'
    else:
        state, reason = 'recorded', 'lifecycle_not_execution_activity'
    return {'state': state, 'reason': reason, 'observed_at': current.isoformat(),
            'recorded_status': campaign.status, 'recorded_phase': campaign.phase,
            'recorded_next_action': campaign.next_action, 'phase': phase,
            'next_action': action, 'freshness': freshness,
            'last_reconciled_at': heartbeat.isoformat() if heartbeat else None,
            'reconciliation_event_digest': last.event_digest if last else None,
            'claim_boundary': 'A campaign lifecycle and reconciliation heartbeat do not prove active worker execution.'}
