from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import require_orchestrator
from app.db.session import get_db
from app.models import Task, TaskEvent
from app.schemas import (
    ExpiredLeaseReapResponse,
    TaskCreate,
    TaskDetailResponse,
    TaskEventResponse,
    TaskMutationResponse,
    TaskResponse,
    TaskResumeRequest,
)
from app.services.governance import rearm_task_approval
from app.services.missions import refresh_mission
from app.services.tasks import (
    compact_task_rows,
    append_task_event,
    build_task,
    persist_new_task,
    reap_expired_leases,
    serialize_task,
)

router = APIRouter(
    prefix="/v1/tasks",
    tags=["tasks"],
    dependencies=[Depends(require_orchestrator)],
)


def _compact_task_payload(item: dict) -> dict:
    contract = item["input_contract"] or {}
    result = item["result"] or {}
    failure = item["failure"] or {}
    item["input_contract"] = {
        key: contract[key]
        for key in ("workflow", "milestone_id")
        if key in contract
    }
    item["expected_outputs"] = []
    item["acceptance_criteria"] = []
    item["approval_policy"] = {}
    item["result"] = {
        key: result[key]
        for key in ("success", "workflow", "base_commit")
        if key in result
    }
    item["failure"] = {
        key: failure[key]
        for key in ("category", "error_category", "message")
        if key in failure
    }
    return item


@router.post(
    "",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_task(
    payload: TaskCreate,
    db: Annotated[Session, Depends(get_db)],
) -> TaskResponse:
    if payload.parent_task_id is not None:
        parent = db.get(Task, payload.parent_task_id)

        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent task not found.",
            )

    task = build_task(payload)

    try:
        persist_new_task(db, task)
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Task creation conflicted with existing data.",
        ) from exc

    db.refresh(task)

    return TaskResponse.model_validate(serialize_task(task))


@router.get(
    "",
    response_model=list[TaskResponse],
)
def list_tasks(
    db: Annotated[Session, Depends(get_db)],
    task_status: Annotated[str | None, Query(alias="status")] = None,
    project: str | None = None,
    assigned_agent_id: uuid.UUID | None = None,
    participating_agent_id: uuid.UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    compact: bool = False,
    active_only: bool = False,
    response: Response = None,
) -> list[TaskResponse]:
    if response is not None:
        # Conservative read boundary. An idle queue may have no mutations for days.
        response.headers["X-Tasks-Observed-At"] = datetime.now(UTC).isoformat()
        response.headers["Cache-Control"] = "no-store"
    statement = select(Task)
    if active_only:
        statement = statement.where(Task.status.in_(["leased", "running"]))

    if task_status is not None:
        statement = statement.where(Task.status == task_status)

    if project is not None:
        statement = statement.where(Task.project == project)
    if assigned_agent_id is not None:
        statement = statement.where(Task.assigned_agent_id == assigned_agent_id)
    if participating_agent_id is not None:
        # A completed/released lease clears assigned_agent_id. Lease events
        # preserve participation without attributing another worker's retry.
        participated = select(TaskEvent.id).where(
            TaskEvent.task_id == Task.id,
            TaskEvent.agent_id == participating_agent_id,
            TaskEvent.event_type == "task_leased",
        ).exists()
        statement = statement.where(or_(Task.assigned_agent_id == participating_agent_id, participated))

    page = statement.order_by(Task.created_at.desc(), Task.id.desc()).offset(offset).limit(limit)
    if compact:
        return [TaskResponse.model_validate(_compact_task_payload(item))
                for item in compact_task_rows(db, page)]
    return [TaskResponse.model_validate(serialize_task(task)) for task in db.scalars(page)]


@router.get("/decision-journal")
def decision_history(
    db: Annotated[Session, Depends(get_db)],
    agent_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
    before: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
    limit: Annotated[int, Query(ge=1, le=25)] = 12,
) -> dict:
    from app.services.decision_journal import TYPES

    # Keep the large worker result out of the index query.
    query = select(
        TaskEvent.id, TaskEvent.task_id, TaskEvent.agent_id, TaskEvent.attempt_number,
        TaskEvent.created_at, Task.task_type, Task.title,
    ).join(Task, Task.id == TaskEvent.task_id).where(
        TaskEvent.event_type == "task_completed", Task.task_type.in_(TYPES),
    )
    if agent_id:
        query = query.where(TaskEvent.agent_id == agent_id)
    if task_id:
        query = query.where(TaskEvent.task_id == task_id)
    if before:
        query = query.where(TaskEvent.id < before)
    records = db.execute(query.order_by(TaskEvent.id.desc()).limit(limit + 1)).all()
    return {
        "items": [
            {"event_id": str(r.id), "task_id": r.task_id, "agent_id": r.agent_id,
             "attempt": r.attempt_number, "recorded_at": r.created_at,
             "task_type": r.task_type, "task_title": r.title}
            for r in records[:limit]
        ],
        "before": str(records[limit - 1].id) if len(records) > limit else None,
    }


