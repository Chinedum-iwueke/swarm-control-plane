"""Prepare an expiry successor from retained adjudication; never approve or execute."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
from app.schemas.alpha_campaign import AlphaCampaignCreate, AlphaDatasetBinding
from app.schemas.alpha_discovery import AlphaResearchMandateCreate
from app.schemas.method_task import MethodTaskContract
from app.services.graph import digest_document as digest
from app.services.method_dependency_handoff import require_dependency_closure
from swarm_worker.method_task import MethodTaskContract as WorkerContract
from swarm_worker.method_episode import MethodEpisode, MethodEpisodePolicy
from swarm_worker.recovery_investigation import catalog as tool_catalog

TASK = '1359d478-79be-4d4c-a21f-9eff771e60fb'
ADJUDICATOR = '5c4b94a9-7be5-4c67-9d39-7f0c60a6721c'
KEY = 'ALPHA004-AEP-ADJUDICATED-EXPIRY-RECOVERY-20261211'
PARENT = 'c18690bd-b5b2-4260-9a1d-1faea2f33049'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--runtime-receipt', type=Path, required=True)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--register-mandate', action='store_true')
    parser.add_argument('--register-campaign', action='store_true')
    args = parser.parse_args()
    envelope = json.loads(args.checkpoint.read_text())
    state = envelope['state']
    assert digest(state) == envelope['digest']
    assert state['binding']['task_id'] == TASK
    runtime = json.loads(args.runtime_receipt.read_text())
    assert runtime['ready'] and not runtime['timed_out']
    with httpx.Client(base_url=args.api_url.rstrip('/'), timeout=120,
            headers={'Authorization': 'Bearer ' + args.token_file.read_text().strip()}) as client:
        def call(method, path, body=None):
            response = client.request(method, path, json=body)
            response.raise_for_status()
            return response.json()
        task = call('GET', '/v1/tasks/' + TASK)['task']
        adjudicator = call('GET', '/v1/tasks/' + ADJUDICATOR)['task']
        assert task['status'] == 'failed' and adjudicator['status'] == 'succeeded'
        review = adjudicator['result']['summary']['alpha_strategy_review']
        assert review['method_adjudication']['decision'] == 'repair'
        original = task['input_contract']
        assert digest(original) == state['binding']['contract_digest']
        assert original['proposal'] == state['proposal'] and state['repairs'] == 0
        mandates = call('GET', '/v1/research/alpha-discovery/mandates')
        old = next(m for m in mandates if m['id'] == original['mandate_id'])
        now = datetime.now(timezone.utc)
        payload = deepcopy(old['specification'])
        payload.pop('authority_boundary', None)
        payload['dataset_bindings'] = [{k: v for k, v in b.items()
            if k in AlphaDatasetBinding.model_fields} for b in payload['dataset_bindings']]
        payload.update(mandate_key=KEY, created_by='codex-loop-recovery', discovery_enabled=False,
            valid_from=now.isoformat(), valid_until=(now + timedelta(hours=8)).isoformat(),
            budget=old['budget'], objective=
            'Continue the independently adjudicated temporal-definition repair from expired task ' + TASK +
            '. Preserve Bulletproof 82f9557, question, experiment, data, windows, all support minima and '
            'byte-replay obligations. A separately activated two-hour method session may use only the '
            'unspent 30 model calls plus two explicitly additional calls (32 total including staged reading), '
            'six tools, two corrections and 1500000 '
            'work units, followed by fresh independent specification and causality reviews and bounded '
            'review-driven recovery. Explicitly allow temporal clarification in uncertainty_procedure '
            'in addition to estimator, falsification_rule and event_support_rationale; no mathematical '
            'change or requirement weakening. Carry the actual adjudication and checkpoint evidence, '
            'preserve all historical charges, and do not repeat consumed adjudication. No discovery, '
            'engineering, shared-code writes, calibration, backtests, orders, capital or promotion. '
            'Campaign activation and any later engineering authority remain separate.')
        payload = AlphaResearchMandateCreate.model_validate(payload).model_dump(mode='json')
        mandate = next((m for m in mandates if m['mandate_key'] == KEY), None)
        prospective = mandate or {'id': old['id'], 'mandate_digest': digest(payload),
                                  'valid_until': payload['valid_until']}
        contract = deepcopy(original)
        contract['evidence_catalog'].update(deepcopy(state['evidence']))
        custody = dict(schema_version='method-expiry-successor-custody-v1',
            parent_task_id=TASK, checkpoint_digest=envelope['digest'],
            historical_charges={k: state[k] for k in ('model_calls','tool_calls','repairs','reserved_work')},
            adjudication_task_id=ADJUDICATOR, adjudication=review,
            runtime_probe=runtime, staged_reading_reference={
                'checkpoint_digest': envelope['digest'], 'location': 'state/evidence_processing',
                'digest': digest(state.get('evidence_processing'))},
            instruction=payload['objective'], scientific_approval=False, execution_authority=False)
        contract['evidence_catalog'][digest(custody)] = custody
        contract['dependencies']['expiry_successor_custody'] = digest(custody)
        for cap, used in [('max_model_calls','model_calls'), ('max_tool_calls','tool_calls'),
                          ('max_repairs','repairs'), ('max_work_units','reserved_work')]:
            contract['policy'][cap] -= state[used]
        contract['policy']['max_model_calls'] += 2
        contract['policy']['max_duration_seconds'] = 7200
        contract['policy']['allowed_method_fields'].append('uncertainty_procedure')
        contract.update(mandate_id=prospective['id'], mandate_digest=prospective['mandate_digest'],
            valid_until=min(now + timedelta(hours=2), datetime.fromisoformat(
                prospective['valid_until'].replace('Z', '+00:00'))).isoformat())
        contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
        WorkerContract.model_validate(contract)
        require_dependency_closure(contract)
        assert contract['proposal'] == original['proposal']
        assert contract['requirements'] == original['requirements']
        assert all(contract['evidence_catalog'][k] == v for k,v in state['evidence'].items())
        probe = SimpleNamespace(policy=MethodEpisodePolicy.model_validate(contract['policy']),
            binding=state['binding'], initial_evidence=contract['evidence_catalog'],
            requirements=contract['requirements'],
            investigation_catalog=tool_catalog(contract['policy']['investigation_tools']))
        preview = deepcopy(state)
        preview.update(model_calls=0, tool_calls=1, repairs=0, reserved_work=250000,
            evidence=contract['evidence_catalog'], evidence_processing={'binding':state['binding'],
            'documents':[], 'receipts':[], 'corrections':[]})
        pages = MethodEpisode._context(probe, preview)['_evidence_stage']['remaining_pages']
        print(json.dumps(dict(validated=True, checkpoint_digest=envelope['digest'],
            evidence_documents=len(contract['evidence_catalog']), initial_reading_pages=pages,
            proposal_unchanged=True, requirements_unchanged=True, policy=contract['policy'])))
        assert pages + 6 <= contract['policy']['max_model_calls'], f'{pages} reading pages leave insufficient repair capacity'
        if mandate is None and args.register_mandate:
            mandate = call('POST', '/v1/research/alpha-discovery/mandates', payload)
        if mandate:
            print(json.dumps({k:mandate.get(k) for k in
                ('id','mandate_key','mandate_digest','status','valid_until')}))
        if args.register_campaign:
            assert mandate and mandate['status'] == 'active', 'Exact mandate approval required'
            assert now < datetime.fromisoformat(mandate['valid_until'].replace('Z', '+00:00'))
            parent = call('GET', '/v1/research/alpha-campaigns/' + PARENT)
            cp = {k:deepcopy(v) for k,v in parent['specification'].items()
                  if k in AlphaCampaignCreate.model_fields}
            cp.update(campaign_key=KEY.replace('ALPHA004-', ''), created_by='codex-loop-recovery',
                objective=mandate['specification']['objective'], budget=parent['budget'],
                research_mandate_id=mandate['id'], research_mandate_digest=mandate['mandate_digest'],
                dataset_bindings=payload['dataset_bindings'],
                method_dispute_policy=None, method_design_requests={contract['candidate_id']:contract})
            cp = AlphaCampaignCreate.model_validate(cp).model_dump(mode='json')
            existing = next((c for c in call('GET','/v1/research/alpha-campaigns?limit=50')
                             if c['campaign_key'] == cp['campaign_key']), None)
            campaign = existing or call('POST', '/v1/research/alpha-campaigns', cp)
            print(json.dumps({'campaign':{k:campaign.get(k) for k in
                ('id','campaign_key','campaign_digest','status')}}))


if __name__ == '__main__':
    main()
