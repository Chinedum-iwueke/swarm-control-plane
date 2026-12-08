"""Scoped revision permission inside an exact-digest approved method contract.

This document is not an approval credential. Campaign activation authorizes the
containing contract; independent review must still accept its scientific result.
"""
from copy import deepcopy
from .scientific_definitions import digest

REVISABLE = frozenset({'estimator', 'uncertainty_procedure', 'missing_data_policy',
    'event_support_rationale', 'falsification_rule', 'estimator_id', 'meaningful_effect',
    'dependence_assumptions', 'multiplicity', 'eligibility_policy', 'undefined_replicate_policy'})
CRITERION = ('Review every revised model-origin choice, its justification, alternatives and '
    'dependencies against the complete current method. Confirm unchanged question, experiment, '
    'data, windows, support minima and resource caps. Prior acceptance is not acceptance of '
    'the revised proposal. Unsupported or contradictory revisions must be rejected.')


def validate_revision(contract):
    ref = contract.get('dependencies', {}).get('design_choice_revision')
    if ref is None:
        return None
    if not isinstance(ref, str):
        raise ValueError('Invalid design-choice revision reference')
    catalog = contract['evidence_catalog']
    permission = catalog.get(ref)
    if (not isinstance(permission, dict) or digest(permission) != ref or set(permission) != {
            'schema_version', 'mandate_digest', 'source_commit', 'candidate_digest',
            'parent_proposal_digest', 'decision_record_digest', 'fields',
            'execution_authority', 'scientific_approval'}
            or permission['schema_version'] != 'design-choice-revision-v1'
            or permission['execution_authority'] is not False or permission['scientific_approval'] is not False
            or any(permission[key] != contract[target] for key, target in (
                ('mandate_digest', 'mandate_digest'), ('source_commit', 'base_ref'), ('candidate_digest', 'candidate_digest')))):
        raise ValueError('Design-choice revision authority binding mismatch')
    if any(not isinstance(permission[key], str) for key in ('parent_proposal_digest', 'decision_record_digest')):
        raise ValueError('Invalid design-choice provenance reference')
    parent = catalog.get(permission['parent_proposal_digest'])
    record = catalog.get(permission['decision_record_digest'])
    if (not isinstance(parent, dict) or digest(parent) != permission['parent_proposal_digest']
            or not isinstance(record, dict)
            or digest(record) != permission['decision_record_digest']
            or record.get('record_digest') != digest({k:v for k,v in record.items() if k != 'record_digest'})
            or record.get('schema_version') != 'prospective-design-decisions-v1'
            or record.get('scientific_approval') is not False or record.get('execution_authority') is not False):
        raise ValueError('Revision requires exact retained parent and decision provenance')
    fields = permission['fields']
    if (not isinstance(fields, list) or not fields or any(not isinstance(field, str) for field in fields)
            or len(set(fields)) != len(fields)
            or not set(fields) <= REVISABLE
            or set(fields) != set(contract['policy']['allowed_method_fields'])):
        raise ValueError('Revision scope crosses protected scientific requirements')
    current = contract['proposal']
    if (not isinstance(parent.get('method'), dict) or set(current) != set(parent)
            or current.get('scientific_identity') != parent.get('scientific_identity')
            or current.get('support_minima') != parent.get('support_minima')
            or set(current['method']) != set(parent['method'])
            or any(current['method'][key] != value for key, value in parent['method'].items() if key not in fields)):
        raise ValueError('Revision changed protected parent definitions')
    for field in fields:
        if field not in parent['method']:
            raise ValueError('Revision field is absent from retained parent: ' + field)
        path = 'scientific_specification.' + field
        decisions = record.get('decisions')
        if not isinstance(decisions, list) or any(not isinstance(item, dict) for item in decisions):
            raise ValueError('Invalid retained decision record')
        matches = [d for d in decisions if path in d.get('paths', [])]
        if (len(matches) != 1 or matches[0].get('classification') != 'proposed_design_choice'
                or matches[0].get('value_digests', {}).get(path) != digest(parent['method'].get(field))):
            raise ValueError('Revision is not a bound model-origin choice: ' + field)
    if contract['requirements'].get('design_choice_revision') != CRITERION:
        raise ValueError('Fresh independent choice/dependency review is mandatory')
    return deepcopy(permission)


def prepare_revision(contract, record, fields):
    """Prepare only; the successor must pass ordinary registration and activation."""
    result = deepcopy(contract)
    result['policy']['allowed_method_fields'] = list(fields)
    parent = deepcopy(result['proposal'])
    permission = dict(schema_version='design-choice-revision-v1',
        mandate_digest=result['mandate_digest'], source_commit=result['base_ref'],
        candidate_digest=result['candidate_digest'], parent_proposal_digest=digest(parent),
        decision_record_digest=digest(record), fields=list(fields),
        scientific_approval=False, execution_authority=False)
    result['evidence_catalog'].update({digest(parent): parent, digest(record): deepcopy(record),
                                      digest(permission): permission})
    result['dependencies']['design_choice_revision'] = digest(permission)
    result['requirements']['design_choice_revision'] = CRITERION
    validate_revision(result)
    return result
