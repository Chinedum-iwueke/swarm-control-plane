from pathlib import Path
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.schemas.proposal import ProposalEngineeringMissionContract
from app.services.alpha_method_engineering import bound_engineering_contract, verified_plan_evidence
from app.services.graph import digest_document as digest


@pytest.mark.parametrize('defect', [None, 'control', 'minima', 'smoke', 'scientific', 'stale'])
def test_handoff_rebinds_only_current_authorized_definition(monkeypatch, defect):
    from app.contracts import requirements_repair as repair
    from app.contracts.engineering_evidence import encode_engineering_evidence, decode_engineering_evidence
    from app.services.alpha_method_engineering import _rebind_plan
    template, packet, *_ = fixture()
    previous = next(iter(packet['evidence'].values()))
    proposal = dict(method=dict(estimator='original', control='fixed'), support_minima=100)
    baseline = dict(proposal=proposal, policy=dict(allowed_method_fields=['estimator']),
                    evidence_catalog=deepcopy(packet['evidence']), dependencies={})
    packet['proposal'] = deepcopy(proposal)
    packet['proposal']['method']['estimator'] = 'clarified'
    inputs = dict(discovery_candidate=dict(question='unchanged', scientific_specification='clarified'))
    current = dict(deepcopy(previous), input_digest=digest(inputs))
    if defect in ('scientific', 'smoke'):
        current['validation_plans'][defect]['partitions']['test']['start'] = '2025-01-02'
    if defect == 'control':
        packet['proposal']['method']['control'] = 'other'
    if defect == 'minima':
        packet['proposal']['support_minima'] = 99
    receipt = dict(schema_version='native-diagnostic-receipt-v1', result=current,
                   subject_digest=digest(proposal if defect == 'stale' else packet['proposal']))
    packet['evidence'].update({digest(current):current, digest(receipt):receipt})
    monkeypatch.setattr(repair, 'diagnostic_payload', lambda *args:(inputs, {'clock':'bound'}))
    monkeypatch.setattr(repair, 'verify_ready', lambda report,*args:report)
    template = template.model_copy(update={'evidence_context':encode_engineering_evidence({'frozen':True})})
    request = SimpleNamespace(contract=template, plan_evidence_digest=digest(previous))
    task = SimpleNamespace(id=uuid4())
    if defect:
        with pytest.raises(ValueError):
            _rebind_plan(request,packet,task,baseline)
        return
    updated = _rebind_plan(request,packet,task,baseline)
    assert updated.feasibility_task_id == task.id and updated.plan_evidence_digest == digest(current)
    assert decode_engineering_evidence(updated.contract.evidence_context)['discovery_candidate'] == inputs['discovery_candidate']
    assert decode_engineering_evidence(template.evidence_context) == {'frozen':True}


def fixture():
    source = 'a'*40
    template = ProposalEngineeringMissionContract(repository='bulletproof_bt', workflow='engineering-mission',
        base_ref=source, milestone_id='AEP-007', work_item_id='example',
        objective='Implement the exact reviewed signal specification.',
        allowed_paths=['src/bt/strategy'], acceptance_criteria=['Exact signal'],
        stop_conditions=['No authority expansion'], max_files_changed=2, max_diff_lines=100,
        max_duration_seconds=600, engineering_episode={'focused_tests': ['tests/test_example.py']})
    plans = {}
    for mode in ('smoke', 'scientific'):
        plan = dict(schema_version='requirements-aware-validation-plan-v1', mode=mode, source_commit=source,
                    status='ready', reasons=[], partitions={'test': {'start': '2025-01-01', 'end': '2025-02-01'}},
                    execution_authority=False)
        plans[mode] = plan | {'plan_digest': digest(plan)}
    report = {'validation_plans': plans}
    packet = dict(source_commit=source, requirements={'target': 'exact'},
                  evidence={digest(report): report}, proposal={'method': {'estimand': 'exact'}})
    identities = {kind: dict(agent_id=kind, profile_digest='b'*64, context_group=kind)
                  for kind in ('strategy_spec', 'causality_leakage')}
    reviews = {kind: dict(identity=identity, verdict=dict(packet_digest=digest(packet), verdict='accept',
                  checks=['target'], findings=[], rationale='Synthetic fixture only.'))
               for kind, identity in identities.items()}
    producers = [dict(agent_id='producer', profile_digest='c'*64, context_group='producer')]
    return template, packet, identities, reviews, producers, digest(report)


