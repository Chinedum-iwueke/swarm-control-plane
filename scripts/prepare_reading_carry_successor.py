"""Prepare a storage successor from verified staged readings; never approve or execute."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from app.services.alpha_method_tasks import verified_method_result, verify_reading_parent
from app.contracts.evidence_processing import reading_carry, encoded
from swarm_worker.evidence_processing import inherited_readings, pending_pages, plan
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


TASK = 'e6cec015-0de3-4fcb-a9c3-16fb461e3bb7'
KEY = 'ALPHA004-AEP-READING-CARRY-20261212'
PARENT = 'eba86b44-d041-4826-b855-4b44a158494e'


def main():
    global TASK, KEY, PARENT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interrupted-review', action='store_true')
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--token-file', type=Path, required=True)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--register-mandate', action='store_true')
    parser.add_argument('--register-campaign', action='store_true')
    args = parser.parse_args()
    if args.interrupted_review:
        TASK = '5a584f24-47eb-4807-bef0-275491be61b6'
        KEY = 'ALPHA004-AEP-READING-RESUME-20261212'
        PARENT = 'a5d3e626-2649-4d6e-900e-50dd695afb0d'
    envelope = json.loads(args.checkpoint.read_text())
    state = envelope['state']
    assert digest(state) == envelope['digest']
    assert state['binding']['task_id'] == TASK
    with httpx.Client(base_url=args.api_url.rstrip('/'), timeout=120,
            headers={'Authorization': 'Bearer ' + args.token_file.read_text().strip()}) as client:
        def call(method, path, body=None):
            response = client.request(method, path, json=body)
            response.raise_for_status()
            return response.json()
        task = call('GET', '/v1/tasks/' + TASK)['task']
        prior = SimpleNamespace(**task)
        original = task['input_contract']
        if args.interrupted_review:
            from swarm_worker.evidence_processing import validate_state_progress, digest as fingerprint
            validate_state_progress(state, original)
            progress = state['evidence_processing']
            if (task['status'] != 'failed' or task['failure']['error_category'] != 'executor_ConnectionError'
                    or state['reason'] != 'reading_recovered_awaiting_authority'
                    or not state['events'][-1].get('recovered_from_output')
                    or fingerprint(original) != progress['binding']['contract_digest']):
                raise ValueError('Interrupted reading custody mismatch')
            recovery = dict(checkpoint=envelope['digest'], binding=progress['binding'],
                receipts=progress['receipts'], charges=dict(max_model_calls=state['model_calls'],
                max_tool_calls=state['tool_calls'], max_repairs=state['repairs'], max_work_units=state['reserved_work']))
            carry = dict(original['reading_carry'], interrupted=recovery)
        else:
            result = verified_method_result(prior)
            if digest(result['state']) != envelope['digest']:
                raise ValueError('Local checkpoint differs from registered task')
            carry = reading_carry(result)
        if original['proposal'] != state['proposal']:
            raise ValueError('Proposal changed')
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
            'Resume method-only repair after storage deferral on task ' + TASK +
            '. Bind Bulletproof 82f9557, unchanged science, data, windows, support minima and replay '
            'requirements. Carry all 26 verified reading receipts for 128 unchanged documents. '
            'Retain all historical charges. Separately activate up to two hours, four unspent model '
            'calls, five tools, two targeted corrections and 1250000 work units. Native static validation '
            'and fresh independent specification and causality reviews required. Bounded review-driven '
            'recovery only within remaining limits. No repeat adjudication, discovery, engineering, '
            'calibration, backtests, capital, orders or promotion.')
        if args.interrupted_review:
            payload.update(interrupted_reading_digest=fingerprint(recovery),
                campaign_activation_policy='explicit_founder', valid_until=old['valid_until'],
                objective='Resume interrupted reading on task ' + TASK + '. ' +
                old['specification']['objective'].split('Separately activated')[0] +
                'Separately activate up to two hours with one verified page carried forward, '
                'seven remaining model calls, five tools, two corrections and 1250000 work units. '
                'Native static checks and fresh specification and causality reviews required. '
                'Post-review recovery within remaining limits only. No repeat adjudication, discovery, '
                'engineering, calibration, backtests, capital, orders or promotion.')
        payload = AlphaResearchMandateCreate.model_validate(payload).model_dump(mode='json')
        mandate = next((m for m in mandates if m['mandate_key'] == KEY), None)
        prospective = mandate or {'id': old['id'], 'mandate_digest': digest(payload),
                                  'valid_until': payload['valid_until']}
        contract = deepcopy(original)
        contract['reading_carry'] = carry
        for cap, used in [('max_model_calls','model_calls'), ('max_tool_calls','tool_calls'),
                          ('max_repairs','repairs'), ('max_work_units','reserved_work')]:
            contract['policy'][cap] -= state[used]
        policy = contract['policy']
        limits = [7,5,2,1250000] if args.interrupted_review else [4,5,2,1250000]
        if [policy[k] for k in ('max_model_calls','max_tool_calls','max_repairs','max_work_units')] != limits:
            raise ValueError('Unexpected unspent budget')
        contract.update(mandate_id=prospective['id'], mandate_digest=prospective['mandate_digest'],
            valid_until=min(now + timedelta(hours=2), datetime.fromisoformat(
                prospective['valid_until'].replace('Z', '+00:00'))).isoformat())
        contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
        WorkerContract.model_validate(contract)
        require_dependency_closure(contract)
        assert contract['proposal'] == original['proposal']
        assert contract['requirements'] == original['requirements']
        if not args.interrupted_review:
            assert all(contract['evidence_catalog'][k] == v for k,v in state['evidence'].items())
            verify_reading_parent(SimpleNamespace(get=lambda _, key: prior if str(key)==TASK else None), contract)
        binding = dict(task_id='preview', contract_digest=digest(contract),
            source_commit=contract['base_ref'], mandate_digest=contract['mandate_digest'],
            findings_digest=contract['findings_digest'])
        if args.interrupted_review:
            receipts = recovery['receipts']
        else:
            receipts = inherited_readings(carry, contract['evidence_catalog'], state['findings'], binding)
            _, units = plan(contract['evidence_catalog'], binding)
            if len(receipts)!=26 or pending_pages(units, receipts, carry['binding']):
                raise ValueError('Incomplete reading coverage')
        probe = SimpleNamespace(policy=MethodEpisodePolicy.model_validate(policy), binding=binding,
            initial_evidence=contract['evidence_catalog'], requirements=contract['requirements'],
            reading_carry=carry, investigation_catalog=tool_catalog(policy['investigation_tools']))
        preview = dict(proposal=contract['proposal'], evidence=state['evidence'],
            findings=state['findings'], model_calls=0, tool_calls=1, reserved_work=250000,
            repairs=0, events=[])
        context = MethodEpisode._context(probe, preview)
        if args.interrupted_review:
            page = context['_evidence_stage']
            if (page['remaining_pages'] != 1 or len(receipts) != 1 or
                    set(page['units']).intersection(receipts[0]['unit_digests'])):
                raise ValueError('Unexpected resumed page assignment')
        elif context['_evidence_read_complete']['notes'] != state['evidence_processing']['receipts']:
            raise ValueError('Reading notes differ')
        print(dict(receipts=len(receipts), contract_bytes=len(encoded(contract)),
                   context_bytes=len(encoded(context)), reading_pages=int(args.interrupted_review), carry_digest=digest(carry)))
        if mandate is None and args.register_mandate:
            mandate = call('POST', '/v1/research/alpha-discovery/mandates', payload)
        if mandate:
            print(json.dumps({k:mandate.get(k) for k in
                ('id','mandate_key','mandate_digest','status','valid_until')}))
        if args.register_campaign and (not mandate or mandate['status'] != 'active' or now >= datetime.fromisoformat(mandate['valid_until'].replace('Z', '+00:00'))):
            raise ValueError('Current exact mandate approval required')
        if args.register_campaign:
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
