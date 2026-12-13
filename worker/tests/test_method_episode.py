import asyncio
from copy import deepcopy

import pytest

from swarm_worker.engineering_episode import canonical_digest, EpisodeIntegrityError
from swarm_worker.method_episode import MethodEpisode, MethodEpisodePolicy, MethodCapacityUnavailable


BINDING = dict(task_id='task-1', source_commit='a'*40, mandate_digest='b'*64, findings_digest='c'*64)


@pytest.mark.parametrize('defect', ['unbound', 'digest', 'document_size', 'catalog_size'])
def test_initial_evidence_preserves_integrity_and_size_bounds(tmp_path, defect):
    document = {'content': 'x' * (1048576 if defect == 'document_size' else 220000)}
    catalog = {canonical_digest(document): document}
    binding = {**BINDING, 'contract_digest': 'd' * 64}
    if defect == 'unbound':
        binding = BINDING
    elif defect == 'digest':
        catalog = {'e' * 64: document}
    elif defect == 'catalog_size':
        catalog = {canonical_digest({**document, 'i': i}): {**document, 'i': i}
                   for i in range(16)}
    with pytest.raises((ValueError, EpisodeIntegrityError)):
        episode(tmp_path, binding=binding, initial_evidence=catalog)


@pytest.mark.asyncio
async def test_initial_catalog_is_retained_once_without_diagnostic_duplication(tmp_path):
    document = {'content': 'retained source'}
    ref = canonical_digest(document)
    engine = episode(tmp_path, binding={**BINDING, 'contract_digest': 'd' * 64},
                     initial_evidence={ref: document})
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert engine.read_evidence(ref) == document
    assert await engine.run() == state
    assert state['tool_calls'] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize('models,tools,work,repairs,inspect,correct,investigate', [
    (2, 2, 500000, 1, True, True, True),
    (1, 2, 500000, 1, True, True, False),
    (2, 1, 500000, 1, True, True, False),
    (2, 2, 499999, 1, True, True, False),
    (2, 2, 249999, 1, True, False, False),
    (0, 2, 500000, 1, True, False, False),
    (2, 2, 500000, 0, True, False, False),
    (2, 2, 500000, 1, False, True, False),
])
async def test_action_capacity_accounts_for_every_reservation(
        tmp_path, models, tools, work, repairs, inspect, correct, investigate):
    async def inspect_tool(*_):
        raise AssertionError('Context calculation must not execute a tool')
    engine = episode(tmp_path,
        policy=MethodEpisodePolicy(allowed_method_fields=['lag'],
            investigation_tools=['read_evidence'] if inspect else []),
        investigation_catalog={'read_evidence': {'description': 'Read retained evidence'}} if inspect else {},
        investigate=inspect_tool if inspect else None)
    await engine.run()
    state = engine.store.load()
    state.update(model_calls=engine.policy.max_model_calls-models,
                 tool_calls=engine.policy.max_tool_calls-tools,
                 reserved_work=engine.policy.max_work_units-work,
                 repairs=engine.policy.max_repairs-repairs)
    before = deepcopy(state)
    capacity = engine._context(state)['action_capacity']
    assert capacity['correct_then_diagnose'] is correct
    assert capacity['inspect_then_correct_then_diagnose'] is investigate
    assert capacity['reservable_tool_calls'] == min(tools, work // 250000)
    assert capacity['scope'] == 'call_and_work_budgets_only'
    assert state == before


@pytest.mark.asyncio
async def test_reasoner_context_reports_charged_capacity_without_refunds(tmp_path):
    engine = episode(tmp_path)
    await engine.run()
    state = engine.store.load()
    state.update(model_calls=engine.policy.max_model_calls - 1,
                 tool_calls=engine.policy.max_tool_calls, repairs=1,
                 reserved_work=engine.policy.max_work_units)
    budget = engine._context(state)['remaining_budget']
    assert budget['model_calls_including_this_call'] == 1
    assert budget['tool_calls'] == budget['work_units'] == 0
    assert budget['corrections'] == engine.policy.max_repairs - 1
    assert budget['work_reserved_per_tool'] == engine.policy.tool_work_limit
    assert budget['each_correction_requires_native_diagnostic_tool']


@pytest.mark.asyncio
async def test_optional_evidence_read_distinguishes_missing_from_corrupt(tmp_path):
    engine = episode(tmp_path)
    await engine.run()
    missing = 'f' * 64
    result = engine.read_evidence(missing, report_unavailable=True)
    assert result == {'schema_version': 'recovery-evidence-unavailable-v1',
        'requested_digest': missing, 'status': 'unavailable',
        'reason': 'not_retained_in_episode', 'scientific_approval': False,
        'execution_authority': False}
    with pytest.raises(EpisodeIntegrityError):
        engine.read_evidence(missing)
    with pytest.raises(EpisodeIntegrityError):
        engine.read_evidence('../secret', report_unavailable=True)
    state = engine.store.load()
    key, document = next(iter(state['evidence'].items()))
    assert engine.read_evidence(key, report_unavailable=True) == document
    state['evidence'][key] = {'tampered': True}
    engine.store.save(state)
    with pytest.raises(EpisodeIntegrityError):
        engine.read_evidence(key, report_unavailable=True)


def test_diagnostic_evidence_is_byte_bounded_not_entry_bounded():
    from swarm_worker.method_episode import Diagnosis
    from swarm_worker.method_task import MethodTaskContract
    from test_alpha_method_design import contract
    evidence = {canonical_digest({'fixture': i}): {'fixture': i} for i in range(300)}
    assert Diagnosis(disposition='ready', findings=[], evidence=evidence, work_units=1).evidence == evidence
    source = contract('a' * 40)
    source['evidence_catalog'] = evidence
    assert MethodTaskContract.model_validate(source).evidence_catalog == evidence
    document = {'text': 'x' * 1048576}
    evidence[canonical_digest(document)] = document
    with pytest.raises(ValueError):
        Diagnosis(disposition='ready', findings=[], evidence=evidence, work_units=1)


@pytest.mark.asyncio
async def test_large_diagnostic_envelope_keeps_individual_document_bounds(tmp_path):
    docs = [{'ordinal':i, 'evidence':'x'*9000} for i in range(32)]
    catalog = {canonical_digest(v):v for v in docs}
    async def large(*_):
        return dict(disposition='ready', findings=[], evidence=catalog, work_units=1)
    state = await episode(tmp_path, diagnose=large).run()
    assert state['status'] == 'ready_for_independent_review'
    assert all(state['evidence'][k] == v for k,v in catalog.items())


@pytest.mark.asyncio
@pytest.mark.parametrize('oversize', [False, True])
async def test_investigation_can_read_large_retained_diagnostic_with_bounded_wrapper(tmp_path, oversize):
    docs = [{'ordinal':i, 'evidence':'x'*9000} for i in range(32)]
    catalog = {canonical_digest(v):v for v in docs}
    async def large(proposal, *_):
        return diagnosis(proposal) | {'evidence': catalog | diagnosis(proposal)['evidence']}
    async def choose(context, *_):
        if not context.get('observations'):
            state = engine.store.load()
            ref = next(k for k,v in state['evidence'].items() if 'disposition' in v)
            return dict(action='inspect', tool='read_evidence', arguments={'digest':ref},
                        rationale='Read the complete retained diagnostic before correction.')
        return await propose(context)
    async def inspect(request, *_):
        document = engine.read_evidence(request['arguments']['digest'])
        if oversize:
            document = {'oversize': 'x'*524289}
        return {'evidence': {canonical_digest(document):document}, 'work_units':1}
    engine = episode(tmp_path, diagnose=large, propose=choose, investigate=inspect,
        policy=MethodEpisodePolicy(allowed_method_fields=['lag'], investigation_tools=['read_evidence']),
        investigation_catalog={'read_evidence': {'description':'Read retained evidence'}})
    state = await engine.run()
    if oversize:
        assert state['status']=='deferred' and state['reason']=='evidence_capacity'
        assert state['events'][-1]['owner'] == 'evidence_storage'
        assert state['tool_calls']==2 and state['repairs']==0
    else:
        assert state['status']=='ready_for_independent_review'
        assert state['tool_calls']==3 and state['model_calls']==2 and state['repairs']==1
        assert state['observations'][0]['evidence_refs']


def diagnosis(proposal, disposition=None):
    evidence = {'source_commit': BINDING['source_commit'], 'proposal_digest': canonical_digest(proposal),
                'observed': proposal['method'].get('lag', 0)}
    digest = canonical_digest(evidence)
    valid = proposal['method'].get('lag') == 1
    return dict(disposition=disposition or ('ready' if valid else 'repair'),
        findings=[] if valid else [dict(requirement_ref='completed_bar', evidence_digest=digest,
            message='Feature must be lagged.', verification='Native timing check')],
        evidence={digest: evidence}, work_units=10)


@pytest.mark.asyncio
@pytest.mark.parametrize('edit', [False, True])
@pytest.mark.parametrize('staged', [False, True])
async def test_numerical_conflict_permits_investigation_not_rebasing(tmp_path, edit, staged):
    from test_evidence_processing import BIND, catalog, receipt
    from swarm_worker.numerical_gate import KEY, VERSION
    check = dict(schema_version=VERSION, issues=['runtime mismatch'])
    ref = canonical_digest(check)

    async def mismatch(proposal, *_):
        result = diagnosis(proposal)
        result['evidence'] = {ref: check}
        result['findings'][0].update(requirement_ref=KEY, evidence_digest=ref)
        return result

    async def inspect(*_):
        observation = {'runtime': 'observed'}
        return dict(evidence={canonical_digest(observation): observation}, work_units=1)

    async def investigate(context, *_):
        assert context['allowed_method_fields'] == []
        assert not context['action_capacity']['correct_then_diagnose']
        if '_evidence_stage' in context:
            return receipt(context)
        if not context['observations']:
            return dict(action='inspect', tool='inspect_numerical_runtime', arguments={},
                        rationale='Check the native environment')
        if edit:
            return await propose(context)
        return dict(action='escalate', disposition='infrastructure_repair', owner='runtime',
                    recovery_condition='Restore the pinned binary and retest', evidence_refs=[ref],
                    rationale='Observed inventory differs from the pin')

    limits = dict(deadline_only=True, evidence_processing='staged', max_context_bytes=262144,
                  max_model_calls=None, max_tool_calls=None, max_work_units=None, max_repairs=None) if staged else {}
    engine = episode(tmp_path, diagnose=mismatch, propose=investigate, investigate=inspect,
        binding=BIND, initial_evidence=catalog() if staged else {},
        investigation_catalog={'inspect_numerical_runtime': {'description': 'Runtime'}},
        policy=MethodEpisodePolicy(allowed_method_fields=['lag'], investigation_tools=['inspect_numerical_runtime'], **limits))
    state = await engine.run()
    assert state['status'] == ('blocked' if edit else 'deferred')
    readings = len(state['evidence_processing']['receipts']) if staged else 0
    assert bool(readings) == staged
    assert state['model_calls'] - readings == state['tool_calls'] == 2
    assert not state['repairs'] and not state['scientific_approval']
    assert state['proposal'] == engine.initial
    assert await engine.run() == state


async def diagnose(proposal, *_):
    return diagnosis(proposal)


async def propose(context, *_):
    return dict(changes={'lag': 1}, addressed_findings=[canonical_digest(f) for f in context['findings']],
                rationale='Use completed observations.')


def episode(tmp_path, **kwargs):
    return MethodEpisode(tmp_path/'episode', binding=kwargs.pop('binding', BINDING),
        proposal=kwargs.pop('proposal', dict(scientific_identity={'target': 'return'},
            support_minima={'observations':100}, method={'lag':0})),
        policy=kwargs.pop('policy', MethodEpisodePolicy(allowed_method_fields=['lag'])),
        diagnose=kwargs.pop('diagnose', diagnose), propose=kwargs.pop('propose', propose),
        authorized=kwargs.pop('authorized', lambda _: True), **kwargs)


@pytest.mark.asyncio
async def test_complete_repair_is_retained_and_not_scientific_approval(tmp_path):
    engine = episode(tmp_path)
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['model_calls'] == state['repairs'] == 1
    assert state['tool_calls'] == 2
    assert state['execution_authority'] is state['scientific_approval'] is False
    assert state['proposal']['scientific_identity'] == engine.initial['scientific_identity']
    assert await engine.run() == state
    for digest, doc in state['evidence'].items():
        assert engine.read_evidence(digest) == doc
    with pytest.raises(EpisodeIntegrityError): engine.read_evidence('../secret')


@pytest.mark.asyncio
@pytest.mark.parametrize('changed_session', [False, True])
async def test_opt_in_session_survives_investigation_and_durable_checkpoint(tmp_path, changed_session):
    binding = {**BINDING, 'contract_digest': 'd'*64}
    identity = {'binding': {'source': binding['source_commit'], 'contract': binding['contract_digest'],
                            'scope': 'method-read-only'},
                'session_id': '11111111-1111-4111-8111-111111111111'}
    calls = []
    async def choose(context, *_):
        private = context['_author_session_state']
        calls.append(private)
        if len(calls) == 1:
            assert private == {'model_calls': 1}
            return dict(action='inspect', tool='inspect_contract', arguments={}, rationale='Investigate',
                        _author_session=deepcopy(identity))
        assert private == {'model_calls': 2, 'author_session': identity}
        result = await propose(context)
        result['_author_session'] = deepcopy(identity)
        if changed_session:
            result['_author_session']['session_id'] = '22222222-2222-4222-8222-222222222222'
        return result
    async def inspect(*_):
        doc = {'observed': 'contract'}
        return {'evidence': {canonical_digest(doc): doc}, 'work_units': 1}
    engine = episode(tmp_path, binding=binding, propose=choose, investigate=inspect,
        policy=MethodEpisodePolicy(allowed_method_fields=['lag'], author_continuity='session',
                                   investigation_tools=['inspect_contract']),
        investigation_catalog={'inspect_contract': {'description': 'Read contract'}})
    state = await engine.run()
    assert state['model_calls'] == 2
    assert state['author_session'] == identity
    assert state['status'] == ('blocked' if changed_session else 'ready_for_independent_review')
    assert await engine.run() == state
    assert len(calls) == 2
    assert state['scientific_approval'] is state['execution_authority'] is False


def test_session_opt_in_does_not_change_legacy_policy_serialization():
    policy = MethodEpisodePolicy(allowed_method_fields=['lag'])
    assert policy.author_continuity == 'reconstructed'
    assert 'author_continuity' not in policy.model_dump()
    assert MethodEpisodePolicy(allowed_method_fields=['lag'], author_continuity='session').model_dump()[
        'author_continuity'] == 'session'


@pytest.mark.asyncio
async def test_definition_correction_retains_review_receipt_and_replays(tmp_path):
    from swarm_worker.method_definitions import definition_catalog, apply_definition_edits
    from swarm_worker.method_review import method_review_packet
    proposal = dict(scientific_identity={'target': 'return'}, support_minima={'observations': 100},
                    method={'lag': 0, 'estimator': 'Old covariance.\n\nRetain first; next >=24h.'})
    async def targeted(context, *_):
        catalog = definition_catalog(context['proposal']['method'], ['lag', 'estimator'])
        first, second = catalog['definitions']
        request = {'base_digest': catalog['proposal_method_digest'], 'edits': [{
            'id': first['id'], 'expected_digest': first['digest'], 'text': 'Defined covariance.'}],
            'rechecked_dependencies': [second['id']]}
        changes, _ = apply_definition_edits(context['proposal']['method'], ['lag', 'estimator'], request)
        return dict(changes={**changes, 'lag': 1}, definition_correction=request,
                    addressed_findings=context['finding_digests'], rationale='Targeted repair')
    engine = episode(tmp_path, proposal=proposal, propose=targeted,
                     policy=MethodEpisodePolicy(allowed_method_fields=['lag', 'estimator']))
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['proposal']['method']['estimator'].endswith('Retain first; next >=24h.')
    receipts = {k: v for k, v in state['evidence'].items()
                if v.get('schema_version') == 'definition-correction-v1'}
    assert len(receipts) == 1
    packet = method_review_packet(state, requirements={'definition': 'Complete'},
                                  evidence=state['evidence'], dependencies={})
    assert all(packet['evidence'][k] == v for k, v in receipts.items())
    assert state['scientific_approval'] is state['execution_authority'] is False
    assert await engine.run() == state


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['outputs', 'caps', 'calibration', 'empty_calibration', 'float_cap'])
async def test_assurance_correction_cannot_weaken_frozen_authority(tmp_path, change):
    assurance = {'required_outputs': ['target'], 'workload': {'caps': {'statistic_evaluation': 100}}}
    initial = dict(scientific_identity={'target': 'return'}, support_minima={'observations': 100},
        method={'schema_version': 'design-adequacy-contract-v2', 'lag': 0, 'assurance': assurance,
                'calibration': {'max_work_units': 100}})
    async def weaken(context, *_):
        altered = deepcopy(assurance)
        updates = {'assurance': altered, 'lag': 1}
        if change == 'outputs': altered['required_outputs'] = []
        elif change == 'caps': altered['workload']['caps']['statistic_evaluation'] = 200
        elif change == 'calibration': updates['calibration'] = {'max_work_units': 200}
        elif change == 'float_cap': altered['workload']['caps']['statistic_evaluation'] = 100.0
        else: updates['calibration'] = {}
        return dict(changes=updates, addressed_findings=[canonical_digest(f) for f in context['findings']], rationale='Invalid weakening fixture')
    engine = episode(tmp_path, proposal=initial, propose=weaken,
        policy=MethodEpisodePolicy(allowed_method_fields=['lag', 'assurance', 'calibration']))
    state = await engine.run()
    assert state['status'] != 'ready_for_independent_review'
    assert state['proposal'] == initial



