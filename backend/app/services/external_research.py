"""RI-017: version-specific surveillance attribution and bounded external sessions."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select

from app.models import ResearchDailyCycle
from app.models.surveillance import (
    SurveillanceFetchReceipt as Fetch,
    SurveillancePublication as Publication,
    SurveillanceRoutingEvent as Route,
    SurveillanceSource as Source,
)
from app.services.daily_research import (
    _current_publications,
    _current_routes,
    valid_nomination,
)
from app.services.graph import digest_document

PROJECT = "systematic-research"


def classify(item, source, current, route, fetched, now):
    if item.publication_status not in ("published", "corrected"):
        return item.publication_status
    if not source.is_enabled:
        return "source_disabled"
    if not fetched:
        return "missing_fetch_receipt"
    if item.published_at > now:
        return "future_publication"
    if item.published_at < now - timedelta(days=30):
        return "expired"
    if not current:
        return "superseded"
    if not item.assessment or not item.routing.get("proposed_question"):
        return "missing_assessment_or_question"
    if route is None:
        return "awaiting_founder_review"
    if route.decision != "propose_question":
        return route.decision
    return "nominated" if valid_nomination(item, route) else "invalid_nomination"


def funnel(db, *, days=7, publication_id=None, offset=0, limit=50):
    now = datetime.now(UTC)
    start = now - timedelta(days=days)
    scope = (Source.project == PROJECT, Source.access_class == "public")
    stmt = (
        select(Publication, Source, Fetch.id)
        .join(Source, Source.id == Publication.source_id)
        .outerjoin(
            Fetch,
            (Fetch.source_id == Source.id)
            & (
                Fetch.receipt_digest
                == Publication.provenance["fetch_receipt_digest"].astext
            ),
        )
        .where(*scope, Publication.project == PROJECT, Publication.created_at <= now)
        .order_by(Publication.created_at.desc(), Publication.id.desc())
    )
    stmt = stmt.where(
        Publication.id == publication_id
        if publication_id
        else Publication.created_at >= start
    )
    ids = stmt.with_only_columns(Publication.id).order_by(None)
    current = set(
        db.scalars(
            _current_publications(PROJECT, now)
            .with_only_columns(Publication.id)
            .where(Publication.id.in_(ids))
        )
    )
    latest = {}
    routes = {}
    for event in db.scalars(
        select(Route)
        .where(
            Route.publication_id.in_(ids),
            Route.decided_by == "founder-operator",
            Route.created_at <= now,
        )
        .order_by(Route.created_at.desc(), Route.id.desc())
    ):
        latest.setdefault(event.publication_id, event)
        routes[str(event.id)] = event
    selected = defaultdict(list)
    if routes:
        selection = ResearchDailyCycle.digest["selection"]
        for cycle_id, row in db.execute(
            select(ResearchDailyCycle.id, selection).where(
                selection["approval_event_id"].astext.in_(list(routes))
            )
        ):
            event = routes[row["approval_event_id"]]
            if (
                row.get("mode") == "approved_research_intelligence"
                and row.get("publication_id") == str(event.publication_id)
                and row.get("approval_event_digest") == event.event_digest
                and row.get("publication_digest")
                == event.proposal.get("publication_digest")
            ):
                selected[event.publication_id].append(str(cycle_id))
    counts = Counter()
    sources = defaultdict(Counter)
    rows = []
    for i, (item, source, receipt) in enumerate(
        db.execute(stmt.execution_options(yield_per=200))
    ):
        event = latest.get(item.id)
        status = classify(item, source, item.id in current, event, receipt, now)
        if status == "nominated" and selected[item.id]:
            status = "selected"
        counts[status] += 1
        sources[source.source_key]["versions"] += 1
        if offset <= i < offset + limit:
            rows.append(
                dict(
                    publication_id=str(item.id),
                    source=source.source_key,
                    publication_digest=item.content_digest,
                    fetch_id=str(receipt) if receipt else None,
                    assessment_digest=digest_document(item.assessment)
                    if item.assessment
                    else None,
                    routing_event=str(event.id) if event else None,
                    status=status,
                    daily_cycle_ids=selected[item.id],
                    age_hours=int((now - item.created_at).total_seconds() / 3600),
                    owner={
                        "awaiting_founder_review": "founder-operator",
                        "nominated": "daily-director",
                        "selected": "daily-program",
                    }.get(status, "surveillance"),
                )
            )
    if not publication_id:
        for key, fetch in db.execute(
            select(Source.source_key, Fetch)
            .join(Fetch, Fetch.source_id == Source.id)
            .where(*scope, Fetch.fetched_at.between(start, now))
        ):
            sources[key].update(
                entries=fetch.entry_count,
                new=fetch.new_count,
                duplicates=fetch.duplicate_count,
                rejected=fetch.rejected_count,
            )
    return dict(
        as_of=now.isoformat(),
        versions=sum(counts.values()),
        counts=dict(counts),
        sources=dict(sources),
        items=rows,
        offset=offset,
        execution_authority=False,
    )


def external_context(db, mandate, context, now):
    """Only an approved topic or a current, exact founder nomination can seed this lane."""
    seed = mandate.specification["external_seed"]
    identity = " ".join(mandate.objective.casefold().split())
    if seed.get("publication_id"):
        row = db.execute(
            _current_routes(PROJECT, now)
            .where(Publication.id == seed["publication_id"], Route.created_at <= now)
            .limit(1)
        ).first()
        if (
            not row
            or not valid_nomination(*row)
            or row[1].event_digest != seed["approval_digest"]
            or row[0].routing["proposed_question"] != mandate.objective
        ):
            raise HTTPException(
                409, "External nomination changed or no longer eligible."
            )
        identity = row[0].content_digest
    return dict(
        session_key=digest_document({"project": PROJECT, "identity": identity}),
        seed=seed,
        cutoff=mandate.valid_from.isoformat(),
        deadline=mandate.valid_until.isoformat(),
        inventory_digest=digest_document(context["data_availability"]),
        corpus_digest=context["research_intelligence"]["digest"],
        policy="systematic-research/internal; metadata is a lead only",
        search_limit=3 if mandate.specification.get("investigation_mode") == "adaptive_v2" else 2,
        intelligence_steps=4 if mandate.specification.get("investigation_mode") == "adaptive_v2" else 3,
        network_access=False,
        execution_authority=False,
    )
