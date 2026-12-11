"""Metadata-only, permission-filtered activity over the existing evidence audit log."""

from __future__ import annotations

import base64
import json
import logging
from datetime import UTC, datetime, timedelta
from functools import wraps
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, load_only

from app.models.agent_context import AgentContextManifest
from app.models.evidence import CanonicalEvidenceAuditEvent as Event
from app.models.evidence import CanonicalEvidenceEdge, EvidenceLifecycleState
from app.models.evidence import CanonicalEvidenceObject as Object
from app.models.task import Task
from app.services.evidence import EvidenceAccessContext
from app.services.lifecycle import INACTIVE_STATES, is_active_expression

KINDS = {
    "created": "knowledge.published",
    "retrieval_returned": "evidence.retrieved",
    "context_locked": "context.prepared",
    "relationship_registered": "relationship.published",
}
LEVELS = {"public": 0, "internal": 1, "restricted": 2, "protected": 3}


def supplemental_activity(function):
    """An optional activity insert cannot roll back valid authoritative work."""

    @wraps(function)
    def record(db, *args, **kwargs):
        # Flush required parent work outside the optional savepoint: its errors must surface.
        db.flush()
        try:
            with db.begin_nested():
                function(db, *args, **kwargs)
                db.flush()
        except SQLAlchemyError:
            logging.getLogger(__name__).warning(
                "Supplemental knowledge activity unavailable: %s", function.__name__
            )

    return record


@supplemental_activity
def record_retrieval(
    db: Session, hits: list[dict], channels: list[str], actor: str, *, task_id=None
) -> None:
    correlation = str(uuid4())
    task = db.get(Task, task_id) if task_id else None
    detail = {"correlation_id": correlation, "channels": channels}
    if task is not None:
        detail.update(
            task_id=str(task.id),
            agent_id=str(task.assigned_agent_id) if task.assigned_agent_id else None,
        )
    for hit in hits:
        db.add(
            Event(
                object_id=hit["object_id"],
                event_type="retrieval_returned",
                actor=actor,
                created_at=datetime.now(UTC),
                detail=json.dumps(detail),
            )
        )
    # The caller commits with its operation; failed/rolled-back operations leave no event.
    db.flush()


@supplemental_activity
def record_context(db: Session, manifest) -> None:
    for item in manifest.context_pack["items"]:
        db.add(
            Event(
                object_id=UUID(item["object_id"]),
                event_type="context_locked",
                actor=manifest.created_by,
                created_at=datetime.now(UTC),
                detail=json.dumps(
                    {
                        "correlation_id": str(manifest.id),
                        "manifest_id": str(manifest.id),
                        "agent_id": str(manifest.agent_id),
                        "task_id": str(manifest.task_id),
                    }
                ),
            )
        )


@supplemental_activity
def record_relationship(db: Session, edge, actor: str) -> None:
    db.add(
        Event(
            object_id=edge.subject_id,
            event_type="relationship_registered",
            actor=actor,
            created_at=datetime.now(UTC),
            detail=json.dumps({"edge_id": str(edge.id)}),
        )
    )


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        return None


def project_event(event, record, observed_at: datetime) -> dict:
    """Never serialize audit detail, source text, queries, prompts or free-form actor strings."""
    try:
        detail = json.loads(event.detail)
    except (ValueError, TypeError):
        detail = {}
    if not isinstance(detail, dict):
        detail = {}
    return {
        "id": str(event.id),
        "kind": KINDS[event.event_type],
        "occurred_at": event.created_at.isoformat(),
        "observed_at": observed_at.isoformat(),
        "object_id": str(record.id),
        "object_type": record.object_type,
        "project": record.project,
        "correlation_id": _uuid(detail.get("correlation_id")),
        "agent_id": _uuid(detail.get("agent_id")),
        "task_id": _uuid(detail.get("task_id")),
        "manifest_id": _uuid(detail.get("manifest_id")),
        "edge_id": _uuid(detail.get("edge_id")),
        "channels": [
            c
            for c in ("exact", "lexical", "vector", "graph")
            if c in detail.get("channels", [])
        ]
        if isinstance(detail.get("channels"), list)
        else [],
    }


