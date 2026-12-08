"""Read-only mechanical feedback for a prospective author response, not approval."""
import json
import sys

MAX_BYTES = 262144
MAX_TEXT = 4000


def inspect_draft(raw):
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
            fields.append(dict(path=path, characters=len(item), remaining=MAX_TEXT-len(item),
                               ending=item[-120:], at_limit=len(item) == MAX_TEXT,
                               exceeds_limit=len(item) > MAX_TEXT))
        elif isinstance(item, dict):
            for key, child in item.items():
                if len(key) > 100:
                    raise ValueError('Draft key exceeds bound')
                visit(child, path + [key], depth+1)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                visit(child, path + [index], depth+1)

    visit(value, [], 0)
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
    return dict(schema_version='method-draft-size-check-v1', fields=fields,
                text_limits_satisfied=not any(f['exceeds_limit'] for f in fields),
                scientific_approval=False, execution_authority=False,
                limitation='Size feedback only; no schema, completeness or scientific validation. '
                           'Check every ending and retained obligation before submission.')


def main():
    try:
        report = inspect_draft(sys.stdin.buffer.read(MAX_BYTES+1))
    except (ValueError, RecursionError) as exc:
        print(json.dumps({'error': str(exc), 'scientific_approval': False, 'execution_authority': False}))
        return 2
    print(json.dumps(report, ensure_ascii=True))
    return 0 if report['text_limits_satisfied'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
