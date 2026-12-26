from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import require_orchestrator
from app.db.session import get_db
from app.services.evidence import ORCHESTRATOR_ACCESS
from app.services.mission_control_telemetry import read_events, snapshot

router = APIRouter(
    prefix="/v1/mission-control/telemetry",
    tags=["mission-control"],
    dependencies=[Depends(require_orchestrator)],
)
_readers = BoundedSemaphore(2)
_inspectors = BoundedSemaphore(2)


@contextmanager
def read_budget(pool=None):
    pool = pool or _readers
    if not pool.acquire(blocking=False):
        raise HTTPException(503, "Telemetry reader capacity reached; retry later")
    try:
        yield
    finally:
        pool.release()


@router.get("/events")
def events(
    db: Annotated[Session, Depends(get_db)],
    cursor: str | None = Query(None, max_length=4096),
    window: str = Query("live", pattern="^(live|1h|1d|7d)$"),
):
    with read_budget():
        db.execute(text("SET TRANSACTION READ ONLY"))
        return read_events(db, ORCHESTRATOR_ACCESS, cursor=cursor, window=window)


@router.get("/snapshot")
def current_snapshot(db: Annotated[Session, Depends(get_db)]):
    with read_budget():
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = 1500"))
        return snapshot(db, ORCHESTRATOR_ACCESS)


@router.get("/changes")
def changes(
    db: Annotated[Session, Depends(get_db)],
    cursor: str | None = Query(None, max_length=64),
    limit: int = Query(256, ge=1, le=500),
):
    from app.services.live_replay import replay

    with read_budget():
        return replay(db, cursor, limit)


@router.get("/inspection")
def inspection(
    db: Annotated[Session, Depends(get_db)],
    campaign_id: UUID | None = None,
    task_id: UUID | None = None,
    attempt: int | None = Query(None, ge=0, le=2147483647),
    offset: int = Query(0, ge=0, le=100000),
):
    from app.services.live_inspection import inspect_execution

    with read_budget(_inspectors):
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = 2000"))
        return inspect_execution(db, campaign_id, task_id, attempt, offset)
