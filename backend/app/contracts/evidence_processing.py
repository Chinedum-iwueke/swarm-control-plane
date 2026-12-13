"""Deterministic reading coverage, not scientific acceptance or source replacement.

Mirror this module in backend contracts. Original evidence remains authoritative.
"""
import hashlib
import json
import re

SEGMENT_BYTES = 16384
PAGE_BYTES = 131072
NOTE_CHARS = 4096
REVIEW_DELTA = 'method-review-reading-delta-v1'


def review_delta(carry):
    return isinstance(carry, dict) and carry.get('schema_version') == REVIEW_DELTA


def reading_units(units, carry, binding):
    """Only the server may attest prior coverage. Never rebind old notes."""
    if not review_delta(carry):
        return units
    prior = set(carry['documents'])
    if (carry['source_commit'] != binding['source_commit']
            or carry['findings_digest'] != binding['findings_digest']
            or binding['findings_digest'] in prior
            or not prior <= {unit['document_digest'] for unit in units.values()}):
        raise ValueError('Review reading coverage differs from successor')
    return {key: unit for key, unit in units.items() if unit['document_digest'] not in prior}


def resumed_pages(carry, units):
    """An approved interruption imports notes, never execution authority."""
    recovery = carry['interrupted']
    binding = recovery['binding']
    receipts = recovery['receipts']
    if not receipts or not re.fullmatch('[a-f0-9]{64}', recovery['checkpoint']):
        raise ValueError('Missing interrupted reading checkpoint')
    if binding['source_commit'] != carry['source_commit'] or binding['findings_digest'] != carry['findings_digest']:
        raise ValueError('Interrupted source or findings changed')
    pending_pages(units, receipts, binding)
    return receipts


def audit_bytes(tools, inherited):
    from .scientific_packet import STORAGE_BYTES
    if tools is None:
        return 32 * 1048576
    return min(32 * 1048576, STORAGE_BYTES + 528384 * (tools + inherited))


def reading_carry(result):
    """Export original receipts only, never budgets, permissions or review status."""
    from .research_handoff import encode
    state = result['state']
    p = state['evidence_processing']
    if (state.get('reason') != 'evidence_capacity' or state['status'] != 'deferred'
            or state['repairs'] or not p['receipts'] or p.get('inherited_count')):
        raise ValueError('Not a recoverable first-generation reading checkpoint')
    receipts = p['receipts']
    return dict(parent_result=result['result_digest'], binding=p['binding'],
                manifest_digest=digest(p['manifest']), findings=digest(state['findings']),
                batches=[encode({'receipts': receipts[i:i+8]}) for i in range(0, len(receipts), 8)])


def inherited_readings(carry, documents, findings, binding):
    from .research_handoff import decode
    old = carry['binding']
    manifest, units = plan(documents, old)
    if (old['task_id'] == binding['task_id'] or old['source_commit'] != binding['source_commit']
            or old['findings_digest'] != binding['findings_digest']
            or digest(findings) != carry['findings'] or digest(manifest) != carry['manifest_digest']
            or not 1 <= len(carry['batches']) <= 16):
        raise ValueError('Reading carry requires unchanged evidence and findings')
    receipts = [r for batch in carry['batches'] for r in decode(batch)['receipts']]
    pending_pages(units, receipts, old)
    return receipts


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def plan(catalog, binding):
    """Conservative closure: process every retained document, including cycles.

    Digest links describe recorded references, not inferred scientific causality.
    Segments retain document identity and byte offsets; notes never replace them.
    """
    if not catalog or any(digest(doc) != ref for ref, doc in catalog.items()):
        raise ValueError('Evidence processing catalog custody mismatch')
    units, edges = {}, {}
    for ref in sorted(catalog):
        raw = encoded(catalog[ref])
        edges[ref] = sorted(set(re.findall(r'[a-f0-9]{64}', raw.decode())) & set(catalog))
        for offset in range(0, len(raw), SEGMENT_BYTES):
            unit = {'document_digest': ref, 'offset': offset, 'document_bytes': len(raw),
                    'content': raw[offset:offset+SEGMENT_BYTES].decode('ascii')}
            units[digest(unit)] = unit
    manifest = {'schema_version': 'method-evidence-processing-v1',
        'binding_digest': digest(binding), 'catalog_digest': digest(catalog),
        'documents': sorted(catalog), 'units': list(units), 'dependencies': edges,
        'dependency_policy': 'complete_catalog', 'scientific_approval': False,
        'execution_authority': False}
    return manifest, units


