"""Read-only institutional measurements. Each count and drill-down share a query."""

from datetime import UTC, datetime, timedelta
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import String, and_, case, cast, func, literal, or_, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import aliased

from app.models.evidence import CanonicalEvidenceAuditEvent as Event
from app.models.evidence import CanonicalEvidenceEdge as Edge
from app.models.evidence import (
    CanonicalEvidenceObject as Object,
)
from app.models.evidence import (
    EvidenceLifecycleState,
)
from app.models.ingestion import (
    ScientificIngestionJob as Ingestion,
)
from app.models.ingestion import (
    ScientificIngestionRecovery as Recovery,
)
from app.models.surveillance import (
    SurveillanceFetchReceipt as Fetch,
)
from app.models.surveillance import (
    SurveillanceSource as Source,
)
from app.models.task import Task

WINDOWS = {"current": 900, "1h": 3600, "1d": 86400, "7d": 604800, "30d": 2592000}
TASKS = {
    "synthesis": (
        "Synthesis",
        and_(
            Task.task_type == "alpha_discovery",
            Task.input_contract["stage"].astext == "intelligence",
        ),
    ),
    "hypothesis": (
        "Hypothesis generation",
        and_(
            Task.task_type == "alpha_discovery",
            Task.input_contract["stage"].astext == "hypothesis",
        ),
    ),
    "review": ("Evidence review", Task.task_type == "alpha_strategy_review"),
    "method_design": ("Method design", Task.task_type == "alpha_method_design"),
    "representation": (
        "Representation design",
        and_(
            Task.task_type == "alpha_discovery",
            Task.input_contract["stage"].astext == "representation",
        ),
    ),
    "memory": (
        "Institutional memory updates",
        Task.task_type == "research_memory_sync",
    ),
}
UNAVAILABLE = {
    "analysis": (
        "Experiment analysis",
        "No dedicated, verified analysis-stage activity mapping is recorded.",
    ),
    "contradiction": (
        "Contradiction investigation",
        "A contradiction edge is not evidence of an active investigation.",
    ),
}


def bounds(window, as_of=None, now=None):
    now = now or datetime.now(UTC)
    if window not in WINDOWS:
        raise HTTPException(422, "Unknown activity window")
    end = as_of or now
    if (
        end.tzinfo is None
        or end > now + timedelta(seconds=5)
        or end < now - timedelta(days=1)
    ):
        raise HTTPException(422, "Invalid or expired observation timestamp")
    return end - timedelta(seconds=WINDOWS[window]), end


def project_filter(model, access):
    return (
        literal(True) if "*" in access.projects else model.project.in_(access.projects)
    )


def visible_ids(access):
    classes = (
        ["public"] if access.max_access_class == "public" else ["public", "internal"]
    )
    return (
        select(Object.id)
        .join(EvidenceLifecycleState, EvidenceLifecycleState.object_id == Object.id)
        .where(
            Object.access_class.in_(classes),
            EvidenceLifecycleState.state == "active",
            project_filter(Object, access),
        )
    )


def records(model, stamp, kind, label, *conditions, object_id=None):
    return select(
        model.id.label("id"),
        stamp.label("occurred_at"),
        literal(kind).label("kind"),
        literal(label).label("label"),
        (object_id if object_id is not None else literal(None)).label("object_id"),
    ).where(*conditions)


