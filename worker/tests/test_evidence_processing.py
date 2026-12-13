from copy import deepcopy
from pathlib import Path
import json

import pytest

from swarm_worker.evidence_processing import plan, pending_pages, digest, validate_state_progress
from swarm_worker.method_episode import MethodEpisodePolicy, MethodCapacityUnavailable
from test_method_episode import episode, propose, BINDING

BIND = {**BINDING, 'contract_digest': 'd' * 64}


def receipt(context):
    batch = context['_evidence_stage']
    return dict(action='evidence_processed', binding_digest=batch['binding_digest'],
        unit_digests=list(batch['units']), notes='Source-linked working observations; originals remain authoritative.',
        scientific_approval=False, execution_authority=False)


def catalog(size=200000):
    document = {'text':'x' * size}
    return {digest(document): document}


def policy(calls=8):
    return MethodEpisodePolicy(allowed_method_fields=['lag'], max_model_calls=calls,
        evidence_processing='staged', max_context_bytes=262144)


@pytest.mark.asyncio
async def test_deadline_only_counts_five_repairs_without_refilling_or_losing_receipts(tmp_path):
    from test_method_episode import diagnose
    opts = dict(max_model_calls=None, max_tool_calls=None, max_work_units=None,
                max_repairs=None, allowed_method_fields=['lag'], evidence_processing='staged',
                max_context_bytes=262144)
    with pytest.raises(ValueError):
        MethodEpisodePolicy(**opts)
    with pytest.raises(ValueError):
        MethodEpisodePolicy(**(opts | dict(deadline_only=True, max_repairs=2)))
    timed = MethodEpisodePolicy(**opts, deadline_only=True)
    lags = iter([2, 3, 4, 5, 1])
    async def author(context, *_):
        if '_evidence_stage' in context:
            return receipt(context)
        assert context['remaining_budget']['corrections'] is None
        return (await propose(context)) | dict(changes={'lag':next(lags)})
    engine = episode(tmp_path, binding=BIND, initial_evidence=catalog(), policy=timed,
                     propose=author, diagnose=diagnose)
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['repairs'] == 5 and state['tool_calls'] == 6 and state['reserved_work'] == 1500000
    validate_state_progress(state, dict(policy=timed.model_dump(), evidence_catalog=catalog()))


def test_mirrored_contract():
    root = Path(__file__).parents[2]
    assert (root/'worker/src/swarm_worker/evidence_processing.py').read_bytes() == (
        root/'backend/app/contracts/evidence_processing.py').read_bytes()


@pytest.mark.asyncio
@pytest.mark.parametrize('explicit_cleanup', [False, True])
async def test_recover_exact_interrupted_reading_once(tmp_path, explicit_cleanup):
    from swarm_worker.engineering_episode import EpisodeIntegrityError
    from swarm_worker.api_client import ConnectionError
    calls = []

    async def interrupted(context, operation, *_):
        calls.append(operation)
        base = tmp_path / 'attempt-1'
        out = base / 'artifacts' / ('method-' + operation)
        logs = base / 'logs' / ('method-' + operation)
        out.mkdir(parents=True)
        logs.mkdir(parents=True)
        packet = {k: context[k] for k in ('binding', 'proposal', 'findings', 'requirements')}
        packet['assigned_batch'] = context['_evidence_stage']
        (out / 'method-evidence-reading.prompt.txt').write_text(json.dumps(packet))
        result = json.dumps({k: receipt(context)[k] for k in ('unit_digests','notes')})
        (out / 'evidence-reading.json').write_text(result)
        (logs / 'method-evidence-reading.stdout.log').write_text(result)
        raise ConnectionError('lost heartbeat')

    e = episode(tmp_path, binding=BIND, initial_evidence=catalog(),
                policy=policy(), propose=interrupted)
    with pytest.raises(ConnectionError):
        await e.run()
    prior = e.store.load()
    out = next(tmp_path.rglob('evidence-reading.json'))
    original = out.read_bytes()
    out.write_text('{}')
    with pytest.raises(EpisodeIntegrityError, match='stdout'):
        e.recover_reading_checkpoint()
    assert e.store.load() == prior
    out.write_bytes(original)
    if explicit_cleanup:
        assert e.recover_reading_checkpoint()
        assert not e.recover_reading_checkpoint()
        state = e.store.load()
        assert state['model_calls'] == len(calls) == 1
        assert len(state['evidence_processing']['receipts']) == 1
        assert state['pending'] is None and state['status'] == 'interrupted'
        assert json.loads(next(tmp_path.rglob('interrupted-*.json')).read_text())['state'] == prior

    async def resume(context, operation, *_):
        assert operation not in calls
        calls.append(operation)
        if '_evidence_stage' in context:
            assert set(context['_evidence_stage']['units']).isdisjoint(json.loads(original)['unit_digests'])
            return receipt(context)
        return await propose(context)

    restarted = episode(tmp_path, binding=BIND, initial_evidence=catalog(), policy=policy(), propose=resume)
    result = await restarted.run()
    assert result['status'] == 'ready_for_independent_review'
    assert result['model_calls'] == len(calls)
    assert sum(bool(event.get('recovered_from_output')) for event in result['events']) == 1


