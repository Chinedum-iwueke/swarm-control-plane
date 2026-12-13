import asyncio
import json
from types import SimpleNamespace
from uuid import UUID

import pytest
from pydantic import ValidationError

from swarm_worker.executors.alpha_strategy_review import (
    AlphaStrategyReviewContract,
    AlphaStrategyReviewExecutor,
    StrategyReviewVerdict,
    review_digest,
)


def contract():
    qualification = {"card": {"claim": "exact card"}, "artifact_bundle": {"strategy_spec": "pinned"}}
    subject = {
        "source_commit": "a" * 40, "producer_agent_ids": ["10000000-0000-4000-8000-000000000001"],
        "card_digest": review_digest(qualification["card"]),
        "artifact_bundle_digest": review_digest(qualification["artifact_bundle"]),
    }
    return {
        "repository": "bulletproof_bt", "workflow": "alpha-strategy-review", "base_ref": "a" * 40,
        "route_id": "20000000-0000-4000-8000-000000000001",
        "assignment_id": "30000000-0000-4000-8000-000000000001",
        "evaluator_agent_id": "40000000-0000-4000-8000-000000000001",
        "evaluator_profile_digest": "e" * 64, "evaluator_package_digest": "f" * 64,
        "review_kind": "strategy_spec", "subject_digest": review_digest(subject),
        "subject": subject, "qualification": qualification, "authority": "review_only_no_execution",
    }


@pytest.mark.asyncio
async def test_review_timeout_publishes_progress_category(tmp_path):
    payload = contract()
    for name in ('artifacts', 'logs', 'repository'):
        (tmp_path / name).mkdir()
    workspace = SimpleNamespace(artifacts=tmp_path/'artifacts', logs=tmp_path/'logs',
        repository=tmp_path/'repository', plan=SimpleNamespace(
            resolved_base_commit=payload['base_ref'], repository='bulletproof_bt',
            task_id='timeout-review', attempt_number=1))

    class Process:
        returncode = None
        stdout = asyncio.StreamReader()

        async def wait(self):
            await asyncio.Event().wait()

    class Runner:
        async def start(self, args, **kwargs):
            assert '--json' in args
            return SimpleNamespace(process=Process())

        async def terminate(self, running, **kwargs):
            running.process.returncode = 0
            running.process.stdout.feed_eof()

    async def heartbeat(_):
        pass

    result = await AlphaStrategyReviewExecutor(codex_home=tmp_path, codex_model='test',
        heartbeat_interval_seconds=1, process_runner=Runner(), effective_uid=lambda:1000).execute(
            task=SimpleNamespace(input_contract=payload, assigned_agent_id=UUID(payload['evaluator_agent_id']),
                attempt_count=1), workspace=workspace,
            workflow=SimpleNamespace(name=payload['workflow'], steps=[], timeout_seconds=0.01), heartbeat=heartbeat)
    assert not result.success and result.steps[0].timed_out
    assert result.termination_reason == 'review_timeout_no_observable_response'
    assert result.summary['review_execution_progress']['first_response_at'] is None


def test_strategy_review_uses_allowlisted_workflow_and_typed_policy():
    from pathlib import Path

    from swarm_worker.policy import _parse_contract
    from swarm_worker.workflows import WorkflowLoader

    parsed = _parse_contract("alpha_strategy_review", contract())
    assert isinstance(parsed, AlphaStrategyReviewContract)
    workflow = WorkflowLoader(Path(__file__).parents[1] / "workflows").load(parsed.workflow)
    assert workflow.task_type == "alpha_strategy_review"
    assert workflow.allowed_repositories == ["bulletproof_bt"]
    assert workflow.steps == []