def measurements(access, window, start, end):
    visible = visible_ids(access)
    edge_visible = lambda column: visible.where(Object.id == column).exists()
    recent = lambda col: and_(col >= start, col <= end)
    result = {}

    def add(key, label, unit, query, section="activity", note=""):
        result[key] = {
            "label": label,
            "unit": unit,
            "query": query,
            "section": section,
            "note": note,
        }

    live = and_(
        Task.status.in_(["running", "in_progress", "executing"]),
        Task.lease_expires_at > end,
        Task.last_execution_heartbeat_at <= end,
        Task.last_execution_heartbeat_at >= end - timedelta(seconds=180),
    )
    for key, (label, condition) in TASKS.items():
        add(
            key,
            label,
            "verified active tasks" if window == "current" else "tasks created",
            records(
                Task,
                Task.created_at,
                "task",
                label,
                condition,
                project_filter(Task, access),
                live if window == "current" else recent(Task.created_at),
            ),
        )
    add(
        "all_tasks",
        "Cognitive tasks",
        "verified active tasks" if window == "current" else "tasks created",
        records(
            Task,
            Task.created_at,
            "task",
            "Cognitive task",
            or_(*(v[1] for v in TASKS.values())),
            project_filter(Task, access),
            live if window == "current" else recent(Task.created_at),
        ),
        "center",
    )
    for key, (label, note) in UNAVAILABLE.items():
        add(key, label, "unavailable", None, note=note)
    classes = (
        ["public"] if access.max_access_class == "public" else ["public", "internal"]
    )
    ingest = and_(
        Ingestion.access_class.in_(classes), project_filter(Ingestion, access)
    )
    add(
        "ingestion",
        "Scientific literature ingestion",
        "jobs received",
        records(
            Ingestion,
            Ingestion.created_at,
            "ingestion",
            "Ingestion job",
            ingest,
            recent(Ingestion.created_at),
        ),
    )
    add(
        "recovery",
        "Knowledge recovery",
        "recovery jobs created",
        records(
            Recovery,
            Recovery.created_at,
            "recovery",
            "Recovery job",
            recent(Recovery.created_at),
        )
        .join(Ingestion, Ingestion.id == Recovery.original_job_id)
        .where(ingest),
    )
    add(
        "surveillance",
        "Journal surveillance",
        "fetch receipts",
        records(
            Fetch,
            Fetch.fetched_at,
            "surveillance",
            "Surveillance fetch",
            recent(Fetch.fetched_at),
        )
        .join(Source, Source.id == Fetch.source_id)
        .where(Source.access_class.in_(classes), project_filter(Source, access)),
        note="Registered public surveillance feeds, not exclusively journals.",
    )
    # Only this typed event writer emits JSON here. Other audit details may be plain text.
    detail = cast(
        case((Event.event_type == "retrieval_returned", Event.detail), else_="{}"),
        JSONB,
    )
    allowed_tasks = select(cast(Task.id, String)).where(project_filter(Task, access))
    add(
        "retrieval",
        "Retrieval",
        "evidence-return events",
        records(
            Event,
            Event.created_at,
            "evidence",
            "Evidence returned by retrieval",
            Event.event_type == "retrieval_returned",
            Event.object_id.in_(visible),
            recent(Event.created_at),
            or_(
                detail["task_id"].astext.is_(None),
                detail["task_id"].astext.in_(allowed_tasks),
            ),
            object_id=Event.object_id,
        ),
        note="One record per source returned, not one per query or proof of use by a model.",
    )

    def objects(key, label, types, section="learning", extra=None, note=""):
        query = records(
            Object,
            Object.created_at,
            "evidence",
            label,
            Object.id.in_(visible),
            Object.object_type.in_(types),
            recent(Object.created_at),
            object_id=Object.id,
        )
        if extra is not None:
            query = query.where(extra)
        add(key, label, "canonical records", query, section, note)

    objects(
        "claims_activity",
        "Claim extraction",
        ["claim"],
        "activity",
        note="Published claims, not extraction attempts.",
    )
    objects("sources", "New sources acquired", ["source"])
    objects("claims", "New scientific claims", ["claim"])
    objects("methods", "New methods identified", ["method"])
    objects("hypotheses", "New hypotheses registered", ["hypothesis"])
    objects(
        "negative",
        "Negative results preserved",
        ["result"],
        extra=Object.payload["outcome"].astext == "negative",
    )
    objects(
        "beliefs",
        "Institutional beliefs revised",
        ["belief"],
        extra=Object.supersedes_object_id.in_(visible),
    )
    add(
        "contradictions",
        "New contradictions discovered",
        "recorded relationships",
        records(
            Edge,
            Edge.created_at,
            "relationship",
            "Recorded contradiction",
            Edge.predicate == "contradicts",
            edge_visible(Edge.subject_id),
            edge_visible(Edge.object_id),
            Edge.access_class.in_(classes),
            or_(
                Edge.provenance_object_id.is_(None),
                edge_visible(Edge.provenance_object_id),
            ),
            or_(Edge.valid_from.is_(None), Edge.valid_from <= end),
            or_(Edge.valid_until.is_(None), Edge.valid_until > end),
            recent(Edge.created_at),
            object_id=Edge.subject_id,
        ),
        "learning",
    )
    subject, prior = aliased(Object), aliased(Object)
    add(
        "reuse",
        "Prior knowledge linked into research",
        "recorded derivations",
        records(
            Edge,
            Edge.created_at,
            "relationship",
            "Prior evidence used in a recorded derivation",
            Edge.predicate == "derived_from",
            edge_visible(Edge.subject_id),
            edge_visible(Edge.object_id),
            Edge.access_class.in_(classes),
            or_(
                Edge.provenance_object_id.is_(None),
                edge_visible(Edge.provenance_object_id),
            ),
            or_(Edge.valid_from.is_(None), Edge.valid_from <= end),
            or_(Edge.valid_until.is_(None), Edge.valid_until > end),
            recent(Edge.created_at),
            object_id=Edge.subject_id,
        )
        .join(subject, subject.id == Edge.subject_id)
        .join(prior, prior.id == Edge.object_id)
        .where(
            prior.created_at < subject.created_at,
            subject.object_type.in_(
                ["hypothesis", "research_candidate", "method", "result", "claim"]
            ),
        ),
        "learning",
        "Explicit derived_from relationships to older knowledge; not proof of model consumption or an inferred causal path.",
    )
    # Expose unsupported measures explicitly rather than substituting successful tasks.
    for key, label, note in [
        (
            "experiments",
            "Experiments completed",
            "Requires terminal BT-009 qualification; successful tasks or run records are not completed experiments.",
        ),
        (
            "awaiting_review",
            "Research findings awaiting review",
            "Missing review records do not establish that review is required.",
        ),
    ]:
        add(key, label, "unavailable", None, "learning", note)
    return result


