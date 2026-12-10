"""Replace read-only commissioning with prospective, bounded candidate repairs.

Validation is read-only by default. Registration never approves authority or
activates a campaign. Cancellation targets only the exact unactivated R2.
"""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
import argparse
import json
import os

import httpx
from app.schemas.alpha_campaign import AlphaCampaignCreate, AlphaDatasetBinding
from app.schemas.alpha_discovery import AlphaResearchMandateCreate
from app.schemas.method_task import MethodTaskContract
from app.services.alpha_method_tasks import verified_method_result
from app.services.graph import digest_document as digest
from app.services.method_dependency_handoff import require_dependency_closure
from swarm_worker.method_task import MethodTaskContract as WorkerContract
from swarm_worker.method_episode import MethodEpisode, MethodEpisodePolicy
from swarm_worker.recovery_investigation import catalog as tool_catalog

PARENT = 'e1e4385d-bc3f-4d50-835e-40dfd738877c'
PARENT_DIGEST = 'ee836582bcd0efdd90137b0dfb27a400bc03b7ee2112df95dc4ae1d47dd4f761'
KEY = 'ALPHA004-AEP-BOUNDED-CANDIDATE-REPAIR-20261210'
CKEY = 'AEP-DISTINCT-BOUNDED-CANDIDATE-REPAIR-20261210'
RELEASE = '114af5f81c2a51b963393e9c9318f8f5519c0743'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--register-mandate', action='store_true')
    parser.add_argument('--register-campaign', action='store_true')
    parser.add_argument('--cancel-read-only', action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
            headers={'Authorization': 'Bearer ' + os.environ['SWARM_ORCHESTRATOR_TOKEN']}, timeout=120) as client:
        def call(method, path, payload=None):
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            return response.json()

        parent = call('GET', '/v1/research/alpha-campaigns/' + PARENT)
        assert parent['campaign_digest'] == PARENT_DIGEST
        assert parent['status'] in {'awaiting_activation', 'cancelled'}
        assert parent.get('activated_at') is None, 'Do not replace a running episode implicitly'
        original = next(iter(parent['specification']['method_design_requests'].values()))
        contract = deepcopy(original)
        task = call('GET', '/v1/tasks/b0ac2a13-0d44-4892-a553-0f3759211433')['task']
        result = verified_method_result(SimpleNamespace(**task))
        state = result['state']
        assert state['model_calls'] == 0 and state['repairs'] == 0 and state['tool_calls'] == 1
        assert contract['proposal'] == state['proposal']
        now = datetime.now(timezone.utc)
        deadline = datetime.fromisoformat(contract['valid_until'].replace('Z', '+00:00'))
        assert (deadline - now).total_seconds() > 1800, 'Prepare fresh time authority if too little remains'
        contract['policy'].pop('investigation_only', None)
        contract['policy']['max_repairs'] = 2
        assert contract['policy']['max_model_calls'] == 32
        assert contract['policy']['max_tool_calls'] == 7
        assert contract['policy']['max_work_units'] == 1750000
        contract['infrastructure_diagnosis']['control_plane_commit'] = RELEASE
        amendment = dict(schema_version='bounded-candidate-repair-authority-v1',
            superseded_campaign_id=PARENT, superseded_campaign_digest=PARENT_DIGEST,
            retained_task_id=task['id'], retained_result_digest=result['result_digest'],
            old_contract_digest=digest(original), source_inspection_commit=RELEASE,
            historical_charges={k: state[k] for k in ('model_calls', 'tool_calls', 'repairs', 'reserved_work')},
            instruction='This prospective authority replaces the historical read-only restriction. '
                'Investigate current review findings, select appropriate evidence/tools, and make up to '
                'two targeted corrections within the existing allowed_method_fields. Preserve frozen '
                'question, estimand, controls, support minima, data and windows. Existing reviewed '
                'design-choice revision rules continue to apply; do not invent support or change '
                'protected requirements. Every correction must pass the registered native checks '
                'and fresh independent specification and causality reviews. Use remaining allowance '
                'for automatic review-driven correction when permitted. Shared-code repairs remain '
                'unverified proposals for separate verification and release; no arbitrary sandbox '
                'code execution or production mutation is available. Earlier no-correction instructions '
                'remain historical evidence, not operative authority for this new campaign.',
            success_criteria=['Agent selects and performs a supported correction without chat-supplied scientific edits',
                'Native checks and fresh separate specification/causality reviews accept the corrected artifact',
                'Permitted review-driven recovery and handoff occur without manual reconciliation',
                'No weakening of frozen requirements or hidden budget reset'],
            scientific_approval=False, execution_authority=False)
        contract['evidence_catalog'][digest(amendment)] = amendment
        contract['dependencies']['infrastructure_commissioning'] = digest(amendment)
        contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
        WorkerContract.model_validate(contract)
        require_dependency_closure(contract)
        assert contract['proposal'] == original['proposal']
        assert contract['requirements'] == original['requirements']
        assert all(contract['evidence_catalog'].get(k) == v for k, v in original['evidence_catalog'].items())
        probe = SimpleNamespace(policy=MethodEpisodePolicy.model_validate(contract['policy']),
            binding=state['binding'], initial_evidence=contract['evidence_catalog'],
            requirements=contract['requirements'], investigation_catalog=tool_catalog(contract['policy']['investigation_tools']))
        fresh = deepcopy(state)
        fresh.update(model_calls=0, tool_calls=1, reserved_work=250000, evidence=contract['evidence_catalog'])
        context = MethodEpisode._context(probe, fresh)
        assert context['action_capacity']['correct_then_diagnose']
        pages = context['_evidence_stage']['remaining_pages']
        assert pages + 10 <= contract['policy']['max_model_calls']
        mandates = call('GET', '/v1/research/alpha-discovery/mandates')
        old = next(v for v in mandates if v['id'] == original['mandate_id'])
        mandate = next((v for v in mandates if v['mandate_key'] == KEY), None)
        objective = ('Bounded candidate-repair commissioning replacing unactivated read-only R2. '
            'Preserve Bulletproof ' + contract['base_ref'] + ', the current proposal as starting point, '
            'all frozen scientific requirements, data, windows and historical charges. Permit TWO '
            'new targeted method correction slots within existing allowed fields, using only the '
            'unspent 32 model calls including staged reading, seven tools and 1750000 reserved work '
            'units, with the original method deadline ' + deadline.isoformat() + '. Read-only '
            'infrastructure inspection binds control-plane ' + RELEASE + ' and approved native '
            'files. After correction require native checks and fresh independent specification '
            'and causality review; permit bounded automatic review-driven recovery without resetting '
            'allowances. If unresolved, allow at most one independent escalation assessment. '
            'Earlier no-correction directives are historical, not current authority. Accepted methods '
            'may hand off to the existing next-stage authorization gate only. No discovery, strategy '
            'engineering, shared-code writes, arbitrary sandbox execution, calibration, backtests, '
            'capital, orders, source release or promotion. Exact campaign activation remains separate.')
        mp = deepcopy(old['specification'])
        mp.pop('authority_boundary', None)
        if mp.get('discovery_catalog'):
            for key in ('execution_authority', 'one_year_candidate_count'):
                mp['discovery_catalog'].pop(key, None)
        mp['dataset_bindings'] = [{k: v for k, v in item.items() if k in AlphaDatasetBinding.model_fields}
                                  for item in mp['dataset_bindings']]
        mp.update(mandate_key=KEY, created_by='codex-loop-recovery', objective=objective,
            valid_from=now.isoformat(), valid_until=old['valid_until'], budget=old['budget'], discovery_enabled=False)
        mp = AlphaResearchMandateCreate.model_validate(mp).model_dump(mode='json')
        print(json.dumps({'initial_reading_pages': pages, 'contract_bytes': len(json.dumps(contract).encode()),
            'evidence_documents': len(contract['evidence_catalog']), 'policy': contract['policy'],
            'protected_science_unchanged': True, 'historical_evidence_unchanged': True,
            'method_deadline': contract['valid_until']}), flush=True)
        if args.cancel_read_only and parent['status'] == 'awaiting_activation':
            cancelled = call('POST', '/v1/research/alpha-campaigns/' + PARENT + '/cancel', dict(
                expected_campaign_digest=PARENT_DIGEST, actor='founder-operator',
                reason='Founder requested replacing unactivated read-only R2 with explicitly bounded candidate-repair authority in chat on December 10, 2026. Preserve this proposal and all prior history; no task was activated.'))
            print(json.dumps({'superseded_read_only_status': cancelled['status']}), flush=True)
        if args.register_mandate and mandate is None:
            mandate = call('POST', '/v1/research/alpha-discovery/mandates', mp)
        if mandate:
            print(json.dumps({'mandate': {k: mandate.get(k) for k in
                ('id', 'mandate_key', 'mandate_digest', 'status', 'valid_until')}}), flush=True)
        if args.register_campaign:
            assert mandate and mandate['status'] == 'active', 'Exact mandate approval required'
            contract.update(mandate_id=mandate['id'], mandate_digest=mandate['mandate_digest'])
            cp = {k: deepcopy(v) for k, v in parent['specification'].items() if k in AlphaCampaignCreate.model_fields}
            cp.update(campaign_key=CKEY, created_by='codex-loop-recovery', budget=parent['budget'],
                objective=mandate['specification']['objective'], research_mandate_id=mandate['id'],
                research_mandate_digest=mandate['mandate_digest'], dataset_bindings=mp['dataset_bindings'],
                method_design_requests={contract['candidate_id']: contract})
            existing = next((v for v in call('GET', '/v1/research/alpha-campaigns?limit=200') if v['campaign_key'] == CKEY), None)
            campaign = existing or call('POST', '/v1/research/alpha-campaigns', AlphaCampaignCreate.model_validate(cp).model_dump(mode='json'))
            print(json.dumps({'campaign': {k: campaign.get(k) for k in ('id', 'campaign_key', 'campaign_digest', 'status')}}))


if __name__ == '__main__':
    main()
