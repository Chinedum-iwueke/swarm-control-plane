from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.method_escalation_assessment import (
    ASSESSMENT_CHECKS, MethodEscalationAssessment, validate_escalation_assessment,
)
from app.services.graph import digest_document as digest


def test_worker_and_api_assessment_contracts_match():
    root = Path(__file__).resolve().parents[2]
    assert (root / 'backend/app/schemas/method_escalation_assessment.py').read_text() == (
        root / 'worker/src/swarm_worker/method_escalation_assessment.py').read_text()


def test_assessment_context_uses_existing_lossless_transport():
    from app.services.review_context import review_context, canonical
    packet, _ = fixture()
    document = {'full_evidence': 'x' * 110000}
    packet['evidence'] = {digest(document): document}
    context = {'subject': {'review_scope': 'method_escalation_assessment'},
               'qualification': {'artifact_bundle': {'method_escalation_packet': packet}}}
    before = deepcopy(context)
    transport = review_context(context)
    assert transport['schema_version'] == 'review-context-file-v1'
    assert transport['original_digest'] == digest(context)
    assert transport['packet_digest'] == digest(packet)
    assert transport['byte_count'] == len(canonical(context).encode())
    assert set(transport['requirements']) == ASSESSMENT_CHECKS
    assert context == before
    packet['evidence'][digest(document)] = {'modified': True, 'full_evidence': 'x'*110000}
    with pytest.raises(ValueError, match='digest mismatch'):
        review_context(context)


def test_packet_builder_preserves_source_and_retained_review_evidence(monkeypatch):
    from app.services import method_escalation_assessment as service
    original = {'schema_version': 'retained-review', 'finding': 'Unresolved defect'}
    observation = {'schema_version': 'search-result', 'hits': []}
    earlier = {'schema_version': 'infrastructure-boundary-inspection-v1', 'status': 'capacity_blocked'}
    contract = {'base_ref': 'a'*40, 'policy': {'max_model_calls': 4},
                'mandate_id': str(uuid4()), 'mandate_digest': 'c'*64, 'valid_until': '2026-12-02T20:00:00Z',
                'requirements': {'target': 'Frozen target'}, 'dependencies': {'review': digest(original)},
                'evidence_catalog': {digest(original): original}}
    state = dict(status='deferred', proposal={'method': 'unchanged'},
        escalation={'action': 'escalate', 'evidence_refs': [digest(observation)]},
        findings=[{'evidence_digest': digest(original)}],
        evidence={digest(original): original, digest(observation): observation, digest(earlier): earlier},
        observations=[{'evidence_refs': [digest(earlier)]}],
        model_calls=1, tool_calls=1, repairs=0, reserved_work=250000)
    result = {'state': state, 'result_digest': 'b'*64}
    task = SimpleNamespace(id='fixture', input_contract=contract)
    calls = []
    def verify(source):
        assert source is task
        calls.append(source)
        return result
    monkeypatch.setattr(service, 'verified_method_result', verify)
    before = deepcopy((contract, result))
    packet = service.build_assessment_packet(task)
    assert len(calls) == 1
    assert packet['evidence'][digest(original)] == original
    assert packet['evidence'][digest(observation)] == observation
    assert packet['evidence'][digest(earlier)] == earlier
    assert packet['accounting']['reserved_work'] == 250000
    assert packet['source_commit'] == 'a'*40
    assert packet['requirements'] == contract['requirements']
    assert packet['dependencies'] == contract['dependencies']
    assert (contract, result) == before
    assert packet['execution_authority'] is packet['scientific_approval'] is False
    state['status'] = 'ready_for_independent_review'
    with pytest.raises(ValueError, match='terminal author escalation'):
        service.build_assessment_packet(task)


def test_packet_builder_never_bypasses_result_custody_failure(monkeypatch):
    from app.services import method_escalation_assessment as service
    def invalid(_):
        raise ValueError('Method result custody mismatch')
    monkeypatch.setattr(service, 'verified_method_result', invalid)
    with pytest.raises(ValueError, match='custody'):
        service.build_assessment_packet(object())


def fixture():
    document = {'source': 'synthetic fixture', 'remaining_calls': 3}
    reference = digest(document)
    packet = dict(schema_version='method-escalation-assessment-packet-v1',
        task_id='fixture', result_digest='a'*64, source_commit='b'*40,
        proposal={'frozen_requirement': 40}, escalation={'action': 'escalate'},
        requirements={'target': 'Frozen target'}, dependencies={'source': reference},
        findings=[], policy={'max_model_calls': 4}, accounting={'model_calls': 1},
        evidence={reference: document}, scientific_approval=False, execution_authority=False)
    assessment = dict(packet_digest=digest(packet), escalation_digest=digest(packet['escalation']),
        decision='confirm_deferral', check_evidence={check: [reference] for check in ASSESSMENT_CHECKS},
        rationale='The retained claim needs independent scientific assessment.',
        recommended_next_action='Retain the closed episode without implying scientific approval.')
    return packet, assessment


