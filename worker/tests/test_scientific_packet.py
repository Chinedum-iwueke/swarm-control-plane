from copy import deepcopy
from pathlib import Path
import base64
import random
import pytest
from swarm_worker.scientific_packet import pack, unpack, STORAGE_BYTES


def test_incompressible_result_uses_segments_without_changing_content():
    from swarm_worker.method_result_transport import encode, decode, digest
    from swarm_worker.models import WorkflowExecutionResult
    value = dict(schema_version='method-task-result-v2', contract_digest='a'*64,
        scientific_approval=False, execution_authority=False,
        retained=base64.b64encode(random.Random(7).randbytes(400000)).decode())
    value['result_digest'] = digest(value)
    encoded = encode(value)
    assert encoded['schema_version'] == 'scientific-packet-v1'
    assert decode(encoded) == value
    WorkflowExecutionResult(workflow='alpha-method-design', repository='bulletproof_bt',
        base_commit='a'*40, task_attempt=1, total_duration_seconds=0, steps=[], success=True,
        summary={'method_episode': encoded})


@pytest.mark.parametrize('defect', ['missing', 'reorder', 'digest', 'purpose', 'authority', 'duplicate'])
def test_segmented_packet_fails_closed(defect):
    packet = pack({'complete': 'x'*100000}, purpose='test')
    if defect == 'missing': packet['segments'].pop()
    if defect == 'reorder': packet['segments'].reverse()
    if defect == 'digest': packet['segments'][0]['sha256'] = '0'*64
    if defect == 'purpose': packet['purpose'] = 'other'
    if defect == 'authority': packet['execution_authority'] = True
    if defect == 'duplicate': packet['segments'][1] = deepcopy(packet['segments'][0])
    with pytest.raises(ValueError):
        unpack(packet, purpose='test')


def test_storage_budget_is_explicit_not_truncation():
    with pytest.raises(ValueError, match='await capacity'):
        pack({'full': 'x'*STORAGE_BYTES}, purpose='test')


def test_three_runtime_copies_match():
    root = Path(__file__).resolve().parents[2]
    content = (root/'worker/src/swarm_worker/scientific_packet.py').read_bytes()
    assert content == (root/'backend/app/contracts/scientific_packet.py').read_bytes()
    assert content == (root.parent/'bulletproof_bt/src/bt/governance/scientific_packet.py').read_bytes()
