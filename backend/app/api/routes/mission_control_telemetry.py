from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Annotated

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


@contextmanager
def read_budget():
    if not _readers.acquire(blocking=False):
        raise HTTPException(503, "Telemetry reader capacity reached; retry later")
    try:
        yield
    finally:
        _readers.release()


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
