from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from app.services.graph import digest_document as digest
from app.services.method_initial_investigation import require_registered_initial_reviews


def fixture():
    subject = dict(candidate_id='candidate', source_commit='a' * 40,
                   review_scope='scientific_requirements')
    review = dict(subject_digest=digest(subject), verdict='reject', blockers=['Define gate'])
    proposal = {'method': {'gate': 'unresolved'}}
    binding = dict(schema_version='method-initial-investigation-v1', candidate_id='candidate',
        candidate_digest='b' * 64, source_commit='a' * 40, proposal_digest=digest(proposal),
        scientific_approval=False, execution_authority=False,
        findings=[dict(review_digest=digest(review), subject_digest=digest(subject), blocker_index=0,
                       requirement_ref='definitions', verification='Check gate')])
    contract = dict(candidate_id='candidate', candidate_digest='b' * 64, base_ref='a' * 40,
        proposal=proposal, requirements={'definitions': 'Explicit gates'}, findings_digest=digest(binding),
        evidence_catalog={digest(v): v for v in (binding, subject, review)})
    assignment = NS(status='completed', review_digest=digest(review), completed_by='reviewer',
                    assignment_digest='assignment')
    route = NS(subject_digest=digest(subject), subject_type='alpha_strategy_qualification')
    event = NS(event_type='evaluation_completed', actor='reviewer', payload=dict(
        assignment_digest='assignment', review_digest=digest(review), alpha_strategy_review=review))
    db = MagicMock()
    db.execute.return_value.all.return_value = [(assignment, route, event)]
    return db, contract, assignment, route, event


def test_registered_review_required_without_mutating_or_republishing():
    db, contract, *_ = fixture()
    require_registered_initial_reviews(db, contract)
    db.execute.assert_called_once()
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize('defect', ['missing', 'actor', 'subject', 'content', 'assignment', 'status'])
def test_custody_mismatch_rejected(defect):
    db, contract, assignment, route, event = fixture()
    if defect == 'missing':
        db.execute.return_value.all.return_value = []
    elif defect == 'actor':
        event.actor = 'producer'
    elif defect == 'subject':
        route.subject_digest = 'other'
    elif defect == 'content':
        event.payload['alpha_strategy_review'] = {'verdict': 'approve'}
    elif defect == 'assignment':
        event.payload['assignment_digest'] = 'other'
    else:
        assignment.status = 'assigned'
    with pytest.raises(ValueError, match='custody'):
        require_registered_initial_reviews(db, contract)


def test_legacy_contract_needs_no_new_custody_lookup():
    db = MagicMock()
    require_registered_initial_reviews(db, {'evidence_catalog': {}, 'findings_digest': 'legacy'})
    db.execute.assert_not_called()