def test_independent_route_is_opt_in_idempotent_and_advisory(monkeypatch):
    from app.services import method_escalation_assessment as service
    from app.services import alpha_method_tasks, alpha_campaign, evaluator_routing
    from app.schemas.evaluator_routing import MethodEscalationReview
    packet, assessment = fixture()
    task = SimpleNamespace(id=uuid4(), input_contract={'candidate_id': str(uuid4())},
        approval_policy={'campaign_digest': 'c'*64})
    campaign = SimpleNamespace(id=uuid4(), specification={}, campaign_digest='c'*64)
    authority = MagicMock()
    monkeypatch.setattr(alpha_method_tasks, 'require_current_method_authority', authority)
    assert service.assess_escalation(None, campaign, task) is None
    authority.assert_not_called()
    campaign.specification['method_escalation_policy'] = 'independent_once'
    producer = dict(agent_id=str(uuid4()), machine='vm1-developer', provider='codex',
        model_family='fixture', runtime='fixture', context_group=str(uuid4()), package_digest='a'*64)
    monkeypatch.setattr(service, 'build_assessment_packet', lambda _: packet)
    monkeypatch.setattr(evaluator_routing, 'task_producer_identity', lambda *_: producer)
    route = SimpleNamespace(id=uuid4(), status='assigned', blocked_reason={})
    create = MagicMock(return_value=route)
    monkeypatch.setattr(evaluator_routing, 'create_route', create)
    validate = MagicMock(return_value=None)
    monkeypatch.setattr(evaluator_routing, 'validated_alpha_strategy_reviews', validate)
    monkeypatch.setattr(alpha_campaign, '_materialize_strategy_review_tasks', lambda *_: None)
    events = []
    monkeypatch.setattr(alpha_campaign, '_append_event', lambda *args: events.append(args[-1]))
    db = MagicMock()
    db.scalar.return_value = None
    db.scalars.return_value.all.return_value = []
    assert service.assess_escalation(db, campaign, task) == {'pending': True}
    assert campaign.next_action == 'await_independent_method_escalation_assessment'
    payload = create.call_args.args[1]
    assert payload.required_review_kinds == ['method_escalation_assessment']
    assert str(payload.producer.agent_id) == producer['agent_id']
    assert events[0]['subject']['producer_agent_ids'] == [producer['agent_id']]
    db.scalar.return_value = SimpleNamespace(payload=events[0])
    db.get.return_value = route
    assert service.assess_escalation(db, campaign, task) == {'pending': True}
    create.assert_called_once()
    assert len(events) == 1
    assessment['decision'] = 'repair_path_identified'
    review = MethodEscalationReview(subject_digest=digest(events[0]['subject']),
        rationale='Independent assessment identifies a bounded repair path.', checks=sorted(ASSESSMENT_CHECKS),
        method_escalation_assessment=assessment)
    validate.return_value = [review]
    monkeypatch.setattr(alpha_method_tasks, 'current_review_identities', lambda *_, **__: [{'agent_id': str(uuid4())}])
    result = service.assess_escalation(db, campaign, task)
    assert result['review']['verdict'] == 'reject'
    assert result['execution_authority'] is result['scientific_approval'] is False
    create.assert_called_once()
    packet['policy']['max_model_calls'] = 5
    with pytest.raises(ValueError, match='Published escalation assessment changed'):
        service.assess_escalation(db, campaign, task)


def test_expired_assessment_authority_cannot_create_route(monkeypatch):
    from app.services import method_escalation_assessment as service, alpha_method_tasks
    def expired(*_):
        raise ValueError('authority expired')
    monkeypatch.setattr(alpha_method_tasks, 'require_current_method_authority', expired)
    prepare = MagicMock()
    monkeypatch.setattr(service, 'build_assessment_packet', prepare)
    with pytest.raises(ValueError, match='authority expired'):
        service.assess_escalation(MagicMock(), SimpleNamespace(id=uuid4(), campaign_digest='c'*64,
            specification={'method_escalation_policy': 'independent_once'}),
            SimpleNamespace(input_contract={'candidate_id': str(uuid4())},
                approval_policy={'campaign_digest': 'c'*64}))
    prepare.assert_not_called()