def test_backend_handoff_passes_exact_worker_verifier_without_rewriting_template(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2]/'worker/src'))
    from swarm_worker.policy import EngineeringMissionContract
    from swarm_worker.accepted_method_handoff import verify_handoff
    template, packet, identities, reviews, producers, plan_digest = fixture()
    original = deepcopy(template.model_dump(mode='json'))
    bound = bound_engineering_contract(template, packet=packet, reviews=reviews, identities=identities,
        producers=producers, registration_receipt={'route_id': 'synthetic-only'},
        plan_evidence_digest=plan_digest)
    worker = EngineeringMissionContract.model_validate(bound.model_dump(mode='json'))
    assert verify_handoff(worker, template.base_ref)['execution_authority'] is False
    assert template.model_dump(mode='json') == original
    with pytest.raises(ValueError, match='rebind'):
        bound_engineering_contract(bound, packet=packet, reviews=reviews, identities=identities,
            producers=producers, registration_receipt={'route_id': 'synthetic-only'},
            plan_evidence_digest=plan_digest)


@pytest.mark.parametrize('state', ['queued', 'failed', 'cancelled'])
def test_native_plan_custody_cannot_use_unfinished_tasks(state):
    template, packet, *_ = fixture()
    request = SimpleNamespace(feasibility_task_id=uuid4(), contract=template)
    db = MagicMock()
    db.get.return_value = SimpleNamespace(status=state)
    with pytest.raises(ValueError, match='successful native planning'):
        verified_plan_evidence(db, request, packet, SimpleNamespace())


@pytest.mark.parametrize('defect', [None, 'proposal', 'candidate', 'receipt', 'unreviewed_plan',
    'missing_smoke', 'missing_scientific', 'extra_mode', 'wrong_source'])
def test_engineering_consumes_verified_method_native_plan(monkeypatch, defect):
    from app.services import alpha_method_tasks, alpha_data_prerequisites
    from app.contracts import requirements_repair
    from app.contracts.engineering_evidence import encode_engineering_evidence
    template, packet, _, _, _, _ = fixture()
    candidate_id = str(uuid4())
    inputs = dict(discovery_candidate={'question': 'accepted corrected question'},
        dataset_bindings=[{'catalog_id': 'fixture'}], representation_plan={}, window={})
    report = next(iter(packet['evidence'].values()))
    if defect == 'missing_smoke': report['validation_plans'].pop('smoke')
    elif defect == 'missing_scientific': report['validation_plans'].pop('scientific')
    elif defect == 'extra_mode': report['validation_plans']['other'] = deepcopy(report['validation_plans']['smoke'])
    elif defect == 'wrong_source': report['validation_plans']['smoke']['source_commit'] = 'f'*40
    plan_key = digest(report)
    receipt = dict(schema_version='native-diagnostic-receipt-v1',
        subject_digest=digest(packet['proposal']), result=report | {'input_digest': digest(inputs), 'status': 'ready'})
    report = receipt['result']
    plan_key = digest(report)
    packet['evidence'] = {plan_key: report}
    prior_packet = deepcopy(packet)
    prior_packet['evidence'] = {digest(receipt): receipt}
    contract = dict(candidate_id=candidate_id, candidate_digest='d'*64, base_ref=template.base_ref,
        diagnostic='requirements_feasibility_v1', evidence_catalog={}, dependencies={})
    planning = SimpleNamespace(status='succeeded', task_type='alpha_method_design', input_contract=deepcopy(contract))
    current = SimpleNamespace(input_contract=contract)
    candidate = SimpleNamespace(candidate_digest='d'*64, document={'historical_science': 'immutable'})
    db = MagicMock()
    db.get.side_effect = [planning, candidate]
    monkeypatch.setattr(alpha_method_tasks, 'verified_method_result', lambda _: dict(
        state={'status': 'ready_for_independent_review'}, review_packet=prior_packet))
    monkeypatch.setattr(requirements_repair, 'diagnostic_payload', lambda *args: (inputs, {}))
    monkeypatch.setattr(requirements_repair, 'verify_ready', lambda report, *args: report)
    data_gate = MagicMock()
    monkeypatch.setattr(alpha_data_prerequisites, 'require_data_prerequisites', data_gate)
    template = template.model_copy(update={'evidence_context': encode_engineering_evidence(inputs)})
    request = SimpleNamespace(feasibility_task_id=uuid4(), plan_evidence_digest=plan_key, contract=template)
    if defect == 'proposal': prior_packet['proposal'] = {'method': {'estimand': 'different'}}
    elif defect == 'candidate': planning.input_contract['candidate_digest'] = 'e'*64
    elif defect == 'receipt': prior_packet['evidence'] = {}
    elif defect == 'unreviewed_plan': packet['evidence'] = {}
    if defect:
        with pytest.raises(ValueError): verified_plan_evidence(db, request, packet, current)
        data_gate.assert_not_called()
    else:
        assert verified_plan_evidence(db, request, packet, current) == report
        data_gate.assert_called_once_with(db, packet, 'd'*64, inputs['dataset_bindings'])


