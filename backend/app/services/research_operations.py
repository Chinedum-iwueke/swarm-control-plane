"""Campaign supervision constrains dispatch, never grants execution authority."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.models import FounderNotification, Task
from app.models.alpha_campaign import (
    AlphaCampaign as Campaign,
)
from app.models.alpha_campaign import (
    AlphaCampaignEvent as Event,
)
from app.services.graph import digest_document
from app.services.research_learning import ASSISTED, HEX, discovery_reports
from app.services.task_observation import execution_observation

MODE = "research_mode_changed"
STEP = "research_task_released"
MODES = Literal["autonomous", "assisted", "guided", "direct"]
OPEN = ("awaiting_activation", "running", "needs_attention")
FIELDS = (
    Task.id,
    Task.task_number,
    Task.task_type,
    Task.status,
    Task.plan_digest,
    Task.attempt_count,
    Task.updated_at,
    Task.lease_expires_at,
    Task.last_execution_heartbeat_at,
)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_campaign_digest: str = Field(pattern=HEX)
    expected_revision: str | None = Field(pattern=HEX)
    mode: MODES
    task_id: UUID | None = None
    plan_digest: str | None = Field(default=None, pattern=HEX)
    attempt_count: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def complete_step(self):
        step = (self.task_id, self.plan_digest, self.attempt_count)
        if any(x is not None for x in step) and not all(x is not None for x in step):
            raise ValueError("Release requires the exact task, plan and attempt.")
        return self


def latest(db, campaign_id):
    return db.scalar(
        select(Event)
        .where(Event.campaign_id == campaign_id, Event.event_type.in_((MODE, STEP)))
        .order_by(Event.sequence.desc())
        .limit(1)
    )


def mode_of(event):
    return event.payload["mode"] if event else "autonomous"


def held(event, task):
    mode = mode_of(event)
    if mode in ("autonomous", "assisted"):
        return False
    release = event.payload.get("released", {}).get(str(task.id))
    return (
        not release
        or release["plan_digest"] != task.plan_digest
        or (mode == "direct" and release["attempt_count"] != task.attempt_count)
    )


def dispatch_allowed(db, task):
    digest = (getattr(task, "approval_policy", None) or {}).get("campaign_digest")
    if not digest:
        return True
    # Never race a mode change or deadlock a director holding the opposite lock.
    cid = db.scalar(
        select(Campaign.id)
        .where(Campaign.campaign_digest == digest)
        .with_for_update(read=True, skip_locked=True)
    )
    return cid is not None and not held(latest(db, cid), task)


def active_controls(db):
    last = (
        select(Event.id.label("event_id"), Event.campaign_id)
        .where(Event.event_type.in_((MODE, STEP)))
        .distinct(Event.campaign_id)
        .order_by(Event.campaign_id, Event.sequence.desc())
        .subquery()
    )
    return db.execute(
        select(
            Event,
            Campaign.id,
            Campaign.campaign_key,
            Campaign.campaign_digest,
            Campaign.status,
            Campaign.phase,
            Campaign.next_action,
        )
        .join_from(Event, last, Event.id == last.c.event_id)
        .join(Campaign, Campaign.id == last.c.campaign_id)
        .where(Campaign.status.in_(OPEN), Event.payload["mode"].astext != "autonomous")
    )


def tasks(db, digest):
    return db.execute(
        select(*FIELDS)
        .where(
            Task.approval_policy["campaign_digest"].astext == digest,
            Task.status.in_(
                ("queued", "running", "leased", "pending_approval", "blocked")
            ),
        )
        .order_by(Task.created_at, Task.id)
    )


def holds(db):
    # Exclude before LIMIT so supervised work cannot starve unrelated queues.
    return [
        task.id
        for event, _, _, digest, *_ in active_controls(db)
        if mode_of(event) in ("guided", "direct")
        for task in tasks(db, digest)
        if task.status == "queued" and held(event, task)
    ]


def apply(db, campaign, command):
    from app.services.alpha_campaign import _append_event

    event = latest(db, campaign.id)
    if (
        campaign.status not in OPEN
        or campaign.campaign_digest != command.expected_campaign_digest
        or (event.event_digest if event else None) != command.expected_revision
    ):
        raise HTTPException(
            409, "Campaign or controls changed. Refresh before continuing."
        )
    body = command.model_dump(mode="json", exclude_none=True)
    kind = MODE
    if command.task_id is not None:
        task = db.execute(
            select(*FIELDS)
            .where(
                Task.id == command.task_id,
                Task.approval_policy["campaign_digest"].astext
                == campaign.campaign_digest,
            )
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if (
            not task
            or task.status != "queued"
            or command.mode != mode_of(event)
            or not held(event, task)
            or task.plan_digest != command.plan_digest
            or task.attempt_count != command.attempt_count
        ):
            raise HTTPException(
                409, "No matching held step. Refresh before continuing."
            )
        kind = STEP
        # Keep only still-queued grants; a changed mode always starts a new generation.
        queued = {
            str(t.id)
            for t in tasks(db, campaign.campaign_digest)
            if t.status == "queued"
        }
        body["released"] = {
            k: v for k, v in event.payload.get("released", {}).items() if k in queued
        }
        body["released"][str(task.id)] = {
            "plan_digest": task.plan_digest,
            "attempt_count": task.attempt_count,
        }
    elif command.mode == mode_of(event):
        raise HTTPException(409, "Mode already selected.")
    return _append_event(db, campaign, kind, "orchestrator", body)


def issue(event, t, now):
    if t.status == "queued":
        if held(event, t):
            return "operator checkpoint"
        if now - max(t.updated_at, event.created_at) >= timedelta(minutes=15):
            return "queued for 15+ minutes; check eligibility and worker availability"
    observation = execution_observation(t, now=now)
    if observation["state"] == "stalled":
        return observation["reason"]
    if t.status == "blocked":
        return "task blocked"


def reconcile_alerts(db, now):
    from app.services.founder_notifications import _insert_once

    current = set()
    for event, cid, key, digest, status, phase, action in active_controls(db):
        incidents = []
        if status == "needs_attention":
            incidents.append((action, phase, ""))
        for t in tasks(db, digest):
            reason = issue(event, t, now)
            if reason:
                incidents.append(
                    (
                        reason,
                        f"{t.task_number} / {t.task_type} / {t.id}",
                        f"{t.plan_digest}:{t.attempt_count}",
                    )
                )
        for reason, subject, attempt in incidents:
            token = "research-stall:" + digest_document(
                {
                    "campaign": digest,
                    "mode": mode_of(event),
                    "subject": subject,
                    "reason": reason,
                    "attempt": attempt,
                }
            )
            current.add(token)
            _insert_once(
                db,
                FounderNotification(
                    kind="alpha_campaign_update",
                    entity_id=cid,
                    state="pending",
                    deduplication_key=token,
                    payload={
                        "campaign_id": str(cid),
                        "state": mode_of(event),
                        "phase": key,
                        "summary": f"{subject}: {reason}. Mission Control > Research modes.",
                    },
                ),
            )
    for (alert,) in db.execute(
        select(FounderNotification).where(
            FounderNotification.state == "pending",
            FounderNotification.deduplication_key.startswith("research-stall:"),
        )
    ):
        if alert.deduplication_key not in current:
            alert.state = "superseded"
            alert.superseded_at = alert.updated_at = now


def snapshot(db, campaign):
    event = latest(db, campaign.id)
    rows = list(tasks(db, campaign.campaign_digest))
    now = datetime.now(UTC)
    kinds = {t.task_type for t in rows}
    # Reports are operator evidence, not verified general rules or model instructions.
    reports = db.scalars(
        select(Event)
        .where(
            Event.event_type == ASSISTED,
            (Event.campaign_id == campaign.id)
            | Event.payload["task_type"].astext.in_(kinds),
        )
        .order_by(Event.created_at.desc())
        .limit(12)
    )
    recent = list(reports) + list(db.scalars(discovery_reports(campaign.id).limit(12)))
    recent.sort(key=lambda e: (e.created_at, e.event_digest), reverse=True)
    return {
        "mode": mode_of(event),
        "revision": event.event_digest if event else None,
        "campaign_digest": campaign.campaign_digest,
        "status": campaign.status,
        "next_action": campaign.next_action,
        "editable": campaign.status in OPEN,
        "execution_authority": False,
        "tasks": [
            {
                **t._asdict(),
                "held": t.status == "queued" and held(event, t),
                "issue": issue(event, t, now) if event else None,
            }
            for t in rows
        ],
        "sources": [
            {
                k: s.get(k)
                for k in ("source_candidate_id", "source_candidate_digest", "question")
            }
            for s in campaign.specification.get("research_queue", [])
        ],
        "reports": [
            {**e.payload, "campaign_id": getattr(e, "campaign_id", campaign.id),
             "event_digest": e.event_digest, "recorded_at": e.created_at}
            for e in recent[:12]
        ],
    }
