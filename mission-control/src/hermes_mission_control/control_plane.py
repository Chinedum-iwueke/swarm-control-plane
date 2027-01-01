from __future__ import annotations

import asyncio
import copy
import json
import time
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .config import MissionControlSettings
from .freshness import age_provenance, build_snapshot_provenance
from .live_projection import CLOCKS, ROUTES, Projection
from .models import ApprovalDecision, IntakeRequest, ProposalDecision


class ControlPlaneError(RuntimeError):
    """A safe, credential-free control-plane error."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ControlPlaneClient:
    def __init__(
        self,
        settings: MissionControlSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.normalized_api_url,
            headers={
                "Authorization": f"Bearer {settings.read_token()}",
                "Accept": "application/json",
            },
            timeout=settings.request_timeout_seconds,
            transport=transport,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        self._telemetry_slots = asyncio.Semaphore(2)
        self._campaign_links = {}
        self._past_mandates = {}
        self._mandate_head = None
        self.projection = Projection()
        self._refresh_lock = None
        self._dashboard_cache: dict[str, Any] | None = None
        self._dashboard_refresh_task: asyncio.Task[dict[str, Any]] | None = None

    async def close(self) -> None:
        if self._dashboard_refresh_task and not self._dashboard_refresh_task.done():
            self._dashboard_refresh_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._dashboard_refresh_task
        await self._client.aclose()

    def warm_dashboard(self) -> None:
        """Populate the first dashboard snapshot without delaying app startup."""
        self._ensure_dashboard_refresh()

    async def readiness(self) -> dict[str, Any]:
        """Verify transport and operator authentication without building a dashboard."""
        health, scopes = await asyncio.gather(
            self._request("GET", "/health", authenticated=False),
            self._request("GET", "/v1/control/scopes"),
        )
        return {"health": health, "control_scopes": scopes}

    async def campaign_home(self, *, campaign_id, digest: str) -> dict:
        return await self._request(
            "GET", "/v1/mission-control/telemetry/campaign-home",
            params={"campaign_id": str(campaign_id), "digest": digest},
        )

    async def campaign_loop(self, **filters):
        return await self._request(
            "GET", "/v1/mission-control/telemetry/campaign-loop",
            params={k: str(v) for k, v in filters.items() if v is not None},
        )

    async def inspection(self, **filters):
        return await self._request(
            "GET", "/v1/mission-control/telemetry/inspection",
            params={k: str(v) for k, v in filters.items() if v is not None},
        )

    async def backtest_activity(self, *, category="all", tier="all", offset=0) -> dict:
        return await self._request(
            "GET",
            "/v1/research/alpha-campaigns/backtests/activity",
            params={"category": category, "tier": tier, "offset": offset, "limit": 50},
        )

    async def candidate_blockers(self, *, category="all", query="", offset=0) -> dict:
        return await self._request(
            "GET",
            "/v1/research/alpha-campaigns/candidates/blockers",
            params={
                "category": category,
                "query": query,
                "offset": offset,
                "limit": 25,
            },
        )

    async def venue_event_history(
        self,
        *,
        environment: str | None = None,
        venue: str | None = None,
        replay_id: str | None = None,
    ) -> dict[str, Any]:
        params = {
            key: value
            for key, value in {
                "environment": environment,
                "venue": venue,
                "replay_id": replay_id,
            }.items()
            if value is not None
        }
        return await self._request("GET", "/v1/execution/events", params=params)

    async def decision_journal(self, params: dict) -> dict:
        return await self._request("GET", "/v1/tasks/decision-journal", params=params)

    async def decision_detail(self, event_id: int) -> dict:
        return await self._request("GET", f"/v1/tasks/decision-journal/{event_id}")

    async def agent_tasks(
        self, agent_id: str, *, offset: int = 0, limit: int = 25
    ) -> list[dict[str, Any]]:
        return await self._request(
            "GET",
            f"/v1/tasks/agent-history/{agent_id}",
            params={
                "offset": offset,
                "limit": limit,
            },
        )

    async def agent_current_tasks(self, agent_id: str) -> list[dict[str, Any]]:
        return await self._request(
            "GET",
            f"/v1/tasks/agent-history/{agent_id}",
            params={
                "current_only": True,
                "limit": 100,
            },
        )

    def projection_summary(self):
        snapshot = self._dashboard_cache
        if not snapshot:
            return None
        meta = copy.deepcopy(snapshot["provenance"])
        age_provenance(meta)
        return {
            "provenance": {"generated_at": meta["generated_at"], "freshness": meta["freshness"]},
            "approval_center": {"counts": snapshot["approval_center"].get("counts", {})},
            "operation_summary": snapshot["operation_summary"],
            "projection_version": snapshot["projection_version"],
            "work_revision": self.projection.cursor,
            "replay_available": bool(self.projection.cursor),
        }

    async def hosted_summary(self):
        return await self._request("GET", "/v1/mission-control/hosted/summary")

    async def dashboard(self, *, refresh: bool = False) -> dict[str, Any]:
        if self._settings.vm2_projection:
            return await self._request("GET", "/v1/mission-control/hosted/dashboard", params={"refresh":refresh})
        if refresh:
            return copy.deepcopy(await asyncio.shield(self._ensure_dashboard_refresh()))
        if self._dashboard_cache is None:
            snapshot = await asyncio.shield(self._ensure_dashboard_refresh())
            return copy.deepcopy(snapshot)

        snapshot = copy.deepcopy(self._dashboard_cache)
        age_provenance(snapshot.get("provenance"))
        if not self.projection.cursor or time.monotonic()-self.projection.clocks_at > 30:
            self._ensure_dashboard_refresh()
        return snapshot

    def _ensure_dashboard_refresh(self) -> asyncio.Task[dict[str, Any]]:
        if self._dashboard_refresh_task is None or self._dashboard_refresh_task.done():
            self._dashboard_refresh_task = asyncio.create_task(
                self._refresh_dashboard_cache()
            )
            self._dashboard_refresh_task.add_done_callback(
                self._consume_background_refresh_error
            )
        return self._dashboard_refresh_task

    @staticmethod
    def _consume_background_refresh_error(
        task: asyncio.Task[dict[str, Any]],
    ) -> None:
        if not task.cancelled():
            task.exception()

    async def _refresh_dashboard_cache(self, keys=None) -> dict[str, Any]:
        if self._refresh_lock is None:
            self._refresh_lock = asyncio.Lock()
        async with self._refresh_lock:
            snapshot = await (
                self._load_dashboard() if keys is None else self._load_dashboard(keys)
            )
            if "provenance" in snapshot:
                self.projection.record(
                    self._dashboard_cache, snapshot, keys, time.monotonic()
                )
            self._dashboard_cache = snapshot
            return snapshot

    async def dashboard_patch(self, since: str) -> dict:
        if self._settings.vm2_projection:
            return await self._request("GET", "/v1/mission-control/hosted/dashboard", params={"since":since})
        if self._dashboard_cache is None:
            await self.dashboard()
        return self.projection.read(self._dashboard_cache, since)

    async def _telemetry_read(self, resource: str, **kwargs) -> dict:
        # The API shares two database reader slots across snapshots, replay
        # and the SSE dispatcher. A window change can request all three at once.
        try:
            await asyncio.wait_for(self._telemetry_slots.acquire(), timeout=5)
        except asyncio.TimeoutError as exc:
            raise ControlPlaneError("Telemetry queue full", status_code=503) from exc
        try:
            for delay in (0, 0.15, 0.45):
                if delay:
                    await asyncio.sleep(delay)
                try:
                    return await self._request(
                        "GET", f"/v1/mission-control/telemetry/{resource}", **kwargs
                    )
                except ControlPlaneError as exc:
                    if exc.status_code != 503 or "reader capacity reached" not in str(exc):
                        raise
                    if delay == 0.45:
                        raise
        finally:
            self._telemetry_slots.release()

    async def poll_changes(self) -> dict:
        """Single upstream replay reader shared by all local overview subscribers."""
        projection = self.projection
        cursor = projection.cursor
        keys = set()
        try:
            for _ in range(4):
                page = await self._telemetry_read(
                    "changes",
                    params={"cursor": cursor} if cursor else {},
                )
                if page["status"] not in {"ok", "reset"}:
                    raise ControlPlaneError("Replay dispatcher unavailable")
                if page["status"] == "reset" or cursor is None:
                    keys = None
                    break
                for event in page["events"]:
                    route = ROUTES.get(event["source"])
                    if not route:
                        keys = None
                        break
                    keys.update(route.split())
                cursor = page["cursor"]
                if keys is None or not page["more"]:
                    break
            else:
                # A slow client must not accumulate an unbounded catch-up queue.
                page = await self._telemetry_read("changes")
                keys = None
            next_cursor = page["cursor"]
            if not isinstance(next_cursor, str) or not next_cursor:
                raise ControlPlaneError("Missing replay cursor")
        except (ControlPlaneError, KeyError, TypeError, ValueError):
            projection.cursor = None
            # Backward-compatible full polling while the replay API is unavailable.
            if (
                self._dashboard_cache is not None
                and time.monotonic() - projection.full_at < 15
            ):
                return self._dashboard_cache
            return await self.dashboard(refresh=True)
        now = time.monotonic()
        if now - projection.full_at >= 120:
            keys = None
        elif keys is not None and now - projection.clocks_at >= 20:
            keys.update(CLOCKS)
        if keys is None:
            # A pre-existing full read may have started before the replay barrier.
            snapshot = await self._refresh_dashboard_cache()
        elif keys:
            snapshot = await self._refresh_dashboard_cache(keys)
        else:
            snapshot = self._dashboard_cache
        projection.cursor = next_cursor
        return snapshot

    async def _load_dashboard(self, keys=None) -> dict[str, Any]:
        task_headers: dict[str, str] = {}
        fetches = {
            "health": self._request("GET", "/health", authenticated=False),
            "tasks": self._request(
                "GET",
                "/v1/tasks",
                params={"limit": 100, "compact": True},
                response_headers=task_headers,
            ),
            "agents": self._request("GET", "/v1/agents"),
            "approvals": self._request(
                "GET", "/v1/approvals", params={"status": "pending"}
            ),
            "approval_center": self._optional_object(
                "/v1/approval-center?compact=true",
                {
                    "generated_at": None,
                    "counts": {
                        "pending": 0,
                        "actionable": 0,
                        "blocked": 0,
                        "decided": 0,
                    },
                    "items": [],
                },
            ),
            "artifacts": self._request("GET", "/v1/artifacts", params={"limit": 100}),
            "control_scopes": self._request("GET", "/v1/control/scopes"),
            "package_deployments": self._request("GET", "/v1/packages/deployments"),
            "proposals": self._request("GET", "/v1/proposals"),
            "missions": self._request("GET", "/v1/missions"),
            "research_programs": self._request("GET", "/v1/research-programs"),
            "research_cycles": self._request("GET", "/v1/research-programs/cycles"),
            "research_domains": self._optional_collection("/v1/research/domains"),
            "research_intelligence_runs": self._optional_collection(
                "/v1/research/intelligence/runs"
            ),
            "research_domain_readiness": self._optional_collection(
                "/v1/research/curricula/readiness"
            ),
            "research_memory_exports": self._optional_collection(
                "/v1/research/memory-exports"
            ),
            "operational_notes": self._optional_collection("/v1/operational-notes"),
            "research_dataset_manifests": self._optional_collection(
                "/v1/research/data-contracts/manifests"
            ),
            "research_dataset_builds": self._optional_collection(
                "/v1/research/data-contracts/builds"
            ),
            "alpha_campaigns": self._optional_collection(
                "/v1/research/alpha-campaigns?compact=true"
            ),
            "backtest_activity": self._optional_object(
                "/v1/research/alpha-campaigns/backtests/activity",
                {"items": [], "counts": {}, "total": 0, "unavailable": True},
            ),
            "research_utilization": self._optional_object(
                "/v1/research/utilization/current",
                {
                    "items": [],
                    "claim_boundary": (
                        "No current native capacity snapshot is available."
                    ),
                    "unavailable": True,
                },
            ),
            "alpha_discovery": self._optional_object(
                "/v1/research/alpha-discovery/overview?compact=true",
                {
                    "mandates": [],
                    "cycles": [],
                    "throughput": {},
                    "stalls": [],
                    "agents": [],
                },
            ),
            "signal_surveillance": self._optional_object(
                "/v1/research/quantitative-receipts/signal-surveillance",
                {
                    "counts": {
                        "families": 0,
                        "trials": 0,
                        "evaluated": 0,
                        "invalid": 0,
                        "question_candidates": 0,
                    },
                    "items": [],
                    "claim_boundary": "No canonical DISC-010 receipt is registered.",
                },
            ),
            "evidence_dossiers": self._optional_collection(
                "/v1/research/memory/dossiers"
            ),
            "evidence_lifecycle_states": self._optional_items(
                "/v1/research/evidence/lifecycle/objects"
            ),
            "blocked_artifact_register": self._optional_object(
                "/v1/research/ingestion/recoveries/blocked-artifacts",
                {"total": 0, "counts_by_classification": {}, "items": []},
            ),
            "fleet_health": self._optional_object(
                "/v1/fleet/health", {"generated_at": None, "machines": []}
            ),
            "observability": self._optional_object(
                "/v1/observability/overview",
                {
                    "generated_at": None,
                    "catalog": None,
                    "summary": {},
                    "services": [],
                    "alerts": [],
                },
            ),
            "execution_telemetry": self._venue_overview(
                "/v1/execution/overview",
                {
                    "generated_at": None,
                    "environment": None,
                    "venues": [],
                    "counts": {"current": 0, "stale": 0, "degraded": 0},
                    "claim_boundary": "No canonical venue replay has been published.",
                },
            ),
            "authority": self._optional_object(
                "/v1/authority/overview",
                {"policy": None, "delegations": [], "exceptions": [], "expired": {}},
            ),
            "codex_auth_recoveries": self._optional_collection(
                "/v1/codex-auth/recoveries"
            ),
            "agent_charters": self._optional_collection(
                "/v1/agent-governance/charters"
            ),
            "agent_capability_grants": self._optional_collection(
                "/v1/agent-governance/grants"
            ),
            "workload_identities": self._optional_object(
                "/v1/workload-identities/overview",
                {
                    "enforcement_active": False,
                    "identities": [],
                    "active_secret_policies": 0,
                    "active_emergency_grants": 0,
                    "expiring_credentials": 0,
                },
            ),
            "institutional_lifecycles": self._optional_object(
                "/v1/lifecycles/projections", {"items": [], "count": 0}
            ),
            "lifecycle_consequences": self._optional_object(
                "/v1/lifecycle-consequences", {"items": [], "count": 0}
            ),
            "operations": self._optional_collection("/v1/operations"),
            "surveillance_sources": self._optional_collection(
                "/v1/research/surveillance/sources"
            ),
            "surveillance_candidates": self._optional_collection(
                "/v1/research/surveillance/candidates"
            ),
            "surveillance_digests": self._optional_collection(
                "/v1/research/surveillance/digests"
            ),
            "scientific_review_queue": self._optional_collection(
                "/v1/research/scientific-fidelity/review-queue"
            ),
            "scientific_benchmarks": self._optional_collection(
                "/v1/research/scientific-fidelity/benchmarks"
            ),
            "mathematics_capabilities": self._optional_collection(
                "/v1/research/scientific-fidelity/mathematics/capabilities"
            ),
            "scientific_assurance": self._optional_object(
                "/v1/research/scientific-fidelity/assurance/overview",
                {
                    "counts": {},
                    "requests": [],
                    "receipts": [],
                    "claim_boundary": "Scientific assurance service is unavailable.",
                },
            ),
            "intelligence_evaluation": self._optional_object(
                "/v1/research/intelligence-evaluation/readiness",
                {
                    "status": "not_demonstrated",
                    "domains": {},
                    "limitations": ["evaluation_service_unavailable"],
                },
            ),
            "derived_state": self._optional_object(
                "/v1/research/derived-state/status",
                {
                    "corpus_epoch": None,
                    "pending_changes": 0,
                    "retrieval": {"stale": True},
                    "graph": {"stale": True},
                    "current": False,
                    "latest_run": None,
                    "claim_boundary": "Derived-state service is unavailable.",
                },
            ),
        }
        # Leave pool headroom for workers. Never orphan requests on a failed refresh.
        result = {}
        if keys is not None:
            result = self._dashboard_cache.copy()
            for name in set(fetches) - keys:
                fetches.pop(name).close()
        pending = iter(fetches.items())

        async def consume():
            for key, request in pending:
                result[key] = await request

        workers = [asyncio.create_task(consume()) for _ in range(3)]
        try:
            await asyncio.gather(*workers)
        finally:
            for worker in workers:
                worker.cancel()
            for _, request in pending:
                request.close()
            await asyncio.gather(*workers, return_exceptions=True)
        if keys is not None and "tasks" not in keys:
            task_headers["x-tasks-observed-at"] = result["provenance"]["sources"]["tasks"]["source_timestamp"]
        counts: dict[str, int] = {}
        for operation in result["operations"]:
            state = operation.get("state", "unknown")
            counts[state] = counts.get(state, 0) + 1
        if keys is None or "operations" in keys:
            result["operation_summary"] = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "counts": counts,
                "active_total": sum(
                    counts.get(state, 0)
                    for state in (
                        "queued",
                        "waiting_approval",
                        "running",
                        "blocked",
                        "stalled",
                    )
                ),
                "terminal_total": sum(
                    counts.get(state, 0) for state in ("succeeded", "failed", "cancelled")
                ),
            }
        result["provenance"] = build_snapshot_provenance(
            result, tasks_observed_at=task_headers.get("x-tasks-observed-at")
        ).model_dump(mode="json")
        return result

    async def task_detail(self, task_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/tasks/{task_id}")

    async def adjudicate_scientific_representation(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        allowed = {
            "representation_id",
            "reviewer_id",
            "reviewer_role",
            "decision",
            "rationale",
            "gold_payload",
            "corpus_digest",
        }
        if set(payload) - allowed:
            raise ValueError("Unsupported scientific adjudication fields.")
        return await self._request(
            "POST", "/v1/research/scientific-fidelity/adjudications", json=payload
        )

    async def alpha_mandates(self) -> list[dict[str, Any]]:
        # Compact overview keeps pending specifications intact and omits
        # historical payloads that can overwhelm the operator connection.
        overview = await self._request(
            "GET", "/v1/research/alpha-discovery/overview?compact=true"
        )
        return overview["mandates"]

    async def approve_alpha_mandate(
        self, mandate_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if set(payload) != {"expected_mandate_digest", "reason"}:
            raise ValueError("Alpha mandate approval fields are invalid.")
        return await self._request(
            "POST",
            f"/v1/research/alpha-discovery/mandates/{mandate_id}/approve",
            json={**payload, "actor": "founder-operator"},
        )

    async def renew_alpha_mandate(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = {
            "source_mandate_id",
            "expected_source_mandate_digest",
            "cadence",
            "objective",
        }
        if set(payload) != required:
            raise ValueError("Alpha mandate renewal fields are invalid.")
        return await self._request(
            "POST",
            "/v1/research/alpha-discovery/mandates/renew",
            json={**payload, "created_by": "founder-mission-control"},
        )

    async def retry_codex_auth(
        self, recovery_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._request(
            "POST", f"/v1/codex-auth/recoveries/{recovery_id}/retry", json=payload
        )

    async def scientific_review_context(self, representation_id: str) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"/v1/research/scientific-fidelity/review-context/{representation_id}",
        )

    async def decide_research_cycle(
        self,
        cycle_id: str,
        expected_question_digest: str,
        decision: str,
        rationale: str,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/research-programs/cycles/{cycle_id}/decision",
            json={
                "expected_question_digest": expected_question_digest,
                "decision": decision,
                "rationale": rationale,
                "decided_by": "founder-operator",
            },
        )

    async def _venue_overview(self, path, fallback):
        overview = await self._optional_object(path, fallback)
        if not getattr(self._settings, "hosted", False):
            return overview
        try:
            token = Path("/run/secrets/arm_a_projection").read_text().strip()
            response = await self._client.get(
                "/v1/arm-a/projection", headers={"X-Arm-Projection": token}
            )
            response.raise_for_status()
            paper = response.json()
            if not isinstance(paper, dict) or paper.get("mode") != "paper":
                raise ValueError("Invalid projection")
        except (OSError, ValueError, httpx.HTTPError):
            paper = {"feed": "unknown", "latest": None}
        return {**overview, "arm_a": paper}

    async def _optional_object(
        self, path: str, fallback: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            response = await self._client.get(path)
        except httpx.TransportError:
            unavailable = copy.deepcopy(fallback)
            unavailable["unavailable"] = True
            unavailable["unavailable_reason"] = "transport_error"
            return unavailable
        if response.status_code == 404:
            unavailable = copy.deepcopy(fallback)
            unavailable["unavailable"] = True
            unavailable["unavailable_reason"] = "endpoint_not_available"
            return unavailable
        if response.is_success:
            result = response.json()
            if isinstance(result, dict):
                return result
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}"
        )

    async def _optional_items(self, path: str) -> list[dict[str, Any]]:
        result = await self._optional_object(path, {"items": []})
        items = result.get("items", [])
        if isinstance(items, list):
            return items
        raise ControlPlaneError("Control plane returned an invalid item collection.")

    async def nominate_publication(self, publication_id: str, payload: dict) -> dict:
        return await self._request(
            "POST",
            f"/v1/research/surveillance/candidates/{publication_id}/disposition",
            json={**payload, "decision": "propose_question", "decided_by": "founder-operator"},
        )

    async def replay_surveillance_candidate(
        self, publication_id: str
    ) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"/v1/research/surveillance/candidates/{publication_id}/replay",
        )

    async def knowledge_graph(self, *, limit: int = 100) -> dict[str, Any]:
        return await self._request(
            "GET", "/v1/research/graph/overview", params={"limit": limit}
        )

    async def knowledge_atlas(self, params: dict) -> dict:
        return await self._request("GET", "/v1/research/graph/atlas", params=params)

    async def knowledge_landscape(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/v1/research/graph/landscape", json=payload)

    async def episode_replay(self, episode_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/research/graph/episodes/{episode_id}/replay"
        )

    async def quantitative_receipt(self, receipt_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/research/quantitative-receipts/{receipt_id}"
        )

    async def knowledge_catalog(self, *, limit: int = 500) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/v1/research/evidence/objects",
            params={"object_type": "source", "limit": limit},
        )

    async def research_evidence_object(self, object_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/research/evidence/objects/{object_id}")

    async def research_evidence_lineage(self, object_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/research/evidence/objects/{object_id}/lineage"
        )

    async def query_knowledge_graph(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/v1/research/graph/query", json=payload)

    async def research_retrieval(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/v1/research/retrieval/query", json=payload)

    async def knowledge_activity(self, cursor: str | None = None) -> dict[str, Any]:
        params = {"limit": 50}
        if cursor:
            params["cursor"] = cursor
        return await self._request(
            "GET", "/v1/research/retrieval/activity", params=params
        )

    async def cognitive_activity(self, params: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "GET", "/v1/research/retrieval/cognition", params=params
        )

    async def telemetry_snapshot(self) -> dict[str, Any]:
        return await self._telemetry_read("snapshot")

    async def telemetry_events(self, *, window="live", cursor=None, follow=None) -> dict[str, Any]:
        params = {"window": window}
        if follow:
            params["follow"] = follow
        if cursor:
            params["cursor"] = cursor
        return await self._telemetry_read("events", params=params)

    async def research_context_pack(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "POST", "/v1/research/graph/context-packs", json=payload
        )

    async def mathematics_search(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "POST", "/v1/research/scientific-fidelity/mathematics/search", json=payload
        )

    async def mathematics_context_pack(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/research/scientific-fidelity/mathematics/context-packs",
            json=payload,
        )

    async def replay_research_citation(self, object_id: str) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"/v1/research/retrieval/objects/{object_id}/replay",
            timeout=120.0,
        )

    async def get_evidence_dossier(self, dossier_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/research/memory/dossiers/{dossier_id}")

    async def replay_evidence_dossier(self, dossier_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/research/memory/dossiers/{dossier_id}/replay"
        )

    async def get_evidence_lifecycle(self, object_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/research/evidence/lifecycle/objects/{object_id}"
        )

    async def transition_evidence_lifecycle(
        self, object_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        allowed = {
            "action",
            "authority",
            "reason",
            "successor_object_id",
            "effective_at",
        }
        if set(payload) - allowed:
            raise ValueError("Unsupported evidence lifecycle fields.")
        return await self._request(
            "POST",
            f"/v1/research/evidence/lifecycle/objects/{object_id}/actions",
            json=payload,
        )

    async def transition_operational_note(
        self, note_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        allowed = {"action", "reason", "assigned_to", "deferred_until", "evidence"}
        if set(payload) - allowed:
            raise ValueError("Unsupported operational-note fields.")
        return await self._request(
            "POST",
            f"/v1/operational-notes/{note_id}/transitions",
            json={"actor": "founder-mission-control", **payload},
        )

    async def transition_service_alert(
        self, alert_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        allowed = {"action", "reason", "silence_seconds"}
        if set(payload) - allowed:
            raise ValueError("Unsupported service-alert fields.")
        return await self._request(
            "POST", f"/v1/observability/alerts/{alert_id}", json=payload
        )

    async def request_operational_note_proposal(
        self, note_id: str, objective: str
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/operational-notes/{note_id}/proposal-request",
            json={
                "requested_by": "founder-mission-control",
                "objective": objective,
            },
        )

    async def propose_research_memory_sync(self) -> dict[str, Any]:
        return await self._request(
            "POST", "/v1/research/memory-sync/proposals", json={}
        )

    async def create_intake(self, request: IntakeRequest) -> dict[str, Any]:
        now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        payload = {
            "task_number": f"FOUNDER-{request.kind.upper()}-{now}",
            "project": request.project,
            "task_type": "founder_request",
            "title": request.title,
            "objective": request.objective,
            "priority": 70,
            "risk_level": request.risk_level,
            "created_by": "founder-mission-control",
            "input_contract": {
                "schema_version": 1,
                "request_kind": request.kind,
                "objective": request.objective,
            },
            "expected_outputs": ["reviewed structured execution plan"],
            "acceptance_criteria": request.acceptance_criteria,
            "approval_policy": {
                "kind": "explicit" if request.risk_level >= 2 else "automatic",
                "risk": request.risk_level,
            },
            "approval_required": request.risk_level >= 2,
            "required_capabilities": ["founder-intake"],
            "allowed_machines": ["vm1-developer"],
            "max_attempts": 1,
        }
        return await self._request("POST", "/v1/tasks", json=payload)

    async def conversations(self) -> list[dict[str, Any]]:
        return await self._request(
            "GET", "/v1/conversations", params={"founder_key": "founder:primary"}
        )

    async def conversation_workspace(self, conversation_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/conversations/{conversation_id}/workspace"
        )

    async def conversation_work_events(
        self, conversation_id: str, *, after: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if after:
            params["after"] = after
        return await self._request(
            "GET", f"/v1/conversations/{conversation_id}/work-events", params=params
        )

    async def open_campaigns(self) -> list[dict]:
        return await self._request("GET", "/v1/conversations/campaigns/open")

    async def create_conversation(self, title: str, message: str, *, campaign: dict | None = None) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/conversations",
            json={
                **({"campaign": campaign} if campaign else {}),
                "founder_key": "founder:primary",
                "channel": "mission-control",
                "title": title,
                "message": message,
            },
        )

    async def add_conversation_turn(
        self, conversation_id: str, message: str
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/conversations/{conversation_id}/turns",
            json={
                "founder_key": "founder:primary",
                "channel": "mission-control",
                "message": message,
            },
        )

    async def transition_conversation(
        self, conversation_id: str, action: str, reason: str
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/conversations/{conversation_id}/transitions",
            json={"founder_key": "founder:primary", "action": action, "reason": reason},
        )

    async def decide_proposal(
        self,
        proposal_id: str,
        action: str,
        decision: ProposalDecision,
    ) -> dict[str, Any]:
        if action not in {"materialize", "reject"}:
            raise ValueError("Unsupported proposal action.")
        payload = {
            "actor": "founder-mission-control",
            "reason": decision.reason,
        }
        if decision.mandate_id is not None:
            payload.update(
                {
                    "mandate_id": str(decision.mandate_id),
                    "mandate_digest": decision.mandate_digest,
                }
            )
        return await self._request(
            "POST",
            f"/v1/proposals/{proposal_id}/{action}",
            json=payload,
        )

    async def _campaign_for_review(self, campaign_id: str) -> dict:
        row = await self._request("GET", f"/v1/research/alpha-campaigns/{campaign_id}")
        if (row.get("id") != campaign_id or row.get("status") != "awaiting_activation"
                or not row.get("campaign_digest") or not row.get("budget")
                or not row.get("specification") or row["specification"].get("summary_only")):
            raise ControlPlaneError("Campaign changed or its activation contract is incomplete.")
        return row

    @staticmethod
    def _activation_blocker(row: dict, mandates: dict) -> str:
        spec = row["specification"]
        boundary = spec.get("authority_boundary") or {}
        if any(boundary.get(k) is not False for k in ("capital", "orders", "production_promotion", "self_approval")):
            return "No-capital research boundary could not be verified."
        parent = spec.get("research_mandate_id")
        digest = spec.get("research_mandate_digest")
        if parent is None and digest is None:
            return ""
        mandate = mandates.get(parent)
        if not mandate or not digest or mandate.get("mandate_digest") != digest:
            return "Linked mandate is missing or changed."
        if mandate["status"] != "active":
            return f"Linked mandate is {mandate['status'].replace('_', ' ')}."
        now = datetime.now(timezone.utc)
        start, end = (datetime.fromisoformat(mandate[k].replace("Z", "+00:00"))
                      for k in ("valid_from", "valid_until"))
        return "" if start <= now < end else "Outside the linked mandate's validity window."

    async def _review_mandates(self) -> dict:
        recent = await self.alpha_mandates()
        current = {m["id"]: m for m in recent}
        if len(recent) < 30:
            return current
        # The overview omits older mandates. Retain only terminal metadata from
        # the history, never the large specifications or a cached authorization.
        head = recent[0]["id"]
        if head != self._mandate_head:
            history = await self._request("GET", "/v1/research/alpha-discovery/mandates")
            older = [m for m in history if m["id"] not in current]
            self._past_mandates = {
                m["id"]: {k: m[k] for k in ("id", "status", "mandate_digest")}
                for m in older if m["status"] in {"superseded", "expired", "completed", "cancelled"}
            }
            self._mandate_head = head if len(older) == len(self._past_mandates) else None
            return {**current, **{m["id"]: m for m in history}}
        return {**self._past_mandates, **current}

    async def research_approvals(self) -> dict:
        campaigns, by_id = await asyncio.gather(
            self._request("GET", "/v1/research/alpha-campaigns",
                          params={"compact": True, "campaign_status": "awaiting_activation", "limit": 200}),
            self._review_mandates(),
        )
        slots = asyncio.Semaphore(3)

        async def inspect(item):
            async with slots:
                try:
                    key = (item["id"], item["campaign_digest"])
                    if key not in self._campaign_links:
                        row = await self._campaign_for_review(item["id"])
                        if row["campaign_digest"] != item["campaign_digest"]:
                            raise ControlPlaneError("Campaign changed before review.")
                        self._campaign_links[key] = {
                            k: row["specification"].get(k)
                            for k in ("research_mandate_id", "research_mandate_digest", "authority_boundary")
                        }
                    blocker = self._activation_blocker({"specification": self._campaign_links[key]}, by_id)
                except ControlPlaneError:
                    blocker = "Campaign contract unavailable. Refresh to retry."
                return {**item, "blocker": blocker}

        if len(self._campaign_links) > 400:
            self._campaign_links.clear()
        rows = await asyncio.gather(*(inspect(item) for item in campaigns))
        return {"campaigns": rows, "mandates": [m for m in by_id.values() if m["status"] == "awaiting_approval"],
                "limited": len(campaigns) == 200}

    async def campaign_review(self, campaign_id: str) -> dict:
        row = await self._campaign_for_review(campaign_id)
        blocker = self._activation_blocker(row, await self._review_mandates())
        return {**{k: row[k] for k in ("id", "campaign_key", "objective", "campaign_digest",
                                      "specification", "budget")}, "blocker": blocker}

    async def activate_campaign(self, campaign_id: str, digest: str, reason: str) -> dict:
        review = await self.campaign_review(campaign_id)
        if review["blocker"] or review["campaign_digest"] != digest or len(reason.strip()) < 10:
            raise ControlPlaneError(review["blocker"] or "Review the current campaign and provide a rationale.")
        result = await self._request(
            "POST", f"/v1/research/alpha-campaigns/{campaign_id}/activate",
            json={"actor": "founder-operator", "expected_campaign_digest": digest, "reason": reason},
        )
        return {"id": result["id"], "status": result["status"]}

    async def approval_review(self, approval_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/approval-center/{approval_id}")

    async def decide_approval(
        self,
        approval_id: str,
        action: str,
        decision: ApprovalDecision,
    ) -> dict[str, Any]:
        if action not in {"approve", "reject"}:
            raise ValueError("Unsupported approval action.")
        return await self._request(
            "POST",
            f"/v1/approval-center/{approval_id}/{action}",
            json={
                "actor": "founder-mission-control",
                "reason": decision.reason,
                "expires_in_seconds": decision.expires_in_seconds,
                "expected_review_digest": decision.expected_review_digest,
            },
        )

    async def resend_approval(self, task_id: str, reason: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/tasks/{task_id}/rearm-approval",
            json={
                "requested_by": "founder-mission-control",
                "reason": reason,
            },
        )

    async def approve_mission(self, mission_id: str, reason: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/missions/{mission_id}/supervision/approve",
            json={"actor": "founder-mission-control", "reason": reason},
        )

    async def paper_pilot(self, payload=None, *, route=None):
        path = (Path("/run/secrets/arm_a_control") if self._settings.hosted
                else Path.home() / ".config/hermes-mission-control/arm-a-control")
        try:
            token = path.read_text().strip()
        except OSError as exc:
            raise ControlPlaneError("Paper controls unavailable") from exc
        return await self._request(
            "GET" if payload is None else "POST",
            f"/v1/arm-a/{route}"
            if route in ("comparisons","audits")
            else "/v1/arm-a/pilot/" + (route or ("status" if payload is None else "command")),
            headers={"X-Pilot-Control": token},
            **({} if payload is None else {"json": payload}),
        )

    async def set_pause(
        self,
        *,
        paused: bool,
        scope_type: str,
        scope_key: str,
        reason: str,
    ) -> dict[str, Any]:
        if scope_type not in {"global", "machine", "agent", "workflow"}:
            raise ValueError("Unsupported control scope.")
        return await self._request(
            "POST",
            f"/v1/control/{'pause' if paused else 'resume'}",
            json={
                "scope_type": scope_type,
                "scope_key": scope_key,
                "reason": reason,
                "actor": "founder-mission-control",
            },
        )

    async def register_research_document(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._request(
            "POST", "/v1/research/knowledge/documents", json=payload
        )

    async def create_scientific_ingestion(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/research/ingestion/jobs",
            json=payload,
            timeout=self._settings.ingestion_timeout_seconds,
        )

    async def scientific_ingestion_by_digest(
        self, content_digest: str
    ) -> dict[str, Any] | None:
        try:
            response = await self._client.get(
                f"/v1/research/ingestion/jobs/by-digest/{content_digest}",
                timeout=self._settings.ingestion_timeout_seconds,
            )
        except httpx.TransportError as exc:
            raise ControlPlaneError("Control plane is currently unreachable.") from exc
        if response.status_code == 404:
            return None
        if response.is_success:
            return response.json()
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}",
            status_code=response.status_code,
        )

    async def scientific_ingestion_by_id(self, job_id: str) -> dict[str, Any] | None:
        try:
            response = await self._client.get(
                f"/v1/research/ingestion/jobs/{job_id}",
                timeout=self._settings.request_timeout_seconds,
            )
        except httpx.TransportError as exc:
            raise ControlPlaneError("Control plane is currently unreachable.") from exc
        if response.status_code == 404:
            return None
        if response.is_success:
            return response.json()
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}"
        )

    async def process_scientific_ingestion(self, job_id: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/research/ingestion/jobs/{job_id}/process",
            timeout=self._settings.ingestion_timeout_seconds,
        )

    async def recovered_scientific_ingestion(
        self, original_job_id: str
    ) -> dict[str, Any] | None:
        try:
            response = await self._client.get(
                f"/v1/research/ingestion/recoveries/by-original-job/{original_job_id}",
                timeout=self._settings.request_timeout_seconds,
            )
        except httpx.TransportError as exc:
            raise ControlPlaneError("Control plane is currently unreachable.") from exc
        if response.status_code == 404:
            return None
        if response.is_success:
            return response.json()
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}"
        )

    async def reconcile_corpus(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "POST", "/v1/research/corpus-sync/runs", json=payload
        )

    async def rebuild_corpus_projections(self, project: str) -> dict[str, Any]:
        run = await self._request(
            "POST",
            "/v1/research/derived-state/reconciliations",
            json={"requested_by": "founder-mission-control", "force_full": False},
            timeout=self._settings.projection_rebuild_timeout_seconds,
        )
        return {
            "evidence": {
                "project": project,
                "scheduled": run is not None,
                "reconciliation_id": run.get("id") if run else None,
                "state": run.get("state") if run else "current",
                "source_epoch": run.get("source_epoch_target") if run else None,
                "strategy": run.get("strategy") if run else "no_change",
            }
        }

    async def register_research_bundle(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "POST", "/v1/research/knowledge/document-bundles", json=payload
        )

    async def research_document_by_digest(
        self, content_digest: str
    ) -> dict[str, Any] | None:
        try:
            response = await self._client.get(
                f"/v1/research/knowledge/documents/by-digest/{content_digest}"
            )
        except httpx.TransportError as exc:
            raise ControlPlaneError("Control plane is currently unreachable.") from exc
        if response.status_code == 404:
            return None
        if response.is_success:
            return response.json()
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}"
        )

    async def register_research_chunk(
        self, document_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/research/knowledge/documents/{document_id}/chunks",
            json=payload,
        )

    async def intervention_target(self, task_id: str):
        return await self._request("GET", f"/v1/research/alpha-campaigns/intervention-targets/{task_id}")

    async def discovery_intervention(self, cycle_id: str, payload: dict):
        return await self._request(
            "POST", f"/v1/research/alpha-campaigns/discovery-cycles/{cycle_id}/interventions", json=payload
        )

    async def campaign_operation(self, campaign_id: str, payload=None, *, intervention=False):
        path = f"/v1/research/alpha-campaigns/{campaign_id}/"
        if payload is None:
            return await self._request("GET", path + "operation")
        return await self._request("POST", path + ("interventions" if intervention else "operation"), json=payload)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        authenticated: bool = True,
        response_headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> Any:
        headers = kwargs.pop("headers", {})
        if not authenticated:
            headers["Authorization"] = ""
        try:
            response = await self._client.request(
                method, path, headers=headers, **kwargs
            )
        except httpx.TransportError as exc:
            raise ControlPlaneError("Control plane is currently unreachable.") from exc
        if response.is_success:
            if response_headers is not None:
                response_headers.update(response.headers)
            return response.json()
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}",
            status_code=response.status_code,
        )

    async def _optional_collection(self, path: str) -> list[dict[str, Any]]:
        try:
            response = await self._client.get(path)
        except httpx.TransportError:
            return []
        if response.status_code == 404:
            return []
        if response.is_success:
            value = response.json()
            if isinstance(value, list):
                return value
        detail = _safe_detail(response)
        raise ControlPlaneError(
            f"Control plane returned HTTP {response.status_code}: {detail}"
        )


def _safe_detail(response: httpx.Response) -> str:
    try:
        value = response.json()
        detail = (
            value.get("detail", "Request failed.") if isinstance(value, dict) else value
        )
        rendered = json.dumps(detail, ensure_ascii=True)
    except (ValueError, TypeError):
        rendered = "Request failed."
    return rendered[:1000]
