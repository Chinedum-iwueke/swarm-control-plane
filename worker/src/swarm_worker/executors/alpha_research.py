from __future__ import annotations

import asyncio
import hashlib
import json
import os
import stat
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from swarm_worker import __version__
from swarm_worker.executors.code_validation import HeartbeatCallback, RootExecutionError
from swarm_worker.models import StepExecutionResult, Task, WorkflowExecutionResult
from swarm_worker.policy import AlphaResearchExecutionContract
from swarm_worker.workflows import WorkflowDefinition
from swarm_worker.workspace import TaskWorkspace


def variant_outputs(artifacts: Path, limit: int) -> dict:
    """Count only nonempty performance files in the new attempt's primary grid.

    A file can precede postprocessing or even a failed run. Never infer verdicts.
    """
    if not 1 <= limit <= 256:
        return {}
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    try:
        with ExitStack() as stack:
            parent = None
            for name in (artifacts, "native-run", "experiment", "runs"):
                parent = os.open(name, flags, dir_fd=parent)
                stack.callback(os.close, parent)
            count = 0
            for i in range(1, limit + 1):
                try:
                    row = os.open(f"row_{i:04d}", flags, dir_fd=parent)
                    try:
                        info = os.stat("performance.json", dir_fd=row, follow_symlinks=False)
                        if stat.S_ISREG(info.st_mode) and info.st_size:
                            count += 1
                    finally:
                        os.close(row)
                except FileNotFoundError:
                    continue
            return {"variant_outputs": count}
    except OSError:
        return {}


class AlphaResearchExecutionError(RuntimeError):
    """The native Bulletproof execution boundary failed closed."""