@pytest.mark.asyncio
@pytest.mark.parametrize('disposition', ['await_data', 'scientifically_infeasible',
    'requirements_conflict', 'requires_new_question', 'await_authority_or_capacity'])
async def test_explicit_deferrals_do_not_call_model(tmp_path, disposition):
    async def blocked(proposal, *_): return diagnosis(proposal, disposition)
    engine = episode(tmp_path, diagnose=blocked)
    state = await engine.run()
    assert state['reason'] == disposition
    assert state['model_calls'] == 0
    assert await engine.run(recovery_token='unrelated') == state


@pytest.mark.asyncio
async def test_capacity_wait_requires_new_token_and_preserves_budget(tmp_path):
    async def quota(*_): raise MethodCapacityUnavailable()
    engine = episode(tmp_path, propose=quota)
    state = await engine.run()
    assert state['reason'] == 'capacity'
    assert state['model_calls'] == 1
    assert await engine.run() == state
    engine.propose = propose
    resumed = await engine.run(recovery_token='provider-probe-1')
    assert resumed['status'] == 'ready_for_independent_review'
    assert resumed['model_calls'] == 2
    assert resumed['deadline'] == state['deadline']


@pytest.mark.asyncio
async def test_same_capacity_signal_cannot_repeatedly_trigger_calls(tmp_path):
    async def quota(*_): raise MethodCapacityUnavailable()
    engine = episode(tmp_path, propose=quota)
    first = await engine.run(recovery_token='probe-1')
    assert (await engine.run(recovery_token='probe-1')) == first
    second = await engine.run(recovery_token='probe-2')
    assert second['model_calls'] == first['model_calls'] + 1
    assert (await engine.run(recovery_token='probe-2')) == second


