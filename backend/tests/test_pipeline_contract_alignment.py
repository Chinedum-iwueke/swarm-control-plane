"""Cross-boundary drift alarms, separate from scientific acceptance tests."""
import importlib
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / 'worker/src'))


@pytest.mark.parametrize('name', [
    'research_handoff', 'scientific_packet', 'scientific_definitions',
    'method_result_transport',
])
def test_lossless_wire_codecs_have_identical_producer_consumer_implementations(name):
    assert (ROOT / 'backend/app/contracts' / (name + '.py')).read_bytes() == (
        ROOT / 'worker/src/swarm_worker' / (name + '.py')).read_bytes()


@pytest.mark.parametrize('backend,worker,symbol', [
    ('app.schemas.method_task', 'swarm_worker.method_task', 'MethodTaskContract'),
    ('app.schemas.method_task', 'swarm_worker.method_episode', 'MethodEpisodePolicy'),
    ('app.schemas.proposal', 'swarm_worker.engineering_episode', 'EngineeringEpisodePolicy'),
    ('app.schemas.evaluator_routing', 'swarm_worker.strategy_review_contract', 'MethodStrategyReview'),
    ('app.schemas.evaluator_routing', 'swarm_worker.strategy_review_contract', 'MethodAdjudicationReview'),
    ('app.schemas.evaluator_routing', 'swarm_worker.strategy_review_contract', 'MethodEscalationReview'),
    ('app.schemas.method_verdict', 'swarm_worker.method_verdict_contract', 'MethodVerdict'),
    ('app.schemas.method_adjudication', 'swarm_worker.method_adjudication_contract', 'MethodAdjudication'),
    ('app.schemas.method_escalation_assessment', 'swarm_worker.method_escalation_assessment', 'MethodEscalationAssessment'),
])
def test_episode_and_review_schema_expectations_are_identical(backend, worker, symbol):
    producer = getattr(importlib.import_module(worker), symbol)
    consumer = getattr(importlib.import_module(backend), symbol)
    assert producer.model_json_schema() == consumer.model_json_schema()


def test_research_handoff_wire_ceiling_fits_completion_consumer():
    from swarm_worker.research_handoff import encode, decode
    from swarm_worker.models import WorkflowCompletionResult
    complete = {'qualification': {'full_definitions': 'complete scientific definition ' * 5000}}
    envelope = encode(complete)
    result = WorkflowCompletionResult(workflow='alpha-research', repository='bulletproof_bt',
        base_commit='a' * 40, task_attempt=1, total_duration_seconds=0,
        steps=[], success=True, downstream_handoff=envelope)
    assert decode(result.downstream_handoff) == complete


def test_publication_transport_is_negotiated_before_executor():
    # Keep runtime handshake coverage visible in the cross-loop audit suite.
    from app.api.routes.governance import artifact_transport_contract
    from swarm_worker.artifact_publication import check_transport_contract
    assert check_transport_contract(artifact_transport_contract(None))['inventory_truncation'] is False


def assert_scalar_bounds(producer, consumer):
    for key, value in consumer.items():
        if key in ('maxLength', 'maxItems', 'maximum', 'exclusiveMaximum'):
            assert key in producer and producer[key] <= value, (key, producer, value)
        elif key in ('minLength', 'minItems', 'minimum', 'exclusiveMinimum'):
            assert key in producer and producer[key] >= value, (key, producer, value)
        elif key == 'pattern':
            assert producer.get(key) == value


@pytest.mark.parametrize('stage', ['hypothesis', 'representation'])
def test_discovery_generation_never_advertises_looser_scalar_bounds_than_intake(stage):
    from swarm_worker.executors.alpha_discovery import _schema
    from app.schemas.alpha_discovery import AlphaPredictiveCandidate, AlphaRepresentationPlan
    model, field = ((AlphaPredictiveCandidate, 'candidates') if stage == 'hypothesis'
                    else (AlphaRepresentationPlan, 'representation_plans'))
    producer = _schema(stage)['properties'][field]['items']['properties']
    consumer = model.model_json_schema()['properties']
    for name, constraint in producer.items():
        assert name in consumer
        assert_scalar_bounds(constraint, consumer[name])


def test_representation_nested_bounds_and_conditional_decision_delivery():
    from swarm_worker.executors.alpha_discovery import _schema
    from app.schemas.alpha_discovery import AlphaRepresentationBasketMember, AlphaRepresentationTransformation
    schema = _schema('representation', context={'method_design_policy': {'require_choice_classification': True}})
    plan = schema['properties']['representation_plans']['items']
    assert 'design_decisions' in plan['required']
    basket = plan['properties']['basket_members']['items']['properties']
    for name, constraint in AlphaRepresentationBasketMember.model_json_schema()['properties'].items():
        assert_scalar_bounds(basket[name], constraint)
    transformation = plan['properties']['transformations']['items']
    for branch in transformation.get('anyOf', [transformation]):
        assert_scalar_bounds(branch['properties']['rationale'],
            AlphaRepresentationTransformation.model_json_schema()['properties']['rationale'])


def test_generation_knows_exact_candidate_budget_and_representation_identities():
    from swarm_worker.executors.alpha_discovery import _schema
    assert _schema('hypothesis', maximum_candidates=2)['properties']['candidates']['maxItems'] == 2
    schema = _schema('representation', maximum_candidates=2,
        context={'raw_candidates': [{'candidate_key': 'a'}, {'candidate_key': 'b'}]})
    plans = schema['properties']['representation_plans']
    assert plans['minItems'] == plans['maxItems'] == 2
    assert plans['items']['properties']['candidate_key']['enum'] == ['a', 'b']
    with pytest.raises(ValueError, match='candidate budget'):
        _schema('representation', maximum_candidates=1,
            context={'raw_candidates': [{'candidate_key': 'a'}, {'candidate_key': 'b'}]})
