from __future__ import annotations

import uuid
import logging
from time import monotonic
from app.schemas.task import TaskHeartbeatAck
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import get_current_agent
from app.db.session import get_db
from app.models import Agent, EngineeringMission
from app.schemas import (
    BrokerTicketRequest,
    BrokerTicketResponse,
    ProviderCapacityCircuitResponse,
    ProviderCapacityDeferral,
    ProviderCapacityDeferralResponse,
    TaskCompleteRequest,
    TaskEventResponse,
    TaskExecutionHeartbeatRequest,
    TaskFailRequest,
    TaskLeaseRequest,
    TaskLeaseResponse,
    TaskMutationResponse,
    TaskReleaseRequest,
    TaskResponse,
    TaskStartRequest,
)
from app.schemas.alpha_campaign import (
    AlphaCampaignResponse,
    AlphaCompletedExecutionRecovery,
)
from app.services.broker_tickets import issue_broker_ticket
from app.services.controls import matching_control_scopes
from app.services.evaluator_routing import complete_strategy_review_task
from app.services.governance import rearm_task_approval
from app.services.missions import refresh_mission
from app.services.provider_capacity import claim_due_probes_or_block, open_circuit
from app.services.tasks import (
    append_task_event,
    clear_lease,
    lease_next_task,
    lock_task,
    reap_expired_leases,
    serialize_task,
    verify_task_lease,
)

router = APIRouter(
    prefix="/v1/agent/tasks",
    tags=["agent-task-runtime"],
)


@router.post(
    "/{task_id}/recover-completed-alpha-execution",
    response_model=AlphaCampaignResponse,
)
def recover_completed_alpha_execution(
    task_id: uuid.UUID,
    payload: AlphaCompletedExecutionRecovery,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> AlphaCampaignResponse:
    from app.services.alpha_campaign import (
        recover_completed_execution,
        serialize_campaign,
    )

    task = lock_task(db, task_id)
    campaign = recover_completed_execution(db, task, agent, payload)
    db.commit()
    db.refresh(campaign)
    return AlphaCampaignResponse.model_validate(serialize_campaign(db, campaign))


def _reconcile_task_graph(db: Session, task) -> None:
    if task.task_graph_node_id is None:
        return
    from app.models import TaskGraph, TaskGraphNode
    from app.services.task_graphs import reconcile_graph

    node = db.get(TaskGraphNode, task.task_graph_node_id)
    graph = db.get(TaskGraph, node.graph_id) if node is not None else None
    if graph is not None:
        reconcile_graph(db, graph)


def _record_graph_task_message(db: Session, task, *, succeeded: bool) -> None:
    if task.task_graph_node_id is None:
        return
    from app.models import TaskGraph, TaskGraphNode
    from app.schemas.task_graph import TaskGraphMessageCreate
    from app.services.task_graphs import append_message

    node = db.get(TaskGraphNode, task.task_graph_node_id)
    graph = db.get(TaskGraph, node.graph_id) if node is not None else None
    if graph is None:
        return
    append_message(
        db,
        graph,
        TaskGraphMessageCreate(
            node_key=node.node_key,
            message_type=node.output_type if succeeded else "failure.report",
            sender=node.role,
            recipient="task-graph-controller",
            payload=task.result if succeeded else task.failure,
        ),
    )


def _append_terminal_event(
    db: Session,
    task,
    event_type: str,
    message: str,
    *,
    agent_id: uuid.UUID,
    payload: dict,
):
    from app.services.agent_context import discard_working_memory

    discarded = discard_working_memory(db, task.id)
    return append_task_event(
        db,
        task,
        event_type,
        message,
        agent_id=agent_id,
        payload={**payload, "working_memory_discarded": discarded},
    )


@router.post(
    "/{task_id}/broker-ticket",
    response_model=BrokerTicketResponse,
)
def get_broker_ticket(
    task_id: uuid.UUID,
    payload: BrokerTicketRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> BrokerTicketResponse:
    task = lock_task(db, task_id)
    verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"running"},
    )
    ticket = issue_broker_ticket(
        db,
        task,
        agent,
        secret=get_settings().infrastructure_broker_secret,
    )
    append_task_event(
        db,
        task,
        "broker_ticket_issued",
        "Issued a bounded infrastructure broker ticket.",
        agent_id=agent.id,
        payload={
            "operation": ticket.payload.contract.operation,
            "expires_at": ticket.payload.expires_at.isoformat(),
        },
    )
    db.commit()
    return ticket