@pytest.mark.asyncio
async def test_storage_successor_reuses_only_verified_original_readings(tmp_path, monkeypatch):
    from swarm_worker.evidence_processing import reading_carry
    from swarm_worker.method_episode import MethodEvidenceCapacity
    from test_method_episode import diagnosis
    source = catalog() | diagnosis({'method': {'lag': 0}, 'scientific_identity': {'target':'return'},
                                    'support_minima': {'observations':100}})['evidence']

    async def author(context, *_):
        return receipt(context) if '_evidence_stage' in context else await propose(context)

    engine = episode(tmp_path/'prior', binding=BIND, initial_evidence=source, policy=policy(), propose=author)
    original = engine._check_storage
    def fail_after_correction(state):
        if state['repairs']:
            raise MethodEvidenceCapacity('compact_result bytes=101 limit=100')
        original(state)
    monkeypatch.setattr(engine, '_check_storage', fail_after_correction)
    prior = await engine.run()
    assert prior['reason'] == 'evidence_capacity' and prior['repairs'] == 0
    assert prior['proposal'] == engine.initial and prior['stage'] == 'propose'
    assert prior['events'][-1]['boundary'].startswith('compact_result')
    carry = reading_carry(dict(state=prior, result_digest='a'*64))
    binding = dict(BIND, task_id='successor', mandate_digest='f'*64, contract_digest='2'*64)
    async def resume(context, *_):
        assert context['_evidence_read_complete']['notes'] == prior['evidence_processing']['receipts']
        return await propose(context)
    successor = episode(tmp_path/'new', binding=binding, initial_evidence=source,
        policy=policy(1), propose=resume, reading_carry=carry)
    state = await successor.run()
    assert state['status'] == 'ready_for_independent_review' and state['model_calls'] == 1
    assert not state['evidence_processing']['receipts']
    contract = dict(policy=policy(1).model_dump(), evidence_catalog=source, reading_carry=carry)
    validate_state_progress(state, contract)
    with pytest.raises(ValueError):
        validate_state_progress(state, dict(contract, reading_carry=None))
    stale = episode(tmp_path/'stale', binding=binding, initial_evidence=source | catalog(10),
        policy=policy(1), propose=resume, reading_carry=carry)
    rejected = await stale.run()
    assert rejected['model_calls'] == 0 and rejected['status'] == 'blocked'


def test_retention_measures_compacted_history_and_bounded_audit_separately():
    from swarm_worker.method_storage import check_storage
    source = {}
    for i in range(6):
        item = {'text':'x'*270000, 'index':i}
        envelope = {'evidence':{digest(item):item}, 'work_units':1}
        source.update({digest(item):item, digest(envelope):envelope})
    state = dict(binding={}, evidence=source)
    audit, compact = check_storage(state, source, 1)
    assert 3145728 < audit[1] < audit[2]
    assert compact[1] < compact[2]
    assert len(state['evidence']) == 12


@pytest.mark.asyncio
async def test_interrupted_review_reads_only_remaining_units(tmp_path):
    from swarm_worker.evidence_processing import REVIEW_DELTA, reading_units
    old = catalog(30000)
    report = catalog(180000)
    source = old | report
    key = next(iter(report))
    binding = BIND | dict(findings_digest=key)
    carry = dict(schema_version=REVIEW_DELTA, documents=list(old), parent_result='a'*64,
                 findings_digest=key, source_commit=binding['source_commit'])
    units = reading_units(plan(source, binding)[1], carry, binding)
    page = pending_pages(units, [], binding)[0]
    prior = receipt({'_evidence_stage':dict(units=page, binding_digest=digest(binding))})
    carry['interrupted'] = dict(binding=binding, receipts=[prior], checkpoint='f'*64)
    successor = binding | dict(task_id='new')
    async def author(context, *_):
        if '_evidence_stage' in context:
            assert not set(context['_evidence_stage']['units']).intersection(page)
            return receipt(context)
        assert context['_evidence_read_complete']['notes'][0] == prior
        return await propose(context)
    state = await episode(tmp_path, binding=successor, initial_evidence=source,
        policy=policy(2), propose=author, reading_carry=carry).run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['model_calls'] == 2
    validate_state_progress(state, dict(evidence_catalog=source, policy=policy(2).model_dump(), reading_carry=carry))


