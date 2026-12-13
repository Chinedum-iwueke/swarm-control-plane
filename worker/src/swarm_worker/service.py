from __future__ import annotations

import asyncio
import hashlib
import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from pydantic import ValidationError as PydanticValidationError

from swarm_worker import __version__
from swarm_worker.api_client import (
    AuthenticationError,
    AuthorityExpiredError,
    ConflictError,
    SwarmAPIClient,
    WorkerAPIError,
    ConnectionError as APIConnectionError,
    ServerError as APIServerError,
)
from swarm_worker.artifact_publication import (
    check_transport_contract, load_publication_checkpoint, save_publication_checkpoint,
    publish_inventory, publication_records, canonical_bytes, manifest_registration_metadata,
    acknowledge_publication,
)
from swarm_worker.config import WorkerSettings
from swarm_worker.executors.alpha_research import AlphaResearchExecutor
from swarm_worker.executors.code_validation import LeaseLost
from swarm_worker.executors.restricted import RestrictedExecutor
from swarm_worker.model_lane import provider_key, worker_providers
from swarm_worker.models import (
    AgentHeartbeat,
    AgentHeartbeatResponse,
    AgentIdentity,
    ArtifactCreateRequest,
    ArtifactResponse,
    LeaseResponse,
    ProviderCapacityDeferral,
    ProviderCapacityDeferralResponse,
    ProviderProbeReport,
    ProviderProbeResponse,
    Task,
    TaskCompleteRequest,
    TaskExecutionHeartbeatRequest,
    TaskFailRequest,
    TaskLeaseRequest,
    TaskMutationResponse,
    TaskReleaseRequest,
    TaskStartRequest,
    StepExecutionResult,
    WorkflowExecutionResult,
    WorkflowCompletionResult,
)
from swarm_worker.policy import (
    ValidatedTaskPolicy,
    WorkerPolicyError,
    validate_task_policy,
)
from swarm_worker.provider_capacity import probe_capacity
from swarm_worker.role_package import VerifiedRolePackage, load_role_package
from swarm_worker.workflows import (
    WorkflowDefinition,
    WorkflowLoader,
    WorkflowPolicyError,
)
from swarm_worker.workspace import TaskWorkspace, WorkspaceManager


class WorkerServiceError(Exception):
    """Base class for single-cycle orchestration failures."""


class WorkerConfigurationError(WorkerServiceError):
    """Worker environment configuration is invalid."""


class IdentityMismatch(WorkerServiceError):
    """The authenticated identity does not match worker configuration."""


class AgentDisabled(WorkerServiceError):
    """The authenticated worker agent is disabled."""


class InvalidLeaseResponse(WorkerServiceError):
    """The lease response contained an invalid task/token combination."""


class ResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoWorkOutcome(ResultModel):
    status: Literal["no_work"] = "no_work"


class PausedOutcome(ResultModel):
    status: Literal["paused"] = "paused"
    reasons: list[str]


class SucceededOutcome(ResultModel):
    status: Literal["succeeded"] = "succeeded"
    task_id: UUID
    task_number: str
    workspace: Path
    result: WorkflowExecutionResult


class FailedOutcome(ResultModel):
    status: Literal["failed"] = "failed"
    task_id: UUID
    task_number: str
    workspace: Path
    failure: dict[str, object]
    retryable: bool


class ReleasedOutcome(ResultModel):
    status: Literal["released"] = "released"
    task_id: UUID
    task_number: str
    reason_category: str


class DeferredOutcome(ResultModel):
    status: Literal["deferred"] = "deferred"
    task_id: UUID
    task_number: str
    provider: str
    next_probe_at: str | None = None


class LeaseLostOutcome(ResultModel):
    status: Literal["lease_lost"] = "lease_lost"
    task_id: UUID
    task_number: str
    phase: str
    workspace: Path | None = None
    detail: str | None = None


