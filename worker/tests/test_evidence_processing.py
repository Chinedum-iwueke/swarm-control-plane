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


def test_mirrored_contract():
    root = Path(__file__).parents[2]
    assert (root/'worker/src/swarm_worker/evidence_processing.py').read_bytes() == (
        root/'backend/app/contracts/evidence_processing.py').read_bytes()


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
