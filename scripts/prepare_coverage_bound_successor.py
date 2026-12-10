"""Prepare current-source coverage and a successor; never activate authority."""
from copy import deepcopy
import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import subprocess
from pathlib import Path

import httpx
from app.schemas.task import TaskCreate
from swarm_worker.policy import AlphaDataAdmissionContract
from app.services.graph import digest_document as digest
from app.services.alpha_method_tasks import verified_method_result
from app.services.alpha_requirements_handoff import build_package
from app.contracts.requirements_repair import specification, diagnostic_payload, verify_ready
from app.schemas.method_task import MethodTaskContract
from swarm_worker.method_task import MethodTaskContract as WorkerContract
from app.schemas.alpha_campaign import AlphaCampaignCreate, AlphaDatasetBinding
from app.services.method_dependency_handoff import require_dependency_closure

MANDATE = 'ffa0c1a7-480c-468c-9e5b-0253950a0587'
DIGEST = '743cf8e8623ef3ed3b7739c0578aa016b9d84e2c684ef9fb4372ddc41915ad5d'
ADMISSION = '4c5df693-0087-4801-960a-3fa388340800'
NUMBER = 'AEP-CLOCK-COVERAGE-20261210'
PARENT = 'cf6691f5-813d-4357-8a94-6663f7e7ba6a'
METHOD = '3636e4de-2de9-45ad-8bfd-3a527388c85d'
KEY = 'AEP-ACCEPTED-COVERAGE-HANDOFF-20261210'


