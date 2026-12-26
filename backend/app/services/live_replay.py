"""One database-serialized replay log. NOTIFY only shortens the wait."""

import logging
from contextlib import asynccontextmanager
from threading import Event, Thread
from time import monotonic

import psycopg
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, engine
from app.models.mission_control_outbox import MissionControlOutbox as Entry
from app.models.mission_control_outbox import ReplayHead
from app.services.mission_control_outbox import lock_pending

LOG = logging.getLogger(__name__)
BATCH = 256
RETENTION = 100_000


def dispatch(db: Session, *, retention=RETENTION) -> int:
    # Serialize position assignment through commit, including across API replicas.
    head = db.scalar(select(ReplayHead).with_for_update(skip_locked=True))
    if head is None:
        return 0
    rows = lock_pending(db, limit=BATCH)
    now = db.scalar(select(func.clock_timestamp()))
    for row in rows:
        head.position += 1
        row.position = head.position
        row.dispatched_at = now
    head.heartbeat = now
    if rows and head.position > retention:
        db.execute(
            text("DELETE FROM mission_control_outbox WHERE position <= :floor"),
            {"floor": head.position - retention},
        )
    return len(rows)


def replay(db: Session, cursor: str | None, limit: int = BATCH) -> dict:
    # Use one repeatable snapshot for retention checks and the page itself.
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    db.execute(text("SET LOCAL statement_timeout = 1500"))
    head = db.scalars(select(ReplayHead)).one()
    now = db.scalar(select(func.clock_timestamp()))
    if not head.heartbeat or not 0 <= (now - head.heartbeat).total_seconds() < 15:
        return {"status": "offline"}
    epoch = str(head.epoch)
    latest = f"{epoch}:{head.position}"
    page = {"status": "ok", "cursor": latest, "events": [], "more": False}
    if cursor is None:
        return page
    prefix, _, value = cursor.partition(":")
    start = int(value) if value.isascii() and value.isdecimal() else -1
    if prefix != epoch or not 0 <= start <= head.position:
        return dict(page, status="reset")
    rows = db.scalars(
        select(Entry)
        .where(Entry.position > start)
        .order_by(Entry.position)
        .limit(limit)
    ).all()
    if len(rows) != min(limit, head.position - start):
        return dict(page, status="reset")
    for row in rows:
        start += 1
        if row.position != start:
            return {"status": "reset", "cursor": latest, "events": [], "more": False}
        page["events"].append(
            {
                "position": str(start),
                "source": row.source,
                "source_event_id": row.source_event_id,
                "entity_id": row.entity_id,
                "occurred_at": row.occurred_at,
                "dispatched_at": row.dispatched_at,
            }
        )
    return dict(page, cursor=f"{epoch}:{start}", more=start < head.position)


def run(stop: Event):
    delay = 1
    while not stop.is_set():
        try:
            with psycopg.connect(
                engine.url.render_as_string(hide_password=False).replace(
                    "postgresql+psycopg://", "postgresql://", 1
                ),
                application_name="mc_live_listener",
                autocommit=True,
                connect_timeout=4,
            ) as listener:
                listener.execute("LISTEN mission_control_outbox_v1")
                while not stop.is_set():
                    with SessionLocal.begin() as db:
                        db.execute(text("SET LOCAL statement_timeout = 3000"))
                        count = dispatch(db)
                    delay = 1
                    if count < BATCH:
                        # Coalesce bursts. Timeout recovers missed notifications.
                        before = monotonic()
                        list(listener.notifies(timeout=2, stop_after=1))
                        stop.wait(max(0, 0.1 - (monotonic() - before)))
        except Exception as exc:  # noqa: BLE001 - keep supervisor alive without logging credentials
            LOG.warning("Live dispatcher unavailable (%s)", type(exc).__name__)
            stop.wait(delay)
            delay = min(delay * 2, 30)


@asynccontextmanager
async def lifespan(app):
    stop = Event()
    thread = Thread(target=run, args=(stop,), name="mc-live-dispatch", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)
