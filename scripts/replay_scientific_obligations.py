"""Offline SCI-006 replay. Run with PYTHONPATH=backend and read-only DB access."""
import argparse
import json
from uuid import UUID

from sqlalchemy import select, text

from app.contracts.scientific_obligations import inventory
from app.db.session import SessionLocal
from app.models.evaluator_routing import EvaluationRoute
from app.models.task import Task
from app.services.alpha_method_tasks import verified_method_result
from app.services.evaluator_routing import task_producer_identity, validated_alpha_strategy_reviews
from app.services.graph import digest_document


def replay(db, limit, task_ids):
    query = select(Task).where(Task.task_type == 'alpha_method_design', Task.status == 'succeeded')
    if task_ids:
        query = query.where(Task.id.in_(task_ids))
    seen = set()
    for task in db.scalars(query.order_by(Task.created_at.desc(), Task.id).limit(limit)):
        if task.input_contract['diagnostic'] != 'requirements_feasibility_v1':
            continue
        packet = verified_method_result(task).get('review_packet')
        if not packet:
            continue
        route = db.scalars(select(EvaluationRoute).where(
            EvaluationRoute.subject_id == 'method:' + str(task.id),
            EvaluationRoute.subject_type == 'alpha_strategy_qualification',
            EvaluationRoute.status == 'completed')).one_or_none()
        if not route:
            continue
        reviews = validated_alpha_strategy_reviews(db, route, subject_digest=route.subject_digest,
            producer_agent_id=task_producer_identity(db, task)['agent_id'])
        if not reviews or len(reviews) != 2 or any(
                r.method_verdict.packet_digest != digest_document(packet) for r in reviews):
            raise ValueError('Cannot verify retained review packet ' + str(task.id))
        nodes, issues = inventory(packet['proposal'])
        seen.add(task.id)
        yield dict(task_id=str(task.id), proposal_digest=digest_document(packet['proposal']),
                   historical_verdicts=sorted(r.verdict for r in reviews), obligations=len(nodes),
                   static_issues=len(issues), scientific_approval=False)
    if set(task_ids) - seen:
        raise ValueError('Some selected IDs lack an eligible reviewed packet')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=28)
    parser.add_argument('--task-id', type=UUID, action='append', default=[])
    args = parser.parse_args()
    if not 1 <= args.limit <= 100 or len(args.task_id) > args.limit:
        parser.error('Choose 1..100 records and no more IDs than the limit')
    with SessionLocal() as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        for row in replay(db, args.limit, args.task_id):
            print(json.dumps(row))
