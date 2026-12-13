"""Single measurement and publication representation for method episodes."""
from copy import deepcopy
import json

from .evidence_processing import digest, encoded
from .method_result_transport import EXPANDED_LIMIT


def compact_method_result(document, initial=None):
    """Transport catalog envelopes by hash; keep the durable episode unchanged."""
    result = deepcopy(document)
    state = result['state']
    evidence = state['evidence']
    envelopes = {key: value for key, value in evidence.items()
        if isinstance(value, dict) and set(value) in ({'disposition', 'evidence', 'findings', 'work_units'},
                          {'evidence', 'work_units'})
        and isinstance(value['evidence'], dict)
        and all(evidence.get(ref) == doc for ref, doc in value['evidence'].items())}
    # Flatten the acyclic diagnostic history, including envelopes from ancestors.
    pending = dict(envelopes)
    envelopes = {}
    while pending:
        ready = {key: value for key, value in pending.items()
                 if not set(value['evidence']) & set(pending)}
        if not ready:
            raise ValueError('Cyclic method evidence envelopes')
        envelopes.update(ready)
        for key in ready:
            del pending[key]
    if envelopes:
        result['schema_version'] = 'method-task-result-v2'
        result['audit_state_digest'] = digest(state)
        result['state_evidence_envelopes'] = {
            key: value | {'evidence': sorted(value['evidence'])}
            for key, value in envelopes.items()}
        state['evidence'] = {key: value for key, value in evidence.items() if key not in envelopes}
        packet = result.get('review_packet')
        if packet and all(state['evidence'].get(key) == value
                          for key, value in packet['evidence'].items()):
            result['review_packet_digest'] = digest(packet)
            result['review_evidence_refs'] = sorted(packet.pop('evidence'))
            if (len(json.dumps(result, sort_keys=True).encode()) > 250000
                    and packet.get('proposal') == state.get('proposal')):
                result['review_proposal_digest'] = digest(packet.pop('proposal'))
        # Reuse only exact, already signed documents. Leave ample room for
        # review references and the final digest on large checkpoints.
        if initial and len(encoded(result)) > EXPANDED_LIMIT - 131072:
            refs = sorted(k for k, v in state['evidence'].items()
                          if k in initial and initial[k] == v and digest(v) == k)
            if refs:
                result['inherited_evidence_refs'] = refs
                for ref in refs:
                    del state['evidence'][ref]
    return result


def check_storage(state, initial, tools):
    document = compact_method_result(dict(schema_version='method-task-result-v1',
        contract_digest=state['binding'].get('contract_digest'), state=state,
        scientific_approval=False, execution_authority=False), initial)
    envelopes = document.get('state_evidence_envelopes', {})
    inherited = len(envelopes.keys() & initial.keys())
    from .evidence_processing import audit_bytes
    return [('audit_state', len(encoded(state)), audit_bytes(tools, inherited)),
            ('compact_result', len(encoded(document | {'result_digest': digest(document)})), EXPANDED_LIMIT)]
