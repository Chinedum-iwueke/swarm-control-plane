import asyncio
import json
from pathlib import Path
import pytest
from swarm_worker.numerical_runtime import inspect_runtime


@pytest.mark.asyncio
@pytest.mark.parametrize('fault', [None, 'oversize', 'authority', 'exit'])
async def test_fixed_runtime_probe_is_bounded_and_does_not_inherit_secrets(monkeypatch, fault):
    document = dict(schema_version='numerical-runtime-observation-v1', scientific_approval=False,
                    execution_authority=fault == 'authority')
    payload = b'x'*70000 if fault == 'oversize' else json.dumps(document).encode()
    class Process:
        returncode = 1 if fault == 'exit' else 0
        stdout = asyncio.StreamReader()
        stderr = asyncio.StreamReader()
        async def wait(self):
            return self.returncode
    process = Process()
    process.stdout.feed_data(payload)
    process.stdout.feed_eof()
    process.stderr.feed_eof()
    async def start(*args, **kwargs):
        assert args[:3] == ('/configured/python', '-I', '-B')
        assert Path(args[3]).name == 'numerical_runtime_probe.py'
        assert set(kwargs['env']) == {'PATH','PYTHONDONTWRITEBYTECODE','LANG'}
        return process
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', start)
    if fault:
        with pytest.raises(ValueError):
            await inspect_runtime(Path('/configured/python'), {'source_commit':'a'*40}, timeout=1)
    else:
        result = await inspect_runtime(Path('/configured/python'), {'source_commit':'a'*40}, timeout=1)
        assert result['binding']['source_commit'] == 'a'*40
        assert result['execution_authority'] is False


@pytest.mark.asyncio
async def test_runtime_probe_timeout_kills_and_reaps_process(monkeypatch):
    class Process:
        returncode = None
        killed = False
        waited = False

        def __init__(self):
            self.stdout = asyncio.StreamReader()
            self.stderr = asyncio.StreamReader()

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.waited = True
            return self.returncode

    process = Process()

    async def start(*args, **kwargs):
        return process

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', start)
    with pytest.raises(asyncio.TimeoutError):
        await inspect_runtime(Path('/configured/python'), {}, timeout=0.01)
    assert process.killed
    assert process.waited