@pytest.mark.parametrize('status', ['failed', 'cancelled', 'succeeded'])
def test_terminal_review_without_valid_receipt_is_not_an_indefinite_wait(monkeypatch, status):
    from app.services import method_escalation_assessment as service
    from app.services import alpha_campaign, evaluator_routing
    packet, _ = fixture()
    campaign = SimpleNamespace(id=uuid4(), campaign_digest='c'*64, status='running',
        specification={'method_escalation_policy': 'independent_once'})
    task = SimpleNamespace(id=uuid4(), input_contract={'candidate_id': str(uuid4())})
    producer = dict(agent_id=str(uuid4()), machine='vm1-developer', provider='codex',
        model_family='fixture', runtime='fixture', context_group=str(uuid4()), package_digest='a'*64)
    route = SimpleNamespace(id=uuid4(), status='assigned', blocked_reason={})
    reviewer = SimpleNamespace(id=uuid4(), status=status, failure={'reason': 'synthetic transport failure'})
    monkeypatch.setattr(service, 'require_assessment_authority', lambda *_: packet)
    monkeypatch.setattr(evaluator_routing, 'task_producer_identity', lambda *_: producer)
    monkeypatch.setattr(evaluator_routing, 'create_route', lambda *_: route)
    monkeypatch.setattr(evaluator_routing, 'validated_alpha_strategy_reviews', lambda *_, **__: None)
    monkeypatch.setattr(alpha_campaign, '_materialize_strategy_review_tasks', lambda *_: None)
    events = []
    monkeypatch.setattr(alpha_campaign, '_append_event', lambda *args: events.append((args[2], args[-1])))
    db = MagicMock()
    db.scalar.return_value = None
    db.scalars.return_value.all.return_value = [reviewer]
    assert service.assess_escalation(db, campaign, task) == {'pending': True}
    assert campaign.status == 'needs_attention'
    assert campaign.next_action == 'repair_method_escalation_assessment'
    detail = campaign.terminal_reason['detail']
    assert detail['source_task_id'] == str(task.id)
    assert detail['terminal_tasks'][0]['failure_digest'] == digest(reviewer.failure)
    assert detail['execution_authority'] is detail['scientific_approval'] is False
    assert events[-1] == ('method_escalation_assessment_blocked', detail)
    assert 'review' not in detail


def test_assessment_review_parsers_match_and_reject_approval(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'worker/src'))
    from swarm_worker.strategy_review_contract import MethodEscalationReview as WorkerReview
    from app.schemas.evaluator_routing import parse_strategy_review, EvaluatorAssignmentComplete
    _, raw = fixture()
    value = dict(subject_digest='d'*64, rationale='Advisory independent escalation assessment.',
        checks=sorted(ASSESSMENT_CHECKS), method_escalation_assessment=raw)
    parsed = parse_strategy_review(value)
    assert parsed.model_dump(mode='json') == WorkerReview.model_validate(value).model_dump(mode='json')
    completion = EvaluatorAssignmentComplete(evaluator_agent_id=uuid4(), review_id='fixture',
        review_digest=digest(parsed.model_dump(mode='json')), alpha_strategy_review=parsed)
    assert completion.alpha_strategy_review.verdict == 'reject'
    value['verdict'] = 'approve'
    for parse in (parse_strategy_review, WorkerReview.model_validate):
        with pytest.raises(ValueError):
            parse(value)


@pytest.mark.parametrize('fault', [None, 'expired', 'not_activated', 'source', 'mandate',
                                 'packet', 'result', 'task', 'closed_campaign'])
