"""Prepare next-stage authority without approving or activating any work."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from types import SimpleNamespace

import httpx

from app.schemas.alpha_campaign import AlphaDatasetBinding
from app.schemas.alpha_discovery import AlphaResearchMandateCreate
from app.services.alpha_method_tasks import verified_method_result


CAMPAIGN = 'cf6691f5-813d-4357-8a94-6663f7e7ba6a'
CAMPAIGN_DIGEST = '13d96f9df691b3d9c5892623c58e2383dc28b71ef00224a7d323be6a355295c6'
TASK = '3636e4de-2de9-45ad-8bfd-3a527388c85d'
RESULT = 'f76292e293c0daf7b09d1ce68e76a31f455d787fa20a0d0f8a03fe593fb19856'
KEY = 'ALPHA004-AEP-ACCEPTED-CLOCK-ENGINEERING-20261210'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--register', action='store_true')
    args = parser.parse_args()
    with httpx.Client(
        base_url=os.environ['SWARM_API_URL'].rstrip('/').removesuffix('/v1'),
        headers={'Authorization': 'Bearer ' + os.environ['SWARM_ORCHESTRATOR_TOKEN']},
        timeout=90,
    ) as client:
        def get(path):
            response = client.get(path)
            response.raise_for_status()
            return response.json()

        campaign = get('/v1/research/alpha-campaigns/' + CAMPAIGN)
        assert campaign['campaign_digest'] == CAMPAIGN_DIGEST
        task = get('/v1/tasks/' + TASK)['task']
        result = verified_method_result(SimpleNamespace(**task))
        assert task['status'] == 'succeeded' and result['result_digest'] == RESULT
        assert result['state']['status'] == 'ready_for_independent_review'
        blockers = [e for e in campaign['events']
                    if e['event_type'] == 'requirements_handoff_blocked'
                    and e['payload']['method_task_id'] == TASK]
        assert len(blockers) == 1, 'Require the observed, durable handoff boundary first'
        blocker = blockers[0]['payload']
        assert blocker['method_review_accepted'] and len(blocker['review_digests']) == 2
        assert blocker['reason'] == 'missing_requirements_clock_lineage'
        mandates = get('/v1/research/alpha-discovery/mandates')
        previous = next(m for m in mandates if m['id'] == campaign['specification']['research_mandate_id'])
        payload = deepcopy(previous['specification'])
        payload.pop('authority_boundary', None)
        for field in ('execution_authority', 'one_year_candidate_count'):
            if payload.get('discovery_catalog'):
                payload['discovery_catalog'].pop(field, None)
        payload['dataset_bindings'] = [
            {k: v for k, v in binding.items() if k in AlphaDatasetBinding.model_fields}
            for binding in payload['dataset_bindings']]
        now = datetime.now(timezone.utc)
        payload.update(
            mandate_key=KEY, created_by='codex-loop-recovery', discovery_enabled=False,
            valid_from=now.isoformat(), valid_until=(now + timedelta(hours=8)).isoformat(),
            budget=previous['budget'],
            objective=(
                'Source-bound continuation of independently accepted method result ' + RESULT +
                ' from task ' + TASK + '. Preserve Bulletproof ' + task['input_contract']['base_ref'] +
                ', exact accepted scientific definitions, question, controls, support minima, '
                'dataset bytes, smoke/scientific partitions and all historical charges. '
                'Restore explicit admitted research-clock custody using retained provenance or '
                'fresh predictor-only selected-panel coverage evidence under the same source. '
                'Permit one governed coverage replay and one native planning refresh; no outcome '
                'inspection, invented provenance or silent rebinding. If unchanged partitions '
                'cannot be verified, defer with evidence. A separately activated successor may '
                'carry zero method-author corrections, one native diagnostic and fresh independent '
                'specification/causality reviews. Only after complete coverage-bound acceptance, '
                'allow separately task-approved strategy engineering with synthetic tests and '
                'independent code review, capped at eight model calls, two repairs, twelve files, '
                '3200 patch lines and two hours. No broad discovery, scientific-method changes, '
                'real-data calibration, timing probes, market-data smoke or scientific backtests, '
                'source release, capital, orders, shadow or live promotion. Exact campaign activation '
                'and engineering task approval remain separate. The old records remain immutable.'),
        )
        payload = AlphaResearchMandateCreate.model_validate(payload).model_dump(mode='json')
        existing = next((m for m in mandates if m['mandate_key'] == KEY), None)
        if existing:
            assert existing['specification']['objective'] == payload['objective']
            mandate = existing
        elif args.register:
            response = client.post('/v1/research/alpha-discovery/mandates', json=payload)
            response.raise_for_status()
            mandate = response.json()
        else:
            print(json.dumps({'validated': True, 'key': KEY, 'scope': payload['objective']}))
            return
        print(json.dumps({k: mandate.get(k) for k in (
            'id', 'mandate_key', 'mandate_digest', 'status', 'valid_until')}))


if __name__ == '__main__':
    main()