def _qualification_handoff(qualification: dict) -> dict:
    """Keep the task summary bounded while preserving execution inputs."""
    artifact_bundle = qualification.get("artifact_bundle")
    if not isinstance(artifact_bundle, dict):
        return qualification
    required_artifacts = ("engine_hypothesis_yaml", "strategy_spec")
    if any(name not in artifact_bundle for name in required_artifacts):
        raise AlphaResearchExecutionError(
            "Qualified strategy is missing a required execution artifact."
        )
    hypothesis_spec = artifact_bundle.get("hypothesis_spec")
    if (
        not isinstance(hypothesis_spec, dict)
        or not isinstance(hypothesis_spec.get("hypothesis_id"), str)
        or not isinstance(hypothesis_spec.get("source_card_hash"), str)
    ):
        raise AlphaResearchExecutionError(
            "Qualified strategy is missing its immutable hypothesis contract."
        )
    retained = {
        key: qualification[key]
        for key in (
            "schema_version",
            "qualified",
            "card",
            "card_digest",
            "dataset",
            "parameter_grid",
            "review",
            "tier",
            "variant_count",
            "window",
            "authority",
            "qualification_scope",
        )
        if key in qualification
    }
    retained["artifact_bundle"] = {
        name: artifact_bundle[name] for name in required_artifacts
    }
    release_keys = ("released_execution_binding", "representation_transition")
    if any(key in artifact_bundle for key in release_keys):
        if not all(isinstance(artifact_bundle.get(key), dict) for key in release_keys):
            raise AlphaResearchExecutionError("Released execution evidence must be complete.")

        def digest(value):
            return hashlib.sha256(json.dumps(
                value, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()).hexdigest()

        binding, transition = (artifact_bundle[key] for key in release_keys)
        contract = artifact_bundle["engine_hypothesis_yaml"]
        try:
            valid = (
                binding.get("schema_version") == "released-execution-contract-binding-v1"
                and transition.get("schema_version") == "released-representation-transition-v1"
                and binding.get("binding_digest") == digest({
                    k: v for k, v in binding.items() if k != "binding_digest"
                })
                and transition.get("evidence_digest") == digest({
                    k: v for k, v in transition.items() if k != "evidence_digest"
                })
                and binding.get("prepared_contract_digest") == digest(contract)
                and binding.get("source_commit") == contract["immutable_contract"]["source_commit"]
                and transition.get("release_source_commit") == binding.get("source_commit")
                and binding.get("requires_independent_execution_review") is True
                and binding.get("execution_authority") is False
                and transition.get("execution_authority") is False
                and transition.get("historical_documents_mutated") is False
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AlphaResearchExecutionError("Released execution evidence is invalid.") from exc
        if not valid:
            raise AlphaResearchExecutionError("Released execution evidence is invalid.")
        retained["artifact_bundle"].update({key: artifact_bundle[key] for key in release_keys})
    encoded_hypothesis = json.dumps(
        hypothesis_spec, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    retained["hypothesis_contract"] = {
        "hypothesis_id": hypothesis_spec["hypothesis_id"],
        "source_card_hash": hypothesis_spec["source_card_hash"],
        "hypothesis_digest": hashlib.sha256(encoded_hypothesis).hexdigest(),
    }
    overlap_receipt = qualification.get("overlap_admission_receipt")
    if overlap_receipt is not None:
        if not isinstance(overlap_receipt, dict):
            raise AlphaResearchExecutionError(
                "Qualified strategy has an invalid overlap admission receipt."
            )
        overlap_document = {
            key: value
            for key, value in overlap_receipt.items()
            if key != "record_digest"
        }
        overlap_digest = hashlib.sha256(
            json.dumps(
                overlap_document, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        if (
            overlap_receipt.get("schema_version")
            != "alpha-basket-overlap-admission-v1.0.0"
            or overlap_receipt.get("authority") != "DATA-002/003"
            or overlap_receipt.get("record_digest") != overlap_digest
        ):
            raise AlphaResearchExecutionError(
                "Qualified strategy has an invalid overlap admission receipt."
            )
        retained["overlap_admission_receipt"] = overlap_receipt
    return retained


def _execution_preparation_handoff(document: dict) -> dict:
    keys = ("hypothesis_card", "card_digest", "prepared_binding", "representation_transition", "execution_authority")
    if (any(key not in document for key in keys)
            or document.get("execution_authority") is not False
            or not isinstance(document.get("prepared_binding"), dict)
            or not isinstance(document.get("hypothesis_card"), dict)):
        raise AlphaResearchExecutionError("Released card preparation is incomplete.")
    card_digest = hashlib.sha256(json.dumps(
        document["hypothesis_card"], sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()).hexdigest()
    if document["card_digest"] != card_digest:
        raise AlphaResearchExecutionError("Released card preparation digest mismatch.")
    return {key: document[key] for key in keys}


def _publication_handoff(publication_envelope: dict) -> dict:
    """Project a durable publication receipt onto the bounded control-plane wire."""
    trial = publication_envelope.get("trial")
    if not isinstance(trial, dict):
        raise AlphaResearchExecutionError(
            "Bulletproof publication envelope is missing its trial receipt."
        )
    required_trial_fields = (
        "trial_id",
        "code_digest",
        "metrics",
        "started_at",
        "ended_at",
        "truth",
        "bundle_digest",
        "bundle_manifest_digest",
        "market_model_bundle_digest",
        "representation_contract_digest",
        "search_plan_digest",
    )
    missing = [name for name in required_trial_fields if name not in trial]
    if missing:
        raise AlphaResearchExecutionError(
            "Bulletproof publication trial is missing: " + ", ".join(missing)
        )

    projected_trial = {name: trial[name] for name in required_trial_fields}
    metrics = projected_trial["metrics"]
    if not isinstance(metrics, dict):
        raise AlphaResearchExecutionError(
            "Bulletproof publication trial metrics must be an object."
        )
    projected_trial["metrics"] = {
        key: value
        for key, value in metrics.items()
        if value is None or isinstance(value, (bool, int, float))
    }
    if not projected_trial["metrics"]:
        raise AlphaResearchExecutionError(
            "Bulletproof publication trial has no bounded scientific measurements."
        )
    evaluation = trial.get("hypothesis_evaluation")
    if isinstance(evaluation, dict):
        projected_trial["hypothesis_evaluation"] = {
            key: evaluation[key]
            for key in ("outcome", "record_digest", "reason")
            if key in evaluation
        }
    else:
        projected_trial["hypothesis_evaluation"] = None

    projected = {
        key: publication_envelope[key]
        for key in (
            "schema_version",
            "bridge_proposal",
            "hypothesis_card",
            "experiment",
            "memory_receipt",
            "producer_gate_report",
            "execution_class",
            "qualification_authority",
        )
        if key in publication_envelope
    }
    projected["trial"] = projected_trial
    projected["durable_evidence"] = {
        "bundle_digest": trial["bundle_digest"],
        "bundle_manifest_digest": trial["bundle_manifest_digest"],
        **(
            {"bundle_path": publication_envelope["durable_bundle_path"]}
            if isinstance(publication_envelope.get("durable_bundle_path"), str)
            else {}
        ),
        "selection_bias_audit_digest": (
            trial.get("selection_bias_audit", {}).get("record_digest")
            if isinstance(trial.get("selection_bias_audit"), dict)
            else None
        ),
        "required_trade_logging_digest": (
            trial.get("required_trade_logging_evaluation", {}).get("record_digest")
            if isinstance(trial.get("required_trade_logging_evaluation"), dict)
            else None
        ),
    }
    return projected


class AlphaResearchExecutor:
    def __init__(
        self,
        *,
        heartbeat_interval_seconds: float,
        effective_uid=os.geteuid,
        python_path: Path = Path(
            "/home/omenka/Projects/bulletproof_bt/.venv/bin/python"
        ),
        capacity_queue_script: Path = Path(
            "/home/omenka/Projects/bulletproof_bt/scripts/queue_alpha_capacity_assignment.py"
        ),
        capacity_database: Path | None = None,
    ) -> None:
        self._heartbeat_interval = max(5.0, heartbeat_interval_seconds)
        self._effective_uid = effective_uid
        self._python = python_path
        self._capacity_queue_script = capacity_queue_script
        configured = os.environ.get("SWARM_BULLETPROOF_CAPACITY_DB")
        self._capacity_database = capacity_database or (
            Path(configured) if configured else None
        )

    def capacity_progress(self) -> dict:
        if self._capacity_database is None:
            return {}
        try:
            path = self._capacity_database.parent / "alpha-capacity-state.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            observed = datetime.fromisoformat(data["updated_at"])
            age = (datetime.now(UTC) - observed).total_seconds()
            return {
                "telemetry_current": 0 <= age <= 60,
                "worker_slots": data.get("worker_slots", {}),
                "jobs": [
                    {
                        "queue_id": item.get("queue_id"),
                        "status": item.get("status"),
                        "estimated_workers": item.get("estimated_workers"),
                    }
                    for item in data.get("jobs", [])[:16]
                ],
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {"telemetry_current": False}

    async def execute(
        self,
        *,
        task: Task,
        workflow: WorkflowDefinition,
        workspace: TaskWorkspace,
        heartbeat: HeartbeatCallback,
    ) -> WorkflowExecutionResult:
        if self._effective_uid() == 0:
            raise RootExecutionError("Alpha research must not run as root.")
        contract = AlphaResearchExecutionContract.model_validate(task.input_contract)
        if workflow.name != "alpha-research-execution" or workflow.steps:
            raise AlphaResearchExecutionError("Alpha workflow identity is invalid.")
        if not self._python.is_file():
            raise AlphaResearchExecutionError("Bulletproof virtualenv is unavailable.")
        dataset = Path(contract.dataset_path)
        resolved_dataset = dataset.resolve(strict=True)
        resolved_root = Path(
            "/home/omenka/Projects/bulletproof_bt/research_data"
        ).resolve(strict=True)
        if (
            not dataset.is_file()
            or dataset.is_symlink()
            or not resolved_dataset.is_relative_to(resolved_root)
        ):
            raise AlphaResearchExecutionError(
                "Admitted dataset is missing or symlinked."
            )
        for binding in contract.dataset_bindings:
            bound_path = Path(binding.dataset_path)
            resolved_path = bound_path.resolve(strict=True)
            if (
                not bound_path.is_file()
                or bound_path.is_symlink()
                or not resolved_path.is_relative_to(resolved_root)
            ):
                raise AlphaResearchExecutionError(
                    "An admitted basket panel is missing or symlinked."
                )

        started_at = datetime.now(UTC)
        started = time.monotonic()
        assignment = workspace.artifacts / "alpha-assignment.json"
        receipt = workspace.artifacts / "alpha-research-receipt.json"
        stdout_path = workspace.logs / "native-alpha.stdout.log"
        stderr_path = workspace.logs / "native-alpha.stderr.log"
        assignment.write_text(
            json.dumps(contract.model_dump(mode="json"), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        command = (
            str(self._python),
            str(workspace.repository / "scripts/run_alpha_research_assignment.py"),
            "--assignment",
            str(assignment),
            "--repository-root",
            str(workspace.repository),
            "--output",
            str(workspace.artifacts / "native-run"),
            "--receipt",
            str(receipt),
        )
        if self._capacity_database is not None and contract.stage == "execute":
            if not 1 <= contract.max_variants <= 8:
                raise AlphaResearchExecutionError(
                    "Capacity-governed grids require 1-8 variants."
                )
            command = (
                str(self._python),
                str(self._capacity_queue_script),
                "--db",
                str(self._capacity_database),
                *command[2:],
            )
        env = {
            "PATH": str(self._python.parent) + ":/usr/bin:/bin",
            "HOME": str(workspace.plan.attempt_directory),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(workspace.repository / "src"),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
        }
        observe_grid = contract.stage == "execute" and not os.path.lexists(
            workspace.artifacts / "native-run"
        )
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=workspace.repository,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
            )
            while True:
                try:
                    return_code = await asyncio.wait_for(
                        process.wait(), timeout=self._heartbeat_interval
                    )
                    break
                except TimeoutError:
                    elapsed = time.monotonic() - started
                    if elapsed >= workflow.timeout_seconds:
                        process.terminate()
                        try:
                            await asyncio.wait_for(process.wait(), timeout=30)
                        except TimeoutError:
                            process.kill()
                            await process.wait()
                        return_code = 124
                        break
                    try:
                        await heartbeat(
                            {
                                "phase": "native_bulletproof_execution",
                                "elapsed_seconds": round(elapsed, 3),
                                "campaign_id": contract.campaign_id,
                                "question_digest": contract.question_digest,
                                "capacity_governed": self._capacity_database is not None
                                and contract.stage == "execute",
                                "capacity": self.capacity_progress(),
                                **(variant_outputs(workspace.artifacts, contract.max_variants)
                                   if observe_grid else {}),
                            }
                        )
                    except asyncio.CancelledError:
                        process.terminate()
                        await process.wait()
                        raise

        ended_at = datetime.now(UTC)
        step = StepExecutionResult(
            name="native-bulletproof-alpha",
            success=return_code == 0,
            return_code=return_code,
            started_at=started_at,
            ended_at=ended_at,
            duration_seconds=max(0.0, time.monotonic() - started),
            stdout_log=stdout_path.relative_to(
                workspace.plan.attempt_directory
            ).as_posix(),
            stderr_log=stderr_path.relative_to(
                workspace.plan.attempt_directory
            ).as_posix(),
        )
        if return_code != 0 or not receipt.is_file():
            return WorkflowExecutionResult(
                workflow=workflow.name,
                repository=contract.repository,
                base_commit=workspace.plan.resolved_base_commit,
                task_attempt=task.attempt_count,
                total_duration_seconds=step.duration_seconds,
                steps=[step],
                success=False,
                termination_reason=(
                    "workflow_timeout"
                    if return_code == 124
                    else "native_bulletproof_failed"
                ),
                worker_version=__version__,
                retryable=True,
            )
        document = json.loads(receipt.read_text(encoding="utf-8"))
        if (
            document.get("stage") != contract.stage
            or document.get("campaign_digest") != contract.campaign_digest
            or document.get("question_digest") != contract.question_digest
            or document.get("dataset_digest") != contract.dataset_digest
            or document.get("source_commit") != workspace.plan.resolved_base_commit
            or document.get("execution_class", "qualification")
            != contract.execution_class
            or document.get("qualification_authority")
            != (contract.execution_class == "qualification")
            or document.get("authority")
            != {
                "capital": False,
                "orders": False,
                "promotion": False,
                "self_approval": False,
            }
        ):
            raise AlphaResearchExecutionError(
                "Bulletproof receipt does not match the leased assignment."
            )
        publication_envelope = document.get("publication_envelope")
        if isinstance(publication_envelope, dict):
            publication_envelope = {
                **_publication_handoff(publication_envelope),
                "task_id": str(task.id),
                "campaign_digest": document["campaign_digest"],
                "source_commit": document["source_commit"],
                "receipt_digest": document["receipt_digest"],
            }
        qualification_handoff = (
            _qualification_handoff(document["qualification"])
            if "qualification" in document
            else None
        )
        downstream_handoff = {
            **(
                {"execution_preparation": _execution_preparation_handoff(document)}
                if contract.stage == "prepare_execution"
                and document["disposition"] == "released_execution_card_prepared"
                else {}
            ),
            **(
                {"publication_envelope": publication_envelope}
                if publication_envelope is not None
                else {}
            ),
            **(
                {"qualification": qualification_handoff}
                if qualification_handoff is not None
                else {}
            ),
        }
        from swarm_worker.research_handoff import encode as encode_handoff
        downstream_handoff = encode_handoff(downstream_handoff)
        return WorkflowExecutionResult(
            workflow=workflow.name,
            repository=contract.repository,
            base_commit=workspace.plan.resolved_base_commit,
            task_attempt=task.attempt_count,
            total_duration_seconds=step.duration_seconds,
            steps=[step],
            success=True,
            worker_version=__version__,
            artifacts=[
                assignment.relative_to(workspace.plan.attempt_directory).as_posix(),
                receipt.relative_to(workspace.plan.attempt_directory).as_posix(),
            ],
            retryable=False,
            downstream_handoff=downstream_handoff,
            summary={
                "disposition": document["disposition"],
                "receipt_digest": document["receipt_digest"],
                "metrics": {
                    key: value
                    for key, value in (document.get("metrics") or {}).items()
                    if key
                    in {
                        "oos_trades",
                        "oos_mean_net_r",
                        "double_cost_oos_mean_net_r",
                        "declared_variant_count",
                        "selected_variant_index",
                        "selection_basis",
                    }
                },
                **(
                    {"alpha_campaign_attempt": document["alpha_campaign_attempt"]}
                    if "alpha_campaign_attempt" in document
                    else {}
                ),
                **(
                    {"hypothesis_card": document["hypothesis_card"]}
                    if "hypothesis_card" in document
                    else {}
                ),
                **(
                    {
                        "qualification_receipt": {
                            "qualified": qualification_handoff.get("qualified"),
                            "card_digest": qualification_handoff.get("card_digest"),
                            "tier": qualification_handoff.get("tier"),
                            "variant_count": qualification_handoff.get("variant_count"),
                        }
                    }
                    if qualification_handoff is not None
                    else {}
                ),
                **(
                    {"engineering_requirement": document["engineering_requirement"]}
                    if "engineering_requirement" in document
                    else {}
                ),
                **(
                    {
                        "commissioning_receipt": {
                            key: document["commissioning_receipt"][key]
                            for key in (
                                "record_digest",
                                "variant_count",
                                "selected_variant_index",
                                "window",
                            )
                        }
                    }
                    if "commissioning_receipt" in document
                    else {}
                ),
                "production_eligible": False,
                "capital_authority": False,
                "execution_class": contract.execution_class,
                "qualification_authority": document["qualification_authority"],
            },
        )
