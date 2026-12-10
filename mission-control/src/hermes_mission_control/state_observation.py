"""Consume backend observations without turning cached evidence into liveness."""
from datetime import datetime


def instant(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed if parsed.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None


def current_execution(record, now, *, allow_leased=False):
    observation = record.get('execution_observation') or {}
    allowed = {'running', 'awaiting_start'} if allow_leased else {'running'}
    if observation.get('state') not in allowed:
        return False
    if record.get('status') not in {'running', 'leased'}:
        return False
    lease = instant(observation.get('lease_expires_at'))
    heartbeat = instant(observation.get('execution_heartbeat_at'))
    observed = instant(observation.get('observed_at'))
    try:
        budget = min(180, float(observation.get('stale_after_seconds', 180)))
    except (TypeError, ValueError):
        return False
    return bool(lease and heartbeat and observed and lease > now
                and 0 <= (now-heartbeat).total_seconds() <= budget
                and 0 <= (now-observed).total_seconds() <= budget)


def campaign_state(campaign, now):
    observation = campaign.get('observation') or {}
    recorded = campaign.get('status', 'unknown')
    if recorded not in {'running', 'needs_attention'}:
        return recorded, False
    if observation.get('state') in {'unknown', 'blocked'}:
        return observation['state'], observation.get('freshness') != 'current'
    stamp = instant(observation.get('last_reconciled_at'))
    if stamp is None or not 0 <= (now-stamp).total_seconds() <= 120:
        return 'unknown', True
    return ('active' if recorded == 'running' else 'blocked'), False