@router.post(
    "/lease",
    response_model=TaskLeaseResponse,
)
def lease_task(
    payload: TaskLeaseRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> TaskLeaseResponse:
    paused_scopes = matching_control_scopes(db, agent)
    if paused_scopes:
        db.rollback()
        return TaskLeaseResponse(
            task=None,
            lease_token=None,
            paused=True,
            pause_reasons=[
                scope.reason or "Paused by operator." for scope in paused_scopes
            ],
        )
    # Hold circuit locks through selection, but do not consume a probe on an
    # empty queue: workers only exercise providers when they receive a task.
    provider_probes, provider_blocks = claim_due_probes_or_block(db, agent, claim=False)
    if provider_blocks:
        db.commit()
        return TaskLeaseResponse(
            task=None,
            lease_token=None,
            paused=True,
            pause_reasons=provider_blocks,
        )
    # A restarted worker cannot release its old lease. Reconcile those leases
    # before selecting work so recovery does not depend on an operator call.
    reap_expired_leases(db)
    task, raw_token, _, prior_failure = lease_next_task(
        db,
        agent,
        payload.lease_seconds,
    )

    if task is None:
        # Approval expiry is reconciled before selection. Persist it even when
        # no eligible task remains, or an expired approval stays queued forever.
        db.commit()

        return TaskLeaseResponse(
            task=None,
            lease_token=None,
            provider_probes=provider_probes,
        )

    provider_probes, provider_blocks = claim_due_probes_or_block(db, agent)
    if provider_blocks:
        db.rollback()
        return TaskLeaseResponse(
            task=None,
            lease_token=None,
            paused=True,
            pause_reasons=provider_blocks,
        )
    db.commit()
    db.refresh(task)

    return TaskLeaseResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        lease_token=raw_token,
        prior_failure=prior_failure,
        provider_probes=provider_probes,
    )


@router.post(
    "/{task_id}/defer-provider-capacity",
    response_model=ProviderCapacityDeferralResponse,
)
def defer_provider_capacity(
    task_id: uuid.UUID,
    payload: ProviderCapacityDeferral,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> ProviderCapacityDeferralResponse:
    task = lock_task(db, task_id)
    verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"leased", "running"},
    )
    event = _append_terminal_event(
        db,
        task,
        "task_provider_capacity_deferred",
        "Task deferred without consuming an attempt because provider capacity is exhausted.",
        agent_id=agent.id,
        payload={
            "provider": payload.provider,
            "retry_after_seconds": payload.retry_after_seconds,
        },
    )
    task.attempt_count = max(0, task.attempt_count - 1)
    task.status = "queued"
    task.failure = {}
    task.completed_at = None
    clear_lease(task)
    circuit, notification_created = open_circuit(
        db,
        provider=payload.provider,
        task=task,
        agent=agent,
        failure_summary=payload.failure_summary,
        retry_after_seconds=payload.retry_after_seconds,
    )
    db.commit()
    db.refresh(task)
    db.refresh(circuit)
    return ProviderCapacityDeferralResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
        circuit=ProviderCapacityCircuitResponse.model_validate(circuit),
        notification_created=notification_created,
    )


@router.post(
    "/{task_id}/start",
    response_model=TaskMutationResponse,
)
def start_task(
    task_id: uuid.UUID,
    payload: TaskStartRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> TaskMutationResponse:
    task = lock_task(db, task_id)
    from app.services.alpha_method_tasks import require_current_method_authority
    require_current_method_authority(db, task)

    now = verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"leased"},
    )

    task.status = "running"
    if task.task_type == "founder_request":
        from app.services.conversations import record_planning_started

        record_planning_started(db, task)
    task.started_at = task.started_at or now
    task.last_execution_heartbeat_at = now

    event = append_task_event(
        db,
        task,
        "task_started",
        payload.message,
        agent_id=agent.id,
        payload={},
    )

    db.commit()
    db.refresh(task)
    db.refresh(event)

    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )


@router.post(
    "/{task_id}/heartbeat",
    response_model=TaskMutationResponse | TaskHeartbeatAck,
)
def heartbeat_task(
    task_id: uuid.UUID,
    payload: TaskExecutionHeartbeatRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
    compact: bool = False,
) -> TaskMutationResponse | TaskHeartbeatAck:
    started = monotonic()
    task = lock_task(db, task_id)
    locked = monotonic()
    from app.services.task_expiry import expire_task, authority_deadline
    if expire_task(db, task) or (task.failure or {}).get('error_category') == 'authority_expired':
        db.commit()
        raise HTTPException(409, detail={'code': 'authority_expired'})
    from app.services.alpha_method_tasks import require_current_method_authority
    require_current_method_authority(db, task)

    now = verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"leased", "running"},
    )

    task.last_execution_heartbeat_at = now
    verified = monotonic()
    task.lease_expires_at = now + timedelta(seconds=payload.lease_seconds)
    deadline = authority_deadline(db, task)
    if deadline is not None:
        task.lease_expires_at = min(task.lease_expires_at, deadline)

    event = append_task_event(
        db,
        task,
        "task_heartbeat",
        payload.message,
        agent_id=agent.id,
        payload={
            "progress": payload.progress,
            "lease_expires_at": (task.lease_expires_at.isoformat()),
        },
    )

    ack = TaskHeartbeatAck(task=dict(id=task.id, lease_expires_at=task.lease_expires_at,
        cancel_requested_at=task.cancel_requested_at, cancel_reason=task.cancel_reason)) if compact else None
    db.commit()
    committed = monotonic()
    if committed - started >= 2:
        logging.getLogger(__name__).warning(
            "Slow heartbeat task=%s lock_fetch=%.3fs verification=%.3fs renewal_commit=%.3fs",
            task_id, locked - started, verified - locked, committed - verified)
    if ack is not None:
        return ack
    db.refresh(task)
    db.refresh(event)

    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )


@router.post(
    "/{task_id}/complete",
    response_model=TaskMutationResponse,
)
def complete_task(
    task_id: uuid.UUID,
    payload: TaskCompleteRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> TaskMutationResponse:
    task = lock_task(db, task_id)

    now = verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"running"},
    )
    if task.cancel_requested_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Task graph cancellation is pending; completion is no longer accepted.",
        )

    if task.task_type == 'alpha_discovery':
        from app.contracts.scientific_packet import unpack, FORMAT
        from copy import deepcopy
        summary = payload.result.get('summary', {})
        candidate_packet = summary.get('alpha_discovery_output', {}) if isinstance(summary, dict) else {}
        if isinstance(candidate_packet, dict) and candidate_packet.get('schema_version') == FORMAT:
            try:
                decoded = unpack(candidate_packet, purpose='alpha-discovery-output')
            except (ValueError, TypeError) as exc:
                raise HTTPException(422, 'Invalid discovery evidence transport') from exc
            result = deepcopy(payload.result)
            result['summary']['alpha_discovery_output'] = decoded
            result['summary']['transport_receipt'] = {
                'content_digest': candidate_packet['sha256'], 'bytes': candidate_packet['byte_count'],
                'segment_count': len(candidate_packet['segments']), 'scientific_approval': False}
            payload = payload.model_copy(update={'result': result})
    from app.services.decision_journal import receipt

    complete_strategy_review_task(db, task, agent, payload.result)
    task.status = "succeeded"
    task.result = payload.result
    task.failure = {}
    task.completed_at = now

    event = _append_terminal_event(
        db,
        task,
        "task_completed",
        payload.message,
        agent_id=agent.id,
        payload={
            "result": payload.result,
            **receipt(task, agent.id, payload.result),
        },
    )
    _record_graph_task_message(db, task, succeeded=True)
    clear_lease(task)
    if task.mission_id is not None:
        refresh_mission(db, task.mission_id)
    _reconcile_task_graph(db, task)

    db.commit()
    db.refresh(task)
    db.refresh(event)

    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )


@router.post(
    "/{task_id}/fail",
    response_model=TaskMutationResponse,
)
def fail_task(
    task_id: uuid.UUID,
    payload: TaskFailRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> TaskMutationResponse:
    task = lock_task(db, task_id)
    if payload.failure.get('error_category') == 'authority_expired':
        from app.services.task_expiry import verify_expiry_cleanup
        verify_expiry_cleanup(db, task, agent, payload.lease_token)
        if payload.retryable:
            raise HTTPException(422, 'Expiry cleanup cannot requeue work.')
        evidence = payload.failure.get('execution_evidence', {})
        prior = task.failure.get('execution_evidence')
        if prior is not None and prior != evidence:
            raise HTTPException(409, 'Expiry checkpoint changed on replay.')
        task.failure = {**task.failure, 'execution_evidence': evidence, 'cleanup_pending': False}
        from sqlalchemy import select
        from app.models import TaskEvent
        event = db.scalar(select(TaskEvent).where(TaskEvent.task_id == task.id,
            TaskEvent.attempt_number == task.attempt_count,
            TaskEvent.event_type == 'task_expiry_checkpoint_published').limit(1))
        if event is None:
            event = append_task_event(db, task, 'task_expiry_checkpoint_published',
                'Retained expiry checkpoint published; no execution or scientific acceptance.',
                agent_id=agent.id, payload=task.failure)
        db.commit()
        db.refresh(task)
        return TaskMutationResponse(task=TaskResponse.model_validate(serialize_task(task)),
            event=TaskEventResponse.model_validate(event))

    now = verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"leased", "running"},
    )

    previous_agent_id = task.assigned_agent_id
    failure_payload = {
        **payload.failure,
        "retryable": payload.retryable,
    }

    task.failure = failure_payload

    event = _append_terminal_event(
        db,
        task,
        "task_failed",
        payload.message,
        agent_id=agent.id,
        payload=failure_payload,
    )

    mission = (
        db.get(EngineeringMission, task.mission_id)
        if task.mission_id is not None
        else None
    )
    supervised = mission is not None and mission.supervision_enabled
    if payload.retryable and task.attempt_count < task.max_attempts and not supervised:
        if task.approval_required:
            rearm_task_approval(
                db,
                task,
                "Retryable execution failure requires renewed approval.",
            )
        else:
            task.status = "queued"

        append_task_event(
            db,
            task,
            "task_requeued",
            (
                "Task returned for renewed approval after retryable failure."
                if task.approval_required
                else "Task requeued after retryable failure."
            ),
            agent_id=previous_agent_id,
            payload={"approval_required": task.approval_required},
        )
    else:
        task.status = "failed"
        task.completed_at = now

    _record_graph_task_message(db, task, succeeded=False)
    clear_lease(task)
    if task.mission_id is not None:
        refresh_mission(db, task.mission_id)
    _reconcile_task_graph(db, task)

    db.commit()
    db.refresh(task)
    db.refresh(event)

    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )


@router.post(
    "/{task_id}/release",
    response_model=TaskMutationResponse,
)
def release_task(
    task_id: uuid.UUID,
    payload: TaskReleaseRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> TaskMutationResponse:
    task = lock_task(db, task_id)

    now = verify_task_lease(
        task,
        agent,
        payload.lease_token,
        allowed_statuses={"leased", "running"},
    )

    previous_status = task.status
    leased_attempt_number = task.attempt_count
    attempt_consumed = previous_status == "running"
    effective_attempt_count = (
        task.attempt_count if attempt_consumed else max(0, task.attempt_count - 1)
    )
    if task.cancel_requested_at is not None:
        task.status = "cancelled"
        task.completed_at = now
    else:
        task.status = (
            "queued" if effective_attempt_count < task.max_attempts else "failed"
        )

    if task.status == "failed":
        task.failure = {
            "reason": "lease_released",
            "message": ("Maximum attempts reached when lease was released."),
        }
        task.completed_at = now

    event = _append_terminal_event(
        db,
        task,
        "task_released",
        payload.message,
        agent_id=agent.id,
        payload={
            "previous_status": previous_status,
            "resulting_status": task.status,
            "leased_attempt_number": leased_attempt_number,
            "attempt_consumed": attempt_consumed,
        },
    )

    task.attempt_count = effective_attempt_count
    if task.status == "queued":
        rearm_task_approval(db, task, "A new approval is required after lease release.")

    if task.status in {"queued", "pending_approval"}:
        append_task_event(
            db,
            task,
            "task_requeued",
            "Task requeued after lease release.",
            agent_id=agent.id,
            payload={},
        )

    clear_lease(task)
    _reconcile_task_graph(db, task)

    db.commit()
    db.refresh(task)
    db.refresh(event)

    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )
