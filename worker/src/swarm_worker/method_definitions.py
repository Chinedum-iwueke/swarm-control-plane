"""Lossless, addressable correction view over native method prose.

Legacy paragraphs are mechanical units, not claims of semantic independence.
All other units are conservative dependencies until a reviewed graph exists.
"""
from copy import deepcopy
import re

from swarm_worker.engineering_episode import EpisodeIntegrityError, canonical_digest
from swarm_worker.scientific_definitions import require_resource_budget, definition_artifact, partition_artifact, PROCESS_BYTES


def definition_parts(value):
    """Bound editable units, not scientific content; joining is byte-preserving."""
    paragraphs = re.split(r'(\n\s*\n)', value)
    parts = []
    for index, text in enumerate(paragraphs):
        if index % 2:
            parts.append(text)
            continue
        chunks = [text[offset:offset+8192] for offset in range(0, len(text), 8192)] or ['']
        for offset, chunk in enumerate(chunks):
            if offset:
                parts.append('')
            parts.append(chunk)
    return parts


def definition_catalog(method, fields):
    definitions = []
    for field, value in method.items():
        if field == 'schema_version' or field.endswith('_digest'):
            continue
        if not isinstance(value, str):
            continue
        for index, text in enumerate(definition_parts(value)):
            if index % 2 or not text:
                continue
            ref = canonical_digest({'field': field, 'index': index, 'text': text})
            definitions.append({'id': ref, 'field': field, 'index': index,
                                'text': text, 'digest': canonical_digest(text),
                                'editable': field in fields})
    return {'version': 1, 'proposal_method_digest': canonical_digest(method),
            'definitions': definitions, 'dependency_policy': 'all_other_definitions',
            'limitation': 'Mechanical legacy blocks; no inferred semantic independence.'}


def _reconstruct_definition_edits(method, fields, request):
    if (not isinstance(method, dict) or not isinstance(fields, list)
            or any(not isinstance(field, str) for field in fields)
            or len(fields) != len(set(fields)) or not isinstance(request, dict)):
        raise EpisodeIntegrityError('Invalid definition correction inputs')
    catalog = definition_catalog(method, fields)
    if set(request) != {'base_digest', 'edits', 'rechecked_dependencies'}:
        raise EpisodeIntegrityError('Invalid definition correction envelope')
    if request['base_digest'] != catalog['proposal_method_digest']:
        raise EpisodeIntegrityError('Stale definition correction base')
    entries = {item['id']: item for item in catalog['definitions']}
    edits = request['edits']
    if not isinstance(edits, list) or not 1 <= len(edits) <= 128:
        raise EpisodeIntegrityError('Bounded nonempty definition edits required')
    seen, parts = set(), {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {'id', 'expected_digest', 'text'}:
            raise EpisodeIntegrityError('Invalid definition edit')
        ref = edit['id']
        if not isinstance(ref, str) or ref not in entries or ref in seen:
            raise EpisodeIntegrityError('Unknown or duplicate definition edit')
        entry = entries[ref]
        if not entry['editable']:
            raise EpisodeIntegrityError('Definition outside allowed method fields')
        text = edit['text']
        if edit['expected_digest'] != entry['digest']:
            raise EpisodeIntegrityError('Definition digest mismatch')
        if not isinstance(text, str) or not text.strip():
            raise EpisodeIntegrityError('Definition deletion or invalid replacement')
        seen.add(ref)
        field = entry['field']
        parts.setdefault(field, definition_parts(method[field]))[entry['index']] = text
    rechecked = request['rechecked_dependencies']
    if (not isinstance(rechecked, list) or any(not isinstance(x, str) for x in rechecked)
            or len(rechecked) != len(set(rechecked)) or set(rechecked) != set(entries) - seen):
        raise EpisodeIntegrityError('Complete dependency recheck required')
    changes = {field: ''.join(value) for field, value in parts.items()}
    return changes, catalog


def preview_definition_edits(method, fields, request):
    """Validate and reconstruct in memory, reporting overflow without an apply receipt."""
    changes, _ = _reconstruct_definition_edits(method, fields, request)
    artifact = definition_artifact({**deepcopy(method), **changes})
    manifest, _ = partition_artifact(artifact)
    lengths = [{'field': field, 'characters': len(text),
                'ending': text[-120:]} for field, text in changes.items()]
    return {'schema_version': 'definition-reconstruction-check-v2', 'fields': lengths,
            'text_limits_satisfied': True, 'artifact_digest': canonical_digest(artifact),
            'transport_manifest': manifest,
            'processing_budget_bytes': PROCESS_BYTES,
            'scientific_approval': False, 'execution_authority': False,
            'limitation': 'Preview only. No edit applied or receipt published; independent review required.'}


def apply_definition_edits(method, fields, request):
    changes, catalog = _reconstruct_definition_edits(method, fields, request)
    successor = {**deepcopy(method), **changes}
    require_resource_budget(successor)
    receipt = {'schema_version': 'definition-correction-v1', 'base': catalog,
               'request': deepcopy(request), 'successor_method_digest': canonical_digest(successor),
               'scientific_approval': False, 'execution_authority': False,
               'limitation': 'Dependency acknowledgements require independent semantic review.'}
    return changes, receipt


def definition_edit_schema(catalog):
    refs = [item['id'] for item in catalog['definitions']]
    return {'type': 'object', 'additionalProperties': False,
            'required': ['base_digest', 'edits', 'rechecked_dependencies'], 'properties': {
                'base_digest': {'type': 'string', 'enum': [catalog['proposal_method_digest']]},
                'edits': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': {
                    'type': 'object', 'additionalProperties': False,
                    'required': ['id', 'expected_digest', 'text'], 'properties': {
                        'id': {'type': 'string', 'enum': [x['id'] for x in catalog['definitions'] if x['editable']]},
                        'expected_digest': {'type': 'string'},
                        'text': {'type': 'string', 'minLength': 1}}}},
                'rechecked_dependencies': {'type': 'array', 'items': {'type': 'string', 'enum': refs}}}}
