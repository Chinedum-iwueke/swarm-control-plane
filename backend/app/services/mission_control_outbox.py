"""Transaction-scoped outbox reader for MC-LIVE-003. No network delivery here."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.mission_control_outbox import MissionControlOutbox


def lock_pending(db: Session, *, limit: int = 100) -> list[MissionControlOutbox]:
    """Lock one bounded batch until commit/rollback, including late commits.

    The dispatcher must persist its replay records and mark dispatched_at in
    the same transaction. A wake-up is never evidence of delivery.
    """
    if not 1 <= limit <= 500:
        raise ValueError("Batch size must be between 1 and 500")
    return list(
        db.scalars(
            select(MissionControlOutbox)
            .where(MissionControlOutbox.dispatched_at.is_(None))
            .order_by(MissionControlOutbox.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
