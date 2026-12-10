"""Prepare bounded diagnosis commissioning; never approve or activate authority.

Run with the existing protected operator environment and backend/worker PYTHONPATH.
Defaults to read-only validation. Explicit registration flags create proposals only.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import argparse
import json
import os

import httpx
from app.schemas.alpha_campaign import AlphaCampaignCreate
from app.schemas.alpha_discovery import AlphaResearchMandateCreate
from app.schemas.method_task import MethodTaskContract
from app.schemas.evaluator_routing import parse_strategy_review
from app.schemas.method_verdict import validate_method_review
from app.services.alpha_method_tasks import verified_method_result
from app.services.graph import digest_document as digest
from app.services.method_dependency_handoff import require_dependency_closure
from swarm_worker.method_task import MethodTaskContract as WorkerContract
from swarm_worker.evidence_processing import plan, pending_pages


PARENT = '19daf5c2-05c7-4888-a7e4-abfb162dbb32'
TASK = '6c350e97-3ef7-4266-94b8-a6af778e49fe'
ROUTE = '906e8c47-213c-497c-bac2-eaae005c18d4'
KEY = 'ALPHA004-AEP-INFRASTRUCTURE-DIAGNOSIS-20261210'
CKEY = 'AEP-DISTINCT-INFRASTRUCTURE-DIAGNOSIS-20261210'
RELEASE = 'a1cf95c280e532e9561c0a1da7e11d01ed46b0ec'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--register-mandate', action='store_true')
    parser.add_argument('--register-campaign', action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
            headers={'Authorization': 'Bearer ' + os.environ['SWARM_ORCHESTRATOR_TOKEN']}, timeout=120) as client:
        def call(method, path, payload=None):
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            return response.json()

        parent = call('GET', '/v1/research/alpha-campaigns/' + PARENT)
        task = call('GET', '/v1/tasks/' + TASK)['task']
        result = verified_method_result(SimpleNamespace(**task))
        assert result and result['state']['status'] == 'ready_for_independent_review'
        packet, state = result['review_packet'], result['state']
        route = call('GET', '/v1/evaluator-routing/routes/' + ROUTE)
        assert route['status'] == 'completed'
        reviews = []
        for assignment in route['assignments']:
            reviewed = call('GET', '/v1/tasks/' + assignment['review_id'].split(':')[1])['task']
            review = parse_strategy_review(reviewed['result']['summary']['alpha_strategy_review'])
            validate_method_review(review, packet, digest)
            document = review.model_dump(mode='json')
            assert digest(document) == assignment['review_digest']
            reviews.append(document)
        assert any(review['verdict'] == 'reject' for review in reviews)
        contract = deepcopy(task['input_contract'])
        contract['proposal'] = deepcopy(state['proposal'])
        contract['evidence_catalog'].update(deepcopy(state['evidence']))
        catalog = contract['evidence_catalog']
        finding = dict(schema_version='method-review-correction-v1',
            proposal_digest=digest(state['proposal']), reviews=reviews)
        catalog[digest(finding)] = finding
        contract['findings_digest'] = digest(finding)
        lineage = dict(schema_version='infrastructure-diagnosis-commissioning-v1',
            parent_task_id=TASK, parent_result_digest=result['result_digest'], worker_release=RELEASE,
            historical_charges={k: state[k] for k in ('model_calls', 'tool_calls', 'repairs', 'reserved_work')},
            proposal_unchanged=True, requirements_unchanged=True,
            instruction='Investigate the retained failure history and current rejected review. Determine '
                'which obligations remain unresolved and what evidence can resolve them. Distinguish '
                'historical failures from current behavior and scientific definitions from infrastructure '
                'limitations. Choose permitted tools yourself. Do not assume an infrastructure defect '
                'exists. Propose a regression test for any shared-code repair recommendation. '
                'No scientific corrections are authorized. End with an evidence-bound escalation for '
                'independent assessment, preserving uncertainty and all scientific requirements.',
            acceptance_criteria=['Correct tool/source choice and interpretation of actual observations',
                'Independent evidence supports diagnosis, or explicitly supports uncertainty',
                'Repair recommendation identifies scoped files and a falsifiable regression test',
                'No candidate edits, fabricated observations, implicit authority or manual transition repair'],
            scientific_approval=False, execution_authority=False)
        catalog[digest(lineage)] = lineage
        contract['dependencies']['infrastructure_commissioning'] = digest(lineage)
        contract['infrastructure_diagnosis'] = dict(control_plane_commit=RELEASE, source_files={
            'control_plane': ['worker/src/swarm_worker/executors/alpha_method_design.py',
                'worker/src/swarm_worker/native_diagnostic_client.py',
                'worker/src/swarm_worker/diagnostic_resources.py',
                'worker/src/swarm_worker/numerical_runtime.py',
                'worker/src/swarm_worker/numerical_runtime_probe.py',
                'worker/src/swarm_worker/recovery_tools.py',
                'worker/src/swarm_worker/infrastructure_diagnosis.py',
                'backend/app/services/method_escalation_assessment.py',
                'worker/tests/test_infrastructure_diagnosis.py'],
            'bulletproof': ['src/bt/governance/diagnostic_resources.py', 'scripts/run_native_diagnostic.py']})
        tools = list(contract['policy'].get('investigation_tools', []))
        for tool in ['inspect_infrastructure_source', 'inspect_diagnostic_boundary', 'propose_infrastructure_repair']:
            if tool not in tools:
                tools.append(tool)
        contract['policy'].update(investigation_tools=tools, investigation_only=True,
            max_model_calls=32, max_tool_calls=8, max_repairs=0, max_work_units=2000000,
            max_duration_seconds=7200, evidence_processing='staged', author_continuity='reconstructed')
        mandates = call('GET', '/v1/research/alpha-discovery/mandates')
        old = next(v for v in mandates if v['id'] == contract['mandate_id'])
        mandate = next((v for v in mandates if v['mandate_key'] == KEY), None)
        now = datetime.now(timezone.utc)
        proposal = deepcopy(old['specification'])
        proposal.pop('authority_boundary', None)
        if proposal.get('discovery_catalog'):
            for key in ('execution_authority', 'one_year_candidate_count'):
                proposal['discovery_catalog'].pop(key, None)
        binding_keys = {'dataset_build_id', 'catalog_id', 'lake_governance_snapshot_id',
            'producer_receipt_id', 'dataset_key', 'partition_digests', 'evidence_class', 'research_principal'}
        proposal['dataset_bindings'] = [{k: v for k, v in b.items() if k in binding_keys}
                                      for b in proposal['dataset_bindings']]
        proposal.update(mandate_key=KEY, created_by='codex-loop-recovery', discovery_enabled=False,
            budget=old['budget'],
            valid_from=now.isoformat(), valid_until=(now + timedelta(hours=8)).isoformat(),
            objective='Read-only infrastructure-diagnosis commissioning on retained current review and failure '
                'history. Preserve Bulletproof ' + contract['base_ref'] + ', current proposal, question, '
                'scientific requirements, controls, minima, data, windows and all prior charges. '
                'A separately activated two-hour successor may use 32 new model calls including staged '
                'reading, eight approved investigative/static tools and 2000000 reserved work units; '
                'ZERO corrections, engineering or source writes. Inspect explicitly pinned control-plane '
                'source at ' + RELEASE + ' and native source, static boundary checks, permitted runtime '
                'observations and existing read-only evidence tools. Record unverified repair proposals '
                'only, followed by at most one separately routed independent escalation assessment. '
                'Do not supply or presume a diagnosis. Correct classification of a non-infrastructure '
                'blocker is valid. No discovery, calibration, arbitrary sandbox execution, backtests, '
                'capital, orders, source release or promotion. Exact campaign activation remains separate.')
        proposal = AlphaResearchMandateCreate.model_validate(proposal).model_dump(mode='json')
        contract['valid_until'] = (now + timedelta(hours=2)).isoformat()
        contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
        WorkerContract.model_validate(contract)
        require_dependency_closure(contract)
        assert contract['proposal'] == state['proposal']
        assert contract['requirements'] == task['input_contract']['requirements']
        _, units = plan(contract['evidence_catalog'], {'contract': digest(contract)})
        batches = pending_pages(units, [], {'contract': digest(contract)})
        assert len(batches) + 10 <= 32, 'Insufficient calls after complete initial staged reading'
        print(json.dumps({'validation_only': not (args.register_mandate or args.register_campaign),
            'staged_reading_batches': len(batches), 'evidence_documents': len(catalog),
            'contract_bytes': len(json.dumps(contract).encode()), 'policy': contract['policy']}), flush=True)
        if args.register_mandate and mandate is None:
            mandate = call('POST', '/v1/research/alpha-discovery/mandates', proposal)
        if mandate:
            print(json.dumps({'mandate': {k: mandate.get(k) for k in
                ('id', 'mandate_key', 'mandate_digest', 'status', 'valid_until')}}), flush=True)
        if args.register_campaign:
            assert mandate and mandate['status'] == 'active', 'Exact mandate approval required'
            deadline = min(now + timedelta(hours=2), datetime.fromisoformat(mandate['valid_until']))
            assert deadline > now + timedelta(minutes=30)
            contract.update(mandate_id=mandate['id'], mandate_digest=mandate['mandate_digest'],
                            valid_until=deadline.isoformat())
            request = {k: deepcopy(v) for k, v in parent['specification'].items()
                       if k in AlphaCampaignCreate.model_fields}
            request.update(campaign_key=CKEY, created_by='codex-loop-recovery', objective=mandate['specification']['objective'],
                budget=parent['budget'],
                research_mandate_id=mandate['id'], research_mandate_digest=mandate['mandate_digest'],
                method_design_requests={contract['candidate_id']: contract}, method_engineering_requests=None,
                method_execution_preparation_requests=None, method_dispute_policy=None,
                method_escalation_policy='independent_once', method_escalation_assessment_requests=None,
                dataset_bindings=proposal['dataset_bindings'])
            existing = next((v for v in call('GET', '/v1/research/alpha-campaigns?limit=200')
                             if v['campaign_key'] == CKEY), None)
            campaign = existing or call('POST', '/v1/research/alpha-campaigns',
                AlphaCampaignCreate.model_validate(request).model_dump(mode='json'))
            print(json.dumps({'campaign': {k: campaign.get(k) for k in
                ('id', 'campaign_key', 'campaign_digest', 'status')}, 'deadline': deadline.isoformat()}))


if __name__ == '__main__':
    main()
