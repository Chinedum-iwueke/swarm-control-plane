from copy import deepcopy
from pathlib import Path
import runpy

import pytest

from swarm_worker.engineering_episode import canonical_digest as digest
from swarm_worker.method_initial_investigation import initial_findings, SCHEMA


def binding():
    subject = dict(candidate_id='candidate', source_commit='a' * 40,
                   review_scope='scientific_requirements')
    review = dict(subject_digest=digest(subject), verdict='reject',
                  blockers=['Define the effective observation estimator.'])
    proposal = {'method': {'estimator': 'unresolved'}}
    document = dict(schema_version=SCHEMA, candidate_id='candidate',
        candidate_digest='b' * 64, source_commit='a' * 40,
        proposal_digest=digest(proposal), scientific_approval=False,
        execution_authority=False, findings=[dict(review_digest=digest(review),
            subject_digest=digest(subject), blocker_index=0,
            requirement_ref='definitions', verification='Replay synthetic cases.')])
    return dict(candidate_id='candidate', candidate_digest='b' * 64,
        base_ref='a' * 40, proposal=proposal, requirements={'definitions': 'Complete gates'},
        findings_digest=digest(document),
        evidence_catalog={digest(v): v for v in (subject, review, document)})


@pytest.fixture(params=['worker', 'backend'])
def validate(request):
    if request.param == 'worker':
        return initial_findings
    path = Path(__file__).parents[2] / 'backend/app/contracts/method_initial_investigation.py'
    return runpy.run_path(str(path))['initial_findings']


def test_exact_binding_preserves_original_review_and_changed_proposal_needs_fresh_review(validate):
    value = binding()
    before = deepcopy(value)
    findings = validate(value, digest, value['proposal'])
    assert findings[0]['message'] == 'Define the effective observation estimator.'
    assert findings[0]['evidence_digest'] == value['findings_digest']
    assert validate(value, digest, {'method': {'estimator': 'corrected'}}) == []
    assert validate(value, digest, value['proposal']) == findings
    assert value == before


@pytest.mark.parametrize('defect', ['candidate', 'proposal', 'missing_review', 'subject',
                                  'duplicate', 'acceptance', 'undeclared', 'index'])
def test_invalid_binding_fails_closed(validate, defect):
    value = binding()
    doc = value['evidence_catalog'].pop(value['findings_digest'])
    finding = doc['findings'][0]
    if defect == 'candidate':
        doc['candidate_id'] = 'other'
    elif defect == 'proposal':
        doc['proposal_digest'] = 'c' * 64
    elif defect == 'missing_review':
        value['evidence_catalog'].pop(finding['review_digest'])
    elif defect in {'subject', 'acceptance'}:
        review = value['evidence_catalog'].pop(finding['review_digest'])
        if defect == 'subject':
            review['subject_digest'] = 'd' * 64
        else:
            review['verdict'] = 'approve'
        finding['review_digest'] = digest(review)
        value['evidence_catalog'][digest(review)] = review
    elif defect == 'duplicate':
        doc['findings'].append(deepcopy(finding))
    elif defect == 'undeclared':
        finding['requirement_ref'] = 'unknown'
    else:
        finding['blocker_index'] = True
    value['findings_digest'] = digest(doc)
    value['evidence_catalog'][digest(doc)] = doc
    with pytest.raises(ValueError):
        validate(value, digest)


def test_history_only_is_not_relabelled_as_actionable(validate):
    value = binding()
    doc = value['evidence_catalog'].pop(value['findings_digest'])
    doc['schema_version'] = 'method-session-retained-review-findings-v1'
    value['findings_digest'] = digest(doc)
    value['evidence_catalog'][digest(doc)] = doc
    assert validate(value, digest) == []