@pytest.mark.parametrize("change", ["subject", "card", "artifacts", "source", "self", "authority"])
def test_review_contract_rejects_substitution_and_self_review(change):
    payload = contract()
    if change == "subject":
        payload["subject_digest"] = "f" * 64
    elif change == "card":
        payload["qualification"]["card"]["claim"] = "substitute"
    elif change == "artifacts":
        payload["qualification"]["artifact_bundle"] = {}
    elif change == "source":
        payload["base_ref"] = "b" * 40
    elif change == "self":
        payload["evaluator_agent_id"] = payload["subject"]["producer_agent_ids"][0]
    else:
        payload["authority"] = "execute"
    with pytest.raises(ValidationError):
        AlphaStrategyReviewContract.model_validate(payload)


def test_review_cannot_approve_unresolved_findings():
    with pytest.raises(ValidationError, match="unresolved blockers"):
        StrategyReviewVerdict(subject_digest="a" * 64, verdict="approve", checks=["causal timing"],
                              rationale="The causal timing remains unverifiable.", blockers=["future join"])


def test_method_review_focus_does_not_select_historical_proposals():
    from copy import deepcopy
    from swarm_worker.executors.alpha_strategy_review import method_review_focus
    current = {'method': {'estimator': 'Retain frozen effect and precision thresholds.'}}
    packet = {'proposal': current, 'evidence': {'old': {
        'proposal': {'method': {'estimator': 'Remove effect and precision thresholds.'}}}}}
    before = deepcopy(packet)
    focus = method_review_focus(packet)
    assert focus['current_proposal_digest'] == review_digest(current)
    assert focus['current_method_field_digests']['estimator'] == review_digest(current['method']['estimator'])
    assert focus['packet_digest'] == review_digest(packet)
    assert focus['current_proposal'] == current
    assert 'not automatic precedence' in focus['boundary']
    assert 'restoration alone cannot earn acceptance' in focus['boundary']
    assert packet == before


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["approve", "reject"])
@pytest.mark.parametrize("scope", [None, "scientific_requirements", "method_design", "large_method", "sci"])
@pytest.mark.parametrize("evidence_fault", [None, "missing_coverage", "tampered"])
async def test_read_only_reviewer_retains_real_verdict_without_execution_authority(tmp_path, verdict, scope, evidence_fault):
    payload = contract()
    packet = None
    sci = scope == 'sci'
    if sci:
        scope = 'method_design'
    large = scope == "large_method"
    if evidence_fault and not large:
        pytest.skip("File transport fault applies only to large method packets")
    if large:
        scope = "method_design"
    if scope == "method_design":
        evidence = {"kind": "synthetic evidence"}
        packet = {"requirements": {"target": "Exact target"}, "evidence": {review_digest(evidence): evidence},
                  "proposal": {"scientific_identity": {"target": "Exact target"},
                               "support_minima": {}, "method": {"estimator": "Synthetic estimator"}}}
        if sci:
            packet['requirements']['scientific_completeness_v1'] = 'Check all definitions'
        if large:
            packet["native_plan"] = {"details": "unique plan evidence" * 6000}
        payload["qualification"]["artifact_bundle"] = {"method_review_packet": packet}
        payload["subject"]["artifact_bundle_digest"] = review_digest(payload["qualification"]["artifact_bundle"])
    if scope:
        payload["subject"]["review_scope"] = scope
        payload["subject_digest"] = review_digest(payload["subject"])
    for name in ("artifacts", "logs", "repository"):
        (tmp_path / name).mkdir()
    workspace = SimpleNamespace(
        artifacts=tmp_path / "artifacts", logs=tmp_path / "logs", repository=tmp_path / "repository",
        plan=SimpleNamespace(resolved_base_commit=payload["base_ref"], repository='bulletproof_bt', task_id='test-review', attempt_number=1),
    )
    process = SimpleNamespace(returncode=0)

    class Runner:
        async def start(self, args, **kwargs):
            assert args[args.index("--sandbox") + 1] == "read-only"
            assert "--ephemeral" in args
            prompt = kwargs["stdin"].read().decode()
            if not large:
                assert "review_only_no_execution" in prompt
            else:
                retained = json.loads((workspace.artifacts / "review-evidence.json").read_text())
                assert retained["qualification"]["artifact_bundle"]["method_review_packet"] == packet
                assert "evidence_coverage" in prompt
            if scope == "method_design":
                assert "every requirement key checked exactly once" in prompt
                assert review_digest(packet['proposal']) in prompt
                assert 'current_method_field_digests' in prompt
                assert 'Historical proposals and prior rejection receipts remain evidence' in prompt
                assert "Inspect the pinned native implementation" not in prompt
                schema = json.loads((workspace.artifacts / 'strategy-review-schema.json').read_text())
                if sci:
                    assert 'definition.estimator' in prompt
                    assert schema['$defs']['Proof']['properties']['obligation']['enum'] == ['definition.estimator']
                checks = schema['$defs']['MethodVerdict']['properties']['checks']
                assert checks['items']['enum'] == sorted(packet['requirements'])
                assert checks['minItems'] == checks['maxItems'] == len(packet['requirements'])
                finding = schema['$defs']['MethodFinding']['properties']
                assert finding['criterion']['enum'] == sorted(packet['requirements'])
                assert finding['evidence_digests']['items']['enum'] == sorted(packet['evidence'])
            elif scope:
                assert "Do not reject solely because correctly specified post-construction checks" in prompt
                assert "Precision arithmetic does not establish adequate power" in prompt
                assert "name the stage that must resolve it" in prompt
                assert "Inspect the pinned native implementation" not in prompt
            else:
                assert "Inspect the pinned native implementation" in prompt
                assert "Trace the production entry point through shared validators" in prompt
                assert "Synthetic fixture-injected receipts" in prompt
                assert "no-observation terminal records" in prompt
            output = {
                "subject_digest": payload["subject_digest"], "verdict": verdict,
                "rationale": "Reviewed the exact frozen card and pinned source.",
                "checks": ["semantic fidelity"], "blockers": [] if verdict == "approve" else ["missing timing"],
            }
            if packet is not None:
                output["method_verdict"] = dict(packet_digest=review_digest(packet),
                    verdict="accept" if verdict == "approve" else "reject", checks=["target"],
                    findings=[] if verdict == "approve" else [dict(criterion="target",
                        evidence_digests=list(packet["evidence"]), violation="missing timing",
                        verification="Inspect timing against exact evidence.")],
                    rationale="Exact method evidence was checked.")
                if sci:
                    output['method_verdict'].update(checks=sorted(packet['requirements']),
                        scientific_checks=[dict(obligation='definition.estimator', depends_on=[],
                            disposition='justified', field='estimator', quote='Synthetic estimator',
                            alternative='Replace it with a mean', resolution='Not the specified estimator', outputs=[])])
            if large:
                output["evidence_coverage"] = {"target": list(packet["evidence"])}
                if evidence_fault == "missing_coverage":
                    del output["evidence_coverage"]
                if evidence_fault == "tampered":
                    path = workspace.artifacts / "review-evidence.json"
                    path.chmod(0o600)
                    path.write_text('{}')
            (workspace.artifacts / "strategy-review.json").write_text(json.dumps(output))
            return SimpleNamespace(process=process)

    executor = AlphaStrategyReviewExecutor(codex_home=tmp_path, codex_model="test-model",
                                           heartbeat_interval_seconds=1, process_runner=Runner(), effective_uid=lambda: 1000)
    task = SimpleNamespace(input_contract=payload, assigned_agent_id=UUID(payload["evaluator_agent_id"]), attempt_count=1)
    async def heartbeat(_metadata):
        pass
    async def execute():
        return await executor.execute(task=task, workflow=SimpleNamespace(name=payload["workflow"], steps=[], timeout_seconds=60),
                                      workspace=workspace, heartbeat=heartbeat)
    if evidence_fault:
        with pytest.raises(ValueError, match="coverage|integrity"):
            await execute()
        return
    result = await execute()
    assert result.success
    assert result.summary["alpha_strategy_review"]["verdict"] == verdict
    assert result.summary["review_digest"] == review_digest(result.summary["alpha_strategy_review"])
    assert "authority" not in result.summary
    if large:
        assert result.summary["review_evidence_access"]["coverage"] == {"target": list(packet["evidence"])}