def _decode(cursor: str | None, now: datetime):
    if not cursor:
        return now - timedelta(minutes=5), UUID(int=0)
    try:
        timestamp, identifier = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        stamp = datetime.fromisoformat(timestamp)
        if stamp.tzinfo is None or stamp > now or stamp < now - timedelta(days=7):
            raise ValueError
        return stamp, UUID(identifier)
    except (ValueError, TypeError, UnicodeError) as exc:
        raise HTTPException(
            422, "Invalid or expired knowledge activity cursor."
        ) from exc


def _cursor(stamp: datetime, identifier: UUID) -> str:
    return base64.urlsafe_b64encode(
        json.dumps([stamp.isoformat(), str(identifier)]).encode()
    ).decode()


def read_activity(
    db: Session,
    access: EvidenceAccessContext,
    *,
    cursor=None,
    limit=50,
    now=None,
    until=None,
):
    now = now or datetime.now(UTC)
    stamp, identifier = _decode(cursor, now)
    limit = max(1, min(limit, 100))
    # Protected evidence is never part of ambient display, even for an operator.
    classes = [
        key
        for key, rank in LEVELS.items()
        if rank <= min(LEVELS[access.max_access_class], 1)
    ]
    statement = (
        select(Event, Object)
        .options(load_only(Object.id, Object.object_type, Object.project, Object.access_class))
        .join(Object, Object.id == Event.object_id)
        .where(
            Event.event_type.in_(KINDS),
            Object.access_class.in_(classes),
            is_active_expression(),
            Event.created_at >= stamp,
            Event.created_at <= (until or now),
            or_(
                Event.created_at > stamp,
                and_(Event.created_at == stamp, Event.id > identifier),
            ),
        )
    )
    if "*" not in access.projects:
        statement = statement.where(Object.project.in_(access.projects))
    rows = db.execute(
        statement.order_by(Event.created_at, Event.id).limit(limit + 1)
    ).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = []
    for event, record in rows:
        item = project_event(event, record, now)
        if item["task_id"]:
            task = db.get(Task, UUID(item["task_id"]))
            if task is None or (
                "*" not in access.projects and task.project not in access.projects
            ):
                continue
        if event.event_type == "context_locked":
            manifest = (
                db.get(AgentContextManifest, UUID(item["manifest_id"]))
                if item["manifest_id"]
                else None
            )
            task = db.get(Task, manifest.task_id) if manifest else None
            if task is None or (
                "*" not in access.projects and task.project not in access.projects
            ):
                continue
            # Identity comes from the manifest, never unverified audit metadata.
            item.update(agent_id=str(manifest.agent_id), task_id=str(manifest.task_id))
        if event.event_type == "relationship_registered":
            edge = (
                db.get(CanonicalEvidenceEdge, UUID(item["edge_id"]))
                if item["edge_id"]
                else None
            )
            if (
                edge is None
                or edge.access_class not in classes
                or edge.subject_id != record.id
            ):
                continue
            if (edge.valid_from and edge.valid_from > now) or (
                edge.valid_until and edge.valid_until <= now
            ):
                continue
            endpoints = [edge.object_id] + (
                [edge.provenance_object_id] if edge.provenance_object_id else []
            )
            visible = True
            for object_id in endpoints:
                endpoint, lifecycle = (
                    db.get(Object, object_id),
                    db.get(EvidenceLifecycleState, object_id),
                )
                if (
                    not endpoint
                    or (lifecycle is not None and lifecycle.state in INACTIVE_STATES)
                    or endpoint.access_class not in classes
                    or (
                        "*" not in access.projects
                        and endpoint.project not in access.projects
                    )
                ):
                    visible = False
                    break
            if not visible:
                continue
            item.update(target_id=str(edge.object_id), predicate=edge.predicate)
        items.append(item)
    next_cursor = (
        _cursor(rows[-1][0].created_at, rows[-1][0].id)
        if rows
        else _cursor(stamp, identifier)
    )
    return {
        "schema_version": "knowledge-activity-v1",
        "items": items,
        "next_cursor": next_cursor,
        "replay_cursor": _cursor(now - timedelta(minutes=5), UUID(int=0)),
        "has_more": has_more,
        "observed_at": now.isoformat(),
        "replay_boundary": "seven_days; initial_five_minutes; late_commits_require_replay",
        "claim_boundary": "Retrieval is not use; prepared context is not model consumption; publication is not graph projection.",
    }
