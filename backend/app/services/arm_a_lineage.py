"""VM2 execution lineage. Portfolio identity is never inferred from a symbol."""

from sqlalchemy import select
from app.models.arm_a import DecisionEvent


def last_execution(db, agent, portfolio):
    event = db.scalar(
        select(DecisionEvent)
        .where(
            DecisionEvent.agent_id == agent,
            DecisionEvent.kind == "execution",
            DecisionEvent.record["execution"]["portfolio"].as_string()
            == str(portfolio),
        )
        .order_by(DecisionEvent.sequence.desc())
        .limit(1)
    )
    return event.record["execution"] if event else None
