"""Standby identities have no agent credentials or scheduler registration."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Standby(Base):
    __tablename__ = "arm_a_standby"
    __table_args__ = (
        CheckConstraint("slot BETWEEN 1 AND 5"),
        CheckConstraint("virtual_usdt_cents > 0"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    slot: Mapped[int] = mapped_column(unique=True)
    identity: Mapped[str] = mapped_column(String(40), unique=True)
    virtual_usdt_cents: Mapped[int] = mapped_column(BigInteger)
    session_id: Mapped[UUID] = mapped_column(unique=True, default=uuid4)
    context_id: Mapped[UUID] = mapped_column(unique=True, default=uuid4)
    journal_id: Mapped[UUID] = mapped_column(unique=True, default=uuid4)


class Approval(Base):
    __tablename__ = "arm_a_approvals"
    # A non-null root sentinel makes concurrent first approvals conflict too.
    __table_args__ = (UniqueConstraint("agent_id", "parent"),)

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[UUID] = mapped_column(ForeignKey("arm_a_standby.id"))
    parent: Mapped[str] = mapped_column(String(64))
    contract: Mapped[dict] = mapped_column(JSON)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketFrame(Base):
    __tablename__ = "arm_a_market_frames"

    digest: Mapped[str] = mapped_column(
        ForeignKey("quantitative_producer_receipts.receipt_digest"), primary_key=True
    )
    as_of: Mapped[int] = mapped_column(BigInteger, unique=True)
    signature: Mapped[str] = mapped_column(String(64))


class AttentionLog(Base):
    __tablename__ = "arm_a_attention"

    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("arm_a_standby.id"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    mandate: Mapped[str] = mapped_column(ForeignKey("arm_a_approvals.digest"))
    frame: Mapped[str] = mapped_column(ForeignKey("arm_a_market_frames.digest"))
    at_ms: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[dict] = mapped_column(JSON)
    event: Mapped[dict] = mapped_column(JSON)


class RiskEvent(Base):
    __tablename__ = "arm_a_risk_events"
    __table_args__ = (UniqueConstraint("agent_id", "sequence"),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    intent_id: Mapped[UUID] = mapped_column(unique=True)
    agent_id: Mapped[UUID] = mapped_column(ForeignKey("arm_a_standby.id"))
    sequence: Mapped[int]
    receipt: Mapped[str] = mapped_column(
        ForeignKey("quantitative_producer_receipts.receipt_digest"), unique=True
    )
    signature: Mapped[str] = mapped_column(String(64))
    committed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    projection: Mapped[dict] = mapped_column(JSON)


class DecisionEvent(Base):
    __tablename__ = "arm_a_decision_events"
    __table_args__ = (
        UniqueConstraint("agent_id", "sequence"),
        UniqueConstraint("agent_id", "kind", "source_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    agent_id: Mapped[UUID] = mapped_column(ForeignKey("arm_a_standby.id"))
    sequence: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[str] = mapped_column(String(64))
    request_digest: Mapped[str] = mapped_column(String(64))
    committed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    record: Mapped[dict] = mapped_column(JSON)


class ComparisonEvent(Base):
    """Research evidence is separate from the decision and order streams."""

    __tablename__ = "arm_a_comparisons"
    __table_args__ = (UniqueConstraint("cohort", "kind", "subject"),)
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    cohort: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(80))
    mandate: Mapped[str] = mapped_column(ForeignKey("arm_a_approvals.digest"))
    observed_ms: Mapped[int] = mapped_column(BigInteger)
    record: Mapped[dict] = mapped_column(JSON)


class RiskPolicyEvent(Base):
    __tablename__ = "arm_risk_policies"
    __table_args__ = (UniqueConstraint("stream", "sequence"),)
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    stream: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    parent: Mapped[str] = mapped_column(String(64))
    observed_ms: Mapped[int] = mapped_column(BigInteger)
    record: Mapped[dict] = mapped_column(JSON)
    signature: Mapped[str] = mapped_column(String(128))
