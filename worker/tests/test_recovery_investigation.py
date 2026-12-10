from copy import deepcopy

import pytest

from swarm_worker.engineering_episode import canonical_digest, EpisodeIntegrityError
from swarm_worker.method_episode import MethodEpisode, MethodEpisodePolicy
from swarm_worker.executors.method_episode import unwrap_investigation_action


@pytest.mark.asyncio
@pytest.mark.parametrize('field,required', [('lag', 1), ('normalization', 'training_only'), ('bootstrap_block', 48)])
async def test_reasoning_selects_evidence_then_repairs_without_error_specific_controller(tmp_path, field, required):
    calls = []
    evidence = {'definition': field, 'required': required, 'source_commit': 'a'*40}
    ref = canonical_digest(evidence)
    plan = dict(claim=f'{field} matches its retained definition',
        required_observation='The exact versioned definition', evidence_source='retained_evidence',
        source_component='episode evidence store', tool_justification='Reads the bound definition',
        interpretation='Compare the definition to the proposed value; a mismatch needs correction',
        remaining_uncertainty='Independent checks still need to verify the corrected method')
    async def diagnose(proposal, *_):
        report = {'valid': proposal['method'][field] == required}
        key = canonical_digest(report)
        return dict(disposition='ready' if report['valid'] else 'repair',
            findings=[] if report['valid'] else [dict(requirement_ref=field, evidence_digest=key,
                message='Implementation differs from retained definition.', verification='independent native check')],
            evidence={key: report}, work_units=1)
    async def propose(context, *_):
        calls.append(deepcopy(context))
        assert context['action_capacity']['correct_then_diagnose'] is True
        if not context.get('observations'):
            assert context['action_capacity']['inspect_then_correct_then_diagnose'] is True
            assert context['action_capacity']['reservable_tool_calls'] == 2
            return dict(action='inspect', tool='inspect_definition', arguments={'digest': ref}, rationale='Resolve exact definition before changing implementation.', plan=plan)
        assert context['observations'][-1]['request']['plan'] == plan
        assert context['action_capacity']['inspect_then_correct_then_diagnose'] is False
        assert context['action_capacity']['reservable_tool_calls'] == 1
        observed = engine.read_evidence(context['observations'][-1]['evidence_refs'][0])
        return dict(changes={observed['definition']: observed['required']},
            addressed_findings=context['finding_digests'], rationale='Match the retained definition.')
    async def investigate(request, proposal, operation, work, remaining):
        assert request['arguments'] == {'digest': ref}
        return dict(evidence={ref: evidence}, work_units=1)
    engine = MethodEpisode(tmp_path/'episode', binding=dict(task_id='fixture', source_commit='a'*40,
        mandate_digest='b'*64, findings_digest='c'*64),
        proposal=dict(scientific_identity={'question': 'unchanged'}, support_minima={'events': 40}, method={field: None}),
        policy=MethodEpisodePolicy(allowed_method_fields=[field], investigation_tools=['inspect_definition'],
            max_model_calls=2, max_tool_calls=3, max_work_units=750000),
        diagnose=diagnose, propose=propose, investigate=investigate,
        investigation_catalog={'inspect_definition': {'read_only': True, 'source_commit': 'a'*40}},
        authorized=lambda _: True)
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['model_calls'] == 2 and state['tool_calls'] == 3 and state['repairs'] == 1
    assert state['reserved_work'] == 750000
    assert state['proposal']['method'][field] == required
    assert state['observations'][0]['request']['plan'] == plan
    assert state['proposal']['scientific_identity'] == engine.initial['scientific_identity']
    assert state['proposal']['support_minima'] == engine.initial['support_minima']
    assert state['execution_authority'] is state['scientific_approval'] is False
    assert await engine.run() == state
    assert len(calls) == 2


def test_new_inspection_schema_requires_plan_and_rejects_empty_claim():
    from swarm_worker.executors.method_episode import investigation_schema
    from swarm_worker.method_episode import InvestigationRequest
    schema = investigation_schema({'type': 'object'}, {'read_log': {}}, [])
    action = dict(action='inspect', correction=None, escalation=None,
        inspection=dict(tool='read_log', arguments_json='{}', rationale='Read evidence'))
    inspection_schema = schema['properties']['inspection']['anyOf'][0]
    assert 'plan' in inspection_schema['required']
    assert inspection_schema['properties']['plan']['additionalProperties'] is False
    plan = dict(claim='Identify failure', required_observation='Failure receipt',
        evidence_source='retained_evidence', source_component='task log',
        tool_justification='Reads the task log', interpretation='Locate the failed check',
        remaining_uncertainty='A log alone does not prove the repair')
    action['inspection']['plan'] = plan
    assert InvestigationRequest.model_validate(unwrap_investigation_action(action)).plan.claim == 'Identify failure'
    action['inspection']['plan']['claim'] = '   '
    with pytest.raises(ValueError):
        InvestigationRequest.model_validate(unwrap_investigation_action(action))