def validate_receipt(receipt, units, binding):
    if (set(receipt) != {'action','binding_digest','unit_digests','notes','scientific_approval','execution_authority'}
            or receipt['action'] != 'evidence_processed'
            or receipt['binding_digest'] != digest(binding)
            or receipt['scientific_approval'] is not False or receipt['execution_authority'] is not False
            or not isinstance(receipt['unit_digests'], list) or not receipt['unit_digests']
            or len(set(receipt['unit_digests'])) != len(receipt['unit_digests'])
            or any(ref not in units for ref in receipt['unit_digests'])
            or not isinstance(receipt['notes'], str) or not receipt['notes'].strip()
            or len(receipt['notes']) > NOTE_CHARS):
        raise ValueError('Invalid evidence processing receipt')
    if len(encoded({key: units[key] for key in receipt['unit_digests']})) > PAGE_BYTES:
        raise ValueError('Evidence processing receipt exceeds batch budget')


def pending_pages(units, receipts, binding, *, page_bytes=PAGE_BYTES, inherited=(), prior_binding=None):
    covered = set()
    for index, receipt in enumerate([*inherited, *receipts]):
        validate_receipt(receipt, units, prior_binding if index < len(inherited) else binding)
        refs = set(receipt['unit_digests'])
        if refs & covered:
            raise ValueError('Duplicate evidence processing coverage')
        covered.update(refs)
    pages, page = [], {}
    for key, unit in units.items():
        if key in covered:
            continue
        if len(encoded({**page, key: unit})) > page_bytes:
            if not page:
                raise ValueError('Evidence processing page budget too small')
            pages.append(page)
            page = {}
        page[key] = unit
        if len(encoded(page)) > page_bytes:
            raise ValueError('Evidence processing page budget too small')
    if page:
        pages.append(page)
    return pages


def validate_state_progress(state, contract):
    """Validate source custody and charges; notes are not proof of comprehension."""
    try:
        _validate_state_progress(state, contract)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Malformed evidence processing checkpoint') from exc


def _validate_state_progress(state, contract):
    progress = state.get('evidence_processing')
    if contract['policy'].get('evidence_processing', 'inline') != 'staged':
        if progress is not None:
            raise ValueError('Unapproved staged evidence processing')
        return
    if progress is None:
        if state.get('repairs', 0):
            raise ValueError('Correction lacks evidence processing coverage')
        return
    receipts = progress['receipts']
    documents = {ref: state['evidence'][ref] for ref in progress['documents']}
    manifest, units = plan(documents, progress['binding'])
    expected = {k: state['binding'][k] for k in ('task_id','source_commit','mandate_digest','findings_digest','contract_digest')}
    if progress['binding'] != expected or progress['manifest'] != manifest:
        raise ValueError('Evidence processing binding or manifest mismatch')
    if not set(contract['evidence_catalog']) <= set(documents):
        raise ValueError('Evidence processing omitted initial evidence')
    carry = contract.get('reading_carry')
    inherited = []
    if review_delta(carry):
        if (progress.get('review_delta_digest') != digest(carry)
                or not set(carry['documents']) <= set(contract['evidence_catalog'])
                or 'inherited_count' in progress):
            raise ValueError('Review reading checkpoint mismatch')
        units = reading_units(units, carry, expected)
        if 'interrupted' in carry:
            inherited = resumed_pages(carry, units)
    elif carry:
        inherited = inherited_readings(carry, contract['evidence_catalog'],
            progress['initial_findings'], expected)
        if progress['inherited_count'] != len(inherited):
            raise ValueError('Incorrect inherited reading count')
    elif 'inherited_count' in progress:
        raise ValueError('Unexpected inherited coverage')
    pending_pages(units, receipts, expected, inherited=inherited,
                  prior_binding=carry.get('interrupted', carry).get('binding') if carry else None)
    events = [event for event in state.get('events', []) if 'processing_receipt_digest' in event]
    if (len(events) != len(receipts) or len(receipts) > state['model_calls']
            or [event['processing_receipt_digest'] for event in events] != [digest(receipt) for receipt in receipts]):
        raise ValueError('Evidence processing charges or event custody mismatch')
    for checkpoint in progress.get('corrections', []):
        count = checkpoint['receipt_count']
        if type(count) is not int or not 0 <= count <= len(receipts):
            raise ValueError('Invalid evidence coverage checkpoint')
        selected = {ref: state['evidence'][ref] for ref in checkpoint['documents']}
        _, required = plan(selected, expected)
        required = reading_units(required, carry, expected)
        covered = {key for receipt in [*inherited, *receipts[:count]] for key in receipt['unit_digests']}
        if not set(required) <= covered or not set(contract['evidence_catalog']) <= set(selected):
            raise ValueError('Correction submitted with incomplete evidence coverage')
    if len(progress.get('corrections', [])) != state['repairs']:
        raise ValueError('Evidence processing correction count mismatch')
    if progress.get('corrections') and progress['corrections'][-1]['proposal_digest'] != digest(state['proposal']):
        raise ValueError('Evidence coverage belongs to a different correction')
