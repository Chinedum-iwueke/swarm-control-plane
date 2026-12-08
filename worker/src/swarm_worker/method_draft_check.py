"""Read-only mechanical feedback for a prospective author response, not approval."""
import json
import sys
import argparse
from pathlib import Path
from swarm_worker.scientific_definitions import ARTIFACT_BYTES, resolve_artifact

MAX_BYTES = 262144


def inspect_draft(raw, *, artifact=None, artifact_digest=None):
    if len(raw) > MAX_BYTES:
        raise ValueError('Draft exceeds bounded input bytes')

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON key')
            result[key] = value
        return result

    def nonfinite(_):
        raise ValueError('Nonfinite JSON number')

    value = json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)
    if not isinstance(value, dict):
        raise ValueError('Draft must be a JSON object')
    fields = []

    def visit(item, path, depth):
        if depth > 16:
            raise ValueError('Draft exceeds nesting bound')
        if isinstance(item, str):
            if len(fields) >= 128:
                raise ValueError('Draft exceeds text-field count bound')
            fields.append(dict(path=path, characters=len(item), ending=item[-120:]))
        elif isinstance(item, dict):
            for key, child in item.items():
                if len(key) > 100:
                    raise ValueError('Draft key exceeds bound')
                visit(child, path + [key], depth+1)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                visit(child, path + [index], depth+1)

    if value.get('schema_version') not in {'definition-reconstruction-request-v1', 'definition-reconstruction-request-v2'}:
        visit(value, [], 0)
    if value.get('schema_version') == 'definition-reconstruction-request-v2':
        if set(value) != {'schema_version', 'artifact_digest', 'allowed_method_fields', 'definition_edits'}:
            raise ValueError('Invalid artifact reconstruction request')
        if artifact is None or value['artifact_digest'] != artifact_digest:
            raise ValueError('Bound method artifact required')
        value = {'schema_version': 'definition-reconstruction-request-v1',
                 'method': resolve_artifact(artifact, artifact_digest),
                 'allowed_method_fields': value['allowed_method_fields'],
                 'definition_edits': value['definition_edits']}
    if value.get('schema_version') == 'definition-reconstruction-request-v1':
        if set(value) != {'schema_version', 'method', 'allowed_method_fields', 'definition_edits'}:
            raise ValueError('Invalid definition reconstruction request')
        from swarm_worker.method_definitions import preview_definition_edits
        from swarm_worker.engineering_episode import EpisodeIntegrityError
        try:
            return preview_definition_edits(value['method'], value['allowed_method_fields'],
                                            value['definition_edits'])
        except EpisodeIntegrityError as exc:
            raise ValueError(str(exc)) from exc
    return dict(schema_version='method-draft-size-check-v2', fields=fields,
                text_limits_satisfied=True, processing_budget_bytes=MAX_BYTES,
                scientific_approval=False, execution_authority=False,
                limitation='Size feedback only; no schema, completeness or scientific validation. '
                           'Check every ending and retained obligation before submission.')


def main():
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument('--artifact')
        parser.add_argument('--artifact-digest')
        args = parser.parse_args()
        document = None
        if bool(args.artifact) != bool(args.artifact_digest):
            raise ValueError('Artifact path and digest must be supplied together')
        if args.artifact:
            path = Path(args.artifact)
            if path.is_symlink() or not path.is_file() or path.stat().st_size > ARTIFACT_BYTES:
                raise ValueError('Invalid or oversized method artifact')
            document = json.loads(path.read_bytes())
        report = inspect_draft(sys.stdin.buffer.read(MAX_BYTES+1), artifact=document,
                               artifact_digest=args.artifact_digest)
    except (ValueError, RecursionError) as exc:
        print(json.dumps({'error': str(exc), 'scientific_approval': False, 'execution_authority': False}))
        return 2
    print(json.dumps(report, ensure_ascii=True))
    return 0 if report['text_limits_satisfied'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
