"""Fixed read-only probe, executed by the configured native Python with -I."""
import hashlib
import json
from pathlib import Path
import platform
import sys


def inspect():
    import numpy as np
    config = np.show_config(mode='dicts')
    # The OS mapping is the observed loaded build, not the wheel's build-machine paths.
    maps = Path('/proc/self/maps').read_text()
    if len(maps) > 2_000_000:
        raise ValueError('Runtime mapping exceeds inspection budget')
    paths = {Path(line.split()[-1]) for line in maps.splitlines()
             if len(line.split()) >= 6 and line.split()[-1].startswith('/')
             and any(name in line.split()[-1].lower() for name in ('numpy', 'openblas', 'lapack', 'libblas', 'libmkl', 'libblis', 'flexiblas', '/libm.'))}
    if len(paths) > 32:
        raise ValueError('Too many numerical binaries')
    binaries, total = [], 0
    for path in sorted(paths):
        before = path.stat()
        total += before.st_size
        if total > 268435456:
            raise ValueError('Numerical binary hashing exceeds budget')
        h = hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1048576), b''):
                h.update(chunk)
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError('Numerical binary changed during inspection')
        binaries.append({'path': str(path), 'bytes': before.st_size, 'sha256': h.hexdigest()})
    return {'schema_version': 'numerical-runtime-observation-v1',
        'python_version': platform.python_version(), 'executable': sys.executable,
        'numpy_version': np.__version__, 'machine': platform.machine(),
        'build_dependencies': config.get('Build Dependencies', {}),
        'loaded_binaries': binaries, 'environment_policy': 'isolated_python_minimal_native_environment',
        'qualification': 'Observed runtime identity only; no numerical replay, compatibility certification or prospective build approval.',
        'scientific_approval': False, 'execution_authority': False}


if __name__ == '__main__':
    print(json.dumps(inspect(), sort_keys=True, allow_nan=False))
