import json
from types import SimpleNamespace
from uuid import UUID

import pytest

from test_alpha_strategy_review_executor import contract
from swarm_worker.executors.alpha_strategy_review import AlphaStrategyReviewExecutor
from swarm_worker.method_escalation_assessment import ASSESSMENT_CHECKS
from swarm_worker.strategy_review_contract import AlphaStrategyReviewContract, review_digest as digest


def assessment_contract(*, large=False):
    raw = contract()
    evidence = {'kind': 'synthetic retained evidence', 'remaining_calls': 3}
    if large:
        evidence['retained_text'] = 'x'*110000
    packet = dict(schema_version='method-escalation-assessment-packet-v1',
        task_id='fixture', result_digest='a'*64, source_commit=raw['base_ref'],
        proposal={'scientific_identity': {}, 'support_minima': {'frozen_requirement': 40},
                  'method': {'estimator': 'Current bootstrap estimator, not historical HAC.'}},
        escalation={'action': 'escalate'},
        requirements={'target': 'Frozen target'}, dependencies={'source': digest(evidence)},
        findings=[], policy={'max_model_calls': 4}, accounting={'model_calls': 1},
        evidence={digest(evidence): evidence}, scientific_approval=False, execution_authority=False)
    bundle = {'method_escalation_packet': packet}
    raw['review_kind'] = 'method_escalation_assessment'
    raw['qualification']['card'] = packet['proposal']
    raw['qualification']['artifact_bundle'] = bundle
    raw['subject'].update(review_scope='method_escalation_assessment', artifact_bundle_digest=digest(bundle),
                          card_digest=digest(packet['proposal']), packet_digest=digest(packet))
    raw['subject_digest'] = digest(raw['subject'])
    return raw, packet


@pytest.mark.parametrize('change', ['kind', 'scope', 'self'])
def test_assessment_contract_rejects_wrong_lane_or_self_review(change):
    raw, _ = assessment_contract()
    if change == 'kind':
        raw['review_kind'] = 'strategy_spec'
    elif change == 'scope':
        raw['subject']['review_scope'] = 'method_design'
        raw['subject_digest'] = digest(raw['subject'])
    else:
        raw['evaluator_agent_id'] = raw['subject']['producer_agent_ids'][0]
    with pytest.raises(ValueError):
        AlphaStrategyReviewContract.model_validate(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize('large', [False, True])
@pytest.mark.parametrize('decision', ['confirm_deferral', 'repair_path_identified', 'insufficient_evidence'])
@pytest.mark.parametrize('fault', [None, 'unknown_evidence', 'approval'])
async def test_assessor_is_read_only_and_never_accepts_science(tmp_path, monkeypatch, decision, fault, large):
    monkeypatch.delenv('SWARM_AGENT_TOKEN', raising=False)
    raw, packet = assessment_contract(large=large)
    for name in ('artifacts', 'logs', 'repository'):
        (tmp_path/name).mkdir()
    workspace = SimpleNamespace(artifacts=tmp_path/'artifacts', logs=tmp_path/'logs',
        repository=tmp_path/'repository', plan=SimpleNamespace(resolved_base_commit=raw['base_ref'],
            repository=raw['repository'], task_id='review-fixture', attempt_number=1))
    calls = []

    class Runner:
        async def start(self, args, **kwargs):
            calls.append(args)
            assert '--ephemeral' in args and 'read-only' in args
            prompt = kwargs['stdin'].read().decode()
            assert 'An author claim is not an independently established finding' in prompt
            assert 'Do not weaken frozen requirements' in prompt
            assert 'qualification.artifact_bundle.method_escalation_packet.proposal' in prompt
            assert 'Current bootstrap estimator, not historical HAC.' in prompt
            assert digest(packet['proposal']) in prompt
            assert 'restoration alone cannot earn acceptance' in prompt
            assert 'Inspect the pinned native implementation' not in prompt
            schema = json.loads((workspace.artifacts/'strategy-review-schema.json').read_text())
            def assert_strict(node):
                if isinstance(node, dict):
                    if node.get('type') == 'object' and 'properties' in node:
                        assert set(node['required']) == set(node['properties'])
                        assert node['additionalProperties'] is False
                    for child in node.values():
                        assert_strict(child)
                elif isinstance(node, list):
                    for child in node:
                        assert_strict(child)
            assert_strict(schema)
            properties = schema['$defs']['MethodEscalationAssessment']['properties']
            assert properties['packet_digest']['enum'] == [digest(packet)]
            assert set(properties['check_evidence']['required']) == ASSESSMENT_CHECKS
            assert properties['check_evidence']['additionalProperties'] is False
            assert 'minProperties' not in json.dumps(schema)
            refs = list(packet['evidence']) if fault != 'unknown_evidence' else ['f'*64]
            output = dict(subject_digest=raw['subject_digest'], verdict='approve' if fault == 'approval' else 'reject',
                rationale='Independent assessment only; no scientific approval.', checks=sorted(ASSESSMENT_CHECKS),
                blockers=[], method_escalation_assessment=dict(
                    packet_digest=digest(packet), escalation_digest=digest(packet['escalation']),
                    decision=decision, check_evidence={key: refs for key in ASSESSMENT_CHECKS},
                    rationale='The retained evidence supports this advisory assessment.',
                    recommended_next_action='Retain history and seek appropriately bounded authority.'))
            if large:
                retained = json.loads((workspace.artifacts/'review-evidence.json').read_text())
                assert retained['qualification']['artifact_bundle']['method_escalation_packet'] == packet
                assert 'evidence_coverage' in schema['properties']
                output['evidence_coverage'] = {key: list(packet['evidence']) for key in ASSESSMENT_CHECKS}
            (workspace.artifacts/'strategy-review.json').write_text(json.dumps(output))
            return SimpleNamespace(process=SimpleNamespace(returncode=0))

    executor = AlphaStrategyReviewExecutor(codex_home=tmp_path, codex_model='fixture',
        heartbeat_interval_seconds=1, process_runner=Runner(), effective_uid=lambda:1000)
    async def heartbeat(_):
        pass
    async def run():
        return await executor.execute(task=SimpleNamespace(input_contract=raw,
            assigned_agent_id=UUID(raw['evaluator_agent_id']), attempt_count=1),
            workflow=SimpleNamespace(name=raw['workflow'], steps=[], timeout_seconds=60),
            workspace=workspace, heartbeat=heartbeat)
    if fault:
        with pytest.raises(ValueError):
            await run()
    else:
        result = await run()
        assert result.success
        review = result.summary['alpha_strategy_review']
        assert review['verdict'] == 'reject'
        assert review['method_escalation_assessment']['decision'] == decision
        assert review['method_escalation_assessment']['execution_authority'] is False
    assert len(calls) == 1
