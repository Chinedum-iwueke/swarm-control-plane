"""Bounded projections of the campaign ledger and independently ordered task events."""

import re
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import literal_column, or_, select
from sqlalchemy.orm import load_only

from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignEvent
from app.models.task import Task
from app.models.task_event import TaskEvent
from app.services.campaign_observation import OUTCOMES, campaign_observation
from app.services.graph import digest_document
from app.services.mission_control_telemetry import TASK_KINDS

PAGE = 8
TASK_PAGE = 12
CATEGORIES = {
    "control": {
        "research_mode_changed",
        "research_task_released",
        "research_intervention_recorded",
    },
    "forward": {
        "campaign_registered",
        "campaign_activated",
        "method_packet_published",
        "scientific_requirements_published",
        "accepted_requirements_handoff_published",
        "execution_preparation_published",
        "execution_task_created",
        "execution_task_consumed",
        "smoke_outcome_published",
        "coverage_successor_published",
    },
    "review": {
        "method_review_routed",
        "method_adjudication_routed",
        "execution_qualification_reviewed",
        "method_escalation_assessment_routed",
        "method_escalation_assessed",
        "engineering_feedback_routed",
    },
    "rework": {
        "strategy_correction_created",
        "strategy_admission_handoff_correction_created",
        "method_correction_created",
        "coverage_successor_materialized",
        "engineering_scaffold_recovered",
    },
    "retry": {
        "admission_reattestation_requested",
        "campaign_resumed",
        "campaign_reconciliation_recovered",
        "pipeline_task_resume_reconciled",
        "inflight_execution_recovered",
        "strategy_correction_recovery",
        "strategy_admission_handoff_recovery",
        "requirements_recovery_reconciled",
    },
    "retained": {"attempt_retained", "representation_contract_invalid_retained"},
    "failure": {"strategy_engineering_exhausted", "campaign_reconciliation_failed"},
    "blocked": {
        "campaign_needs_attention",
        "requirements_handoff_blocked",
        "method_escalation_assessment_blocked",
        "candidate_deferred",
        "engineering_feedback_deferred",
    },
    "terminal": {"campaign_cancelled", "campaign_completed_no_candidate"},
}
TYPES = {kind: category for category, kinds in CATEGORIES.items() for kind in kinds}
OUTCOME_NAMES = {"positive", "negative", "invalid", "failed", "candidate", "deferred"}


def ledger_page(rows, campaign_id):
    """Input is newest first with a predecessor for the oldest visible record."""
    items = []
    for i, row in enumerate(rows[:PAGE]):
        previous = rows[i + 1] if i + 1 < len(rows) else None
        document = {
            "campaign_id": str(row.campaign_id),
            "sequence": row.sequence,
            "event_type": row.event_type,
            "actor": row.actor,
            "payload": row.payload,
            "previous_digest": row.previous_digest,
        }
        if (
            row.campaign_id != campaign_id
            or digest_document(document) != row.event_digest
            or (
                previous is None
                and (row.sequence != 1 or row.previous_digest is not None)
            )
            or (
                previous is not None
                and (
                    previous.campaign_id != campaign_id
                    or previous.sequence + 1 != row.sequence
                    or previous.event_digest != row.previous_digest
                )
            )
        ):
            raise HTTPException(409, "Campaign ledger discontinuity")
        kind = row.event_type
        data = row.payload
        item = {
            "id": str(row.id),
            "sequence": row.sequence,
            "digest": row.event_digest,
            "previous": row.previous_digest,
            "at": row.created_at,
            "type": kind if kind in TYPES else "other_record",
            "category": TYPES.get(kind, "other"),
        }
        if kind == "attempt_retained":
            if (
                not isinstance(data.get("outcome"), str)
                or data.get("outcome") not in OUTCOME_NAMES
                or not re.fullmatch("[0-9a-f]{64}", str(data.get("attempt_digest")))
            ):
                raise HTTPException(409, "Invalid retained attempt")
            try:
                item["attempt_id"] = str(UUID(str(data.get("attempt_id"))))
            except ValueError as exc:
                raise HTTPException(409, "Invalid retained attempt") from exc
            item.update(attempt_digest=data["attempt_digest"], outcome=data["outcome"])
        items.append(item)
    return items[::-1]