@pytest.mark.asyncio
@pytest.mark.parametrize('action', ['unknown_tool', 'repeat_tool', 'infrastructure', 'invented_evidence'])
async def test_investigation_boundaries_and_escalation(tmp_path, action):
    from test_method_episode import episode, diagnosis
    ref = canonical_digest({'log': 'retained failure'})
    async def propose(context, *_):
        if action in {'infrastructure', 'invented_evidence'}:
            return dict(action='escalate', disposition='infrastructure_repair', owner='platform-maintainer',
                recovery_condition='Review and deploy shared-code correction separately.',
                evidence_refs=context['evidence_refs'][:1] if action == 'infrastructure' else ['f'*64],
                rationale='Candidate edits cannot correct the shared parser.')
        return dict(action='inspect', tool='shell' if action == 'unknown_tool' else 'read_log',
            arguments={}, rationale='Inspect retained failure.')
    effects = []
    async def investigate(*_):
        effects.append(True)
        return dict(evidence={ref: {'log': 'retained failure'}}, work_units=1)
    engine = episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'], investigation_tools=['read_log']),
        propose=propose, investigate=investigate, investigation_catalog={'read_log': {'read_only': True}})
    state = await engine.run()
    assert state['proposal'] == engine.initial and state['repairs'] == 0
    if action == 'infrastructure':
        assert state['status'] == 'deferred' and state['escalation']['owner'] == 'platform-maintainer'
        assert state['reason'] == 'infrastructure_repair'
        assert await engine.run(recovery_token='not-new-code-authority') == state
    else:
        assert state['status'] == 'blocked'
    assert len(effects) == (1 if action == 'repeat_tool' else 0)


@pytest.mark.asyncio
async def test_inspection_rechecks_authority_before_effect(tmp_path):
    from test_method_episode import episode
    allowed = True
    async def propose(*_):
        nonlocal allowed
        allowed = False
        return dict(action='inspect', tool='read_log', arguments={}, rationale='Inspect failure.')
    async def forbidden(*_):
        pytest.fail('Effect ran after authority revocation')
    engine = episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'], investigation_tools=['read_log']),
        propose=propose, investigate=forbidden, investigation_catalog={'read_log': {'read_only': True}},
        authorized=lambda _: allowed)
    state = await engine.run()
    assert state['reason'] == 'authority' and state['tool_calls'] == 1


def test_action_envelope_cannot_mix_inspection_and_correction():
    valid = dict(action='inspect', correction=None, escalation=None,
        inspection=dict(tool='read_log', arguments_json='{}', rationale='Inspect evidence.'))
    assert unwrap_investigation_action(valid)['arguments'] == {}
    valid['correction'] = {'changes': {'lag': 1}}
    with pytest.raises(EpisodeIntegrityError): unwrap_investigation_action(valid)


@pytest.mark.asyncio
async def test_pinned_source_ignores_worktree_and_rejects_escape(tmp_path):
    import subprocess
    from swarm_worker.recovery_tools import read_pinned_source
    repository = tmp_path/'repository'
    repository.mkdir()
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=repository, text=True).strip()
    git('init', '-q')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    file = repository/'src/bt/fixture.py'
    file.parent.mkdir(parents=True)
    file.write_text('LAG = 1\n')
    git('add', '.')
    git('commit', '-qm', 'Pinned source fixture')
    commit = git('rev-parse', 'HEAD')
    file.write_text('LAG = 999\n')
    receipt = await read_pinned_source(repository, commit, 'src/bt/fixture.py', timeout=5)
    assert receipt['content'] == 'LAG = 1\n'
    assert receipt['source_commit'] == commit and receipt['execution_authority'] is False
    missing = await read_pinned_source(repository, commit, 'src/bt/missing.py', timeout=5)
    assert missing['status'] == 'unavailable' and 'content' not in missing
    for path in ['/etc/passwd', 'src/bt/../../secret.py', '--help', '.env']:
        with pytest.raises(EpisodeIntegrityError):
            await read_pinned_source(repository, commit, path, timeout=5)


@pytest.mark.parametrize('arguments', ['[]', '{"digest":"a","digest":"b"}'])
def test_inspection_arguments_reject_ambiguous_or_non_object_payload(arguments):
    with pytest.raises(EpisodeIntegrityError):
        unwrap_investigation_action(dict(action='inspect', correction=None, escalation=None,
            inspection=dict(tool='read_evidence', arguments_json=arguments, rationale='Inspect evidence')))


def test_default_policy_preserves_old_episode_binding(tmp_path):
    from test_method_episode import episode
    engine = episode(tmp_path)
    assert 'investigation_tools' not in engine.store.binding['policy']
    assert 'investigation_catalog' not in engine.store.binding
    assert 'reconsider_escalation' not in engine.store.binding['policy']


