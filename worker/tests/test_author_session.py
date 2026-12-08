import json

import pytest

from swarm_worker.author_session import session_author
from swarm_worker.engineering_episode import EpisodeIntegrityError
from test_engineering_episode_executor import fixture, step


@pytest.mark.asyncio
async def test_read_only_method_session_resumes_exact_thread_and_preserves_schema(tmp_path, monkeypatch):
    monkeypatch.delenv('SWARM_AGENT_TOKEN', raising=False)
    monkeypatch.setenv('SWARM_OPENAI_BILLING_LANE', 'subscription')
    executor, _, _, workspace = fixture(tmp_path, '1', 1)
    state = {'model_calls': 1}
    binding = {'source_commit': 'a'*40, 'contract_digest': 'b'*64}
    calls = []
    ident = '11111111-1111-4111-8111-111111111111'
    async def author(**kwargs):
        calls.append(kwargs)
        result = step('method-proposal', workspace)
        (workspace.logs/'method-proposal.stdout.log').write_text(json.dumps({
            'type': 'thread.started', 'thread_id': ident}))
        return result
    executor._run_codex = author
    args = dict(executor=executor, state=state, binding=binding, prompt='current evidence',
        workspace=workspace, heartbeat=None, heartbeat_failures=[], remaining=10,
        sandbox='read-only', name='method-proposal', output_name='correction.json',
        output_schema=workspace.artifacts/'schema.json', reasoning_effort='high')
    await session_author(**args)
    state['model_calls'] = 2
    await session_author(**args)
    assert 'resume' not in calls[0]['args']
    assert calls[1]['args'][calls[1]['args'].index('resume')+1] == ident
    for call in calls:
        assert call['args'][call['args'].index('--sandbox')+1] == 'read-only'
        assert '--ephemeral' not in call['args'] and '--last' not in call['args']
        assert '--output-schema' in call['args']
    with pytest.raises(EpisodeIntegrityError, match='binding changed'):
        await session_author(**{**args, 'sandbox': 'workspace-write'})
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_session_quota_before_launch_does_not_start_process(tmp_path, monkeypatch):
    from swarm_worker.method_episode import MethodCapacityUnavailable
    executor, _, _, workspace = fixture(tmp_path, '1', 1)
    async def unavailable(): return False
    async def forbidden(**kwargs): pytest.fail('quota must prevent launch')
    monkeypatch.setattr('swarm_worker.author_session.model_call_allowed', unavailable)
    executor._run_codex = forbidden
    with pytest.raises(MethodCapacityUnavailable):
        await session_author(executor, state={'model_calls': 1},
            binding={'source_commit': 'a'*40, 'contract_digest': 'b'*64}, prompt='test',
            workspace=workspace, heartbeat=None, heartbeat_failures=[], remaining=10, sandbox='read-only')


@pytest.mark.asyncio
@pytest.mark.parametrize('changed', ['contract', 'provider', 'scope'])
async def test_method_session_rejects_authority_or_provider_change(tmp_path, monkeypatch, changed):
    monkeypatch.delenv('SWARM_AGENT_TOKEN', raising=False)
    monkeypatch.setenv('SWARM_OPENAI_BILLING_LANE', 'subscription')
    executor, _, _, workspace = fixture(tmp_path, '1', 1)
    identity = dict(source='a'*40, contract='b'*64, workspace=str(workspace.repository),
        model=executor._codex_model, home=executor._codex_environment()['CODEX_HOME'],
        provider='codex', scope='method-read-only')
    identity[changed] = 'different'
    async def forbidden(**kwargs): pytest.fail('mismatch must prevent launch')
    executor._run_codex = forbidden
    with pytest.raises(EpisodeIntegrityError, match='binding changed'):
        await session_author(executor, state={'model_calls': 2, 'author_session': {
            'binding': identity, 'session_id': '11111111-1111-4111-8111-111111111111'}},
            binding={'source_commit': 'a'*40, 'contract_digest': 'b'*64}, prompt='test',
            workspace=workspace, heartbeat=None, heartbeat_failures=[], remaining=10, sandbox='read-only')