@pytest.mark.asyncio
async def test_review_delta_reads_new_evidence_without_charging_old_coverage(tmp_path):
    from swarm_worker.evidence_processing import REVIEW_DELTA
    original = catalog(400000)
    report = {'reviews':[{'violation':'first'}, {'violation':'second'}]}
    key = digest(report)
    carry = dict(schema_version=REVIEW_DELTA, documents=list(original), parent_result='a'*64,
        findings_digest=key, source_commit=BIND['source_commit'])
    source = original | {key:report}
    binding = BIND | dict(findings_digest=key)
    pages = []
    async def author(context, *_):
        if '_evidence_stage' in context:
            pages.extend(u['document_digest'] for u in context['_evidence_stage']['units'].values())
            return receipt(context)
        assert key in pages and not set(original).intersection(pages)
        return await propose(context)
    state = await episode(tmp_path, binding=binding, initial_evidence=source,
        policy=policy(2), propose=author, reading_carry=carry).run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['model_calls'] == 2 and state['repairs'] == 1
    contract = dict(evidence_catalog=source, policy=policy(2).model_dump(), reading_carry=carry)
    validate_state_progress(state, contract)
    with pytest.raises(ValueError, match='checkpoint'):
        validate_state_progress(state, contract | {'reading_carry':carry | {'parent_result':'c'*64}})
    with pytest.raises(ValueError, match='incomplete'):
        state['evidence_processing']['corrections'][0]['receipt_count'] = 0
        validate_state_progress(state, contract)


@pytest.mark.parametrize('character', ['x', '\u2026', '\U0001d6fc'])
def test_notes_use_schema_character_limit_not_utf8_bytes(character):
    from swarm_worker.evidence_processing import validate_receipt, NOTE_CHARS
    _, units = plan(catalog(10), BIND)
    value = dict(action='evidence_processed', binding_digest=digest(BIND),
        unit_digests=list(units), notes=character*NOTE_CHARS,
        scientific_approval=False, execution_authority=False)
    validate_receipt(value, units, BIND)
    value['notes'] += character
    with pytest.raises(ValueError, match='Invalid evidence processing receipt'):
        validate_receipt(value, units, BIND)


def test_dependency_graph_and_segments_retain_complete_source():
    leaf = {'definition': 'retain all obligations'}
    ref = digest(leaf)
    document = {'dependency': ref, 'text': 'x' * 80000}
    source = {digest(document): document, ref:leaf}
    manifest, units = plan(source, BIND)
    assert manifest['dependencies'][digest(document)] == [ref]
    for key, original in source.items():
        selected = [unit for unit in units.values() if unit['document_digest'] == key]
        assert json.loads(''.join(unit['content'] for unit in selected)) == original
    assert manifest['scientific_approval'] is False
    assert plan(dict(reversed(list(source.items()))), BIND) == (manifest, units)


@pytest.mark.asyncio
async def test_staged_reading_then_correction_is_durable_and_charged(tmp_path):
    contexts = []
    async def author(context, *_):
        contexts.append(deepcopy(context))
        return receipt(context) if '_evidence_stage' in context else await propose(context)
    engine = episode(tmp_path, binding=BIND, initial_evidence=catalog(), policy=policy(), propose=author)
    state = await engine.run()
    assert state['status'] == 'ready_for_independent_review'
    assert state['repairs'] == 1 and state['tool_calls'] == 2
    assert state['model_calls'] == len(state['evidence_processing']['receipts']) + 1
    assert '_evidence_read_complete' in contexts[-1]
    assert state['evidence_processing']['receipts']
    assert all(value.get('action') != 'evidence_processed' for value in state['evidence'].values())
    assert await engine.run() == state
    contract = {'policy':policy().model_dump(), 'evidence_catalog':catalog()}
    validate_state_progress(state, contract)
    for defect in ('coverage','charge','binding','proposal'):
        bad = deepcopy(state)
        if defect == 'coverage':
            bad['evidence_processing']['receipts'].pop()
        elif defect == 'charge':
            bad['model_calls'] = 0
        elif defect == 'binding':
            bad['evidence_processing']['binding']['source_commit'] = 'f' * 40
        else:
            bad['evidence_processing']['corrections'][-1]['proposal_digest'] = 'f' * 64
        with pytest.raises(ValueError):
            validate_state_progress(bad, contract)