def read_cognition(
    db,
    access,
    *,
    window="current",
    as_of=None,
    metric=None,
    offset=0,
    limit=25,
    now=None,
):
    start, end = bounds(window, as_of, now)
    specs = measurements(access, window, start, end)
    if metric is not None and metric not in specs:
        raise HTTPException(422, "Unknown cognitive measurement")
    output = {
        "schema_version": "cognitive-activity-v1",
        "as_of": end.isoformat(),
        "since": start.isoformat(),
        "window": window,
    }
    chosen = {metric: specs[metric]} if metric else specs
    entries = []
    deadline = monotonic() + 4
    for key, spec in chosen.items():
        query = spec["query"]
        item = {k: v for k, v in spec.items() if k != "query"}
        count, rows = None, []
        available = query is not None
        if query is not None:
            remaining = deadline - monotonic()
            if remaining <= 0:
                available = False
            else:
                try:
                    with db.begin_nested():
                        # A large corpus cannot hold the whole dashboard request indefinitely.
                        db.execute(
                            text(
                                f"SET LOCAL statement_timeout = {max(1, min(1500, int(remaining * 1000)))}"
                            )
                        )
                        count = db.scalar(
                            select(func.count()).select_from(query.subquery())
                        )
                        if metric:
                            limit = max(1, min(limit, 50))
                            rows = (
                                db.execute(
                                    query.order_by(
                                        query.selected_columns.occurred_at.desc(),
                                        query.selected_columns.id.desc(),
                                    )
                                    .offset(offset)
                                    .limit(limit)
                                )
                                .mappings()
                                .all()
                            )
                except DBAPIError as exc:
                    if getattr(exc.orig, "sqlstate", None) != "57014":
                        raise
                    available, count = False, None
            if not available:
                item["note"] = (
                    "Measurement exceeded its read budget; choose a shorter window or retry this measurement. No count is inferred."
                )
        item.update(key=key, count=count, available=available)
        if metric:
            item["records"] = [
                {
                    **dict(r),
                    "id": str(r["id"]),
                    "object_id": str(r["object_id"]) if r["object_id"] else None,
                    "occurred_at": r["occurred_at"].isoformat(),
                }
                for r in rows
            ]
            item["next_offset"] = (
                offset + len(rows)
                if count is not None and offset + len(rows) < count
                else None
            )
        entries.append(item)
    output["measurements"] = entries
    return output