@pytest.mark.asyncio
@pytest.mark.parametrize('enabled,budget,disposition,expected', [
    (True, 3, 'await_authority_or_capacity', 2),
    (True, 1, 'await_authority_or_capacity', 1),
    (False, 3, 'await_authority_or_capacity', 1),
    (True, 3, 'infrastructure_repair', 1),
    (True, 3, 'await_data', 1),
])
async def test_escalation_reconsideration_is_optional_bounded_and_can_confirm(
        tmp_path, enabled, budget, disposition, expected):
    from test_method_episode import episode
    contexts = []
    async def propose(context, *_):
        contexts.append(deepcopy(context))
        return dict(action='escalate', disposition=disposition, owner='reviewer',
            recovery_condition='Supply missing independently verified evidence.',
            evidence_refs=context['evidence_refs'][:1], rationale='Evidence remains insufficient.')
    engine = episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'],
        investigation_tools=['read_log'], reconsider_escalation=enabled, max_model_calls=budget),
        propose=propose, investigate=lambda *_: None, investigation_catalog={'read_log': {}})
    state = await engine.run()
    assert state['reason'] == disposition and state['status'] == 'deferred'
    assert state['model_calls'] == expected and state['repairs'] == 0
    assert state['proposal'] == engine.initial
    if expected == 2:
        check = contexts[1]['escalation_reconsideration']
        assert check['proposed_escalation']['disposition'] == disposition
        assert engine.read_evidence(check['result_ref']) == check['proposed_escalation']
    assert await engine.run() == state
    assert len(contexts) == expected


@pytest.mark.asyncio
async def test_reconsideration_can_choose_permitted_repair(tmp_path):
    from test_method_episode import episode
    async def propose(context, *_):
        if 'escalation_reconsideration' not in context:
            return dict(action='escalate', disposition='requirements_conflict', owner='reviewer',
                recovery_condition='Resolve the definition.', evidence_refs=context['evidence_refs'][:1],
                rationale='Proposed lag conflicts with the requirement.')
        return dict(changes={'lag': 1}, addressed_findings=context['finding_digests'],
            rationale='The method field is mutable; preserve the frozen requirement.')
    engine = episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'],
        investigation_tools=['read_log'], reconsider_escalation=True), propose=propose,
        investigate=lambda *_: None, investigation_catalog={'read_log': {}})
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['model_calls'] == 2 and state['repairs'] == 1
    assert state['proposal']['scientific_identity'] == engine.initial['scientific_identity']
    assert state['proposal']['support_minima'] == engine.initial['support_minima']
    assert state['scientific_approval'] is state['execution_authority'] is False


@pytest.mark.asyncio
async def test_reconsideration_restart_keeps_charge_and_rechecks_authority(tmp_path):
    import asyncio
    from test_method_episode import episode
    calls = 0
    allowed = True
    async def propose(context, *_):
        nonlocal calls
        calls += 1
        if calls == 2:
            assert 'escalation_reconsideration' in context
            raise asyncio.CancelledError()
        return dict(action='escalate', disposition='requirements_conflict', owner='reviewer',
            recovery_condition='Resolve obligations.', evidence_refs=context['evidence_refs'][:1],
            rationale='Definition conflict requires examination.')
    engine = episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'],
        investigation_tools=['read_log'], reconsider_escalation=True, max_model_calls=2),
        propose=propose, investigate=lambda *_: None, investigation_catalog={'read_log': {}},
        authorized=lambda _: allowed)
    with pytest.raises(asyncio.CancelledError):
        await engine.run()
    assert engine.store.load()['model_calls'] == 2
    allowed = False
    state = await engine.run()
    assert state['reason'] == 'authority' and calls == 2
    allowed = True
    state = await engine.run(recovery_token='new-authority-same-budget')
    assert state['reason'] == 'repair_or_model_budget_exhausted'
    assert state['model_calls'] == 2 and calls == 2


@pytest.mark.asyncio
async def test_interrupted_inspection_keeps_reservation(tmp_path):
    import asyncio
    from test_method_episode import episode
    interrupted = True
    async def propose(*_):
        return dict(action='inspect', tool='read_log', arguments={}, rationale='Inspect retained log.')
    async def investigate(*_):
        nonlocal interrupted
        if interrupted:
            interrupted = False
            raise asyncio.CancelledError()
        document = {'observed': 'retained'}
        return dict(evidence={canonical_digest(document): document}, work_units=1)
    engine = episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'],
        investigation_tools=['read_log'], max_tool_calls=2), propose=propose,
        investigate=investigate, investigation_catalog={'read_log': {'read_only': True}})
    with pytest.raises(asyncio.CancelledError): await engine.run()
    state = engine.store.load()
    assert state['tool_calls'] == 2 and state['pending'] is not None
    state = await engine.run()
    assert state['reason'] == 'tool_budget_exhausted' and state['tool_calls'] == 2
