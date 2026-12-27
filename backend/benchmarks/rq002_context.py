"""Offline candidate selection, authorized traversal and context construction."""

import itertools
import re
from time import monotonic
from uuid import UUID

from benchmarks import rq001, rq002, rq002_questions


def pool_query(query):
    tokens = list(
        dict.fromkeys(
            t
            for t in re.findall("[a-z0-9]+", query.lower())
            if len(t) > 2
            and t not in rq002.STOP
            and t not in {"are", "the", "might", "without", "more", "even", "just"}
        )
    )[:14]
    if len(tokens) < 2:
        raise ValueError("insufficient terms")
    return " | ".join(f"({a} & {b})" for a, b in itertools.pairwise(tokens))


def stable(db, req, access, search):
    from app.services.retrieval import (
        EvidenceRetrievalProjection as Row,
    )
    from app.services.retrieval import (
        _authorized_statement,
    )
    from sqlalchemy import func

    document = func.to_tsvector("simple", Row.content_text)
    match = func.to_tsquery("simple", pool_query(req.query))
    statement = (
        _authorized_statement(req, access)
        .where(document.op("@@")(match))
        .order_by(Row.object_id)
        .limit(500)
    )
    candidates = db.scalars(statement).all()
    result = search(db, req, access, paired_projections=candidates, anchor_trace={})
    result["adaptive_trace"] = [
        {
            "pool": rq001.digest(
                [(str(row.object_id), row.content_digest) for row in candidates]
            ),
            "count": len(candidates),
            "selection": pool_query(req.query),
        }
    ]
    return result


def authorized(db, req, access, ids):
    from app.services.retrieval import (
        EvidenceRetrievalProjection as Row,
    )
    from app.services.retrieval import (
        _authorized_statement,
        get_evidence_object,
    )

    scope = req.model_copy(update={"scientific_types": ["paragraph", "section"]})
    result = {}
    if not ids:
        return result
    for row in db.scalars(
        _authorized_statement(scope, access)
        .where(Row.object_id.in_(ids))
        .order_by(Row.object_id)
    ):
        obj = get_evidence_object(db, row.object_id, access, audit=False)
        if (
            row.content_digest != obj.content_digest
            or row.project != obj.project
            or row.access_class != obj.access_class
            or row.content_text != obj.payload["content_text"]
            or row.scientific_type != obj.payload["scientific_type"]
        ):
            raise ValueError("stale navigation")
        result[row.object_id] = obj
    return result


def ref(obj):
    return {
        "object": str(obj.id),
        "digest": obj.content_digest,
        "coordinates": obj.payload["coordinates"],
        "type": obj.payload["scientific_type"],
    }


def traverse(db, req, access, hits):
    from app.models.evidence import CanonicalEvidenceEdge as Edge
    from sqlalchemy import func, or_, select

    frontier = {h["object_id"] for h in hits[:4]}
    seen = set(frontier)
    paths = []
    additions = []
    classes = (
        ["public", "internal"] if access.max_access_class == "internal" else ["public"]
    )
    for hop in (1, 2):
        if not frontier:
            break
        # Only unqualified links or links with an independently visible provenance object.
        from app.models.evidence import CanonicalEvidenceObject as Object

        edges = db.scalars(
            select(Edge)
            .where(
                or_(Edge.subject_id.in_(frontier), Edge.object_id.in_(frontier)),
                Edge.access_class.in_(classes),
                or_(Edge.valid_from.is_(None), Edge.valid_from <= func.now()),
                or_(Edge.valid_until.is_(None), Edge.valid_until > func.now()),
                or_(
                    Edge.provenance_object_id.is_(None),
                    Edge.provenance_object_id.in_(
                        select(Object.id).where(
                            Object.project == req.project,
                            Object.access_class.in_(classes),
                        )
                    ),
                ),
            )
            .order_by(Edge.id)
            .limit(64)
        ).all()
        targets = authorized(
            db,
            req,
            access,
            {i for e in edges for i in (e.subject_id, e.object_id)} - seen,
        )
        for e in edges:
            dest = e.object_id if e.subject_id in frontier else e.subject_id
            if dest in targets:
                paths.append(
                    {
                        "hop": hop,
                        "edge": str(e.id),
                        "predicate": e.predicate,
                        "from": str(e.subject_id),
                        "to": str(e.object_id),
                        "target": ref(targets[dest]),
                    }
                )
        for key, obj in targets.items():
            if obj.payload["scientific_type"] == "paragraph":
                additions.append(
                    {
                        "object_id": key,
                        "project": obj.project,
                        "access_class": obj.access_class,
                        "scientific_type": "paragraph",
                        "text": obj.payload["content_text"],
                        "citation": {
                            "content_digest": obj.content_digest,
                            "coordinates": obj.payload["coordinates"],
                        },
                    }
                )
        seen.update(targets)
        frontier = set(list(targets)[:8])
    return additions, paths