@pytest.mark.asyncio
async def test_readiness_with_remaining_findings_and_missing_evidence_rejected(tmp_path):
    async def false_ready(proposal, *_):
        return diagnosis(proposal, 'ready')
    assert (await episode(tmp_path/'ready', diagnose=false_ready).run())['status'] == 'blocked'
    async def unbound(proposal, *_):
        result = diagnosis(proposal)
        result['findings'][0]['evidence_digest'] = 'f'*64
        return result
    assert (await episode(tmp_path/'unbound', diagnose=unbound).run())['status'] == 'blocked'


@pytest.mark.asyncio
async def test_crash_reserves_calls_and_does_not_restart_diagnosis(tmp_path):
    async def crash(*_): raise RuntimeError('worker died')
    engine = episode(tmp_path, propose=crash)
    with pytest.raises(RuntimeError): await engine.run()
    saved = engine.store.load()
    assert saved['model_calls'] == 1 and saved['pending']
    state = await episode(tmp_path).run()
    assert state['model_calls'] == 2 and state['tool_calls'] == 2
    assert any(e.get('status') == 'interrupted' for e in state['events'])


@pytest.mark.asyncio
@pytest.mark.parametrize('bad', ['scope', 'finding', 'authority', 'unchanged'])
async def test_invalid_corrections_never_cross_review_boundary(tmp_path, bad):
    async def invalid(context, *_):
        result = await propose(context)
        if bad == 'scope': result['changes'] = {'scientific_identity': {'target': 'new'}}
        if bad == 'finding': result['addressed_findings'] = ['invented']
        if bad == 'authority': result['scientific_approval'] = True
        if bad == 'unchanged': result['changes'] = {'lag': 0}
        return result
    state = await episode(tmp_path, propose=invalid).run()
    assert state['status'] == 'blocked'
    assert state['tool_calls'] == 1


