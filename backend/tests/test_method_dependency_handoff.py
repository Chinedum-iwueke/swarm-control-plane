from copy import deepcopy

import pytest

from app.services.graph import digest_document as digest
from app.services.method_dependency_handoff import compile_dependency_successor, require_dependency_closure
from app.services.method_dependency_handoff import rebind_pending_review_correction


def fixture():
    old = {'scope': 'old commissioning authority'}
    current = {'inputs': 'current reviewed inputs'}
    return dict(proposal={'method': {}}, requirements={'criterion': 'unchanged'},
                dependencies={'scope': digest(old), 'planning': digest(current)},
                evidence_catalog={digest(current): current}), old, current


def test_explicit_retirement_preserves_history_and_does_not_mutate_parent():
    contract, old, current = fixture()
    before = deepcopy(contract)
    result = compile_dependency_successor(contract, replacements={}, retired_documents={'scope': old})
    require_dependency_closure(result)
    assert contract == before
    assert result['proposal'] == before['proposal']
    archive = next(v for v in result['evidence_catalog'].values() if 'documents' in v)
    assert archive['documents'][digest(old)] == old
    assert archive['parent_contract_digest'] == digest(before)
    assert archive['execution_authority'] is False
    assert result['dependencies'] == {'planning': digest(current)}


def test_replacement_and_retirement_are_explicit_and_fail_closed():
    contract, old, current = fixture()
    with pytest.raises(ValueError, match='Unresolved.*scope'):
        compile_dependency_successor(contract, replacements={}, retired_documents={})
    with pytest.raises(ValueError, match='custody'):
        compile_dependency_successor(contract, replacements={}, retired_documents={'scope': {'wrong': True}})
    contract['proposal']['method']['reference'] = digest(old)
    with pytest.raises(ValueError, match='current science'):
        compile_dependency_successor(contract, replacements={}, retired_documents={'scope': old})
    contract['proposal']['method'].clear()
    new = {'scope': 'new proposed scope, requires approval'}
    result = compile_dependency_successor(contract, replacements={'scope': new}, retired_documents={})
    assert result['dependencies']['scope'] == digest(new)
    assert result['evidence_catalog'][digest(new)] == new


def test_tampered_catalog_and_unknown_replacement_are_rejected():
    contract, old, _ = fixture()
    with pytest.raises(ValueError, match='Unknown'):
        compile_dependency_successor(contract, replacements={'missing': old}, retired_documents={})
    contract['evidence_catalog'][digest(old)] = {'tampered': True}
    with pytest.raises(ValueError, match='Unresolved'):
        require_dependency_closure(contract)


def test_indirect_scientific_dependencies_cannot_be_retired():
    contract, old, _ = fixture()
    definition = {'inputs': [digest(old)]}
    key = digest(definition)
    contract['evidence_catalog'][key] = definition
    contract['proposal']['method']['definition'] = key
    with pytest.raises(ValueError, match='current science'):
        compile_dependency_successor(contract, replacements={}, retired_documents={'scope': old})


def test_same_prospective_input_has_identical_output_without_authority_changes():
    contract, old, _ = fixture()
    contract['valid_until'] = '2026-11-28T15:36:59Z'
    contract['policy'] = {'max_model_calls': 2}
    kwargs = dict(replacements={}, retired_documents={'scope': old})
    first = compile_dependency_successor(contract, **kwargs)
    assert first == compile_dependency_successor(contract, **kwargs)
    assert first['valid_until'] == contract['valid_until']
    assert first['policy'] == contract['policy']


def test_pending_findings_follow_pointer_change_without_rewriting_reviews():
    old_doc, new_doc = {'source_commit': 'old'}, {'source_commit': 'new'}
    proposal = {'scientific_identity': {'question': 'fixed'}, 'support_minima': {'n': 80},
                'method': {'planning_inputs_digest': digest(old_doc), 'estimator': 'fixed'}}
    report = dict(schema_version='method-review-correction-v1', proposal_digest=digest(proposal),
                  reviews=[{'verdict': 'reject', 'blockers': ['exact replay required']}],
                  scientific_approval=False, execution_authority=False)
    contract = dict(base_ref='new', proposal=deepcopy(proposal), findings_digest=digest(report),
                    evidence_catalog={digest(old_doc):old_doc, digest(new_doc):new_doc, digest(report):report},
                    policy={'max_model_calls': 3}, valid_until='unchanged')
    contract['proposal']['method']['planning_inputs_digest'] = digest(new_doc)
    before = deepcopy(contract)
    result = rebind_pending_review_correction(contract, rejected_proposal=proposal)
    assert contract == before
    fresh = result['evidence_catalog'][result['findings_digest']]
    assert fresh['proposal_digest'] == digest(result['proposal'])
    assert fresh['reviews'] == report['reviews']
    assert result['evidence_catalog'][digest(report)] == report
    assert result['policy'] == before['policy'] and result['valid_until'] == before['valid_until']
    changed = deepcopy(contract)
    changed['proposal']['method']['estimator'] = 'changed'
    with pytest.raises(ValueError, match='scientific content'):
        rebind_pending_review_correction(changed, rejected_proposal=proposal)
    changed = deepcopy(contract)
    changed['evidence_catalog'][digest(report)]['reviews'][0]['verdict'] = 'accept'
    with pytest.raises(ValueError, match='custody'):
        rebind_pending_review_correction(changed, rejected_proposal=proposal)
