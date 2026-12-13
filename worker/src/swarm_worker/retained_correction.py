"""Read a finished, charged author response without invoking the provider."""
import hashlib
import json
import os
from tempfile import NamedTemporaryFile

from .evidence_processing import digest, encoded


def _unique(items):
    if len(dict(items)) != len(items):
        raise ValueError('Duplicate recovery field')
    return dict(items)


def retained_correction(root):
    root = root.resolve(strict=True)

    def read(path, limit=262144):
        if not path.is_file() or path.resolve() != path or path.stat().st_size > limit:
            raise ValueError('Invalid retained correction file')
        return path.read_bytes()

    envelope = json.loads(read(root/'method-episode/state.json', 34*1048576), object_pairs_hook=_unique)
    state = envelope['state']
    binding = state['evidence_processing']['binding']
    op = digest([state['binding'], len(state['events'])-1, 'propose', digest(state['proposal'])])
    if (envelope['digest'] != digest(state) or state['events'][-1].get('operation') != op
            or state.get('reason') != 'evidence_capacity' or state.get('status') != 'deferred'):
        raise ValueError('Not a recoverable checkpoint')
    folder = 'method-' + op
    output, = root.glob(f'attempt-*/artifacts/{folder}/correction.json')
    raw = read(output)
    log = read(output.parents[2]/'logs'/folder/'method-proposal.stdout.log', 262146)
    prompt = read(output.with_name('method-proposal.prompt.txt'), 1048576)
    delivery = json.loads(read(output.with_name('method-proposal.downstream-delivery.json')))
    assignment = json.loads(prompt.splitlines()[-1], object_pairs_hook=_unique)
    if (not raw.strip() or raw.strip() != log.strip()
            or delivery['delivered_prompt_sha256'] != hashlib.sha256(prompt).hexdigest()
            or delivery['task_id'] != binding['task_id'] or delivery['call'] != 'method-proposal'
            or assignment['binding'] != binding or assignment['proposal'] != state['proposal']
            or assignment['findings'] != state['findings']
            or assignment['allowed_method_fields'] != state['binding']['policy']['allowed_method_fields']
            or assignment['_evidence_read_complete']['notes'] != state['evidence_processing']['receipts']):
        raise ValueError('Retained output, assignment or checkpoint mismatch')
    return dict(operation=op, checkpoint=envelope['digest'], prompt_digest=delivery['delivered_prompt_sha256'],
                output=json.loads(raw, object_pairs_hook=_unique))


def preserve_correction(root):
    """Archive an unapproved candidate, without altering the paid checkpoint."""
    from .method_definitions import apply_definition_edits
    from .scientific_definitions import definition_artifact
    retained = retained_correction(root)
    directory = root.resolve(strict=True) / 'method-episode'
    state = json.loads((directory / 'state.json').read_bytes(), object_pairs_hook=_unique)['state']
    response = retained['output']
    edit = response['correction']
    if (digest(state) != retained['checkpoint'] or response['action'] != 'correct'
            or response['inspection'] is not None or response['escalation'] is not None
            or any(v is not None for v in edit['changes'].values()) or not edit['rationale']
            or set(edit['addressed_findings']) != {digest(f) for f in state['findings']}):
        raise ValueError('Expected an exact targeted response to the retained findings')
    method = state['proposal']['method']
    changes, receipt = apply_definition_edits(method, state['binding']['policy']['allowed_method_fields'],
                                               edit['definition_edits'])
    artifact = definition_artifact(method | changes)
    record = dict(schema_version='unapproved-method-correction-v1', status='awaiting_scope_approval',
                  scientific_approval=False, execution_authority=False, retained=retained,
                  correction_receipt=receipt, definition=artifact, definition_digest=digest(artifact))
    data = encoded(record)
    path = directory / f'recovered-{digest(retained)}.json'
    with NamedTemporaryFile(dir=directory) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
                raise ValueError('Conflicting recovery archive')
    return path
