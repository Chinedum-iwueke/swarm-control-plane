from copy import deepcopy
from pathlib import Path
import pytest

from swarm_worker.investigation_capabilities import preflight
from swarm_worker.method_task import MethodTaskContract
from test_alpha_method_design import contract, fixture, AlphaMethodDesignExecutor, WorkflowLoader


def obligation():
    return dict(requirement='runtime', source='runtime_identity', tool='inspect_numerical_runtime',
        stage='method', owner='runtime custodian', recovery_condition='Bind a numerical runtime observation and expose the approved inspection tool')


def configured():
    value = contract('a'*40)
    value['requirements']['runtime'] = 'Identify the available native numerical build; not proof of replay.'
    value['investigation_obligations'] = [obligation()]
    return value


def test_mirror_and_legacy_serialization():
    root = Path(__file__).parents[2]
    assert (root/'worker/src/swarm_worker/investigation_capabilities.py').read_bytes() == (root/'backend/app/contracts/investigation_capabilities.py').read_bytes()
    assert 'investigation_obligations' not in MethodTaskContract.model_validate(contract('a'*40)).model_dump(mode='json')
    assert preflight(contract('a'*40))['mapping_present'] is False


def test_capability_and_stage_are_distinct():
    value = configured()
    assert preflight(value)['gaps'] == [obligation()]
    value['policy']['investigation_tools'] = ['inspect_numerical_runtime']
    assert preflight(value)['gaps'] == []
    MethodTaskContract.model_validate(value)
    value['policy']['investigation_tools'] = []
    value['investigation_obligations'][0]['stage'] = 'engineering'
    assert not preflight(value)['gaps']
    assert len(preflight(value)['later_stage_obligations']) == 1


def test_literature_cannot_establish_runtime_identity():
    value = configured()
    value['investigation_obligations'][0]['tool'] = 'search_evidence'
    with pytest.raises(ValueError, match='cannot establish'):
        preflight(value)


@pytest.mark.asyncio
async def test_missing_capability_defers_before_model_or_native_call(tmp_path, monkeypatch):
    engineering, task, _, workspace = fixture(tmp_path, '1', 1)
    task.input_contract = configured()
    task.input_contract['base_ref'] = workspace.metadata.resolved_base_commit
    workflow = WorkflowLoader(Path(__file__).parents[1]/'workflows').load('alpha-method-design')
    async def permit():
        return {'allowed': True}
    async def forbidden(*args, **kwargs):
        pytest.fail('Capability gap must stop before native or model inference')
    async def heartbeat(_):
        pass
    monkeypatch.setattr('swarm_worker.executors.alpha_method_design.model_capacity_permit', permit)
    monkeypatch.setattr('swarm_worker.executors.alpha_method_design.NativeDiagnosticClient.run', forbidden)
    engineering._run_codex = forbidden
    executor = AlphaMethodDesignExecutor(engineering, python=Path('/unused'), effective_uid=lambda:1000)
    result = await executor.execute(task=task, workflow=workflow, workspace=workspace, heartbeat=heartbeat)
    state = result.summary['method_episode']['state']
    assert state['status'] == 'deferred'
    assert state['model_calls'] == 0 and state['repairs'] == 0
    assert state['reason'] == 'await_authority_or_capacity'
    assert any(doc.get('schema_version') == 'investigation-capability-preflight-v1' for doc in state['evidence'].values())
