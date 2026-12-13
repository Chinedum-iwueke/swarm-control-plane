"""Bounded fixed-command adapter; callers cannot supply paths or code."""
import asyncio
import json
from pathlib import Path


async def inspect_runtime(python, binding, *, timeout, dimensions=()):
    script = Path(__file__).with_name('numerical_runtime_probe.py')
    threads = dict(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1") if dimensions else {}
    process = await asyncio.create_subprocess_exec(str(python), '-I', '-B', str(script), *map(str, dimensions),
        env={'PATH': '/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE': '1', 'LANG': 'C.UTF-8', **threads},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

    async def read(stream):
        result = bytearray()
        while chunk := await stream.read(8192):
            result.extend(chunk)
            if len(result) > 65536:
                raise ValueError('Runtime probe output exceeds budget')
        return bytes(result)

    try:
        stdout, _ = await asyncio.wait_for(asyncio.gather(read(process.stdout), read(process.stderr)), timeout=min(timeout, 30))
        await asyncio.wait_for(process.wait(), timeout=1)
        if process.returncode != 0:
            raise ValueError('Numerical runtime inspection failed')
        document = json.loads(stdout)
        if (document.get('schema_version') != 'numerical-runtime-observation-v1'
                or document.get('scientific_approval') is not False
                or document.get('execution_authority') is not False):
            raise ValueError('Invalid runtime observation')
        document['binding'] = binding
        if threads:
            document['threads'] = threads
        return document
    finally:
        if process.returncode is None:
            process.kill()
        await process.wait()