@pytest.mark.asyncio
async def test_binding_policy_and_state_integrity(tmp_path):
    engine = episode(tmp_path)
    await engine.run()
    with pytest.raises(EpisodeIntegrityError):
        await episode(tmp_path, binding={**BINDING, 'source_commit':'d'*40}).run()
    with pytest.raises(EpisodeIntegrityError):
        await episode(tmp_path, policy=MethodEpisodePolicy(allowed_method_fields=['lag'], max_repairs=3)).run()
    with engine.store.locked():
        with pytest.raises(EpisodeIntegrityError): await engine.run()


@pytest.mark.asyncio
async def test_authority_checked_between_stages_and_no_model_when_expired(tmp_path):
    calls = []
    def authority(_):
        calls.append(1)
        return len(calls) == 1
    state = await episode(tmp_path, authorized=authority).run()
    assert state['reason'] == 'authority' and state['model_calls'] == 0


@pytest.mark.asyncio
async def test_deadline_enforced_and_not_reset(tmp_path):
    async def slow(*_): await asyncio.sleep(2)
    engine = episode(tmp_path, diagnose=slow,
        policy=MethodEpisodePolicy(allowed_method_fields=['lag'], max_duration_seconds=1))
    state = await engine.run()
    assert state['reason'] == 'deadline_exhausted'
    assert (await engine.run(recovery_token='new'))['deadline'] == state['deadline']


