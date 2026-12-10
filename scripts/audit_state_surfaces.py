"""Read-only inventory of state declarations, writes and consumers; not certification."""
import argparse
import ast
import json
from pathlib import Path


FIELDS = {'state', 'status', 'phase', 'next_action', 'is_active', 'is_enabled',
          'expires_at', 'valid_until', 'heartbeat_at', 'last_heartbeat_at',
          'lease_expires_at', 'last_execution_heartbeat_at'}


def inventory(root):
    models, writes, readers = [], [], []
    for base in ('backend/app', 'mission-control/src/hermes_mission_control'):
        for path in sorted((root / base).rglob('*.py')):
            tree = ast.parse(path.read_text(), filename=str(path))
            relative = str(path.relative_to(root))
            if '/models/' in relative:
                for cls in tree.body:
                    if not isinstance(cls, ast.ClassDef):
                        continue
                    fields = [node.target.id for node in cls.body
                              if isinstance(node, ast.AnnAssign)
                              and isinstance(node.target, ast.Name)
                              and (node.target.id in FIELDS or node.target.id.endswith('_status'))]
                    if fields:
                        models.append(dict(path=relative, symbol=cls.name, fields=fields, line=cls.lineno))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr in FIELDS:
                    entry = dict(path=relative, field=node.attr, line=node.lineno)
                    (writes if isinstance(node.ctx, ast.Store) else readers).append(entry)
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                      and node.func.attr == 'get' and node.args
                      and isinstance(node.args[0], ast.Constant)
                      and node.args[0].value in FIELDS):
                    readers.append(dict(path=relative, field=node.args[0].value, line=node.lineno))
    return dict(models=models, writes=writes, readers=readers,
                limits='Syntactic Python inventory only; excludes dynamic SQL, JSON mutation, JavaScript, remote services and semantic reachability.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', action='store_true')
    args = parser.parse_args()
    result = inventory(Path(__file__).resolve().parents[1])
    if args.summary:
        result = {**{key: len(result[key]) for key in ('models', 'writes', 'readers')},
                  'limits': result['limits']}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
