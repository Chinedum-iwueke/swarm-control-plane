import hashlib
import json
from types import SimpleNamespace

import pytest

from swarm_worker.downstream_contract import STAGES, deliver, digest


@pytest.mark.parametrize('stage', STAGES)
def test_delivery_records_exact_bound_prompt_without_granting_authority(tmp_path, stage):
    workspace = SimpleNamespace(artifacts=tmp_path, plan=SimpleNamespace(
        resolved_base_commit='a'*40, repository='bulletproof_bt', task_id='task', attempt_number=2))
    prompt = deliver('Original requirements remain intact.', workspace, stage=stage,
        name='call', binding={'mandate_digest': 'b'*64})
    trace = json.loads((tmp_path/'call.downstream-delivery.json').read_text())
    assert prompt.endswith('Original requirements remain intact.')
    assert trace['contract_digest'] == digest(trace['contract'])
    assert trace['delivered_prompt_sha256'] == hashlib.sha256(prompt.encode()).hexdigest()
    assert trace['contract']['execution_authority'] is False
    assert trace['contract']['examples'] == []
    assert trace['contract']['binding']['mandate_digest'] == 'b'*64
    assert trace['attempt'] == 2
    with pytest.raises(FileExistsError):
        deliver('Changed', workspace, stage=stage, name='call')


def test_unknown_stage_rejected_before_writing(tmp_path):
    with pytest.raises(ValueError):
        deliver('input', SimpleNamespace(artifacts=tmp_path), stage='invented', name='call')
    assert not list(tmp_path.iterdir())
