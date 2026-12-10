"""Versioned read-only capabilities for bounded method investigation."""
from copy import deepcopy
import re

TOOLS = {
    'inspect_infrastructure_source': {
        'description': 'Read a complete explicitly authorized Python source file from the pinned control-plane or Bulletproof commit. No live logs, secrets, working-tree reads or commands. Scope is in infrastructure_diagnosis.',
        'arguments': {'component': 'control_plane or bulletproof', 'path': 'Exact approved source_files entry'}},
    'inspect_diagnostic_boundary': {
        'description': 'Read the pinned native diagnostic resource contract and reproduce its static complete-evidence capacity preflight against the current proposal. Does not execute model code, calibration or backtests.',
        'arguments': {}},
    'propose_infrastructure_repair': {
        'description': 'Record an unverified shared-code repair proposal, never apply it. Cite retained observations, name scoped files, describe the change, regression test and independent verification plan. Then escalate infrastructure_repair citing this receipt. This proposal is not scientific evidence.',
        'arguments': {'diagnosis': 'bounded explanation', 'component': 'approved component',
            'affected_paths': '1..8 approved paths', 'evidence_refs': '1..16 retained digests',
            'proposed_change': 'recommended change', 'regression_test': 'reproduction and assertions',
            'verification_plan': 'independent checks and separate release approval; text fields at most 1000 characters'}},
    'inspect_numerical_runtime': {
        'description': 'Inspect the configured native Python numerical runtime and hash its loaded NumPy binaries. No user-selected commands or paths, market data, QR computation, or scientific acceptance. Runtime identity is not proof of numerical replay.',
        'arguments': {}},
    'compute_reproducibility_fixtures': {
        'description': 'Compute bounded synthetic SHA-256 seed and NumPy integer-stream fixtures at the pinned native source. No arbitrary code, market data, calibration or scientific acceptance. Choose explicit preimages and parameters; the tool does not choose scientific conventions.',
        'arguments': {'cases': '1 to 16 objects: preimage_utf8 (1..4096 UTF-8 bytes), seed_bytes (1..32), byte_order (big/little), generator (PCG64/PCG64DXSM), integer_high (1..2147483648, exclusive), draw_count (1..256). No other fields.'}},
    'search_evidence': {
        'description': 'Search canonical evidence within the exact task retrieval scope. Results retain provenance and are not scientific approval.',
        'arguments': {'query': '2 to 1000 characters; no model-selected project or access scope'}},
    'inspect_native_source': {
        'description': 'Read a complete Python file from the immutable native source commit, at most 64 KiB. No working-tree files or commands.',
        'arguments': {'path': 'src/bt/, scripts/, or tests/ Python path; no traversal'}},
    'read_evidence': {
        'description': 'Read a retained evidence document by exact digest.',
        'arguments': {'digest': 'retained SHA-256 digest'}},
    'inspect_contract': {
        'description': 'Inspect frozen requirements, source and permitted repair scope.',
        'arguments': {}},
    'reproduce_diagnostic': {
        'description': 'Run the exact approved native diagnostic on the current proposal, not a shell command.',
        'arguments': {}},
}


def catalog(names):
    if not set(names) <= set(TOOLS):
        raise ValueError('Unknown investigation tool; explicit adapter commissioning required')
    return {key: deepcopy(TOOLS[key]) for key in names}


def diagnostic_catalog(initial, state, tools, digest):
    """Admit recorded tool observations, never arbitrary author output."""
    catalog(tools)
    result = deepcopy(initial)
    if any(digest(value) != key for key, value in result.items()):
        raise ValueError('Initial investigation evidence custody mismatch')
    retained = state.get('evidence', {})
    for observation in state.get('observations', []):
        request = observation.get('request', {})
        refs = observation.get('evidence_refs', [])
        if (request.get('tool') not in tools or not isinstance(refs, list)
                or not 1 <= len(refs) <= 16 or any(not isinstance(ref, str) for ref in refs)
                or len(refs) != len(set(refs))):
            raise ValueError('Unapproved investigation observation')
        for ref in refs:
            document = retained.get(ref)
            if not isinstance(document, dict) or digest(document) != ref:
                raise ValueError('Investigation observation custody mismatch')
            if document.get('schema_version') == 'infrastructure-repair-proposal-v1':
                # Retained for escalation/audit, not promoted to native scientific evidence.
                continue
            if request.get('tool') == 'read_evidence' and ref not in result:
                requested = request.get('arguments', {}).get('digest')
                # A negative tool receipt is not the missing source or an author claim.
                unavailable = dict(schema_version='recovery-evidence-unavailable-v1',
                    requested_digest=requested, status='unavailable',
                    reason='not_retained_in_episode', scientific_approval=False,
                    execution_authority=False)
                if (not isinstance(requested, str)
                        or not re.fullmatch('[a-f0-9]{64}', requested)
                        or document != unavailable):
                    raise ValueError('Evidence reread cannot promote an author claim')
            result[ref] = deepcopy(document)
    return result