RunOnceOutcome = (
    NoWorkOutcome
    | PausedOutcome
    | SucceededOutcome
    | FailedOutcome
    | ReleasedOutcome
    | DeferredOutcome
    | LeaseLostOutcome
)


class AgentAPI(Protocol):
    async def aclose(self) -> None: ...

    async def get_identity(self) -> AgentIdentity: ...

    async def send_agent_heartbeat(
        self,
        heartbeat: AgentHeartbeat,
    ) -> AgentHeartbeatResponse: ...

    async def lease_task(self, request: TaskLeaseRequest) -> LeaseResponse: ...

    async def start_task(
        self,
        task_id: UUID | str,
        request: TaskStartRequest,
    ) -> TaskMutationResponse: ...

    async def heartbeat_task(
        self,
        task_id: UUID | str,
        request: TaskExecutionHeartbeatRequest,
    ) -> TaskMutationResponse: ...

    async def complete_task(
        self,
        task_id: UUID | str,
        request: TaskCompleteRequest,
    ) -> TaskMutationResponse: ...

    async def fail_task(
        self,
        task_id: UUID | str,
        request: TaskFailRequest,
    ) -> TaskMutationResponse: ...

    async def defer_provider_capacity(
        self,
        task_id: UUID | str,
        request: ProviderCapacityDeferral,
    ) -> ProviderCapacityDeferralResponse: ...

    async def report_provider_probe(
        self, provider: str, request: ProviderProbeReport
    ) -> ProviderProbeResponse: ...

    async def check_provider_capacity(self) -> dict: ...

    async def artifact_transport_contract(self) -> dict: ...

    async def release_task(
        self,
        task_id: UUID | str,
        request: TaskReleaseRequest,
    ) -> TaskMutationResponse: ...

    async def register_artifact(
        self,
        task_id: UUID | str,
        request: ArtifactCreateRequest,
    ) -> ArtifactResponse: ...

    async def get_task_context(self, task_id: UUID | str, lease_token: str): ...


class WorkspacePreparer(Protocol):
    def prepare(
        self,
        *,
        task_id: UUID,
        task_number: str,
        attempt_number: int,
        repository: str,
        base_ref: str,
        validation_only: bool = False,
    ) -> TaskWorkspace: ...


class WorkflowExecutor(Protocol):
    async def execute(
        self,
        *,
        task: Task,
        workflow: WorkflowDefinition,
        workspace: TaskWorkspace,
        heartbeat: Callable[[dict[str, object]], Awaitable[None]],
    ) -> WorkflowExecutionResult: ...


SettingsLoader = Callable[[], WorkerSettings]
APIClientFactory = Callable[[WorkerSettings], AgentAPI]
WorkflowLoaderFactory = Callable[[WorkerSettings], WorkflowLoader]
WorkspaceManagerFactory = Callable[[WorkerSettings], WorkspacePreparer]
ExecutorFactory = Callable[[WorkerSettings], WorkflowExecutor]
PolicyValidator = Callable[..., ValidatedTaskPolicy]
RolePackageLoader = Callable[[WorkerSettings], VerifiedRolePackage]


def _default_workflow_loader(settings: WorkerSettings) -> WorkflowLoader:
    return WorkflowLoader(settings.swarm_workflow_directory)


def _default_role_package_loader(settings: WorkerSettings) -> VerifiedRolePackage:
    return load_role_package(
        settings.swarm_role_package_manifest,
        settings.swarm_workflow_directory,
    )


def _default_workspace_manager(settings: WorkerSettings) -> WorkspaceManager:
    return WorkspaceManager(
        settings.swarm_repository_root,
        settings.swarm_workspace_root,
    )


def _default_executor(settings: WorkerSettings) -> RestrictedExecutor:
    return RestrictedExecutor(
        codex_home=settings.swarm_codex_home,
        codex_model=settings.swarm_codex_model,
        engineering_timeout_seconds=settings.swarm_engineering_timeout_seconds,
        heartbeat_interval_seconds=settings.swarm_task_heartbeat_seconds,
        settings=settings,
    )