@pytest.mark.asyncio
async def test_insufficient_budget_defers_before_paid_reading(tmp_path):
    async def forbidden(*_):
        raise AssertionError('Must reserve complete reading plus correction capacity')
    state = await episode(tmp_path, binding=BIND, initial_evidence=catalog(), policy=policy(2), propose=forbidden).run()
    assert state['reason'] == 'evidence_processing_budget_exhausted'
    assert state['model_calls'] == 0 and state['repairs'] == 0


@pytest.mark.asyncio
async def test_reading_requires_reserved_native_check_capacity(tmp_path):
    p = policy().model_copy(update={'max_tool_calls': 1})
    async def forbidden(*_):
        raise AssertionError('No tools remain to check a correction')
    state = await episode(tmp_path, binding=BIND, initial_evidence=catalog(1000), policy=p, propose=forbidden).run()
    assert state['reason'] == 'evidence_processing_budget_exhausted'
    assert state['model_calls'] == 0


@pytest.mark.asyncio
async def test_read_only_staged_investigation_needs_no_correction_reservation(tmp_path):
    p = policy().model_copy(update={'investigation_only': True, 'max_repairs': 0,
        'max_tool_calls': 1, 'investigation_tools': ['inspect_contract']})
    async def author(context, *_):
        if '_evidence_stage' in context:
            return receipt(context)
        assert context['remaining_budget']['corrections'] == 0
        assert not context['action_capacity']['correct_then_diagnose']
        return dict(action='escalate', disposition='infrastructure_repair', owner='platform-maintainer',
            recovery_condition='Independent assessment of retained evidence',
            evidence_refs=context['evidence_refs'][:1], rationale='Read-only diagnosis does not edit science')
    engine = episode(tmp_path, binding=BIND, initial_evidence=catalog(1000), policy=p,
        propose=author, investigation_catalog={'inspect_contract': {}}, investigate=lambda *_: None)
    state = await engine.run()
    assert state['reason'] == 'infrastructure_repair'
    assert state['repairs'] == 0 and state['tool_calls'] == 1
    assert state['model_calls'] == len(state['evidence_processing']['receipts']) + 1
    assert state['proposal'] == engine.initial
    assert await engine.run() == state


@pytest.mark.asyncio
async def test_unread_batch_cannot_return_a_correction(tmp_path):
    state = await episode(tmp_path, binding=BIND, initial_evidence=catalog(), policy=policy(), propose=propose).run()
    assert state['status'] == 'blocked' and state['repairs'] == 0
    assert state['proposal']['method']['lag'] == 0


@pytest.mark.asyncio
async def test_restart_reuses_completed_coverage_without_refunding_failed_call(tmp_path):
    seen = []
    failed = False
    async def author(context, *_):
        nonlocal failed
        if '_evidence_stage' in context:
            ids = list(context['_evidence_stage']['units'])
            if seen and not failed:
                failed = True
                raise MethodCapacityUnavailable('provider unavailable')
            seen.append(ids)
            return receipt(context)
        return await propose(context)
    kwargs = dict(binding=BIND, initial_evidence=catalog(), policy=policy(), propose=author)
    first = await episode(tmp_path, **kwargs).run()
    assert first['reason'] == 'capacity' and len(seen) == 1
    final = await episode(tmp_path, **kwargs).run(recovery_token='new-probe')
    assert final['status'] == 'ready_for_independent_review'
    assert len({key for batch in seen for key in batch}) == sum(map(len, seen))
    assert final['model_calls'] == len(final['evidence_processing']['receipts']) + 2


def test_new_dependency_adds_work_without_repeating_unchanged_units():
    source = catalog(20000)
    _, units = plan(source, BIND)
    pages = pending_pages(units, [], BIND)
    old = dict(action='evidence_processed',binding_digest=digest(BIND),unit_digests=list(pages[0]),
        notes='Retained working notes.',scientific_approval=False,execution_authority=False)
    addition = {'dependency':next(iter(source)), 'new_definition':'explicit new obligation'}
    manifest, updated = plan(source | {digest(addition):addition}, BIND)
    remaining = pending_pages(updated, [old], BIND)
    assert all(unit['document_digest'] == digest(addition) for page in remaining for unit in page.values())
    assert manifest['dependencies'][digest(addition)] == list(source)
