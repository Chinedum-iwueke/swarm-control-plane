"""Revision-bound overview of the authorized projection. No raw evidence payloads."""

from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select, text

from app.models.graph import EvidenceGraphProjectionEdge as Edge
from app.models.graph import EvidenceGraphProjectionNode as Node
from app.models.graph import EvidenceGraphProjectionState
from app.services.graph import (
    PROJECTION_NAME,
    _landscape_access_classes,
    _landscape_node_scope,
    _node_response,
    _validate_landscape_project,
    graph_corpus_digest,
)
from app.services.retrieval import corpus_epoch


def _revision(db):
    state = db.scalar(
        select(EvidenceGraphProjectionState)
        .where(EvidenceGraphProjectionState.projection_name == PROJECTION_NAME)
        .execution_options(populate_existing=True)
    )
    if (
        not state
        or (state.source_epoch and state.source_epoch != corpus_epoch(db))
        or (not state.source_epoch and state.corpus_digest != graph_corpus_digest(db))
    ):
        raise HTTPException(409, "Knowledge projection missing or stale")
    return state.corpus_digest


def _bridges(db, visible, access, at):
    # Endpoints AND provenance must be in the same authorized population.
    source, target, provenance = visible.alias(), visible.alias(), visible.alias()
    stmt = (
        select(source.c.object_type, target.c.object_type, Edge.predicate, func.count())
        .select_from(Edge)
        .join(source, source.c.object_id == Edge.subject_id)
        .join(target, target.c.object_id == Edge.object_id)
        .join(provenance, provenance.c.object_id == Edge.provenance_object_id)
        .where(
            Edge.access_class.in_(_landscape_access_classes(access)),
            or_(Edge.valid_from.is_(None), Edge.valid_from <= at),
            or_(Edge.valid_until.is_(None), Edge.valid_until > at),
        )
        .group_by(source.c.object_type, target.c.object_type, Edge.predicate)
        .order_by(
            func.count().desc(),
            source.c.object_type,
            target.c.object_type,
            Edge.predicate,
        )
        .limit(1001)
    )
    return [
        {"source": s, "target": t, "predicate": p, "count": n}
        for s, t, p, n in db.execute(stmt)
    ]


_overview_lock = Lock()
_overview = None


def atlas(db, access, *, kind=None, project=None, q=None, after=None, revision=None):
    # Cache only the default, revision-checked PostgreSQL overview. Never reuse
    # it for another access scope or across an edge validity transition.
    global _overview
    if (
        any((kind, project, q, after, revision))
        or db.get_bind().dialect.name != "postgresql"
    ):
        return _read(
            db, access, kind=kind, project=project, q=q, after=after, revision=revision
        )
    if not _overview_lock.acquire(timeout=12):
        raise HTTPException(503, "Atlas overview is being refreshed")
    try:
        db.execute(text("SET LOCAL statement_timeout = 3500"))
        key = (
            db.get_bind(),
            access.max_access_class,
            frozenset(access.projects),
            _revision(db),
        )
        if _overview and _overview[0] == key and monotonic() < _overview[1]:
            return {**_overview[2], "observed_at": datetime.now(UTC)}
        result = _read(db, access, revision=key[-1])
        timed = db.scalar(
            select(Edge.edge_id)
            .where(or_(Edge.valid_from.is_not(None), Edge.valid_until.is_not(None)))
            .limit(1)
        )
        if timed is None:
            _overview = (key, monotonic() + 120, result)
        return result
    finally:
        _overview_lock.release()


def _read(
    db,
    access,
    *,
    kind=None,
    project=None,
    q=None,
    after: UUID | None = None,
    revision=None,
):
    _validate_landscape_project(access, project)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET LOCAL statement_timeout = 3500"))
    current = _revision(db)
    if (revision and revision != current) or (
        after and (not revision or not (kind or q))
    ):
        raise HTTPException(409, "Atlas revision changed. Reopen the overview.")
    at = datetime.now(UTC)
    base = _landscape_node_scope(
        select(Node.object_id, Node.object_type), access, project
    )
    overview = not (kind or q)
    if kind:
        base = base.where(Node.object_type == kind)
    if q:
        base = base.where(Node.label.icontains(q, autoescape=True))
    # Keep the authorized selection inline. A materialized CTE referenced
    # three times loses the projection's primary key lookup on skewed corpora.
    visible = base.subquery()
    groups = db.execute(
        select(visible.c.object_type, func.count())
        .group_by(visible.c.object_type)
        .order_by(visible.c.object_type)
    ).all()
    pg = db.get_bind().dialect.name == "postgresql"
    if overview and pg:
        # Full-corpus authorization checks span three joins for each edge.
        db.execute(text("SET LOCAL statement_timeout = 12000"))
    bridges = _bridges(db, visible, access, at) if overview else []
    if overview and pg:
        db.execute(text("SET LOCAL statement_timeout = 6000"))
    # Round-robin representation keeps rare decisions beside high-volume sources.
    stmt = base.with_only_columns(Node)
    if after:
        stmt = stmt.where(Node.object_id > after)
    limit = 2000 if overview else 500
    if overview:
        # Sort identifiers and types only. Load labels for the visible page.
        ids = db.scalars(
            base.with_only_columns(Node.object_id)
            .order_by(
                func.row_number().over(
                    partition_by=Node.object_type, order_by=Node.object_id
                ),
                Node.object_id,
            )
            .limit(limit + 1)
        ).all()
        by_id = {
            n.object_id: n for n in db.scalars(stmt.where(Node.object_id.in_(ids)))
        }
        if len(by_id) != len(ids):
            raise HTTPException(409, "Atlas revision changed during read")
        records = [by_id[key] for key in ids]
    else:
        records = db.scalars(stmt.order_by(Node.object_id).limit(limit + 1)).all()
    if _revision(db) != current:
        raise HTTPException(409, "Atlas revision changed during read")
    return {
        "scope": "canonical",
        "revision": current,
        "observed_at": at,
        "communities": [{"type": t, "count": n} for t, n in groups],
        "bridges": bridges[:1000],
        "bridges_truncated": len(bridges) > 1000,
        "nodes": [_node_response(n) for n in records[:limit]],
        "next": str(records[limit - 1].object_id)
        if not overview and len(records) > limit
        else None,
    }