class WorkerService:
    def __init__(
        self,
        *,
        settings_loader: SettingsLoader = WorkerSettings,
        api_client_factory: APIClientFactory = SwarmAPIClient,
        workflow_loader_factory: WorkflowLoaderFactory = _default_workflow_loader,
        workspace_manager_factory: WorkspaceManagerFactory = (
            _default_workspace_manager
        ),
        executor_factory: ExecutorFactory = _default_executor,
        policy_validator: PolicyValidator = validate_task_policy,
        role_package_loader: RolePackageLoader = _default_role_package_loader,
    ) -> None:
        self._settings_loader = settings_loader
        self._api_client_factory = api_client_factory
        self._workflow_loader_factory = workflow_loader_factory
        self._workspace_manager_factory = workspace_manager_factory
        self._executor_factory = executor_factory
        self._policy_validator = policy_validator
        self._role_package_loader = role_package_loader

    async def run_once(self) -> RunOnceOutcome:
        settings = self._load_settings()
        settings.prepare_directories()
        api = self._api_client_factory(settings)
        task = None
        lease_token: str | None = None
        started = False

        try:
            identity = await api.get_identity()
            self._validate_identity(identity, settings)
            role_package = self._role_package_loader(settings)
            manifest = role_package.manifest
            if settings.swarm_machine not in manifest.allowed_machines:
                raise WorkerConfigurationError(
                    "Role package does not allow the configured machine."
                )
            if not set(manifest.required_capabilities).issubset(identity.capabilities):
                raise WorkerConfigurationError(
                    "Agent identity lacks role-package capabilities."
                )
            if identity.risk_ceiling > manifest.risk_ceiling:
                raise WorkerConfigurationError(
                    "Agent risk ceiling exceeds role-package ceiling."
                )
            heartbeat_response = await api.send_agent_heartbeat(
                AgentHeartbeat(
                    status="idle",
                    runtime="hermes",
                    runtime_version=__version__,
                    capabilities=identity.capabilities,
                    metadata={
                        "research_capacity": AlphaResearchExecutor(
                            heartbeat_interval_seconds=30
                        ).capacity_progress(),
                        "agent_slug": settings.swarm_agent_slug,
                        "machine": settings.swarm_machine,
                        "worker_version": __version__,
                        "model_providers": worker_providers(role_package.manifest.task_types),
                        "role_package": role_package.manifest.name,
                        "role_package_version": role_package.manifest.version,
                        "role_package_digest": role_package.manifest_digest,
                    },
                )
            )
            if (
                heartbeat_response.status != "idle"
                or heartbeat_response.presence != "online"
            ):
                raise WorkerServiceError(
                    "Control plane did not confirm idle online presence."
                )

            capacity = await api.check_provider_capacity()
            if capacity["reasons"]:
                return PausedOutcome(reasons=capacity["reasons"])
            for provider in capacity["providers"]:
                if provider != provider_key():
                    return PausedOutcome(reasons=[f"No availability probe configured for {provider}"])
                try:
                    healthy, detail = await probe_capacity(settings.swarm_codex_home, settings.swarm_codex_model)
                except (OSError, ValueError) as exc:
                    healthy, detail = False, f"Provider probe configuration failure: {type(exc).__name__}"
                await api.report_provider_probe(provider, ProviderProbeReport(
                    outcome="healthy" if healthy else "exhausted",
                    failure_summary=detail, retry_after_seconds=21_600,
                ))
                if not healthy:
                    return PausedOutcome(reasons=[detail or "Provider capacity unavailable"])

            lease = await api.lease_task(
                TaskLeaseRequest(lease_seconds=settings.swarm_lease_seconds)
            )
            if lease.paused:
                return PausedOutcome(reasons=lease.pause_reasons[:10])
            if lease.task is None and lease.lease_token is None:
                return NoWorkOutcome()
            if lease.task is None or lease.lease_token is None:
                raise InvalidLeaseResponse(
                    "Control plane returned an incomplete task lease."
                )
            task = lease.task.model_copy(
                update={"prior_failure": dict(lease.prior_failure)}
            )
            lease_token = lease.lease_token
            provider_probes = list(lease.provider_probes)

            try:
                if task.task_type not in role_package.manifest.task_types:
                    raise WorkerConfigurationError(
                        "Task type is absent from the deployed role package."
                    )
                workflow_loader = self._workflow_loader_factory(settings)
                validated = self._policy_validator(
                    task,
                    identity,
                    workflow_loader,
                    worker_machine=settings.swarm_machine,
                )
                if not isinstance(validated, ValidatedTaskPolicy):
                    raise TypeError("Policy validator returned an invalid result.")
                if validated.workflow.name not in {
                    artifact.name for artifact in role_package.manifest.workflows
                }:
                    raise WorkerConfigurationError(
                        "Workflow is absent from the deployed role package."
                    )
                if (
                    validated.contract.repository
                    not in role_package.manifest.repository_profile.repositories
                ):
                    raise WorkerConfigurationError(
                        "Repository is absent from the deployed role package."
                    )
            except (WorkerPolicyError, WorkflowPolicyError) as exc:
                return await self._release_or_lease_lost(
                    api=api,
                    task_id=task.id,
                    task_number=task.task_number,
                    lease_token=lease_token,
                    category=type(exc).__name__,
                    phase="policy_release",
                    detail=str(exc),
                )
            except Exception as exc:  # noqa: BLE001 - injected policy boundary
                return await self._release_or_lease_lost(
                    api=api,
                    task_id=task.id,
                    task_number=task.task_number,
                    lease_token=lease_token,
                    category=f"policy_{type(exc).__name__}",
                    phase="policy_release",
                )

            try:
                workspace_manager = self._workspace_manager_factory(settings)
                workspace = workspace_manager.prepare(
                    task_id=task.id,
                    task_number=task.task_number,
                    attempt_number=task.attempt_count,
                    repository=validated.contract.repository,
                    base_ref=validated.contract.base_ref,
                    execution_key=lease_token,
                )
                if not isinstance(workspace, TaskWorkspace):
                    raise TypeError("Workspace manager returned an invalid result.")
                if task.input_contract.get("governed_context_required") is True:
                    context = await api.get_task_context(task.id, lease_token)
                    if (
                        context.task_id != task.id
                        or context.attempt_number != task.attempt_count
                    ):
                        raise WorkerConfigurationError(
                            "Context manifest does not match the leased attempt."
                        )
                    context_path = (
                        workspace.plan.attempt_directory / "context-manifest.json"
                    )
                    encoded = json.dumps(
                        context.model_dump(mode="json"), sort_keys=True, indent=2
                    ).encode("utf-8")
                    descriptor = os.open(
                        context_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                    )
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(encoded)
            except Exception as exc:  # noqa: BLE001 - workspace boundary
                return await self._release_or_lease_lost(
                    api=api,
                    task_id=task.id,
                    task_number=task.task_number,
                    lease_token=lease_token,
                    category=f"workspace_{type(exc).__name__}",
                    phase="workspace_release",
                )

            try:
                await api.start_task(
                    task.id,
                    TaskStartRequest(
                        lease_token=lease_token,
                        message="Restricted worker started task execution.",
                    ),
                )
            except ConflictError as exc:
                return await self._release_or_lease_lost(
                    api=api, task_id=task.id, task_number=task.task_number,
                    lease_token=lease_token, category="start_conflict", phase="start",
                    detail=str(exc),
                )
            except AuthenticationError as exc:
                return self._lease_lost(task, "start", workspace, str(exc))
            started = True

            async def send_task_heartbeat(
                progress: dict[str, object],
            ):
                if (progress.get('phase') == 'publication' and publication_ready
                        and execution_result.termination_reason == 'authority_expired'):
                    return  # Cleanup retries never renew execution authority.
                send = getattr(api, "heartbeat_ack", api.heartbeat_task)
                heartbeat_result = await send(
                    task.id,
                    TaskExecutionHeartbeatRequest(
                        lease_token=lease_token,
                        lease_seconds=settings.swarm_lease_seconds,
                        message="Restricted worker task heartbeat.",
                        progress=progress,
                    ),
                )
                heartbeat_task = getattr(heartbeat_result, "task", None)
                if (
                    heartbeat_task is not None
                    and heartbeat_task.cancel_requested_at is not None
                ):
                    raise asyncio.CancelledError(
                        heartbeat_task.cancel_reason or "Task graph cancelled."
                    )
                return getattr(heartbeat_task, "lease_expires_at", None)

            publication_ready = False
            try:
                check_transport_contract(await api.artifact_transport_contract())
                binding = dict(task_id=str(task.id), attempt=task.attempt_count,
                    source=workspace.metadata.resolved_base_commit, workflow=validated.workflow.name,
                    contract_digest=hashlib.sha256(canonical_bytes(task.input_contract)).hexdigest())
                saved = load_publication_checkpoint(workspace.plan.attempt_directory, binding)
                executor = self._executor_factory(settings)
                from swarm_worker.recovery_tools import bind_recovery_search
                async def search_recovery_evidence(query, operation_id):
                    return await api.search_recovery_evidence(task.id, lease_token, query, operation_id)
                with bind_recovery_search(search_recovery_evidence):
                    if saved is not None:
                        execution_result = WorkflowCompletionResult.model_validate(saved)
                    else:
                        execution_result = await executor.execute(
                            task=task, workflow=validated.workflow, workspace=workspace,
                            heartbeat=send_task_heartbeat)
                        paths = execution_result.artifacts + [relative
                            for step in execution_result.steps for relative in (step.stdout_log, step.stderr_log)]
                        references = publish_inventory(workspace.plan.attempt_directory, paths,
                            primary=next((p for p in execution_result.artifacts
                                          if p.endswith('method-episode-result.json')), None))
                        execution_result = WorkflowCompletionResult.model_validate(
                            execution_result.model_dump(mode='python') | {'artifacts': references})
                    save_publication_checkpoint(workspace.plan.attempt_directory, binding,
                                                execution_result.model_dump(mode='json'))
                    publication_ready = True
                await self._retry_publication(lambda: self._register_execution_artifacts(
                    api, task, lease_token, workspace, execution_result,
                    role_package.manifest.version), send_task_heartbeat)
            except AuthorityExpiredError:
                return await self._publish_expiry_cleanup(api, task, lease_token, workspace,
                    validated.workflow.name, binding, role_package.manifest.version)
            except LeaseLost:
                return self._lease_lost(task, "execution", workspace)
            except Exception as exc:  # noqa: BLE001 - executor boundary
                return await self._fail_or_lease_lost(
                    api=api,
                    task=task,
                    lease_token=lease_token,
                    workspace=workspace,
                    category=('artifact_publication_pending' if publication_ready else f"executor_{type(exc).__name__}"),
                    failed_step=None,
                    return_code=None,
                    stdout_log=None,
                    stderr_log=None,
                    retryable=publication_ready,
                    detail=str(exc),
                )

            capacity = execution_result.summary.get("provider_capacity")
            if (
                not execution_result.success
                and execution_result.termination_reason == "provider_capacity"
                and isinstance(capacity, dict)
                and isinstance(capacity.get("provider"), str)
            ):
                provider = capacity["provider"]
                summary = str(
                    capacity.get("failure_summary") or "Provider capacity exhausted."
                )
                retry_after = capacity.get("retry_after_seconds", 900)
                retry_after_seconds = (
                    retry_after if isinstance(retry_after, int) else 900
                )
                try:
                    deferred = await api.defer_provider_capacity(
                        task.id,
                        ProviderCapacityDeferral(
                            lease_token=lease_token,
                            provider=provider,
                            failure_summary=summary[:2000],
                            retry_after_seconds=retry_after_seconds,
                        ),
                    )
                except (AuthenticationError, ConflictError):
                    return self._lease_lost(task, "provider_capacity", workspace)
                acknowledge_publication(workspace.plan.attempt_directory, binding)
                return DeferredOutcome(
                    task_id=task.id,
                    task_number=task.task_number,
                    provider=provider,
                    next_probe_at=(
                        deferred.circuit.next_probe_at.isoformat()
                        if deferred.circuit.next_probe_at
                        else None
                    ),
                )

            exercised_providers = self._exercised_providers(execution_result)
            await self._close_healthy_provider_probes(
                api,
                [
                    provider
                    for provider in provider_probes
                    if provider in exercised_providers
                ],
            )

            if not execution_result.success:
                failed_step = next(
                    (
                        step
                        for step in reversed(execution_result.steps)
                        if not step.success
                    ),
                    None,
                )
                episode = execution_result.summary.get('engineering_episode', {})
                if isinstance(episode, dict) and 'terminal_step' in episode:
                    failed_step = (StepExecutionResult.model_validate(episode['terminal_step'])
                                   if episode['terminal_step'] is not None else None)
                category = execution_result.termination_reason or "step_failed"
                outcome = await self._fail_or_lease_lost(
                    api=api,
                    task=task,
                    lease_token=lease_token,
                    workspace=workspace,
                    category=category,
                    failed_step=(failed_step.name if failed_step is not None else None),
                    return_code=(
                        failed_step.return_code if failed_step is not None else None
                    ),
                    stdout_log=(
                        failed_step.stdout_log if failed_step is not None else None
                    ),
                    stderr_log=(
                        failed_step.stderr_log if failed_step is not None else None
                    ),
                    retryable=execution_result.retryable
                    or category
                    in {
                        "step_timeout",
                        "workflow_timeout",
                    },
                    execution_evidence=(
                        {
                            "summary": execution_result.summary,
                            "artifacts": execution_result.artifacts,
                        }
                        if execution_result.summary or execution_result.artifacts
                        else None
                    ),
                )
                if isinstance(outcome, FailedOutcome):
                    acknowledge_publication(workspace.plan.attempt_directory, binding)
                return outcome

            try:
                await self._retry_publication(lambda: api.complete_task(
                    task.id,
                    TaskCompleteRequest(
                        lease_token=lease_token,
                        message="Restricted validation workflow succeeded.",
                        result=execution_result.model_dump(mode="json"),
                    ),
                ), send_task_heartbeat)
            except (AuthenticationError, ConflictError) as exc:
                return self._lease_lost(task, "complete", workspace, str(exc))

            acknowledge_publication(workspace.plan.attempt_directory, binding)
            return SucceededOutcome(
                task_id=task.id,
                task_number=task.task_number,
                workspace=workspace.plan.attempt_directory,
                result=execution_result,
            )
        except (asyncio.CancelledError, KeyboardInterrupt):
            if task is not None and lease_token is not None:
                await self._release_after_cancellation(
                    api,
                    task.id,
                    lease_token,
                    started=started,
                )
            raise
        finally:
            await api.aclose()

    def _load_settings(self) -> WorkerSettings:
        try:
            settings = self._settings_loader()
        except PydanticValidationError:
            raise WorkerConfigurationError("Worker configuration is invalid.") from None
        if not isinstance(settings, WorkerSettings):
            raise WorkerConfigurationError(
                "Settings loader returned an invalid configuration."
            )
        return settings

    @staticmethod
    def _validate_identity(
        identity: AgentIdentity,
        settings: WorkerSettings,
    ) -> None:
        if not identity.is_enabled:
            raise AgentDisabled("Authenticated agent is disabled.")
        if (
            identity.slug != settings.swarm_agent_slug
            or identity.machine != settings.swarm_machine
        ):
            raise IdentityMismatch(
                "Authenticated identity does not match worker configuration."
            )

    @staticmethod
    def _lease_lost(
        task: Task,
        phase: str,
        workspace: TaskWorkspace | None,
        detail: str | None = None,
    ) -> LeaseLostOutcome:
        return LeaseLostOutcome(
            task_id=task.id,
            task_number=task.task_number,
            phase=phase,
            workspace=(
                workspace.plan.attempt_directory if workspace is not None else None
            ),
            detail=detail,
        )

    async def _release_or_lease_lost(
        self,
        *,
        api: AgentAPI,
        task_id: UUID,
        task_number: str,
        lease_token: str,
        category: str,
        phase: str,
        detail: str | None = None,
    ) -> ReleasedOutcome | LeaseLostOutcome:
        safe_detail = " ".join((detail or "").split())[:600]
        diagnostic = f" {safe_detail}" if safe_detail else ""
        try:
            await api.release_task(
                task_id,
                TaskReleaseRequest(
                    lease_token=lease_token,
                    message=(
                        "Restricted worker released task before start: "
                        f"{category[:100]}.{diagnostic}"
                    ),
                ),
            )
        except (AuthenticationError, ConflictError):
            return LeaseLostOutcome(
                task_id=task_id,
                task_number=task_number,
                phase=phase,
            )
        return ReleasedOutcome(
            task_id=task_id,
            task_number=task_number,
            reason_category=category[:100],
        )

    async def _fail_or_lease_lost(
        self,
        *,
        api: AgentAPI,
        task: Task,
        lease_token: str,
        workspace: TaskWorkspace,
        category: str,
        failed_step: str | None,
        return_code: int | None,
        stdout_log: str | None,
        stderr_log: str | None,
        retryable: bool,
        detail: str | None = None,
        execution_evidence: dict[str, object] | None = None,
    ) -> FailedOutcome | LeaseLostOutcome:
        failure: dict[str, object] = {
            "error_category": category[:100],
            "failed_step": failed_step,
            "return_code": return_code,
            "stdout_log": stdout_log,
            "stderr_log": stderr_log,
            "retryable": retryable,
            "worker_version": __version__,
        }
        if detail:
            failure["detail"] = detail[:2000]
        if execution_evidence:
            failure["execution_evidence"] = execution_evidence
        try:
            await api.fail_task(
                task.id,
                TaskFailRequest(
                    lease_token=lease_token,
                    message="Restricted validation workflow failed.",
                    failure=failure,
                    retryable=retryable,
                ),
            )
        except (AuthenticationError, ConflictError):
            return self._lease_lost(task, "fail", workspace)
        return FailedOutcome(
            task_id=task.id,
            task_number=task.task_number,
            workspace=workspace.plan.attempt_directory,
            failure=failure,
            retryable=retryable,
        )

    @staticmethod
    def _exercised_providers(execution: WorkflowExecutionResult) -> set[str]:
        step_providers = {
            "coding-agent": "codex",
            "coding-correction": "codex",
            "independent-review": "codex",
            "independent-strategy-review": "codex",
            "alpha-intelligence": "codex",
            "alpha-hypothesis": "codex",
            "alpha-representation": "codex",
            "copilot-author": "copilot",
        }
        return {
            provider_key() if provider == "codex" else provider
            for step in execution.steps
            if step.return_code == 0 and not step.timed_out
            if (provider := step_providers.get(step.name)) is not None
        }

    @staticmethod
    async def _close_healthy_provider_probes(
        api: AgentAPI, providers: list[str]
    ) -> None:
        for provider in providers:
            try:
                await api.report_provider_probe(
                    provider,
                    ProviderProbeReport(outcome="healthy"),
                )
            except WorkerAPIError:
                # A stale half-open probe expires and is reclaimed. Provider
                # bookkeeping must never corrupt the scientific task result.
                continue

    async def _publish_expiry_cleanup(self, api, task, lease_token, workspace,
                                      workflow, binding, workflow_version):
        # The executor has unwound and terminated its subprocess before this path.
        # Preserve existing artifacts as evidence, never as an accepted result.
        paths = [str(p.relative_to(workspace.plan.attempt_directory))
                 for directory in (workspace.artifacts, workspace.logs)
                 for p in directory.rglob('*') if p.is_file() and not p.is_symlink()
                 and 'publication' not in p.relative_to(directory).parts]
        refs = publish_inventory(workspace.plan.attempt_directory, paths)
        result = WorkflowCompletionResult(workflow=workflow, repository=task.input_contract['repository'],
            base_commit=workspace.metadata.resolved_base_commit, task_attempt=task.attempt_count,
            total_duration_seconds=0, steps=[], success=False, retryable=False,
            termination_reason='authority_expired', worker_version=__version__, artifacts=refs,
            summary={'authority_expiry': {'execution_authority': False, 'scientific_approval': False,
                'checkpoint_kind': 'retained_files_only', 'duration_unknown': True}})
        save_publication_checkpoint(workspace.plan.attempt_directory, binding, result.model_dump(mode='json'))
        await self._register_execution_artifacts(api, task, lease_token, workspace, result, workflow_version)
        return await self._fail_or_lease_lost(api=api, task=task, lease_token=lease_token,
            workspace=workspace, category='authority_expired', failed_step=None, return_code=None,
            stdout_log=None, stderr_log=None, retryable=False,
            execution_evidence={'summary': result.summary, 'artifacts': result.artifacts})

    async def _register_execution_artifacts(
        self,
        api: AgentAPI,
        task: Task,
        lease_token: str,
        workspace: TaskWorkspace,
        execution: WorkflowExecutionResult,
        workflow_version: str,
    ) -> None:
        publication = manifest_registration_metadata(workspace.plan.attempt_directory)
        log_metadata = {relative: {'step': step.name, 'stream': stream}
                        for step in execution.steps
                        for stream, relative in (('stdout', step.stdout_log), ('stderr', step.stderr_log))}
        for entry in publication_records(workspace.plan.attempt_directory):
            await api.register_artifact(
                task.id,
                ArtifactCreateRequest(
                    lease_token=lease_token,
                    artifact_type=('log' if entry['purpose'] == 'execution_log'
                                   else _artifact_type(Path(entry['path']).name)),
                    name=Path(entry['path']).name,
                    size_bytes=entry['size_bytes'],
                    sha256=entry['sha256'],
                    location=f"workspace://{entry['path']}",
                    storage_backend="workspace",
                    workflow=execution.workflow,
                    workflow_version=workflow_version,
                    source_commit=execution.base_commit,
                    metadata={**log_metadata.get(entry['path'], {}),
                              **({'authority_expired_cleanup': True}
                                 if execution.termination_reason == 'authority_expired' else {}),
                              "execution_artifact": True, "purpose": entry['purpose'],
                              "manifest": 'artifacts/publication/manifest.json',
                              "publication": publication},
                ),
            )

    @staticmethod
    async def _retry_publication(operation, heartbeat):
        for attempt in range(3):
            try:
                return await operation()
            except (APIConnectionError, APIServerError):
                if attempt == 2:
                    raise
                await heartbeat({'phase': 'publication', 'stage': 'retry', 'attempt': attempt + 1})
                await asyncio.sleep(2 ** attempt)

    @staticmethod
    async def _release_after_cancellation(
        api: AgentAPI,
        task_id: UUID,
        lease_token: str,
        *,
        started: bool,
    ) -> None:
        release = asyncio.create_task(
            api.release_task(
                task_id,
                TaskReleaseRequest(
                    lease_token=lease_token,
                    message=(
                        "Restricted worker released task after cancellation "
                        f"({'running' if started else 'leased'})."
                    ),
                ),
            )
        )
        try:
            await asyncio.shield(release)
        except WorkerAPIError:
            pass


def _artifact_type(name: str) -> str:
    if name in {"pr-bundle.json", "research-evidence.json"}:
        return "result"
    if name.endswith((".md", ".html", ".pdf")):
        return "report"
    return "evidence"
