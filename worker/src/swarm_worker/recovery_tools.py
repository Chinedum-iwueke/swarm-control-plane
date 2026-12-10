"""Bounded inspection of immutable source; no model-selected shell commands."""
import asyncio
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pydantic import BaseModel, ConfigDict, Field

from swarm_worker.engineering_episode import EpisodeIntegrityError


class RecoveryEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    lease_token: str = Field(min_length=1, max_length=512)
    operation_id: str = Field(pattern=r'^[a-f0-9]{64}$')
    query: str = Field(min_length=2, max_length=1000)


_search = ContextVar('leased_recovery_search', default=None)


@contextmanager
def bind_recovery_search(callback):
    token = _search.set(callback)
    try:
        yield
    finally:
        _search.reset(token)


async def search_evidence(query, operation_id):
    callback = _search.get()
    if callback is None:
        raise EpisodeIntegrityError('No leased evidence-search adapter is bound')
    return await callback(query, operation_id)


async def read_pinned_source(repository, source_commit, path, *, timeout, component='bulletproof'):
    from swarm_worker.infrastructure_diagnosis import safe_source_path
    if (not re.fullmatch(r'[a-f0-9]{40}', source_commit)
            or not safe_source_path(component, path)):
        raise EpisodeIntegrityError('source inspection is restricted to pinned native Python files')
    environment = {'PATH': '/usr/bin:/bin', 'GIT_CONFIG_NOSYSTEM': '1',
                   'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_TERMINAL_PROMPT': '0'}
    tree = await asyncio.create_subprocess_exec(
        '/usr/bin/git', '--no-replace-objects', '--no-pager', 'ls-tree', source_commit, '--', path,
        cwd=repository, env=environment,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        entry, _ = await asyncio.wait_for(tree.communicate(), timeout=timeout)
    finally:
        if tree.returncode is None:
            tree.kill()
        await tree.wait()
    if tree.returncode != 0 or not entry.startswith((b'100644 blob ', b'100755 blob ')):
        return {'schema_version': 'recovery-source-inspection-v1', 'source_commit': source_commit,
                'path': path, 'status': 'unavailable', 'reason': 'pinned_regular_file_unavailable',
                'execution_authority': False}
    process = await asyncio.create_subprocess_exec(
        '/usr/bin/git', '--no-replace-objects', '--no-pager', 'show', f'{source_commit}:{path}',
        cwd=repository, env=environment,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        async def read():
            try:
                content = await process.stdout.readexactly(65537)
            except asyncio.IncompleteReadError as error:
                content = error.partial
            if len(content) > 65536:
                return {'status': 'unavailable', 'reason': 'file_exceeds_inspection_bound'}
            if await process.wait() != 0:
                return {'status': 'unavailable', 'reason': 'pinned_file_could_not_be_read'}
            try:
                return {'status': 'available', 'content': content.decode('utf-8')}
            except UnicodeDecodeError:
                return {'status': 'unavailable', 'reason': 'file_is_not_utf8'}
        result = await asyncio.wait_for(read(), timeout=timeout)
    finally:
        if process.returncode is None:
            process.kill()
        await process.wait()
    return {'schema_version': 'recovery-source-inspection-v1', 'source_commit': source_commit,
            'path': path, **result, 'execution_authority': False}
