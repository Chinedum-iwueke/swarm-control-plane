"""Read-only rollout check for API-backed director containers. Requires Docker access."""
from __future__ import annotations

import argparse
import json
import subprocess


def inspect_container(name: str) -> dict:
    result = subprocess.run(
        ['docker', 'inspect', '--format', '{{.Image}} {{.State.Status}}', name],
        text=True, capture_output=True, check=True, timeout=15,
    )
    image, status = result.stdout.strip().split()
    return {'container': name, 'image': image, 'status': status}


def check(api: str, consumers: list[str], inspect=inspect_container) -> dict:
    records, errors = [], []
    for name in dict.fromkeys([api, *consumers]):
        try:
            records.append(inspect(name))
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            # Do not echo Docker errors or container configuration/environment.
            errors.append({'container': name, 'error': type(exc).__name__})
    reference = next((r for r in records if r['container'] == api), None)
    for record in records:
        if record['status'] != 'running':
            errors.append({'container': record['container'], 'error': 'not_running'})
        if reference and record['image'] != reference['image']:
            errors.append({'container': record['container'], 'error': 'image_mismatch'})
    return {'ready': not errors, 'reference': api, 'containers': records, 'errors': errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default='swarm-api')
    parser.add_argument('consumers', nargs='*',
                        default=['invariance-swarm-alpha-campaign-director-runtime'])
    args = parser.parse_args()
    result = check(args.api, args.consumers)
    print(json.dumps(result, sort_keys=True))
    return 0 if result['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