def test_historical_assessment_has_new_exact_authority_without_reopening_parent(monkeypatch, fault):
    from fastapi import HTTPException
    from app.services import method_escalation_assessment as service
    packet, _ = fixture()
    now = datetime.now(timezone.utc)
    candidate_id = str(uuid4())
    task = SimpleNamespace(id=uuid4(), status='succeeded',
        input_contract={'candidate_id': candidate_id, 'base_ref': packet['source_commit']},
        approval_policy={'campaign_digest': 'old-expired-campaign'})
    request = dict(task_id=str(task.id), result_digest=packet['result_digest'],
        packet_digest=digest(packet), valid_until=(now+timedelta(minutes=30)).isoformat())
    campaign = SimpleNamespace(id=uuid4(), status='running', activated_at=now,
        budget={'max_duration_seconds': 3600}, specification={
            'method_escalation_policy': 'independent_once',
            'method_escalation_assessment_requests': {candidate_id: request},
            'bulletproof_source_commit': packet['source_commit'],
            'research_mandate_id': str(uuid4()), 'research_mandate_digest': 'f'*64})
    mandate = SimpleNamespace(status='active', mandate_digest='f'*64,
        valid_from=now-timedelta(minutes=1), valid_until=now+timedelta(hours=1),
        specification={'bulletproof_source_commit': packet['source_commit']})
    if fault == 'expired':
        request['valid_until'] = (now-timedelta(seconds=1)).isoformat()
    elif fault == 'not_activated':
        campaign.activated_at = None
    elif fault == 'source':
        campaign.specification['bulletproof_source_commit'] = 'c'*40
    elif fault == 'mandate':
        mandate.status = 'revoked'
    elif fault in {'packet', 'result'}:
        request[f'{fault}_digest'] = 'e'*64
    elif fault == 'task':
        request['task_id'] = str(uuid4())
    elif fault == 'closed_campaign':
        campaign.status = 'completed_no_candidate'
    before = deepcopy(task.__dict__)
    monkeypatch.setattr(service, 'build_assessment_packet', lambda _: packet)
    db = MagicMock()
    db.get.return_value = mandate
    if fault:
        with pytest.raises(HTTPException):
            service.require_assessment_authority(db, campaign, task)
    else:
        assert service.require_assessment_authority(db, campaign, task) == packet
    assert task.__dict__ == before


def test_historical_assessment_dispatch_does_not_create_an_author_task(monkeypatch):
    from app.services import alpha_campaign, method_escalation_assessment
    candidate_id = str(uuid4())
    campaign = SimpleNamespace(hypothesis_count=0, specification={
        'research_queue': [{'source_candidate_id': candidate_id}],
        'method_escalation_assessment_requests': {candidate_id: {'task_id': str(uuid4())}}})
    dispatch = MagicMock(return_value=None)
    monkeypatch.setattr(method_escalation_assessment, 'advance_assessment_request', dispatch)
    create = MagicMock(side_effect=AssertionError('Historical assessment must not rerun drafting'))
    monkeypatch.setattr(alpha_campaign, '_create_stage_task', create)
    db = MagicMock()
    assert alpha_campaign._advance_governed_pipeline_ready(db, campaign) is None
    dispatch.assert_called_once_with(db, campaign, candidate_id)
    create.assert_not_called()
    db.scalar.assert_not_called()


@pytest.mark.parametrize('decision', ['confirm_deferral', 'repair_path_identified', 'insufficient_evidence'])
def test_all_decisions_remain_non_authorizing_and_preserve_packet(decision):
    packet, raw = fixture()
    before = deepcopy(packet)
    raw['decision'] = decision
    result = MethodEscalationAssessment.model_validate(raw)
    validate_escalation_assessment(result, packet, digest)
    assert result.execution_authority is result.scientific_approval is False
    assert packet == before


@pytest.mark.parametrize('field,value', [
    ('scientific_approval', True), ('execution_authority', True),
    ('decision', 'approve'), ('restart', True),
])
def test_assessment_cannot_grant_authority(field, value):
    _, raw = fixture()
    raw[field] = value
    with pytest.raises(ValidationError):
        MethodEscalationAssessment.model_validate(raw)


@pytest.mark.parametrize('mutation', ['packet', 'claim', 'missing_check', 'unknown_evidence',
                                     'duplicate_evidence', 'empty_evidence', 'corrupt_evidence', 'authority'])
def test_assessment_rejects_changed_bindings_and_incomplete_evidence(mutation):
    packet, raw = fixture()
    if mutation == 'packet':
        packet['policy']['max_model_calls'] = 5
    elif mutation == 'claim':
        raw['escalation_digest'] = 'f'*64
    elif mutation == 'missing_check':
        raw['check_evidence'].pop('remaining_capacity')
    elif mutation == 'unknown_evidence':
        raw['check_evidence']['scientific_support'] = ['f'*64]
    elif mutation == 'duplicate_evidence':
        raw['check_evidence']['scientific_support'] *= 2
    elif mutation == 'empty_evidence':
        raw['check_evidence']['scientific_support'] = []
    elif mutation == 'corrupt_evidence':
        next(iter(packet['evidence'].values()))['remaining_calls'] = 99
        raw['packet_digest'] = digest(packet)
    else:
        packet['execution_authority'] = True
        raw['packet_digest'] = digest(packet)
    with pytest.raises(ValueError):
        validate_escalation_assessment(MethodEscalationAssessment.model_validate(raw), packet, digest)
