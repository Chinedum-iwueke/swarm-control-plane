"""Recover a saved completion locally and prepare zero-author-call review authority.

This never changes the failed task's status or activates a campaign. The historical
publication failure and spent budgets remain recorded. Native refresh/review require
the separately approved successor, not a fabricated successful historical task.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
from app.schemas.alpha_campaign import AlphaCampaignCreate, AlphaDatasetBinding
from app.schemas.method_task import MethodTaskContract
from app.services.alpha_method_tasks import verified_method_result
from app.services.graph import digest_document as digest
from app.services.method_dependency_handoff import require_dependency_closure
from swarm_worker.method_task import MethodTaskContract as WorkerContract
from swarm_worker.models import WorkflowCompletionResult
from swarm_worker.artifact_publication import publish_inventory, publication_records, save_publication_checkpoint, MANIFEST_PATH

TASK = 'd968f122-91cf-4459-a759-9af1f71de6b9'
PARENT = '1e105801-03ae-4bc6-8e98-9e5caedc50d6'
KEY = 'AEP-DISTINCT-PUBLICATION-REVIEW-20261211'
WORKSPACE = Path('/home/omenka/Projects/swarm-agent-workspaces/AM-11bafaf1afd0637bbe074257dcdf2bb2c06757b9-d968f122-91cf-4459-a759-9af1f71de6b9')


def prepare(call, register=False):
    task = call('GET', '/v1/tasks/' + TASK)['task']
    assert task['status'] == 'failed', 'Do not rewrite historical task state'
    parent = call('GET', '/v1/research/alpha-campaigns/' + PARENT)
    mandate = next(m for m in call('GET', '/v1/research/alpha-discovery/mandates')
                   if m['id'] == parent['specification']['research_mandate_id'])
    attempts = list(WORKSPACE.glob('attempt-1-execution-*'))
    assert len(attempts) == 1
    root = attempts[0]
    saved = json.loads((root / 'artifacts/method-episode-result.json').read_text())
    checkpoint = json.loads((WORKSPACE / 'method-episode/state.json').read_text())
    assert digest(checkpoint['state']) == checkpoint['digest']
    # Exercise the exact consumer validator on an offline completion candidate.
    # This is NOT a persisted success, acceptance, or review receipt.
    verification = SimpleNamespace(id=TASK, input_contract=task['input_contract'], status='succeeded',
                                    result={'summary': {'method_episode': saved}})
    result = verified_method_result(verification)
    assert result['state'] == checkpoint['state']
    assert result['state']['status'] == 'ready_for_independent_review'
    paths = ['artifacts/method-episode-result.json'] + sorted(
        path.relative_to(root).as_posix() for path in (root / 'artifacts').rglob('*.downstream-delivery.json'))
    references = publish_inventory(root, paths, primary=paths[0])
    records = list(publication_records(root))
    manifest = json.loads((root / MANIFEST_PATH).read_text())
    completion = WorkflowCompletionResult(workflow='alpha-method-design', repository=task['input_contract']['repository'],
        base_commit=task['input_contract']['base_ref'], task_attempt=task['attempt_count'],
        total_duration_seconds=(datetime.fromisoformat(task['completed_at']) - datetime.fromisoformat(task['started_at'])).total_seconds(),
        steps=[], success=True, artifacts=references, summary={'method_episode': saved})
    binding = dict(task_id=TASK, attempt=task['attempt_count'], source=completion.base_commit,
        workflow=completion.workflow, contract_digest=digest(task['input_contract']))
    save_publication_checkpoint(root, binding, completion.model_dump(mode='json'))
    receipt = dict(schema_version='saved-method-publication-recovery-v1', task_id=TASK,
        parent_campaign_id=PARENT, result_digest=result['result_digest'], checkpoint_digest=checkpoint['digest'],
        manifest=next(record for record in records if record['path'] == MANIFEST_PATH),
        inventory_sha256=manifest['inventory_sha256'], artifact_count=manifest['artifact_count'],
        historical_charges={key:result['state'][key] for key in ('model_calls','tool_calls','repairs','reserved_work')},
        recovery_model_calls=0, canonical_task_status='failed', scientific_approval=False, execution_authority=False,
        qualification='Local checkpoint and publication inventory verified; no historical status rewrite. '
            'Fresh native handoff and independent review require explicit successor activation.')
    contract = deepcopy(task['input_contract'])
    contract['proposal'] = deepcopy(result['state']['proposal'])
    contract['evidence_catalog'].update(deepcopy(result['state']['evidence']))
    contract['evidence_catalog'][digest(receipt)] = receipt
    contract['dependencies']['publication_recovery'] = digest(receipt)
    contract['findings_digest'] = digest(receipt)
    now = datetime.now(timezone.utc)
    assert mandate['status'] == 'active'
    expiry = min(now + timedelta(hours=2), datetime.fromisoformat(mandate['valid_until'].replace('Z', '+00:00')))
    assert now < expiry
    contract['valid_until'] = expiry.isoformat()
    contract['policy'].update(max_model_calls=0, max_repairs=0, max_tool_calls=1,
        max_work_units=250000, max_duration_seconds=7200, investigation_tools=[])
    contract['investigation_obligations'] = []
    contract['infrastructure_diagnosis'] = None
    contract = MethodTaskContract.model_validate(contract).model_dump(mode='json')
    WorkerContract.model_validate(contract)
    require_dependency_closure(contract)
    assert contract['requirements'] == task['input_contract']['requirements']
    assert contract['proposal'] == result['state']['proposal']
    cp = {key:deepcopy(value) for key,value in parent['specification'].items() if key in AlphaCampaignCreate.model_fields}
    cp['dataset_bindings'] = [{key:value for key,value in item.items() if key in AlphaDatasetBinding.model_fields}
                              for item in cp['dataset_bindings']]
    cp.update(campaign_key=KEY, created_by='codex-loop-recovery', budget=parent['budget'],
        objective='Publication recovery and review-only successor for retained numerical-definition correction. '
            'Preserve exact corrected proposal, all evidence and historical charges. Zero new author calls or '
            'corrections, one native static refresh, then fresh independent specification and causality reviews. '
            'No engineering, calibration, backtests, orders or promotion. Historical failed task stays immutable.',
        method_design_requests={contract['candidate_id']:contract})
    cp = AlphaCampaignCreate.model_validate(cp).model_dump(mode='json')
    output = dict(recovery=receipt, transport_references=len(references),
                  method_deadline=expiry.isoformat(), registered=False)
    if register:
        existing = next((c for c in call('GET', '/v1/research/alpha-campaigns?limit=200')
                         if c['campaign_key'] == KEY), None)
        campaign = existing or call('POST', '/v1/research/alpha-campaigns', cp)
        output.update(registered=True, campaign={key:campaign.get(key) for key in
            ('id','campaign_key','campaign_digest','status')})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--register', action='store_true')
    args = parser.parse_args()
    with httpx.Client(base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
            headers={'Authorization':'Bearer '+os.environ['SWARM_ORCHESTRATOR_TOKEN']}, timeout=120) as client:
        def call(method, path, payload=None):
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            return response.json()
        print(json.dumps(prepare(call, args.register), sort_keys=True))


if __name__ == '__main__':
    main()