def prepare(call, mandate, coverage, register):
    assert coverage['status'] == 'succeeded', 'Wait for governed coverage completion'
    parent = call('GET', '/v1/research/alpha-campaigns/' + PARENT)
    task = call('GET', '/v1/tasks/' + METHOD)['task']
    result = verified_method_result(SimpleNamespace(**task))
    assert result['result_digest'] == 'f76292e293c0daf7b09d1ce68e76a31f455d787fa20a0d0f8a03fe593fb19856'
    contract = deepcopy(task['input_contract'])
    accepted = result['state']['proposal']
    contract['proposal'] = deepcopy(accepted)
    catalog = contract['evidence_catalog']
    catalog.update(deepcopy(result['state']['evidence']))
    original = catalog[accepted['method']['planning_inputs_digest']]
    inputs = deepcopy(original['inputs'])
    inputs['discovery_candidate']['scientific_specification'] = specification(accepted['method'])
    batch = coverage['result']['summary']['alpha_data_admission']
    clock = batch['predictor_coverage_evidence']
    fresh = build_package(inputs | {'selected_panel_admission': {
        'candidate_id': contract['candidate_id'], 'candidate_digest': contract['candidate_digest']}},
        batch, source_commit=contract['base_ref'], allowed_window=coverage['input_contract']['coverage_window'])
    old_package = inputs['validation_requirements']
    assert [{k:v for k,v in c.items() if k in ('instrument','intervals','research_bar_minutes')}
            for c in fresh['coverage']] == [{k:v for k,v in c.items() if k in ('instrument','intervals','research_bar_minutes')}
            for c in old_package['coverage']], 'Coverage changed'
    assert {k:v for k,v in fresh['requirements'].items() if k != 'basis_digest'} == {
        k:v for k,v in accepted['support_minima'].items() if k != 'basis_digest'}, 'Scientific requirements changed'
    # Retain all existing constraints; replace only verified custody fields.
    old_package['coverage'] = fresh['coverage']
    old_package['requirements']['basis_digest'] = fresh['requirements']['basis_digest']
    for field in ('review_receipt', 'native_feasibility_receipt'):
        old_package.pop(field, None)
    document = dict(schema_version='requirements-repair-inputs-v1', source_commit=contract['base_ref'], inputs=inputs)
    catalog[digest(document)] = document
    catalog[digest(clock)] = clock
    contract['proposal']['method']['planning_inputs_digest'] = digest(document)
    contract['proposal']['support_minima'] = deepcopy(old_package['requirements'])
    contract['dependencies'].update(planning_inputs=digest(document), requirements_clock=digest(clock))
    payload, lineage = diagnostic_payload(contract['proposal'], catalog, contract['dependencies'], contract['base_ref'], digest)
    assert lineage and specification(contract['proposal']['method']) == specification(accepted['method'])
    repo = '/home/omenka/Projects/bulletproof-release-definition-delivery'
    assert subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'], text=True).strip() == contract['base_ref']
    assert not subprocess.check_output(['git','-C',repo,'status','--porcelain'], text=True).strip()
    env = dict(os.environ, PYTHONPATH=repo + '/src')
    cache = Path('/tmp/aep-coverage-plan-' + digest(payload) + '.json')
    if cache.exists():
        output = cache.read_text()
    else:
        output = subprocess.check_output(['/home/omenka/Projects/bulletproof_bt/.venv/bin/python','-c',
            'import json,sys; from bt.governance.requirements_feasibility import plan_requirements; '
            'p=json.load(sys.stdin); print(json.dumps(plan_requirements(p["inputs"],source_commit=p["source"])))'],
            input=json.dumps({'inputs':payload,'source':contract['base_ref']}), text=True, env=env, cwd=repo)
        verify_ready(json.loads(output), payload, contract['base_ref'], digest)
        with cache.open('x') as stream:
            stream.write(output)
        cache.chmod(0o600)
    report = verify_ready(json.loads(output), payload, contract['base_ref'], digest)
    prior = [v['result'] for v in catalog.values() if v.get('schema_version') == 'native-diagnostic-receipt-v1'
             and v.get('subject_digest') == digest(accepted) and v.get('result',{}).get('status') == 'ready']
    assert len(prior) == 1, 'Unique accepted native receipt required'
    for mode in ('smoke','scientific'):
        assert report['validation_plans'][mode]['partitions'] == prior[0]['validation_plans'][mode]['partitions'], 'Partitions changed'
    catalog[digest(report)] = report
    route = call('GET', '/v1/evaluator-routing/routes/d0ddd962-c537-440e-959b-3ae7362f9fb5')
    # Retain the registered route as provenance, not approval of this successor.
    catalog[digest(route)] = route
    retained_reviews = []
    for review_id in ('f39bbe4e-a479-411f-afbb-8c79e14ff2b0', '4579273e-d47a-4e6b-a1e4-663dc2eba1f5'):
        review_task = call('GET', '/v1/tasks/' + review_id)['task']
        assert review_task['status'] == 'succeeded'
        evidence = dict(schema_version='retained-independent-review-task-v1', task_id=review_id,
                        input_contract_digest=digest(review_task['input_contract']),
                        subject=review_task['input_contract']['subject'], result=review_task['result'])
        catalog[digest(evidence)] = evidence
        retained_reviews.append(digest(evidence))
    amendment = dict(schema_version='accepted-method-clock-successor-v1', parent_campaign_id=PARENT,
        parent_task_id=METHOD, parent_result_digest=result['result_digest'],
        coverage_task_id=coverage['id'], coverage_result_digest=digest(coverage['result']),
        retained_review_task_digests=retained_reviews,
        prior_proposal_digest=digest(accepted), proposal_digest=digest(contract['proposal']),
        requirements_lineage=lineage, native_report_digest=digest(report),
        scientific_definitions_unchanged=True, partitions_unchanged=True,
        historical_charges={k:result['state'][k] for k in ('model_calls','tool_calls','repairs','reserved_work')},
        instruction='Restore verified coverage custody only. Zero author corrections. Refresh native checks and obtain fresh independent reviews. Historical rejection and correction instructions are retained evidence, not new authority.',
        scientific_approval=False, execution_authority=False)
    catalog[digest(amendment)] = amendment
    contract['dependencies'].update(coverage_successor=digest(amendment), native_feasibility=digest(report), retained_reviews=digest(route))
    contract['findings_digest'] = digest(amendment)
    contract.update(mandate_id=MANDATE, mandate_digest=DIGEST,
        valid_until=min(datetime.now(timezone.utc)+timedelta(hours=2),
            datetime.fromisoformat(mandate['valid_until'].replace('Z','+00:00'))).isoformat())
    contract['policy'].update(max_model_calls=0, max_repairs=0, max_tool_calls=1,
        max_work_units=250000, tool_work_limit=250000, max_duration_seconds=7200)
    for field in ('investigation_tools','investigation_only','reconsider_escalation'):
        contract['policy'].pop(field, None)
    for field in ('investigation_obligations','infrastructure_diagnosis','retrieval_scope'):
        contract.pop(field, None)
    contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
    WorkerContract.model_validate(contract)
    require_dependency_closure(contract)
    cp = {k:deepcopy(v) for k,v in parent['specification'].items() if k in AlphaCampaignCreate.model_fields}
    cp.update(campaign_key=KEY, created_by='codex-loop-recovery', budget=parent['budget'],
        objective='Coverage-bound continuation of independently accepted method. Zero author corrections; one native refresh and fresh independent specification/causality reviews. Engineering requires separate task approval; no calibration, backtests, orders or promotion.',
        research_mandate_id=MANDATE, research_mandate_digest=DIGEST,
        dataset_bindings=[{k:v for k,v in b.items() if k in AlphaDatasetBinding.model_fields}
                          for b in mandate['specification']['dataset_bindings']],
        method_design_requests={contract['candidate_id']:contract})
    cp = AlphaCampaignCreate.model_validate(cp).model_dump(mode='json')
    print(json.dumps({'validated':True,'evidence_documents':len(catalog),'native_report_digest':digest(report),
        'definitions_unchanged':True,'partitions_unchanged':True,'deadline':contract['valid_until']}), flush=True)
    if register:
        existing = next((c for c in call('GET','/v1/research/alpha-campaigns?limit=200') if c['campaign_key']==KEY),None)
        campaign = existing or call('POST','/v1/research/alpha-campaigns',cp)
        assert campaign['status'] == 'awaiting_activation'
        assert campaign['specification']['research_mandate_digest'] == DIGEST
        print(json.dumps({k:campaign.get(k) for k in ('id','campaign_key','campaign_digest','status')}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request-coverage', action='store_true')
    parser.add_argument('--prepare-successor', action='store_true')
    parser.add_argument('--register-successor', action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
            headers={'Authorization': 'Bearer ' + os.environ['SWARM_ORCHESTRATOR_TOKEN']}, timeout=90) as c:
        def call(method, path, body=None):
            response = c.request(method, path, json=body)
            response.raise_for_status()
            return response.json()
        mandate = next(m for m in call('GET', '/v1/research/alpha-discovery/mandates') if m['id'] == MANDATE)
        assert mandate['mandate_digest'] == DIGEST and mandate['status'] == 'active'
        assert datetime.now(timezone.utc) < datetime.fromisoformat(mandate['valid_until'].replace('Z','+00:00')), 'Mandate expired'
        old = call('GET', '/v1/tasks/' + ADMISSION)['task']
        contract = deepcopy(old['input_contract'])
        spec = mandate['specification']
        contract.update(base_ref=spec['bulletproof_source_commit'], source_commit=spec['bulletproof_source_commit'])
        # Retain the selection catalog: this is a source replay, not discovery.
        assert spec['dataset_bindings'][0]['dataset_digest'] == old['result']['summary'][
            'alpha_data_admission']['predictor_coverage_evidence']['assets']['BTCUSDT']['panel_digest']
        contract = AlphaDataAdmissionContract.model_validate(contract).model_dump(mode='json', exclude_none=True)
        payload = TaskCreate(task_number=NUMBER, project='bulletproof_bt', task_type='alpha_data_admission',
            title='Restore current-source predictor coverage custody',
            objective='Replay the exact admitted predictor panel and representation under the approved source. '
                'Preserve candidate identity, dataset bytes and historical evidence. No outcome inspection or backtest.',
            priority=88, risk_level=0, parent_task_id=ADMISSION, created_by='codex-loop-recovery',
            input_contract=contract, max_attempts=1,
            required_capabilities=old['required_capabilities'], allowed_machines=old['allowed_machines'],
            expected_outputs=['Source-bound native admission and predictor coverage receipt'],
            acceptance_criteria=['Same panel bytes, representation, coverage and candidate', 'No scientific acceptance or execution authority'],
            approval_policy={'kind':'canonical_research_mandate','mandate_id':MANDATE,'mandate_digest':DIGEST,
                             'scope':'one governed predictor-only coverage replay','risk_level':0})
        tasks = call('GET', '/v1/tasks?project=bulletproof_bt&limit=200&compact=true')
        existing = next((t for t in tasks if t['task_number'] == NUMBER), None)
        if existing:
            task = call('GET', '/v1/tasks/' + existing['id'])['task']
            assert task['input_contract'] == contract and task['parent_task_id'] == ADMISSION
        elif args.request_coverage:
            task = call('POST', '/v1/tasks', payload.model_dump(mode='json'))
        else:
            print(json.dumps({'validated': True, 'task_number': NUMBER, 'source': contract['source_commit']}))
            return
        print(json.dumps({k: task.get(k) for k in ('id','task_number','status','execution_observation')}))
        if args.prepare_successor or args.register_successor:
            prepare(call, mandate, task, args.register_successor)


if __name__ == '__main__':
    main()
