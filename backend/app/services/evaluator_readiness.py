"""Evaluator availability is operational evidence, not scientific authority."""
from datetime import UTC, datetime

from sqlalchemy import select

from app.models import Agent
from app.models.evaluator_routing import EvaluatorAssignment, EvaluatorProfile
from app.models.task import Task
from app.services.agents import calculate_presence
from app.services.task_observation import execution_observation

DISPATCH_GRACE_SECONDS = 120
STALL_CATEGORY = 'evaluator_dispatch_stalled'


def profile_readiness(profile, agent, *, now=None):
    if agent is None:
        return 'agent_missing'
    presence = calculate_presence(agent, now)
    if presence != 'online':
        return 'agent_' + presence
    if (profile.status != 'active' or profile.machine != agent.machine
            or profile.runtime != '/'.join(filter(None, [agent.runtime, agent.runtime_version]))):
        return 'evaluator_identity_drift'
    if not set(profile.capabilities).issubset(set(agent.capabilities)):
        return 'evaluator_capability_drift'
    return None


def assignment_blocker(profile, agent, task, *, now=None):
    if task is not None and task.status == 'failed' and (getattr(task, 'failure', None) or {}).get(
            'detail') == 'Cyclic definition dependencies':
        return 'review_dependency_contract_failed'
    current = now or datetime.now(UTC)
    reason = profile_readiness(profile, agent, now=current) if profile else 'profile_missing'
    # Long-running workers report task heartbeats independently of idle polling.
    if task is not None and task.status in {'leased', 'running'} and agent is not None:
        observation = execution_observation(task, now=current)
        if (agent.is_enabled and profile is not None and profile.status == 'active'
                and profile.machine == agent.machine
                and profile.runtime == '/'.join(filter(None, [agent.runtime, agent.runtime_version]))
                and set(profile.capabilities).issubset(set(agent.capabilities))
                and str(task.assigned_agent_id) == str(profile.agent_id)
                and observation['state'] in {'running', 'awaiting_start'}):
            return None
    if reason:
        return reason
    if task is None:
        return 'review_task_missing'
    if task.status in {'queued', 'pending_approval'}:
        created = task.created_at
        if created is None or created.tzinfo is None or created > current:
            return 'dispatch_timestamp_unknown'
        if (current-created).total_seconds() > DISPATCH_GRACE_SECONDS:
            return 'review_task_unclaimed' if task.status == 'queued' else 'review_task_awaiting_approval'
    elif task.status in {'leased', 'running'}:
        observation = execution_observation(task, now=current)
        if observation['state'] in {'unknown', 'stalled'}:
            return observation['reason']
    elif task.status in {'failed', 'cancelled', 'expired', 'rejected', 'superseded'}:
        return 'review_task_' + task.status
    elif task.status == 'succeeded':
        completed = task.completed_at
        if completed is None or completed.tzinfo is None or completed > current:
            return 'review_completion_timestamp_unknown'
        if (current-completed).total_seconds() > DISPATCH_GRACE_SECONDS:
            return 'review_receipt_unreconciled'
    return None


def reconcile_dispatch(db, route, *, now=None):
    """Retain assigned identities and tasks; emit only changed operational states."""
    if route.status != 'assigned' or route.subject_type != 'alpha_strategy_qualification':
        return
    current = now or datetime.now(UTC)
    blocked = []
    assignments = db.scalars(select(EvaluatorAssignment).where(
        EvaluatorAssignment.route_id == route.id,
        EvaluatorAssignment.status == 'assigned')).all()
    for assignment in assignments:
        profile = db.get(EvaluatorProfile, assignment.evaluator_profile_id)
        agent = db.get(Agent, profile.agent_id) if profile else None
        task = db.scalar(select(Task).where(Task.task_number == f'AR-{assignment.id}'))
        reason = assignment_blocker(profile, agent, task, now=current)
        if reason:
            blocked.append(dict(assignment_id=str(assignment.id), review_kind=assignment.review_kind,
                agent_id=str(profile.agent_id) if profile else None,
                task_id=str(task.id) if task else None, reason=reason))
    from app.services.evaluator_routing import append_event
    if blocked:
        payload = dict(category=STALL_CATEGORY,
            assignments=sorted(blocked, key=lambda v:v['assignment_id']),
            owner='evaluator_runtime_operator',
            recovery_condition='Restore the exact independent evaluator heartbeat/capabilities and task dispatch; do not substitute a producer or silently reassign identity.',
            dispatch_grace_seconds=DISPATCH_GRACE_SECONDS)
        if any(item['reason'] == 'review_dependency_contract_failed' for item in blocked):
            payload.update(owner='review_contract_operator',
                recovery_condition='Verify retained review dependencies and restore publication for the same assigned reviewer.')
        if route.blocked_reason != payload:
            route.blocked_reason = payload
            append_event(db, route, 'evaluator_dispatch_stalled', 'evaluator-router', payload)
    elif route.blocked_reason.get('category') == STALL_CATEGORY:
        prior = route.blocked_reason
        route.blocked_reason = {}
        append_event(db, route, 'evaluator_dispatch_recovered', 'evaluator-router',
                     {'prior_blocker': prior, 'assigned_identities_preserved': True})
