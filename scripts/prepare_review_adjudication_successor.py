"""Prepare unchanged-method review/adjudication with bounded conditional repair.

Registration does not approve a mandate or activate a campaign. Uses existing
review -> independent adjudication -> correction/recheck controller routing.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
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

PARENT = '77400fdb-f941-4fa7-ac04-70d24f27e450'
TASK = '8a932807-16a6-4fda-832f-70c91c483e34'
RESULT = '79397ef05c378be3e1e99ceca8d181e1d2293471853557e12638d787bee8805c'
ROUTE = 'abb086b7-4b8e-4935-b5ec-9f5c36af196d'
KEY = 'ALPHA004-AEP-REVIEW-ADJUDICATION-20261211'
CKEY = 'AEP-DISTINCT-REVIEW-ADJUDICATION-20261211'


def prepare_contract(task, result, route, mandate, now):
    packet = result['review_packet']
    reviews = [e['payload']['alpha_strategy_review'] for e in route['events']
               if e['event_type'] == 'evaluation_completed']
    assert route['status'] == 'completed' and len(reviews) == 2
    for review in reviews:
        assert review['subject_digest'] == route['subject_digest']
        validate_method_review(MethodStrategyReview.model_validate(review), packet, digest)
    assert any(r['verdict'] == 'reject' for r in reviews)
    contract = deepcopy(task['input_contract'])
    contract['proposal'] = deepcopy(result['state']['proposal'])
    catalog = contract['evidence_catalog']
    catalog.update(deepcopy(result['state']['evidence']))
    assert not any(v.get('schema_version') == 'method-adjudication-receipt-v1' for v in catalog.values())
    receipt = dict(schema_version='method-review-adjudication-continuation-v1',
        parent_campaign_id=PARENT, parent_task_id=TASK, parent_result_digest=RESULT,
        parent_packet_digest=digest(packet), original_route_id=ROUTE, reviews=reviews,
        historical_charges={k:result['state'][k] for k in ('model_calls','tool_calls','repairs','reserved_work')},
        instruction='Preserve the exact current proposal for the initial static refresh and fresh separate '
            'specification/causality reviews. If rejection persists, use independent_once adjudication before '
            'correction. Independently distinguish a scientific or computational omission from a library '
            'implementation choice or later conformance test. Neither the original reviewer nor chat is '
            'presumed correct. Apply the complete definitions and existing requirements, not a new '
            'requirement for every primitive to have a named library entry point. If adjudication substantiates '
            'a defect, clarify permitted method fields with justification and native checks; if it requests '
            'recheck, preserve the method. Fresh independent reviews remain required. No silent acceptance, '
            'requirement weakening or resetting old charges. Actual independent implementation replay stays '
            'a later authorized engineering/execution gate. Historical zero-repair authority is superseded '
            'only prospectively by this approved successor. No engineering or execution authority.',
        scientific_approval=False, execution_authority=False)
    catalog[digest(receipt)] = receipt
    contract['dependencies']['review_adjudication_continuation'] = digest(receipt)
    # Not an initial-correction seed: unchanged diagnostics and independent review first.
    contract['findings_digest'] = digest(receipt)
    tools = ['read_evidence', 'inspect_contract', 'inspect_native_source', 'inspect_numerical_runtime']
    contract['policy'].update(max_model_calls=32, max_repairs=2, max_tool_calls=8,
        max_work_units=2000000, tool_work_limit=250000, max_duration_seconds=7200,
        evidence_processing='staged', author_continuity='reconstructed',
        allowed_method_fields=['estimator','event_support_rationale','falsification_rule'],
        investigation_tools=tools)
    contract['infrastructure_diagnosis'] = None
    contract['investigation_obligations'] = []
    contract.update(mandate_id=mandate['id'], mandate_digest=mandate['mandate_digest'],
        valid_until=min(now+timedelta(hours=2), datetime.fromisoformat(mandate['valid_until'].replace('Z','+00:00'))).isoformat())
    contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
    WorkerContract.model_validate(contract)
    require_dependency_closure(contract)
    assert contract['proposal'] == result['state']['proposal']
    assert contract['requirements'] == task['input_contract']['requirements']
    assert all(contract['evidence_catalog'][k] == v for k,v in result['state']['evidence'].items())
    probe = SimpleNamespace(policy=MethodEpisodePolicy.model_validate(contract['policy']),
        binding=result['state']['binding'], initial_evidence=catalog, requirements=contract['requirements'],
        investigation_catalog=tool_catalog(tools))
    state = deepcopy(result['state'])
    state.update(model_calls=0, tool_calls=1, repairs=0, reserved_work=250000, evidence=catalog,
        evidence_processing={'binding':deepcopy(state['binding']),'documents':[],'receipts':[],'corrections':[]})
    context = MethodEpisode._context(probe,state)
    pages = context['_evidence_stage']['remaining_pages']
    print(json.dumps(dict(validated=True, evidence_documents=len(catalog), initial_reading_pages=pages,
        proposal_unchanged=True, requirements_unchanged=True, historical_evidence_preserved=True,
        method_deadline=contract['valid_until'])), flush=True)
    # Two correction submissions plus four investigation/decision calls must fit
    # after complete reading; these are reserved capacity, not guaranteed success.
    assert pages+6 <= contract['policy']['max_model_calls'], 'Insufficient staged-reading and repair capacity'
    return contract


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--register-mandate',action='store_true')
    parser.add_argument('--register-campaign',action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
            headers={'Authorization':'Bearer '+os.environ['SWARM_ORCHESTRATOR_TOKEN']},timeout=120) as client:
        def call(method,path,body=None):
            response=client.request(method,path,json=body)
            response.raise_for_status()
            return response.json()
        parent=call('GET','/v1/research/alpha-campaigns/'+PARENT)
        assert parent['status']=='completed_no_candidate'
        task=call('GET','/v1/tasks/'+TASK)['task']
        result=verified_method_result(SimpleNamespace(**task))
        assert result['result_digest']==RESULT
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
            objective='Unchanged-method source-bound review and independent adjudication before conditional '
            'clarification of the retained square-root replay finding. Preserve Bulletproof 82f9557, exact '
            'question, experiment, data, windows, support minima, replay requirements and historical charges. '
            'A separately activated two-hour campaign permits initial static refresh and fresh specification/'
            'causality reviews, then at most one independent adjudication per lineage if rejection persists. '
            'Neither reviewer nor chat conclusions are presumed correct. Reserve 32 new model calls including '
            'staged reading, eight tools, two targeted corrections and 2000000 work units for permitted '
            'clarification/recheck and fresh independent reviews. Allowed clarification fields: estimator, '
            'event_support_rationale and falsification_rule; no change to scientific meaning or requirements. '
            'Native readiness alone cannot authorize correction of an unsubstantiated scientific finding. '
            'Separate reviewers and adjudicator remain mandatory; old charges stay intact. No discovery, '
            'engineering, shared-code writes, calibration, market-data backtests, capital, orders or promotion. '
            'Exact campaign activation remains separate.')
        payload=AlphaResearchMandateCreate.model_validate(payload).model_dump(mode='json')
        mandate=next((m for m in mandates if m['mandate_key']==KEY),None)
        preview=mandate or dict(id=old['id'],mandate_digest=digest(payload),valid_until=payload['valid_until'])
        prepare_contract(task,result,route,preview,now)
        if mandate is None and args.register_mandate:
            mandate=call('POST','/v1/research/alpha-discovery/mandates',payload)
        if mandate:
            print(json.dumps({'mandate':{k:mandate.get(k) for k in ('id','mandate_key','mandate_digest','status','valid_until')}}),flush=True)
        if args.register_campaign:
            assert mandate and mandate['status']=='active', 'Exact mandate approval required'
            assert now<datetime.fromisoformat(mandate['valid_until'].replace('Z','+00:00'))
            contract=prepare_contract(task,result,route,mandate,now)
            cp={k:deepcopy(v) for k,v in parent['specification'].items() if k in AlphaCampaignCreate.model_fields}
            cp.update(campaign_key=CKEY,created_by='codex-loop-recovery',budget=parent['budget'],
                objective=mandate['specification']['objective'],research_mandate_id=mandate['id'],
                research_mandate_digest=mandate['mandate_digest'],dataset_bindings=payload['dataset_bindings'],
                method_dispute_policy='independent_once',
                method_design_requests={contract['candidate_id']:contract})
            cp=AlphaCampaignCreate.model_validate(cp).model_dump(mode='json')
            existing=next((c for c in call('GET','/v1/research/alpha-campaigns?limit=200') if c['campaign_key']==CKEY),None)
            campaign=existing or call('POST','/v1/research/alpha-campaigns',cp)
            print(json.dumps({'campaign':{k:campaign.get(k) for k in ('id','campaign_key','campaign_digest','status')}}))


if __name__=='__main__':
    main()
