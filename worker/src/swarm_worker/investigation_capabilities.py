"""Explicit obligation-to-capability mapping; not scientific acceptance."""
SOURCES = {
    'infrastructure_implementation': {'inspect_infrastructure_source'},
    'diagnostic_boundary': {'inspect_diagnostic_boundary'},
    'runtime_identity': {'inspect_numerical_runtime'},
    'literature': {'search_evidence', 'read_evidence'},
    'native_implementation': {'inspect_native_source'},
    'retained_evidence': {'read_evidence', 'inspect_contract'},
    'synthetic_rng': {'compute_reproducibility_fixtures'},
    'native_diagnostic': {'reproduce_diagnostic'},
}
STAGES = {'method', 'engineering', 'execution'}


def preflight(contract):
    obligations = contract.get('investigation_obligations', [])
    if not isinstance(obligations, list) or len(obligations) > 64:
        raise ValueError('Invalid investigation obligations')
    gaps, pending, seen = [], [], set()
    for item in obligations:
        if not isinstance(item, dict) or set(item) != {
                'requirement', 'source', 'tool', 'stage', 'owner', 'recovery_condition'}:
            raise ValueError('Obligation requires explicit requirement, source, tool, stage, owner and recovery condition')
        if any(not isinstance(v, str) or not v.strip() or len(v) > 1000 for v in item.values()):
            raise ValueError('Invalid investigation obligation value')
        key = (item['requirement'], item['source'], item['stage'])
        if item['requirement'] not in contract['requirements'] or key in seen:
            raise ValueError('Obligation must name a declared requirement without duplicate mappings')
        seen.add(key)
        if item['source'] not in SOURCES or item['stage'] not in STAGES:
            raise ValueError('Unknown evidence source or verification stage')
        if item['tool'] not in SOURCES[item['source']]:
            raise ValueError('Investigation tool cannot establish this evidence source')
        if item['stage'] != 'method':
            pending.append(item)
        elif item['tool'] not in contract['policy'].get('investigation_tools', []):
            gaps.append(item)
    mapped = {item['requirement'] for item in obligations}
    return {'schema_version': 'investigation-capability-preflight-v1',
        'unmapped_requirements': sorted(set(contract['requirements']) - mapped),
        'mapping_present': bool(obligations), 'gaps': gaps, 'later_stage_obligations': pending,
        'scientific_approval': False, 'execution_authority': False}

