"""Prepare bounded definition repair; registration never approves or activates."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
from types import SimpleNamespace

import httpx
from app.schemas.alpha_campaign import AlphaCampaignCreate, AlphaDatasetBinding
from app.schemas.alpha_discovery import AlphaResearchMandateCreate
from app.schemas.evaluator_routing import MethodStrategyReview
from app.schemas.method_task import MethodTaskContract
from app.schemas.method_verdict import validate_method_review
from app.services.alpha_method_tasks import verified_method_result
from app.services.graph import digest_document as digest
from app.services.method_dependency_handoff import require_dependency_closure
from swarm_worker.method_task import MethodTaskContract as WorkerContract
from swarm_worker.method_episode import MethodEpisode, MethodEpisodePolicy
from swarm_worker.recovery_investigation import catalog as tool_catalog

PARENT = '8818ac82-d2fd-4b10-9651-c99008c68266'
TASK = '569bd951-e1ed-4b4d-8400-ae29dd8b546a'
RESULT = 'b2ac6249342a7389f3e41f9084d1d8993869ea725f83219f8e181f36145470ac'
ROUTE = 'ec078cb0-3c6e-4c22-ba65-a892d95424ee'
KEY = 'ALPHA004-AEP-NUMERICAL-DEFINITIONS-20261211'
CAMPAIGN_KEY = 'AEP-DISTINCT-NUMERICAL-DEFINITIONS-20261211'
CONTROL_SOURCE = '78c4dc947a432eb366899bdc9f42722e6f4da9a2'
NATIVE_PATH = 'src/bt/experiments/adaptive_representation.py'


def correction_contract(task, result, route, mandate, now):
    packet = result['review_packet']
    reviews = [e['payload']['alpha_strategy_review'] for e in route['events']
               if e['event_type'] == 'evaluation_completed']
    assert route['status'] == 'completed' and len(reviews) == 2
    for review in reviews:
        assert review['subject_digest'] == route['subject_digest']
        validate_method_review(MethodStrategyReview.model_validate(review), packet, digest)
    rejected = [r for r in reviews if r['verdict'] == 'reject']
    assert len(rejected) == 1 and len(rejected[0]['method_verdict']['findings']) == 2
    contract = deepcopy(task['input_contract'])
    contract['proposal'] = deepcopy(result['state']['proposal'])
    catalog = contract['evidence_catalog']
    catalog.update(deepcopy(packet['evidence']))
    report = dict(schema_version='method-review-correction-v1', parent_task_id=TASK,
        packet_digest=digest(packet), proposal_digest=digest(contract['proposal']), reviews=rejected,
        scientific_approval=False, execution_authority=False)
    catalog[digest(report)] = report
    complete_reviews = dict(schema_version='retained-method-reviews-v1', route_id=ROUTE,
        route_digest=route['route_digest'], packet_digest=digest(packet), reviews=reviews,
        scientific_approval=False, execution_authority=False)
    catalog[digest(complete_reviews)] = complete_reviews
    source = subprocess.check_output(['git','-C','/home/omenka/Projects/bulletproof-release-definition-delivery',
        'show',contract['base_ref'] + ':' + NATIVE_PATH], text=True)
    source_document = dict(schema_version='pinned-native-source-observation-v1', source_commit=contract['base_ref'],
        path=NATIVE_PATH, content=source, scientific_approval=False, execution_authority=False)
    catalog[digest(source_document)] = source_document
    authority = dict(schema_version='bounded-definition-repair-scope-v1', parent_campaign_id=PARENT,
        parent_task_id=TASK, parent_result_digest=RESULT, parent_packet_digest=digest(packet),
        mandate_digest=mandate['mandate_digest'],
        historical_charges={k:result['state'][k] for k in ('model_calls','tool_calls','repairs','reserved_work')},
        instruction='New prospective correction authority supersedes historical zero-correction instructions, '
            'not scientific requirements. Investigate both complete reviews against the exact current proposal, '
            'its dependencies and pinned implementation. Define permitted computation/serialization choices '
            'and resolve ambiguity within estimator and falsification_rule only. Preserve log1p as the '
            'mathematical control, all frozen experiment fields, support minima, data, windows and replay '
            'requirements. Existing code is available evidence, not automatic normative adoption. Justify '
            'chosen implementations and alternatives; distinguish a specification omission from demonstrated '
            'numerical divergence. Do not invent expected bits or claim fixtures ran. Actual independently '
            'implemented replay is a later engineering/execution gate. Check the complete revised method and '
            'dependencies before submission. Fresh independent reviews remain mandatory, and permitted '
            'review-driven recovery must preserve cumulative limits. Shared-code defects require proposals, '
            'not writes. No engineering, market outcomes, calibration, backtests, orders or promotion.',
        scientific_approval=False, execution_authority=False)
    catalog[digest(authority)] = authority
    contract['dependencies'].update(retained_reviews=digest(complete_reviews),
        numerical_definition_authority=digest(authority), representation_implementation=digest(source_document))
    contract['findings_digest'] = digest(report)
    contract.update(mandate_id=mandate['id'], mandate_digest=mandate['mandate_digest'],
        valid_until=min(now+timedelta(hours=2), datetime.fromisoformat(mandate['valid_until'].replace('Z','+00:00'))).isoformat())
    tools = ['read_evidence','inspect_contract','inspect_native_source','inspect_numerical_runtime',
             'inspect_infrastructure_source','inspect_diagnostic_boundary','propose_infrastructure_repair']
    contract['policy'].update(max_model_calls=32,max_repairs=2,max_tool_calls=8,max_work_units=2000000,
        tool_work_limit=250000,max_duration_seconds=7200,evidence_processing='staged',
        allowed_method_fields=['estimator','falsification_rule'],investigation_tools=tools)
    contract['infrastructure_diagnosis'] = dict(control_plane_commit=CONTROL_SOURCE, source_files={
        'bulletproof':[NATIVE_PATH], 'control_plane':[
            'worker/src/swarm_worker/executors/alpha_method_design.py',
            'backend/app/services/alpha_method_recovery.py',
            'worker/src/swarm_worker/executors/alpha_strategy_review.py']})
    contract['investigation_obligations'] = [dict(requirement='definitions',source=source_kind,tool=tool,
        stage='method',owner='method_designer',recovery_condition=condition) for source_kind,tool,condition in (
            ('retained_evidence','read_evidence','Read exact active definitions and both reviews; history is not current approval.'),
            ('infrastructure_implementation','inspect_infrastructure_source','Inspect pinned implementation for reusable semantics, not proof of normative adoption.'),
            ('runtime_identity','inspect_numerical_runtime','Use runtime inventory only if identity is disputed; it cannot prove numerical replay.'))]
    contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
    WorkerContract.model_validate(contract)
    require_dependency_closure(contract)
    assert contract['proposal'] == result['state']['proposal'], 'Preparation cannot supply a scientific correction'
    assert contract['requirements'] == task['input_contract']['requirements']
    assert all(catalog[k] == v for k,v in packet['evidence'].items()), 'Evidence was lost'
    probe = SimpleNamespace(policy=MethodEpisodePolicy.model_validate(contract['policy']),
        binding=result['state']['binding'], initial_evidence=catalog,requirements=contract['requirements'],
        investigation_catalog=tool_catalog(tools))
    state = deepcopy(result['state'])
    state.update(model_calls=0,tool_calls=1,repairs=0,reserved_work=250000,evidence=catalog,
                 evidence_processing={'binding':deepcopy(state['binding']),
                     'documents':[],'receipts':[],'corrections':[]})
    context = MethodEpisode._context(probe,state)
    pages = context['_evidence_stage']['remaining_pages']
    assert pages+8 <= contract['policy']['max_model_calls'], 'Insufficient room after staged reading'
    print(json.dumps({'contract_validated':True,'evidence_documents':len(catalog),'initial_reading_pages':pages,
        'proposal_unchanged':True,'method_deadline':contract['valid_until']}),flush=True)
    return contract


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--register-mandate',action='store_true')
    parser.add_argument('--register-campaign',action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
            headers={'Authorization':'Bearer '+os.environ['SWARM_ORCHESTRATOR_TOKEN']},timeout=120) as client:
        def call(method,path,body=None):
            response=client.request(method,path,json=body);response.raise_for_status();return response.json()
        parent=call('GET','/v1/research/alpha-campaigns/'+PARENT)
        task=call('GET','/v1/tasks/'+TASK)['task']
        result=verified_method_result(SimpleNamespace(**task))
        assert result['result_digest']==RESULT and result['state']['status']=='ready_for_independent_review'
        route=call('GET','/v1/evaluator-routing/routes/'+ROUTE)
        mandates=call('GET','/v1/research/alpha-discovery/mandates')
        old=next(m for m in mandates if m['id']==parent['specification']['research_mandate_id'])
        now=datetime.now(timezone.utc)
        payload=deepcopy(old['specification'])
        payload.pop('authority_boundary',None)
        payload['dataset_bindings']=[{k:v for k,v in b.items() if k in AlphaDatasetBinding.model_fields}
                                     for b in payload['dataset_bindings']]
        payload.update(mandate_key=KEY,created_by='codex-loop-recovery',discovery_enabled=False,
            valid_from=now.isoformat(),valid_until=(now+timedelta(hours=8)).isoformat(),budget=old['budget'],
            objective='Bounded correction of the independently rejected numerical definitions from task '+TASK+
            '. Preserve Bulletproof '+task['input_contract']['base_ref']+', exact question, experiment, log1p control, '
            'all support minima, replay obligations, data, verified coverage/windows and historical charges. '
            'A separately activated two-hour method session may use 32 new model calls including staged reading, '
            'eight tools, two targeted corrections and 2000000 work units, then fresh independent specification '
            'and causality reviews and bounded automatic review-driven recovery within the same allowance. '
            'Only estimator and falsification_rule may be clarified; permitted equivalent implementation choices '
            'require justification and complete dependency review. Read-only infrastructure scope pins control-plane '+
            CONTROL_SOURCE+' and explicitly listed files, including the native representation implementation. '
            'No weakening byte-replay requirements, changing mathematical controls, discovery, strategy engineering, '
            'shared-code writes, arbitrary code execution, calibration, timing probes, market-data backtests, '
            'orders or promotion. Previous authority stays expired; campaign activation remains separate.')
        payload=AlphaResearchMandateCreate.model_validate(payload).model_dump(mode='json')
        mandate=next((m for m in mandates if m['mandate_key']==KEY),None)
        preview=mandate or dict(id=old['id'],mandate_digest=digest(payload),valid_until=payload['valid_until'])
        correction_contract(task,result,route,preview,now)
        if mandate is None and args.register_mandate:
            mandate=call('POST','/v1/research/alpha-discovery/mandates',payload)
        if mandate:
            print(json.dumps({'mandate':{k:mandate.get(k) for k in ('id','mandate_key','mandate_digest','status','valid_until')}}),flush=True)
        if args.register_campaign:
            assert mandate and mandate['status']=='active'
            assert now<datetime.fromisoformat(mandate['valid_until'].replace('Z','+00:00'))
            contract=correction_contract(task,result,route,mandate,now)
            cp={k:deepcopy(v) for k,v in parent['specification'].items() if k in AlphaCampaignCreate.model_fields}
            cp.update(campaign_key=CAMPAIGN_KEY,created_by='codex-loop-recovery',budget=parent['budget'],
                objective=mandate['specification']['objective'],research_mandate_id=mandate['id'],
                research_mandate_digest=mandate['mandate_digest'],dataset_bindings=payload['dataset_bindings'],
                method_design_requests={contract['candidate_id']:contract})
            cp=AlphaCampaignCreate.model_validate(cp).model_dump(mode='json')
            existing=next((c for c in call('GET','/v1/research/alpha-campaigns?limit=200') if c['campaign_key']==CAMPAIGN_KEY),None)
            campaign=existing or call('POST','/v1/research/alpha-campaigns',cp)
            print(json.dumps({'campaign':{k:campaign.get(k) for k in ('id','campaign_key','campaign_digest','status')}}))


if __name__=='__main__':
    main()
