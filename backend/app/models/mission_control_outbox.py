"""Internal invalidations. Consumers must authorize reads of the original record."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class MissionControlOutbox(Base):
    __tablename__ = "mission_control_outbox"
    __table_args__ = (
        UniqueConstraint("source", "source_event_id", name="uq_mc_outbox_event"),
        Index(
            "ix_mc_replay_position",
            "position",
            unique=True,
            postgresql_where=text("position IS NOT NULL"),
        ),
        Index(
            "ix_mc_outbox_pending", "id", postgresql_where=text("dispatched_at IS NULL")
        ),
    )

    # Sequence allocation order is NOT commit order. Always scan pending rows.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    schema_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    source: Mapped[str] = mapped_column(String(64))
    source_event_id: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    position: Mapped[int | None] = mapped_column(BigInteger)


class ReplayHead(Base):
    __tablename__ = "mc_replay_head"
    __table_args__ = (CheckConstraint("singleton"),)

    singleton: Mapped[bool] = mapped_column(primary_key=True)
    epoch: Mapped[UUID]
    position: Mapped[int] = mapped_column(BigInteger)
    heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