@router.get("/decision-journal/{event_id}")
def decision_detail(
    event_id: int, db: Annotated[Session, Depends(get_db)],
) -> dict:
    from app.services.decision_journal import TYPES, journal

    row = db.execute(
        select(TaskEvent, Task.task_type).join(Task, Task.id == TaskEvent.task_id).where(
            TaskEvent.id == event_id, TaskEvent.event_type == "task_completed",
            Task.task_type.in_(TYPES),
        )
    ).first() if 0 < event_id <= 9223372036854775807 else None
    if not row:
        raise HTTPException(404, "Journal source unavailable")
    return journal(*row)


@router.get("/agent-history/{agent_id}", response_model=list[TaskResponse])
def agent_task_history(
    agent_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    current_only: bool = False,
) -> list[TaskResponse]:
    return list_tasks(
        db, assigned_agent_id=agent_id if current_only else None,
        participating_agent_id=None if current_only else agent_id,
        active_only=current_only, offset=offset, limit=limit, compact=True,
    )


@router.post(
    "/reap-expired-leases",
    response_model=ExpiredLeaseReapResponse,
)
def reap_task_leases(
    db: Annotated[Session, Depends(get_db)],
) -> ExpiredLeaseReapResponse:
    inspected, requeued, failed = reap_expired_leases(db)
    db.commit()

    return ExpiredLeaseReapResponse(
        inspected=inspected,
        requeued=requeued,
        failed=failed,
    )


@router.post(
    "/{task_id}/rearm-approval",
    response_model=TaskMutationResponse,
)
def rearm_expired_task_approval(
    task_id: uuid.UUID,
    payload: TaskResumeRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TaskMutationResponse:
    task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    if task.status not in {"pending_approval", "queued"} or not task.approval_required:
        raise HTTPException(
            status_code=409,
            detail=(
                "Only an approval-gated task pending approval or stranded queued "
                "work can be rearmed."
            ),
        )
    rearm_task_approval(db, task, payload.reason)
    event = append_task_event(
        db,
        task,
        "task_approval_rearmed",
        "Expired task approval returned to review.",
        payload={"requested_by": payload.requested_by, "reason": payload.reason},
    )
    db.commit()
    db.refresh(task)
    db.refresh(event)
    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )


@router.post(
    "/{task_id}/resume",
    response_model=TaskMutationResponse,
)
def resume_failed_task(
    task_id: uuid.UUID,
    payload: TaskResumeRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TaskMutationResponse:
    task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    if task.status != "failed":
        raise HTTPException(
            status_code=409,
            detail="Only a failed task can be resumed.",
        )

    previous_attempts = task.attempt_count
    task.max_attempts = max(task.max_attempts, previous_attempts + 1)
    task.completed_at = None
    task.result = {}
    if payload.diagnostic_context:
        task.failure = {
            **task.failure,
            "operator_retry_context": payload.diagnostic_context,
        }
    rearm_task_approval(db, task, payload.reason)
    event = append_task_event(
        db,
        task,
        "task_resumed",
        "Failed task checkpoint resumed by operator.",
        payload={
            "requested_by": payload.requested_by,
            "reason": payload.reason,
            "previous_attempts": previous_attempts,
            "next_attempt": previous_attempts + 1,
            "diagnostic_context": payload.diagnostic_context,
        },
    )
    if task.mission_id is not None:
        refresh_mission(db, task.mission_id)
    db.commit()
    db.refresh(task)
    db.refresh(event)
    return TaskMutationResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        event=TaskEventResponse.model_validate(event),
    )


@router.get(
    "/{task_id}",
    response_model=TaskDetailResponse,
)
def get_task(
    task_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> TaskDetailResponse:
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found.",
        )

    events = db.scalars(
        select(TaskEvent)
        .where(TaskEvent.task_id == task.id)
        .order_by(TaskEvent.id.asc())
    ).all()

    return TaskDetailResponse(
        task=TaskResponse.model_validate(serialize_task(task)),
        events=[TaskEventResponse.model_validate(event) for event in events],
    )
