from copy import deepcopy
import pytest
from swarm_worker.design_decisions import bind_decisions


PLAN = {'scientific_requirements': {'minimum_test_bars': 1000},
        'scientific_specification': {'estimator': 'Fully defined estimator'}}
DECISIONS = [{'paths': ['scientific_requirements.minimum_test_bars', 'scientific_specification.estimator'],
    'classification': 'proposed_design_choice', 'justification': 'A prospective derivation requiring review.',
    'alternatives': ['Larger partition with different uncertainty tradeoffs.'],
    'evidence_digests': [], 'limitations': 'Not an observed effect and not independently accepted.'}]


def test_choices_bind_exact_content_not_founder_authority():
    result = bind_decisions(PLAN, DECISIONS, [])
    assert not result['scientific_approval'] and not result['execution_authority']
    assert len(result['decisions'][0]['value_digests']) == 2


@pytest.mark.parametrize('defect', ['missing', 'duplicate', 'authority', 'empirical', 'citation', 'blank'])
def test_incomplete_or_unjustified_classification_rejected(defect):
    records = deepcopy(DECISIONS)
    if defect == 'missing': records[0]['paths'].pop()
    if defect == 'duplicate': records *= 2
    if defect == 'authority': records[0]['classification'] = 'retained_requirement'
    if defect == 'empirical': records[0]['classification'] = 'empirical_assumption'
    if defect == 'citation': records[0]['evidence_digests'] = ['a'*64]
    if defect == 'blank': records[0]['justification'] = ''
    with pytest.raises(ValueError):
        bind_decisions(PLAN, records, [])


def test_retained_requirements_must_match_exactly():
    records = deepcopy(DECISIONS)
    records[0]['classification'] = 'retained_requirement'
    assert bind_decisions(PLAN, records, [], PLAN)
    changed = deepcopy(PLAN)
    changed['scientific_requirements']['minimum_test_bars'] = 10
    with pytest.raises(ValueError):
        bind_decisions(changed, records, [], PLAN)


def test_path_feedback_collects_all_defects_without_echoing_unknown_input():
    records = deepcopy(DECISIONS) + deepcopy(DECISIONS)
    records[0]['paths'][1] = 'untrusted model text'
    records[1]['paths'].pop()
    with pytest.raises(ValueError) as exc:
        bind_decisions(PLAN, records, [])
    detail = str(exc.value)
    assert 'duplicate: scientific_requirements.minimum_test_bars' in detail
    assert 'unknown: decisions[0].paths[1]' in detail
    assert 'missing: scientific_specification.estimator' in detail
    assert 'untrusted model text' not in detail