def campaign_loop(db, campaign_id, digest, before=None, task_before=None):
    campaign = db.scalar(
        select(AlphaCampaign)
        .where(AlphaCampaign.id == campaign_id)
        .options(
            load_only(
                AlphaCampaign.id,
                AlphaCampaign.campaign_digest,
                AlphaCampaign.heartbeat_at,
                AlphaCampaign.phase,
                AlphaCampaign.next_action,
                AlphaCampaign.status,
            )
        )
    )
    if not campaign:
        raise HTTPException(404, "Campaign unavailable")
    if campaign.campaign_digest != digest:
        raise HTTPException(409, "Campaign revision changed")
    query = (
        select(AlphaCampaignEvent)
        .where(AlphaCampaignEvent.campaign_id == campaign_id)
        .order_by(AlphaCampaignEvent.sequence.desc())
    )
    reconciliation = db.scalars(
        query.where(AlphaCampaignEvent.event_type.in_(OUTCOMES)).limit(1)
    ).all()
    if before is not None:
        query = query.where(AlphaCampaignEvent.sequence < before)
    rows = db.scalars(query.limit(PAGE + 1)).all()
    events = ledger_page(rows, campaign_id)
    ref = literal_column("(tasks.input_contract ->> 'campaign_id')")
    binding = literal_column("(tasks.approval_policy ->> 'campaign_digest')")
    tasks = (
        select(
            TaskEvent.id,
            TaskEvent.task_id,
            TaskEvent.event_type,
            TaskEvent.created_at,
            TaskEvent.attempt_number,
            TaskEvent.agent_id,
            Task.task_number,
            Task.task_type,
            Task.input_contract["stage"].as_string().label("stage"),
            ref.label("ref"),
            binding.label("binding"),
        )
        .join(Task, Task.id == TaskEvent.task_id)
        .where(
            or_(ref == str(campaign_id), binding == digest),
            TaskEvent.event_type.in_(set(TASK_KINDS) - {"task_heartbeat"}),
        )
    )
    if task_before is not None:
        tasks = tasks.where(TaskEvent.id < task_before)
    # Resolve campaign membership before taking the most recent events.
    # Otherwise LIMIT can drive a backward scan across the entire task log.
    bound = tasks.cte("bound_activity").prefix_with(
        "MATERIALIZED", dialect="postgresql"
    )
    records = db.execute(
        select(bound).order_by(bound.c.id.desc()).limit(TASK_PAGE + 1)
    ).all()
    activity = []
    for r in records[:TASK_PAGE]:
        if r.ref not in (None, str(campaign_id)) or r.binding not in (None, digest):
            raise HTTPException(409, "Conflicting task binding")
        stage = {
            "engineering_mission": "engineering",
            "alpha_strategy_review": "review",
        }.get(r.task_type)
        if r.task_type == "alpha_research_execution" and r.stage in (
            "draft",
            "qualify",
            "execute",
        ):
            stage = r.stage
        activity.append(
            {
                "id": str(r.id),
                "task_id": str(r.task_id),
                "number": r.task_number,
                "attempt": r.attempt_number,
                "stage": stage,
                "type": r.event_type,
                "at": r.created_at,
                "agent_id": str(r.agent_id) if r.agent_id else None,
            }
        )
    now = datetime.now(UTC)
    return {
        "schema_version": "campaign-loop-v1",
        "campaign_id": str(campaign_id),
        "digest": digest,
        "observed_at": now,
        "observation": campaign_observation(campaign, reconciliation, now=now),
        "events": events,
        "more": len(rows) > PAGE,
        "tasks": activity,
        "more_tasks": len(records) > TASK_PAGE,
        "before": before,
        "task_before": str(task_before) if task_before is not None else None,
    }
