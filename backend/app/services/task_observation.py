"""Read-only execution evidence, separate from a task's durable lifecycle."""
from datetime import UTC, datetime


def execution_observation(task, *, now=None, stale_after_seconds=180):
    current = now or datetime.now(UTC)
    status = task.status
    heartbeat = getattr(task, 'last_execution_heartbeat_at', None)
    lease = getattr(task, 'lease_expires_at', None)
    state, reason = 'inactive', 'no_execution_claim'
    if status in {'leased', 'running', 'in_progress', 'executing'}:
        if lease is None or lease.tzinfo is None:
            state, reason = 'unknown', 'missing_or_invalid_lease'
        elif lease <= current:
            state, reason = 'stalled', 'lease_expired'
        elif heartbeat is None or heartbeat.tzinfo is None:
            state, reason = 'unknown', 'missing_or_invalid_execution_heartbeat'
        elif heartbeat > current:
            state, reason = 'unknown', 'future_execution_heartbeat'
        elif (current - heartbeat).total_seconds() > stale_after_seconds:
            state, reason = 'stalled', 'execution_heartbeat_stale'
        elif status == 'leased':
            state, reason = 'awaiting_start', 'valid_lease_not_started'
        else:
            state, reason = 'running', 'valid_lease_and_execution_heartbeat'
    elif status in {'succeeded', 'failed', 'cancelled', 'rejected', 'expired', 'superseded'}:
        state, reason = 'terminal', 'recorded_terminal_state'
    return dict(state=state, reason=reason, recorded_status=status,
                observed_at=current.isoformat(),
                execution_heartbeat_at=heartbeat.isoformat() if heartbeat else None,
                lease_expires_at=lease.isoformat() if lease else None,
                stale_after_seconds=stale_after_seconds,
                claim_boundary='Lease/heartbeat evidence is not proof of scientific completion.')
