"""Separate execution authority expiry from bounded terminal-evidence custody."""
from datetime import datetime, timezone, timedelta
import hmac

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import load_only

from app.models import AlphaCampaign, AlphaResearchMandate, Task
from app.core.security import digest_task_lease_token


def authority_deadline(db, task, seen=None):
    seen = set() if seen is None else seen
    if task.id in seen:
        raise ValueError('Cyclic task authority lineage')
    seen.add(task.id)
    contract = task.input_contract or {}
    deadlines = []
    if task.task_type == 'alpha_method_design':
        raw = contract.get('valid_until')
        if raw:
            deadlines.append(datetime.fromisoformat(raw.replace('Z', '+00:00')))
        import uuid
        if contract.get('mandate_id'):
            mandate = db.get(AlphaResearchMandate, uuid.UUID(str(contract['mandate_id'])))
            if mandate:
                deadlines.append(mandate.valid_until)
    if task.task_type == 'alpha_strategy_review':
        parent_id = contract.get('subject', {}).get('producer_task_id')
        if parent_id:
            import uuid
            parent = db.get(Task, uuid.UUID(str(parent_id)))
            if parent:
                inherited = authority_deadline(db, parent, seen)
                if inherited:
                    deadlines.append(inherited)
    digest = (getattr(task, 'approval_policy', None) or {}).get('campaign_digest')
    if digest:
        # Do not load the full scientific specification to check a lease deadline.
        campaign = db.scalar(select(AlphaCampaign).options(load_only(
            AlphaCampaign.activated_at, AlphaCampaign.budget, AlphaCampaign.status,
            AlphaCampaign.completed_at)).where(AlphaCampaign.campaign_digest == digest))
        if campaign and campaign.activated_at:
            deadlines.append(campaign.activated_at + timedelta(seconds=campaign.budget['max_duration_seconds']))
            if campaign.status in {'completed', 'completed_no_candidate', 'cancelled', 'needs_attention'} and campaign.completed_at:
                deadlines.append(campaign.completed_at)
    return min(deadlines) if deadlines else None


def expire_task(db, task, now=None):
    from app.services.tasks import append_task_event
    now = now or datetime.now(timezone.utc)
    deadline = authority_deadline(db, task)
    if deadline is None or now < deadline or task.status not in {'queued', 'pending_approval', 'leased', 'running'}:
        return False
    task.status = 'failed'
    task.completed_at = now
    task.failure = {'error_category': 'authority_expired', 'retryable': False,
                    'authority_deadline': deadline.isoformat(), 'cleanup_pending': True}
    # Retain only the expired attempt credential for cleanup; status fences execution.
    if task.lease_expires_at:
        task.lease_expires_at = min(task.lease_expires_at, deadline)
    append_task_event(db, task, 'task_authority_expired',
        'Execution authority expired; only terminal checkpoint publication remains permitted.',
        agent_id=task.assigned_agent_id, payload=task.failure)
    return True


def verify_expiry_cleanup(db, task, agent, token):
    expire_task(db, task)
    now = datetime.now(timezone.utc)
    if (task.status != 'failed' or task.failure.get('error_category') != 'authority_expired'
            or task.assigned_agent_id != agent.id or not task.lease_token_digest
            or not task.completed_at or now > task.completed_at + timedelta(hours=24)
            or not hmac.compare_digest(digest_task_lease_token(token), task.lease_token_digest)):
        raise HTTPException(409, 'Expired-attempt cleanup identity is not valid.')
    return now


def reconcile_expired_tasks(db):
    # Lease polling must not hold unrelated, healthy task locks until commit.
    # Flush local campaign closures before refreshing any identity-map objects.
    db.flush()
    eligible = select(Task).where(
        Task.status.in_(['queued', 'pending_approval', 'leased', 'running']),
        Task.task_type.in_(['alpha_method_design', 'alpha_strategy_review']))
    now = datetime.now(timezone.utc)
    due = [t.id for t in db.scalars(eligible).all()
           if (deadline := authority_deadline(db, t)) is not None and deadline <= now]
    if not due:
        return 0
    tasks = db.scalars(eligible.where(Task.id.in_(due)).execution_options(
        populate_existing=True).with_for_update(skip_locked=True)).all()
    return sum(expire_task(db, task) for task in tasks)