def window(db, req, access, hit):
    from app.models.ingestion import ScientificIngestionJob as Job
    from app.services.retrieval import get_evidence_object
    from sqlalchemy import select

    key = hit["object_id"]
    obj = get_evidence_object(db, key, access, audit=False)
    if (
        obj.content_digest != hit["citation"]["content_digest"]
        or obj.payload["content_text"] != hit["text"]
    ):
        raise ValueError("seed binding")
    native = obj.producer.get("native_id", "").split(":")
    if len(native) != 4 or native[0] != "ingestion" or native[3] != str(key):
        return hit, [ref(obj)]
    ids = db.scalar(
        select(Job.published_object_ids).where(
            Job.id == UUID(native[1]),
            Job.project == req.project,
            Job.access_class == obj.access_class,
        )
    )
    if not ids or key not in ids:
        return hit, [ref(obj)]
    pos = ids.index(key)
    nearby = ids[max(0, pos - 3) : pos + 4]
    parent = obj.payload.get("parent_object_id")
    rows = authorized(
        db, req, access, set(nearby) | ({UUID(parent)} if parent else set())
    )
    return assemble(hit, obj, nearby, rows)


def assemble(hit, obj, nearby, rows):
    parent = obj.payload.get("parent_object_id")
    parts = [obj]
    if (
        parent
        and UUID(parent) in rows
        and rows[UUID(parent)].payload["scientific_type"] == "section"
    ):
        parts.insert(0, rows[UUID(parent)])
    pos = nearby.index(obj.id)
    for group in (reversed(nearby[:pos]), nearby[pos + 1 :]):
        for i in group:
            if i not in rows:
                break
            other = rows[i]
            if (
                other.payload["scientific_type"] != "paragraph"
                or other.payload.get("parent_object_id") != parent
            ):
                break
            parts.append(other)
            break
    if any(
        p.payload["artifact_object_id"] != obj.payload["artifact_object_id"]
        for p in parts
    ):
        raise ValueError("cross-document context")
    parts.sort(
        key=lambda p: (
            p.payload["coordinates"]["page"],
            p.payload["coordinates"]["line_start"],
            str(p.id),
        )
    )
    return dict(hit, text="\n\n".join(p.payload["content_text"] for p in parts)), [
        ref(p) for p in parts
    ]


def combine(original, extra):
    # Keep the original first choice, then take the first novel alternative.
    unique = {}
    for hit in [*original[:1], *extra, *original[1:]]:
        unique.setdefault(hit["citation"]["content_digest"], hit)
    return list(unique.values())[:18]


def experiment(plans):
    mapped = rq002_questions.validate(plans)

    def compare(db, req, access, search):
        arms = {}

        def record(name, run, start):
            arms[name] = dict(run, ms=round(1000 * (monotonic() - start)))

        start = monotonic()
        record("baseline", search(db, req, access), start)
        start = monotonic()
        base = stable(db, req, access, search)
        record("stable", base, start)
        run = base
        if req.query in mapped:
            plan = mapped[req.query]
            other = stable(
                db, req.model_copy(update={"query": plan["query"]}), access, search
            )
            if other["stale"] or other["corpus_digest"] != base["corpus_digest"]:
                raise ValueError("changed rewrite corpus")
            hits = combine(base["hits"], other["hits"])
            run = dict(
                base,
                hits=hits,
                abstained=not hits,
                adaptive_trace=[
                    *base["adaptive_trace"],
                    plan,
                    *other["adaptive_trace"],
                ],
            )
        record("reasoned", run, start)
        if req.query in mapped:
            additions, paths = traverse(db, req, access, run["hits"])
            wanted = set(rq002.terms(req.query))
            hits = (
                sorted(
                    combine(run["hits"], additions),
                    key=lambda h: -len(wanted.intersection(rq002.terms(h["text"]))),
                )
                if additions
                else run["hits"]
            )
            run = dict(
                run,
                hits=hits,
                adaptive_trace=[*run["adaptive_trace"], {"edges": paths}],
            )
        record("traversal", run, start)
        windows = [window(db, req, access, h) for h in run["hits"][:2]]
        record(
            "context",
            dict(
                run,
                hits=[h for h, _ in windows],
                adaptive_trace=[
                    *run["adaptive_trace"],
                    {"windows": [w for _, w in windows]},
                ],
            ),
            start,
        )
        return arms

    return compare
