"""Require canonical evaluator custody before commissioning initial findings."""
from sqlalchemy import select

from app.contracts.method_initial_investigation import SCHEMA, initial_findings
from app.models.evaluator_routing import EvaluationRoute, EvaluationRouteEvent, EvaluatorAssignment
from app.services.graph import digest_document as digest


def require_registered_initial_reviews(db, contract):
    catalog = contract['evidence_catalog']
    binding = catalog.get(contract['findings_digest'], {})
    if binding.get('schema_version') != SCHEMA:
        return
    initial_findings(contract, digest)
    for key in sorted({f['review_digest'] for f in binding['findings']}):
        review = catalog[key]
        rows = db.execute(select(EvaluatorAssignment, EvaluationRoute, EvaluationRouteEvent)
            .join(EvaluationRoute, EvaluationRoute.id == EvaluatorAssignment.route_id)
            .join(EvaluationRouteEvent, EvaluationRouteEvent.route_id == EvaluationRoute.id)
            .where(EvaluatorAssignment.review_digest == key,
                   EvaluatorAssignment.status == 'completed',
                   EvaluationRoute.subject_digest == review['subject_digest'],
                   EvaluationRouteEvent.event_type == 'evaluation_completed',
                   EvaluationRouteEvent.payload['review_digest'].astext == key)).all()
        if not any(
            assignment.status == 'completed'
            and assignment.review_digest == key
            and route.subject_type == 'alpha_strategy_qualification'
            and route.subject_digest == review['subject_digest']
            and event.event_type == 'evaluation_completed'
            and event.actor == assignment.completed_by
            and event.payload.get('assignment_digest') == assignment.assignment_digest
            and event.payload.get('review_digest') == key
            and event.payload.get('alpha_strategy_review') == review
            for assignment, route, event in rows
        ):
            raise ValueError('Initial investigation review lacks canonical completion custody')