@pytest.mark.asyncio
@pytest.mark.parametrize('field,value', [('max_model_calls', 0), ('max_repairs',0),
    ('max_tool_calls',1), ('max_work_units',1), ('max_context_bytes',1024)])
async def test_independent_budgets_and_context_do_not_reset(tmp_path, field, value):
    policy = MethodEpisodePolicy(allowed_method_fields=['lag'], **{field:value})
    engine = episode(tmp_path, policy=policy)
    state = await engine.run()
    assert state['status'] == 'deferred'
    assert await engine.run(recovery_token='new') == state


@pytest.mark.asyncio
async def test_diagnostic_evidence_and_work_are_not_trusted_blindly(tmp_path):
    async def invalid(proposal, *_):
        result = diagnosis(proposal)
        result['work_units'] = 10000000
        return result
    assert (await episode(tmp_path, diagnose=invalid).run())['status'] == 'blocked'


@pytest.mark.asyncio
@pytest.mark.parametrize('field,target', [('warmup',48), ('block_length',12), ('lag',1)])
async def test_materially_different_deterministic_repairs(tmp_path, field, target):
    async def native(proposal, *_):
        result = diagnosis(proposal)
        ready = proposal['method'].get(field) == target
        result['disposition'] = 'ready' if ready else 'repair'
        if ready: result['findings'] = []
        else:
            result['findings'][0].update(requirement_ref=field, message=f'Expected {target}',
                verification=f'Check {field} equals {target}')
        return result
    async def model(context, *_):
        result = await propose(context)
        result['changes'] = {field:target}
        return result
    state = await episode(tmp_path, diagnose=native, propose=model,
        policy=MethodEpisodePolicy(allowed_method_fields=[field])).run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['repairs'] == 1