def test_scheduler_materializes_once_and_retains_engineering_approval(monkeypatch):
    from app.services import alpha_method_engineering as module, alpha_method_tasks, evaluator_routing
    from app.schemas.alpha_campaign import MethodEngineeringRequest
    template, packet, identities, reviews, producers, plan_digest = fixture()
    from app.contracts.engineering_evidence import encode_engineering_evidence, decode_engineering_evidence
    template = template.model_copy(update={"evidence_context": encode_engineering_evidence({"execution_authority": False})})
    preflight = MagicMock()
    monkeypatch.setattr(module, "verify_scaffold", preflight)
    candidate = str(uuid4())
    method = SimpleNamespace(id=uuid4(), input_contract={'candidate_id': candidate})
    request = MethodEngineeringRequest(contract=template, feasibility_task_id=uuid4(),
                                       plan_evidence_digest=plan_digest).model_dump(mode='json')
    campaign = SimpleNamespace(id=uuid4(), campaign_digest='e'*64,
                              specification={'method_engineering_requests': {candidate: request}})
    campaign.specification.update(authority="no_capital", may_place_orders=False, may_promote_live=False,
        may_self_approve=False, authority_boundary=dict(capital=False, orders=False, production_promotion=False, self_approval=False))
    route = SimpleNamespace(id=uuid4())
    assignments, profiles, events = [], {}, []
    for kind, identity in identities.items():
        profile_id = uuid4()
        profiles[profile_id] = identity
        assignments.append(SimpleNamespace(evaluator_profile_id=profile_id, review_kind=kind,
                                           assignment_digest=kind, review_digest=kind))
        events.append(SimpleNamespace(payload={'assignment_digest': kind, 'review_digest': kind,
                                               'alpha_strategy_review': {'method_verdict': reviews[kind]['verdict']}}))
    monkeypatch.setattr(alpha_method_tasks, 'require_current_method_authority', lambda *_: None)
    monkeypatch.setattr(module, 'verified_plan_evidence', lambda *_: None)
    monkeypatch.setattr(alpha_method_tasks, 'route_method_review',
                        lambda *_: (route, [SimpleNamespace(verdict='approve')]*2))
    monkeypatch.setattr(evaluator_routing, 'require_independence',
                        lambda *_: SimpleNamespace(receipt_digest='d'*64))
    monkeypatch.setattr(evaluator_routing, '_profile_identity', lambda p: p)
    monkeypatch.setattr(evaluator_routing, 'task_producer_identity', lambda *_: producers[0])
    saved = MagicMock()
    monkeypatch.setattr(module, 'persist_new_task', saved)
    db = MagicMock()
    db.get.side_effect = lambda _, key: profiles.get(key)
    db.scalar.return_value = None
    db.scalars.return_value.all.side_effect = [assignments, events, assignments, events]
    created = module.materialize_method_engineering(db, campaign, method, packet, producers[0], route, request)
    assert created.approval_required is True
    assert created.parent_task_id == method.id
    assert created.task_type == 'engineering_mission'
    db.scalar.return_value = created
    assert module.materialize_method_engineering(db, campaign, method, packet, producers[0], route, request) is created
    saved.assert_called_once()
    preflight.assert_called_once()
    assert decode_engineering_evidence(created.input_contract["evidence_context"])["authority"] == campaign.specification["authority_boundary"]
    assert campaign.specification['method_engineering_requests'][candidate] == request
