"""Read-only federation of durable logs; never a scheduler or source of task truth."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, literal, or_, select, text, tuple_
from sqlalchemy.exc import DBAPIError

from app.models.agent import Agent
from app.models.governance import ApprovalEvent, TaskApproval
from app.models.mission_control_outbox import MissionControlOutbox
from app.models.observability import AlertRoutingEvent
from app.models.task import Task
from app.models.task_event import TaskEvent
from app.services.backtest_activity import _has_native_receipt
from app.services.knowledge_activity import _cursor as knowledge_cursor
from app.services.knowledge_activity import read_activity
from app.services.task_observation import execution_observation

VERSION = "mission-control-telemetry-v1"
SOURCES = ("tasks", "knowledge", "approvals", "health")
WINDOWS = {"live": 300, "1h": 3600, "1d": 86400, "7d": 604800}
TASK_KINDS = {
    "task_created": "task.created",
    "task_leased": "agent.task.assigned",
    "task_released": "agent.task.released",
    "task_started": "agent.task.started",
    "task_heartbeat": "agent.task.heartbeat",
    "task_completed": "agent.task.completed",
    "task_succeeded": "agent.task.completed",
    "task_failed": "agent.task.failed",
    "task_cancelled": "task.cancelled",
    "task_authority_denied": "task.authority_denied",
    "task_authority_expired": "task.authority_expired",
    "task_provider_capacity_deferred": "task.capacity_deferred",
    "lease_expired": "task.lease_expired",
    "task_requeued": "task.requeued",
    "task_resumed": "task.resumed",
}
APPROVAL_KINDS = {
    f"approval_{kind}"
    for kind in (
        "requested",
        "approved",
        "granted",
        "rejected",
        "expired",
        "consumed",
        "superseded",
        "cancelled",
        "issued",
    )
}


def scope_key(access):
    return hashlib.sha256(
        json.dumps(
            [sorted(access.projects), access.max_access_class, access.actor]
        ).encode()
    ).hexdigest()


def encode(value):
    return base64.urlsafe_b64encode(
        json.dumps(value, separators=(",", ":")).encode()
    ).decode()


def initial(access, window, now):
    if window not in WINDOWS:
        raise HTTPException(422, "Unknown telemetry window")
    return {
        "v": 1,
        "scope": scope_key(access),
        "window": window,
        "since": (now - timedelta(seconds=WINDOWS[window])).isoformat(),
        "until": None if window == "live" else now.isoformat(),
        "positions": {},
    }


def decode(cursor, access, window, now):
    if not cursor:
        return initial(access, window, now)
    try:
        if len(cursor) > 4096:
            raise ValueError
        value = json.loads(base64.urlsafe_b64decode(cursor))
        if not isinstance(value, dict):
            raise TypeError
        if (
            value["v"] != 1
            or value["scope"] != scope_key(access)
            or value["window"] != window
        ):
            raise ValueError
        since = datetime.fromisoformat(value["since"])
        until = datetime.fromisoformat(value["until"]) if value["until"] else now
        if (
            since.tzinfo is None
            or until.tzinfo is None
            or not now - timedelta(days=8) <= since <= until <= now
        ):
            raise ValueError
        if not isinstance(value["positions"], dict) or set(value["positions"]) - set(
            SOURCES
        ):
            raise ValueError
        for name, position in value["positions"].items():
            if name == "knowledge":
                if not isinstance(position, str) or len(position) > 512:
                    raise ValueError
            else:
                if not isinstance(position, list) or len(position) != 2:
                    raise ValueError
                stamp, identifier = position
                if (
                    not since <= datetime.fromisoformat(stamp) <= until
                    or type(identifier) is not int
                    or identifier < 0
                ):
                    raise ValueError
        return value
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError) as exc:
        raise HTTPException(
            409,
            "Telemetry cursor invalid, scope changed or retention expired; reload snapshot.",
        ) from exc


def project_filter(access):
    return (
        literal(True) if "*" in access.projects else Task.project.in_(access.projects)
    )


def envelope(
    source,
    identifier,
    kind,
    stamp,
    now,
    *,
    project=None,
    task_id=None,
    agent_id=None,
    object_id=None,
):
    identifier = str(identifier)
    return {
        "schema_version": VERSION,
        "id": f"{source}:{identifier}",
        "kind": kind,
        "occurred_at": stamp.isoformat() if isinstance(stamp, datetime) else stamp,
        "observed_at": now.isoformat(),
        "source": source,
        "source_event_id": identifier,
        "producer": {
            "tasks": "task-runtime",
            "knowledge": "canonical-evidence-audit",
            "approvals": "governance",
            "health": "observability",
        }[source],
        "project": project,
        "access_class": "internal",
        "fact_class": "recorded_event",
        "task_id": str(task_id) if task_id else None,
        "agent_id": str(agent_id) if agent_id else None,
        "object_id": str(object_id) if object_id else None,
        "correlation_id": str(task_id or object_id) if task_id or object_id else None,
        "causation_id": None,
        "provenance": [{"source": source, "record_id": identifier}],
        "details": {},
        "synthetic": False,
    }


def _mapping(value):
    return value if isinstance(value, dict) else {}


def task_event(db, row, now):
    e = envelope(
        "tasks",
        row.id,
        TASK_KINDS[row.event_type],
        row.created_at,
        now,
        project=row.project,
        task_id=row.task_id,
        agent_id=row.agent_id,
    )
    e["details"] = {
        "attempt": row.attempt_number,
        "source_event_type": row.event_type,
        "parent_task_id": str(row.parent_task_id) if row.parent_task_id else None,
    }
    # A completion may contain zero choices. Only the verified journal detail
    # can establish the decision, never a status change or an outbox hint.
    if row.event_type == "task_completed" and row.task_type in (
        "alpha_discovery",
        "alpha_strategy_review",
    ):
        e["details"]["journal_source"] = row.task_type
    if row.event_type == "task_created" and row.task_type == "alpha_strategy_review":
        e["kind"] = "review.requested"
    # Old attempts must not borrow the latest attempt's receipt.
    if (
        row.task_type == "alpha_research_execution"
        and row.event_type in {"task_completed", "task_succeeded", "task_failed"}
        and row.attempt_number == row.attempt_count
    ):
        task = db.execute(
            select(
                Task.status,
                Task.input_contract["stage"].as_string().label("stage"),
                Task.result["summary"].label("summary"),
                Task.result["downstream_handoff"]["publication_envelope"].label(
                    "publication"
                ),
            ).where(Task.id == row.task_id)
        ).one_or_none()
        summary = _mapping(task.summary) if task is not None else {}
        publication = _mapping(task.publication) if task is not None else {}
        if (
            task is not None
            and task.status in {"succeeded", "failed", "cancelled"}
            and task.stage == "execute"
            and isinstance(summary.get("receipt_digest"), str)
            and re.fullmatch(r"[0-9a-f]{64}", summary["receipt_digest"])
            and _has_native_receipt(
                summary,
                _mapping(summary.get("alpha_campaign_attempt")),
                publication,
                _mapping(publication.get("trial")),
            )
        ):
            e["kind"] = (
                "experiment.failed"
                if row.event_type == "task_failed"
                else "experiment.completed"
            )
            e["details"]["receipt_digest"] = summary.get("receipt_digest")
            e["details"]["claim_boundary"] = (
                "Native terminal receipt, not scientific acceptance or promotion."
            )
    return e


def knowledge_event(row, now):
    kind = {
        "evidence.retrieved": "knowledge.retrieved",
        "context.prepared": "knowledge.context.prepared",
        "relationship.traversed": "knowledge.relationship.traversed",
        "relationship.published": "knowledge.relationship.created",
    }.get(row["kind"], "evidence.published")
    if row["kind"] == "knowledge.published":
        kind = {
            "source": "knowledge.source.registered",
            "claim": "knowledge.claim.published",
            "hypothesis": "research.hypothesis.registered",
            "research_candidate": "research.question.published",
            "belief": "knowledge.belief.published",
            "decision": "governance.decision.published",
        }.get(row["object_type"], kind)
    if (
        row["kind"] == "relationship.published"
        and row.get("predicate") == "contradicts"
    ):
        kind = "knowledge.contradiction.recorded"
    e = envelope(
        "knowledge",
        row["id"],
        kind,
        row["occurred_at"],
        now,
        project=row["project"],
        task_id=row.get("task_id"),
        agent_id=row.get("agent_id"),
        object_id=row["object_id"],
    )
    e["correlation_id"] = row.get("correlation_id") or e["correlation_id"]
    e["details"] = {
        key: row[key]
        for key in (
            "object_type",
            "manifest_id",
            "content_digest",
            "target_digest",
            "edge_digest",
            "direction",
            "step",
            "edge_id",
            "target_id",
            "predicate",
            "channels",
        )
        if row.get(key) is not None
    }
    return e


def read_log(db, access, name, position, since, until, now, limit, focus=None):
    model = {
        "tasks": TaskEvent,
        "approvals": ApprovalEvent,
        "health": AlertRoutingEvent,
    }[name]
    stamp, identifier = position or [since.isoformat(), 0]
    stamp = datetime.fromisoformat(stamp)
    if stamp < since:
        stamp, identifier = since, 0
    if name == "tasks":
        query = (
            select(
                TaskEvent.id,
                TaskEvent.created_at,
                TaskEvent.task_id,
                TaskEvent.agent_id,
                TaskEvent.attempt_number,
                TaskEvent.event_type,
                Task.project,
                Task.task_type,
                Task.attempt_count,
                Task.parent_task_id,
            )
            .join(Task, Task.id == TaskEvent.task_id)
            .where(project_filter(access), TaskEvent.event_type.in_(TASK_KINDS))
        )
    elif name == "approvals":
        query = (
            select(
                ApprovalEvent.id,
                ApprovalEvent.created_at,
                ApprovalEvent.event_type,
                TaskApproval.task_id,
                Task.project,
            )
            .join(TaskApproval, TaskApproval.id == ApprovalEvent.approval_id)
            .join(Task, Task.id == TaskApproval.task_id)
            .where(project_filter(access), ApprovalEvent.event_type.in_(APPROVAL_KINDS))
        )
    else:
        if "*" not in access.projects:
            return [], position, False
        query = select(
            AlertRoutingEvent.id,
            AlertRoutingEvent.created_at,
            AlertRoutingEvent.event_type,
        )
    if focus:
        field = (
            TaskApproval.task_id
            if name == "approvals"
            else TaskEvent.task_id
            if focus[0] == "task"
            else TaskEvent.agent_id
        )
        query = query.where(field == focus[1])
    query = query.where(
        model.created_at >= stamp,
        model.created_at <= until,
        or_(
            model.created_at > stamp,
            and_(model.created_at == stamp, model.id > identifier),
        ),
    )
    rows = db.execute(query.order_by(model.created_at, model.id).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    events = []
    for row in rows:
        if name == "tasks":
            e = task_event(db, row, now)
        else:
            e = envelope(
                name,
                row.id,
                "governance.approval.recorded"
                if name == "approvals"
                else "system.alert.routing",
                row.created_at,
                now,
                project=getattr(row, "project", None),
                task_id=getattr(row, "task_id", None),
            )
            # Do not expose free-form reason, message, payload, actor or service internals.
            e["details"] = (
                {"source_event_type": row.event_type}
                if name == "approvals"
                or row.event_type
                in {
                    "fired",
                    "reopened",
                    "recovered",
                    "silence_expired",
                    "acknowledge",
                    "silence",
                    "unsilence",
                }
                else {}
            )
            if name == "health" and row.event_type in {
                "fired",
                "reopened",
                "recovered",
            }:
                e["kind"] = "system.health.changed"
            if name == "approvals" and row.event_type in {
                "approval_requested",
                "approval_issued",
            }:
                e["kind"] = "governance.approval.requested"
        events.append(e)
    if name == "tasks":
        from app.services.agent_handoffs import bind_handoffs

        bind_handoffs(db, rows, events)
    next_position = [rows[-1].created_at.isoformat(), rows[-1].id] if rows else position
    return events, next_position, more


PUBLICATION_SOURCES = {
    "tasks": "task_events",
    "knowledge": "canonical_evidence_audit_events",
    "approvals": "approval_events",
    "health": "alert_routing_events",
}


def attach_publication_times(db, events):
    """One indexed lookup for already authorized identities. No payload or positions."""
    if not events:
        return
    index = {
        (PUBLICATION_SOURCES[e["source"]], e["source_event_id"]): e for e in events
    }
    outbox = MissionControlOutbox
    try:
        with db.begin_nested():
            db.execute(text("SET LOCAL statement_timeout = 250"))
            rows = db.execute(
                select(outbox.source, outbox.source_event_id, outbox.enqueued_at).where(
                    tuple_(outbox.source, outbox.source_event_id).in_(list(index))
                )
            ).all()
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != "57014":
            raise
        return
    for table, key, stamp in rows:
        index[table, key]["enqueued_at"] = stamp.isoformat()


FOLLOW_SOURCES = {
    "task": ("tasks", "knowledge", "approvals"),
    "agent": ("tasks", "knowledge"),
    "object": ("knowledge",),
}


def read_events(
    db, access, *, cursor=None, window="live", now=None, per_source=25, follow=None
):
    now = now or datetime.now(UTC)
    state = decode(cursor, access, window, now)
    focus = None
    if follow is not None:
        try:
            key, value = follow.split(":")
            focus = key, UUID(value)
            if key not in FOLLOW_SOURCES or str(focus[1]) != value:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "Unknown follow target") from exc
    if cursor and state.get("follow") != follow:
        raise HTTPException(409, "Follow target changed")
    if focus:
        state["follow"] = follow
    since = datetime.fromisoformat(state["since"])
    retention_gap = since < now - timedelta(days=7)
    since = max(since, now - timedelta(days=7))
    until = datetime.fromisoformat(state["until"]) if state["until"] else now
    if until < since:
        raise HTTPException(409, "Historical replay expired; reload snapshot")
    events, statuses, more = [], {}, False
    per_source = max(1, min(per_source, 25))
    for source in FOLLOW_SOURCES[focus[0]] if focus else SOURCES:
        # Public source text does not imply public access to operational activity.
        if access.max_access_class == "public":
            statuses[source] = {"state": "not_authorized"}
            continue
        if source == "health" and "*" not in access.projects:
            statuses[source] = {"state": "not_authorized"}
            continue
        try:
            with db.begin_nested():
                db.execute(text("SET LOCAL statement_timeout = 1200"))
                if source == "knowledge":
                    position = state["positions"].get(source)
                    if position:
                        try:
                            stamp, identifier = json.loads(
                                base64.urlsafe_b64decode(position)
                            )
                            stamp = datetime.fromisoformat(stamp)
                            UUID(identifier)
                            if stamp.tzinfo is None or stamp > until:
                                raise ValueError
                            if stamp < since:
                                position = None
                        except (ValueError, TypeError, UnicodeError) as exc:
                            raise HTTPException(
                                409, "Invalid knowledge cursor; reload snapshot"
                            ) from exc
                    page = read_activity(
                        db,
                        access,
                        cursor=position or knowledge_cursor(since, UUID(int=0)),
                        limit=per_source,
                        now=now,
                        until=until,
                        focus=focus,
                    )
                    items, position, remaining = (
                        [knowledge_event(r, now) for r in page["items"]],
                        page["next_cursor"],
                        page["has_more"],
                    )
                else:
                    items, position, remaining = read_log(
                        db,
                        access,
                        source,
                        state["positions"].get(source),
                        since,
                        until,
                        now,
                        per_source,
                        focus,
                    )
            events.extend(items)
            if position is not None:
                state["positions"][source] = position
            statuses[source] = {
                "state": "catching_up" if remaining else "current",
                "has_more": remaining,
            }
            more = more or remaining
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) != "57014":
                raise
            statuses[source] = {"state": "degraded", "reason": "read_budget_exceeded"}
    if focus:
        events = [
            event for event in events if event.get(f"{focus[0]}_id") == str(focus[1])
        ]
    attach_publication_times(db, events)
    return {
        "schema_version": VERSION,
        "observed_at": now.isoformat(),
        "window": window,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "events": sorted(events, key=lambda e: (e["occurred_at"], e["id"])),
        "sources": statuses,
        "has_more": more,
        "next_cursor": encode(state),
        "replay_cursor": encode({**initial(access, "live", now), "follow": follow}),
        "follow": follow,
        "retention_seconds": 604800,
        "late_commit_replay_seconds": 300,
        "retention_gap": retention_gap,
        "ordering": "Recorded timestamp plus stable source identity; not global commit or causal order.",
        "gaps": [
            "Agent heartbeats are sampled current state, not a durable heartbeat journal.",
            "No inferred handoffs, tool calls, progress percentages or model reasoning.",
            "Late commits outside the live five-minute replay need explicit historical replay within seven days.",
        ],
        "synthetic": False,
    }


def snapshot(db, access, *, now=None, limit=100):
    now = now or datetime.now(UTC)
    query = select(
        Task.id,
        Task.assigned_agent_id,
        Task.attempt_count,
        Task.task_type,
        Task.status,
        Task.lease_expires_at,
        Task.last_execution_heartbeat_at,
    ).where(project_filter(access), Task.status.in_(["leased", "running"]))
    rows = (
        db.execute(query.order_by(Task.id).limit(limit + 1)).all()
        if access.max_access_class != "public"
        else []
    )
    tasks = [
        {
            "id": str(r.id),
            "agent_id": str(r.assigned_agent_id) if r.assigned_agent_id else None,
            "attempt": r.attempt_count,
            "task_type": r.task_type,
            "observation": execution_observation(
                SimpleNamespace(**r._mapping), now=now
            ),
        }
        for r in rows[:limit]
    ]
    agents = []
    agent_rows = (
        db.execute(
            select(Agent.id, Agent.is_enabled, Agent.last_heartbeat_at)
            .order_by(Agent.id)
            .limit(limit + 1)
        ).all()
        if "*" in access.projects and access.max_access_class != "public"
        else []
    )
    for r in agent_rows[:limit]:
        age = (
            (now - r.last_heartbeat_at).total_seconds() if r.last_heartbeat_at else None
        )
        agents.append(
            {
                "id": str(r.id),
                "enabled": r.is_enabled,
                "heartbeat_at": r.last_heartbeat_at.isoformat()
                if r.last_heartbeat_at
                else None,
                "observation": "retired"
                if not r.is_enabled
                else "unknown"
                if age is None or age < 0
                else "current"
                if age <= 180
                else "stale",
            }
        )
    return {
        "schema_version": VERSION,
        "observed_at": now.isoformat(),
        "tasks": tasks,
        "agents": agents,
        "tasks_truncated": len(rows) > limit,
        "agents_truncated": len(agent_rows) > limit,
        "cursor": encode(initial(access, "live", now)),
        "synthetic": False,
        "claim_boundary": "Bounded current observations; use authoritative detail APIs for full state. Events never overwrite this snapshot.",
    }