@pytest.mark.asyncio
async def test_session_change_refused_without_latest_fallback(tmp_path,monkeypatch):
    monkeypatch.delenv('SWARM_AGENT_TOKEN',raising=False)
    monkeypatch.setenv('SWARM_OPENAI_BILLING_LANE','subscription')
    executor,_,_,workspace=fixture(tmp_path,'1',1)
    state={'model_calls':1}
    binding={'source_commit':'a'*40,'contract_digest':'b'*64}
    async def heartbeat(_): pass
    async def author(**kwargs):
        result=step('coding-agent',workspace)
        (workspace.logs/'coding-agent.stdout.log').write_text(json.dumps({'type':'thread.started',
            'thread_id':'11111111-1111-4111-8111-111111111111'}))
        return result
    executor._run_codex=author
    await session_author(executor,state=state,binding=binding,prompt='fixture',workspace=workspace,
        heartbeat=heartbeat,heartbeat_failures=[],remaining=10)
    executor._codex_model='different-model'
    with pytest.raises(EpisodeIntegrityError,match='binding changed'):
        await session_author(executor,state=state,binding=binding,prompt='fixture',workspace=workspace,
            heartbeat=heartbeat,heartbeat_failures=[],remaining=10)


@pytest.mark.asyncio
async def test_lost_session_identity_does_not_start_another_paid_author(tmp_path,monkeypatch):
    monkeypatch.delenv('SWARM_AGENT_TOKEN',raising=False)
    executor,_,_,workspace=fixture(tmp_path,'1',1)
    with pytest.raises(EpisodeIntegrityError,match='identity unavailable'):
        await session_author(executor,state={'model_calls':2},binding={'source_commit':'a'*40,'contract_digest':'b'*64},
            prompt='fixture',workspace=workspace,heartbeat=None,heartbeat_failures=[],remaining=10)


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['workspace', 'model', 'source', 'home'])
async def test_verified_relocation_permits_only_workspace_change(tmp_path, monkeypatch, change):
    monkeypatch.delenv('SWARM_AGENT_TOKEN', raising=False)
    monkeypatch.setenv('SWARM_OPENAI_BILLING_LANE', 'subscription')
    executor, _, _, workspace = fixture(tmp_path, '1', 1)
    binding = {'source_commit': 'a'*40, 'contract_digest': 'b'*64}
    state = {'model_calls': 1, 'code_digest': 'unchanged'}
    calls = []

    async def author(**kwargs):
        calls.append(kwargs)
        result = step('coding-agent', workspace)
        (workspace.logs/'coding-agent.stdout.log').write_text(json.dumps({
            'type': 'thread.started', 'thread_id': '11111111-1111-4111-8111-111111111111'}))
        return result

    executor._run_codex = author
    args = dict(executor=executor, state=state, binding=binding, prompt='fixture',
                workspace=workspace, heartbeat=None, heartbeat_failures=[], remaining=10)
    await session_author(**args)
    state['author_session']['binding']['workspace'] = '/prior/task/repository'
    relocation = {'from': '/prior/task/repository', 'to': str(workspace.repository),
                  'code_digest': 'unchanged'}
    if change != 'workspace':
        state['author_session']['binding'][change] = 'changed'
    with pytest.raises(EpisodeIntegrityError, match='binding changed'):
        await session_author(**args)
    assert len(calls) == 1
    if change != 'workspace':
        with pytest.raises(EpisodeIntegrityError, match='binding changed'):
            await session_author(**args, verified_relocation=relocation)
        assert len(calls) == 1
        return
    await session_author(**args, verified_relocation=relocation)
    assert calls[-1]['args'][calls[-1]['args'].index('--cd')+1] == str(workspace.repository)
    assert 'resume' in calls[-1]['args'] and '--last' not in calls[-1]['args']
    assert state['author_session_relocations'] == [relocation]