@pytest.mark.asyncio
async def test_reviewer_defers_model_capacity_without_local_retry(tmp_path):
    payload = contract()
    for name in ("artifacts", "logs", "repository"):
        (tmp_path / name).mkdir()
    workspace = SimpleNamespace(
        artifacts=tmp_path / "artifacts", logs=tmp_path / "logs",
        repository=tmp_path / "repository",
        plan=SimpleNamespace(resolved_base_commit=payload["base_ref"], repository='bulletproof_bt', task_id='test-review', attempt_number=1),
    )

    class Runner:
        calls = 0

        async def start(self, _args, **kwargs):
            self.calls += 1
            kwargs["stderr"].write(
                b"ERROR: Selected model is at capacity. Please try again in 2 hours.\n"
            )
            kwargs["stderr"].flush()
            return SimpleNamespace(process=SimpleNamespace(returncode=1))

    async def heartbeat(_metadata):
        return None

    runner = Runner()
    executor = AlphaStrategyReviewExecutor(
        codex_home=tmp_path, codex_model="test-model",
        heartbeat_interval_seconds=1, process_runner=runner,
        effective_uid=lambda: 1000,
    )
    task = SimpleNamespace(
        input_contract=payload,
        assigned_agent_id=UUID(payload["evaluator_agent_id"]), attempt_count=1,
    )
    result = await executor.execute(
        task=task,
        workflow=SimpleNamespace(
            name=payload["workflow"], steps=[], timeout_seconds=60
        ),
        workspace=workspace,
        heartbeat=heartbeat,
    )

    assert not result.success
    assert result.termination_reason == "provider_capacity"
    assert result.retryable is False
    assert result.summary["provider_capacity"] == {
        "provider": "codex",
        "failure_summary": (
            "ERROR: Selected model is at capacity. Please try again in 2 hours."
        ),
        "retry_after_seconds": 7200,
    }
    assert runner.calls == 1
    assert "Selected model is at capacity" in (
        workspace.logs / "review.stderr.log"
    ).read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_lease_loss_terminates_the_owned_reviewer_process(tmp_path):
    payload = contract()
    for name in ("artifacts", "logs", "repository"):
        (tmp_path / name).mkdir()
    workspace = SimpleNamespace(
        artifacts=tmp_path / "artifacts", logs=tmp_path / "logs", repository=tmp_path / "repository",
        plan=SimpleNamespace(resolved_base_commit=payload["base_ref"], repository='bulletproof_bt', task_id='test-review', attempt_number=1),
    )

    class Process:
        returncode = None
        wait_cancelled = False

        async def wait(self):
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                self.wait_cancelled = True
                raise

    class Runner:
        terminated = False

        async def start(self, *args, **kwargs):
            self.process = Process()
            return SimpleNamespace(process=self.process)

        async def terminate(self, running, *, grace_seconds):
            self.terminated = True
            running.process.returncode = -15

    runner = Runner()
    executor = AlphaStrategyReviewExecutor(codex_home=tmp_path, codex_model="test-model",
                                           heartbeat_interval_seconds=1, process_runner=runner, effective_uid=lambda: 1000)

    async def lost(metadata):
        raise RuntimeError("lease lost")

    task = SimpleNamespace(input_contract=payload, assigned_agent_id=UUID(payload["evaluator_agent_id"]), attempt_count=1)
    with pytest.raises(RuntimeError, match="lease lost"):
        await executor.execute(task=task, workflow=SimpleNamespace(name=payload["workflow"], steps=[], timeout_seconds=60),
                               workspace=workspace, heartbeat=lost)
    assert runner.terminated
    assert runner.process.wait_cancelled
