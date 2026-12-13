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


def identity_qr(n):
    import numpy as np
    if not 1 <= n <= 128:
        raise ValueError("Invalid QR fixture size")
    x = np.eye(n, dtype=np.float64)
    q, r = np.linalg.qr(x, mode="reduced")
    expected = x.tobytes()
    # Diagnostic copies only. The raw hashes below remain the acceptance evidence.
    def mismatch(matrix):
        normalized = matrix.copy()
        normalized[normalized == 0] = 0.0
        return dict(different_values=int(np.count_nonzero(matrix != x)),
                    zero_normalized_bytes_equal=normalized.tobytes() == expected)
    solutions = []
    for sign in (1.0, 0.0, -1.0):
        y = np.zeros(n)
        y[min(1, n-1)] = sign
        solutions.append(np.linalg.solve(r, q.T @ y).tobytes() == y.tobytes())
    return dict(dimension=n, q_bytes_equal=q.tobytes() == expected,
                q_comparison=mismatch(q), r_comparison=mismatch(r),
                r_bytes_equal=r.tobytes() == expected, solutions_equal=all(solutions),
                negative_zeros=int(np.sum((q == 0) & np.signbit(q))),
                q_sha256=hashlib.sha256(q.tobytes()).hexdigest(),
                r_sha256=hashlib.sha256(r.tobytes()).hexdigest())


if __name__ == '__main__':
    if len(sys.argv) > 9:
        raise ValueError("Too many QR fixtures")
    checks = [identity_qr(int(n)) for n in sys.argv[1:]]
    document = inspect()
    if checks:
        document.update(identity_qr=checks, qualification="Synthetic identity QR only; not operational qualification.")
    print(json.dumps(document, sort_keys=True, allow_nan=False))
