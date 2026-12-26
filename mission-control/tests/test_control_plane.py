from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from hermes_mission_control.config import MissionControlSettings
from hermes_mission_control.control_plane import (
    ControlPlaneClient,
    ControlPlaneError,
)
from hermes_mission_control.models import (
    ApprovalDecision,
    IntakeRequest,
    MandateRenewalRequest,
    ProposalDecision,
)


@pytest.mark.asyncio
async def test_agent_history_and_current_queries_use_distinct_authoritative_filters(settings):
    client = ControlPlaneClient(settings)
    calls = []
    async def request(method, path, **kwargs):
        calls.append((path, kwargs["params"]))
        return []
    client._request = request
    try:
        await client.agent_tasks("agent-1", offset=25, limit=25)
        await client.agent_current_tasks("agent-1")
    finally:
        await client.close()
    assert calls[0][0] == "/v1/tasks/agent-history/agent-1"
    assert "assigned_agent_id" not in calls[0][1]
    assert calls[0][1]["offset"] == 25
    assert calls[1][0] == calls[0][0]
    assert calls[1][1]["current_only"] is True


@pytest.mark.asyncio
async def test_conversation_work_event_cursor_is_forwarded_without_mutation(
    settings: MissionControlSettings,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "conversation_id": "conversation-id",
                "events": [],
                "next_cursor": "cursor-1",
                "has_more": False,
                "high_watermark": "cursor-1",
            },
        )

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.conversation_work_events(
            "conversation-id", after="cursor-1", limit=25
        )
    finally:
        await client.close()

    assert seen[0].url.path == "/v1/conversations/conversation-id/work-events"
    assert dict(seen[0].url.params) == {"limit": "25", "after": "cursor-1"}


@pytest.mark.asyncio
async def test_readiness_checks_health_and_operator_authentication(
    settings: MissionControlSettings,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/control/scopes":
            return httpx.Response(200, json={"scopes": ["control:read"]})
        return httpx.Response(500)

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.readiness()
    finally:
        await client.close()

    assert result == {
        "health": {"status": "ok"},
        "control_scopes": {"scopes": ["control:read"]},
    }
    assert [request.url.path for request in seen] == [
        "/health",
        "/v1/control/scopes",
    ]
    assert seen[0].headers["authorization"] == ""
    assert seen[1].headers["authorization"] == (
        "Bearer operator-token-that-is-long-enough"
    )


@pytest.mark.asyncio
async def test_dashboard_uses_bearer_without_exposing_token(
    settings: MissionControlSettings,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path in {
            "/v1/tasks", "/v1/approval-center", "/v1/research/alpha-campaigns",
            "/v1/research/alpha-discovery/overview",
        }:
            assert request.url.params["compact"] == "true"
        if request.url.path == "/v1/tasks":
            return httpx.Response(
                200, json=[], headers={"X-Tasks-Observed-At": datetime.now(timezone.utc).isoformat()}
            )
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/research/alpha-campaigns/backtests/activity":
            return httpx.Response(200, json={"items": [], "counts": {}, "total": 0})
        if request.url.path == "/v1/research/utilization/current":
            return httpx.Response(
                200,
                json={
                    "items": [],
                    "claim_boundary": "Native capacity custody only.",
                },
            )
        if request.url.path.endswith("/blocked-artifacts"):
            return httpx.Response(
                200,
                json={"total": 0, "counts_by_classification": {}, "items": []},
            )
        if request.url.path.endswith("/evidence/lifecycle/objects"):
            return httpx.Response(200, json={"items": [], "count": 0})
        if request.url.path == "/v1/fleet/health":
            return httpx.Response(200, json={"generated_at": None, "machines": []})
        if request.url.path == "/v1/observability/overview":
            return httpx.Response(
                200,
                json={
                    "generated_at": None,
                    "catalog": None,
                    "summary": {},
                    "services": [],
                    "alerts": [],
                },
            )
        if request.url.path == "/v1/execution/overview":
            return httpx.Response(
                200,
                json={
                    "generated_at": "2026-09-12T12:00:00Z",
                    "environment": None,
                    "venues": [],
                    "counts": {"current": 0, "stale": 0, "degraded": 0},
                    "claim_boundary": "Canonical replay evidence only.",
                },
            )
        if request.url.path == "/v1/operations/summary":
            return httpx.Response(
                200,
                json={
                    "generated_at": None,
                    "counts": {},
                    "active_total": 0,
                    "terminal_total": 0,
                },
            )
        if request.url.path == "/v1/authority/overview":
            return httpx.Response(
                200,
                json={
                    "policy": {"version": "1.0.0", "status": "active"},
                    "delegations": [],
                    "exceptions": [],
                    "expired": {},
                },
            )
        if request.url.path == "/v1/workload-identities/overview":
            return httpx.Response(
                200,
                json={
                    "enforcement_active": True,
                    "identities": [],
                    "active_secret_policies": 0,
                    "active_emergency_grants": 0,
                    "expiring_credentials": 0,
                },
            )
        if request.url.path == "/v1/lifecycles/projections":
            return httpx.Response(200, json={"items": [], "count": 0})
        if request.url.path == "/v1/lifecycle-consequences":
            return httpx.Response(200, json={"items": [], "count": 0})
        if request.url.path == "/v1/approval-center":
            return httpx.Response(
                200,
                json={
                    "generated_at": None,
                    "counts": {
                        "pending": 0,
                        "actionable": 0,
                        "blocked": 0,
                        "decided": 0,
                    },
                    "items": [],
                },
            )
        if request.url.path == "/v1/research/intelligence-evaluation/readiness":
            return httpx.Response(
                200,
                json={
                    "status": "not_demonstrated",
                    "domains": {},
                    "limitations": ["no_evaluation_suite"],
                },
            )
        if request.url.path == "/v1/research/derived-state/status":
            return httpx.Response(
                200,
                json={
                    "corpus_epoch": 42,
                    "pending_changes": 0,
                    "retrieval": {"source_epoch": 42, "stale": False},
                    "graph": {"source_epoch": 42, "stale": False},
                    "current": True,
                    "latest_run": None,
                    "claim_boundary": "Derived state is current.",
                },
            )
        if request.url.path == "/v1/research/alpha-discovery/overview":
            return httpx.Response(
                200,
                json={
                    "mandates": [],
                    "cycles": [],
                    "throughput": {},
                    "stalls": [],
                    "agents": [],
                },
            )
        if request.url.path == (
            "/v1/research/quantitative-receipts/signal-surveillance"
        ):
            return httpx.Response(
                200,
                json={
                    "counts": {
                        "families": 0,
                        "trials": 0,
                        "evaluated": 0,
                        "invalid": 0,
                        "question_candidates": 0,
                    },
                    "items": [],
                    "claim_boundary": "Research questions only.",
                },
            )
        if request.url.path == "/v1/research/scientific-fidelity/assurance/overview":
            return httpx.Response(
                200,
                json={
                    "counts": {"verified": 1},
                    "requests": [],
                    "receipts": [],
                    "claim_boundary": "Exact source-bound expressions only.",
                },
            )
        return httpx.Response(200, json=[])

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.dashboard()
    finally:
        await client.close()
    assert result["health"]["status"] == "ok"
    authenticated = [request for request in seen if request.url.path != "/health"]
    assert authenticated
    assert all(
        request.headers["authorization"] == "Bearer operator-token-that-is-long-enough"
        for request in authenticated
    )
    assert "operator-token-that-is-long-enough" not in json.dumps(result)
    assert "evidence_dossiers" in result
    assert "evidence_lifecycle_states" in result
    assert "surveillance_candidates" in result
    assert result["blocked_artifact_register"]["total"] == 0
    assert result["fleet_health"]["machines"] == []
    assert result["observability"]["services"] == []
    assert result["execution_telemetry"]["venues"] == []
    assert result["operations"] == []
    assert result["operation_summary"]["active_total"] == 0
    assert result["authority"]["policy"]["status"] == "active"
    assert result["workload_identities"]["enforcement_active"] is True
    assert result["institutional_lifecycles"]["count"] == 0
    assert result["lifecycle_consequences"]["count"] == 0
    assert result["intelligence_evaluation"]["status"] == "not_demonstrated"
    assert result["derived_state"]["current"] is True
    assert result["alpha_campaigns"] == []
    assert "backtest_activity" in result
    assert result["research_utilization"]["items"] == []
    assert result["alpha_discovery"]["mandates"] == []
    assert result["scientific_assurance"]["counts"]["verified"] == 1
    assert result["provenance"]["schema_version"] == "mission-control-provenance-v1"
    assert result["provenance"]["sources"]["health"]["freshness"] == "unknown"
    assert result["provenance"]["sources"]["tasks"]["freshness"] == "current"
    task_request = next(request for request in seen if request.url.path == "/v1/tasks")
    assert dict(task_request.url.params) == {"limit": "100", "compact": "true"}
    approval_request = next(
        request for request in seen if request.url.path == "/v1/approvals"
    )
    assert dict(approval_request.url.params) == {"status": "pending"}
    assert not any(request.url.path == "/v1/operations/summary" for request in seen)


@pytest.mark.asyncio
async def test_venue_event_history_uses_bounded_query_and_bearer(
    settings: MissionControlSettings,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "schema_version": "mission-control-venue-event-history-v1",
                "events": [],
                "counts": {"events": 0},
                "replay_coverage": [],
                "claim_boundary": "Immutable evidence only.",
            },
        )

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.venue_event_history(
            environment="demo", venue="bybit", replay_id="replay-1"
        )
    finally:
        await client.close()
    request = seen[0]
    assert request.url.path == "/v1/execution/events"
    assert dict(request.url.params) == {
        "environment": "demo",
        "venue": "bybit",
        "replay_id": "replay-1",
    }
    assert request.headers["authorization"].startswith("Bearer ")
    assert result["events"] == []


@pytest.mark.asyncio
async def test_task_detail_is_loaded_separately(settings) -> None:
    def handler(request):
        assert request.url.path == "/v1/tasks/123"
        return httpx.Response(200, json={"task": {"id": "123"}, "events": []})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.task_detail("123")
    finally:
        await client.close()

    assert result == {"task": {"id": "123"}, "events": []}


@pytest.mark.asyncio
async def test_refresh_bounds_fanout_and_drains_after_failure(settings):
    active = peak = 0
    full = asyncio.Event()
    release = asyncio.Event()

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        if active == 3:
            full.set()
        try:
            if request.url.path == "/health":
                await release.wait()
                return httpx.Response(503)
            await asyncio.Event().wait()
        finally:
            active -= 1

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        first = asyncio.create_task(client.dashboard(refresh=True))
        second = asyncio.create_task(client.dashboard(refresh=True))
        await asyncio.wait_for(full.wait(), 2)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert active == peak == 3
        release.set()
        with pytest.raises(ControlPlaneError):
            await asyncio.wait_for(second, 2)
        assert active == 0
        assert client._dashboard_cache is None
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_dashboard_returns_cached_snapshot_while_refreshing(settings) -> None:
    client = ControlPlaneClient(settings, transport=httpx.MockTransport(lambda _: None))
    refresh_started = asyncio.Event()
    release_refresh = asyncio.Event()
    calls = 0

    async def load_dashboard():
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"generation": 1}
        refresh_started.set()
        await release_refresh.wait()
        return {"generation": 2}

    client._load_dashboard = load_dashboard  # type: ignore[method-assign]
    try:
        assert await client.dashboard() == {"generation": 1}
        assert await client.dashboard() == {"generation": 1}
        await refresh_started.wait()
        release_refresh.set()
        assert client._dashboard_refresh_task is not None
        await client._dashboard_refresh_task
        assert await client.dashboard() == {"generation": 2}
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_backtest_queue_filter_pagination_and_authentication(settings):
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/v1/research/alpha-campaigns/backtests/activity"
        assert dict(request.url.params) == {
            "category": "finished",
            "tier": "Tier3",
            "offset": "50",
            "limit": "50",
        }
        assert request.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(200, json={"items": [], "offset": 50, "total": 50})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.backtest_activity(
            category="finished", tier="Tier3", offset=50
        )
        assert result["offset"] == 50
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_candidate_blockers_authenticated_bounded_query(settings):
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/v1/research/alpha-campaigns/candidates/blockers"
        assert dict(request.url.params) == {"category": "deferred", "query": "SONIC", "offset": "25", "limit": "25"}
        assert request.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(200, json={"items": [], "total": 25})
    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        assert (await client.candidate_blockers(category="deferred", query="SONIC", offset=25))["total"] == 25
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_surveillance_replay_uses_authenticated_read_only_route(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        assert request.headers["authorization"] == (
            "Bearer operator-token-that-is-long-enough"
        )
        return httpx.Response(200, json={"exact_replay": True})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        replay = await client.replay_surveillance_candidate("publication-id")
    finally:
        await client.close()
    assert replay["exact_replay"] is True
    assert seen == [
        (
            "GET",
            "/v1/research/surveillance/candidates/publication-id/replay",
        )
    ]


@pytest.mark.asyncio
async def test_service_alert_action_uses_bounded_authenticated_route(
    settings: MissionControlSettings,
) -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"state": "acknowledged"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.transition_service_alert(
            "alert-id", {"action": "acknowledge", "reason": "Founder owns response."}
        )
    finally:
        await client.close()
    assert result["state"] == "acknowledged"
    assert seen == [
        (
            "POST",
            "/v1/observability/alerts/alert-id",
            {"action": "acknowledge", "reason": "Founder owns response."},
        )
    ]


@pytest.mark.asyncio
async def test_research_copilot_uses_only_canonical_read_routes(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/replay"):
            assert request.extensions["timeout"]["read"] == 120.0
        seen.append(
            (
                request.method,
                request.url.path,
                json.loads(request.content) if request.content else None,
            )
        )
        assert request.headers["authorization"] == (
            "Bearer operator-token-that-is-long-enough"
        )
        return httpx.Response(200, json={"ok": True})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.research_retrieval({"query": "momentum"})
        await client.research_context_pack(
            {"query": "momentum", "object_ids": ["object-id"]}
        )
        await client.replay_research_citation("object-id")
    finally:
        await client.close()
    assert seen == [
        ("POST", "/v1/research/retrieval/query", {"query": "momentum"}),
        (
            "POST",
            "/v1/research/graph/context-packs",
            {"query": "momentum", "object_ids": ["object-id"]},
        ),
        ("GET", "/v1/research/retrieval/objects/object-id/replay", None),
    ]


@pytest.mark.asyncio
async def test_graph_explorer_uses_authenticated_read_only_query(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.method,
                request.url.path,
                json.loads(request.content) if request.content else None,
            )
        )
        return httpx.Response(200, json={"nodes": [], "edges": []})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    payload = {
        "root_ids": ["11111111-1111-4111-8111-111111111111"],
        "max_nodes": 80,
    }
    try:
        await client.query_knowledge_graph(payload)
    finally:
        await client.close()
    assert seen == [("POST", "/v1/research/graph/query", payload)]


@pytest.mark.asyncio
async def test_landscape_uses_authenticated_read_only_query(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.method,
                request.url.path,
                json.loads(request.content) if request.content else None,
            )
        )
        return httpx.Response(200, json={"nodes": [], "edges": []})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    payload = {"max_nodes": 80, "max_edges": 160}
    try:
        await client.knowledge_landscape(payload)
    finally:
        await client.close()
    assert seen == [("POST", "/v1/research/graph/landscape", payload)]


@pytest.mark.asyncio
async def test_episode_and_receipt_replay_use_bounded_read_routes(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.episode_replay("episode-id")
        await client.quantitative_receipt("receipt-id")
    finally:
        await client.close()

    assert seen == [
        ("GET", "/v1/research/graph/episodes/episode-id/replay"),
        ("GET", "/v1/research/quantitative-receipts/receipt-id"),
    ]


@pytest.mark.asyncio
async def test_optional_dashboard_transport_failure_degrades_only_optional_panel(
    settings: MissionControlSettings,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("bounded optional timeout", request=request)

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        object_result = await client._optional_object(
            "/v1/optional-object", {"items": []}
        )
        collection_result = await client._optional_collection(
            "/v1/optional-collection"
        )
    finally:
        await client.close()

    assert object_result == {
        "items": [],
        "unavailable": True,
        "unavailable_reason": "transport_error",
    }
    assert collection_result == []


@pytest.mark.asyncio
async def test_conversation_client_uses_canonical_cross_channel_identity(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.method,
                request.url.path,
                json.loads(request.content) if request.content else None,
            )
        )
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"conversation": {}})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.conversations()
        await client.conversation_workspace("conversation-id")
        await client.create_conversation("BTC research", "Test the risk-off claim.")
        await client.add_conversation_turn("conversation-id", "Use January 2022.")
        await client.transition_conversation(
            "conversation-id", "finish", "Founder completed the thread."
        )
    finally:
        await client.close()

    assert seen[0] == ("GET", "/v1/conversations", None)
    assert seen[1] == (
        "GET",
        "/v1/conversations/conversation-id/workspace",
        None,
    )
    assert seen[2][2]["founder_key"] == "founder:primary"
    assert seen[2][2]["channel"] == "mission-control"
    assert seen[3][2]["message"] == "Use January 2022."
    assert seen[4][2]["action"] == "finish"


@pytest.mark.asyncio
async def test_dossier_client_uses_authenticated_read_only_routes(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        assert request.headers["authorization"] == (
            "Bearer operator-token-that-is-long-enough"
        )
        if request.url.path.endswith("/replay"):
            return httpx.Response(200, json={"exact_replay": True, "impacts": []})
        return httpx.Response(200, json={"id": "dossier-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        dossier = await client.get_evidence_dossier("dossier-id")
        replay = await client.replay_evidence_dossier("dossier-id")
    finally:
        await client.close()
    assert dossier["id"] == "dossier-id"
    assert replay["exact_replay"] is True
    assert seen == [
        ("GET", "/v1/research/memory/dossiers/dossier-id"),
        ("GET", "/v1/research/memory/dossiers/dossier-id/replay"),
    ]


@pytest.mark.asyncio
async def test_lifecycle_client_reads_and_submits_only_structured_actions(
    settings: MissionControlSettings,
) -> None:
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        return httpx.Response(200, json={"dossier_digest": "a" * 64})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    payload = {
        "action": "retract",
        "authority": "knowledge-steward",
        "reason": "Evidence was retracted by its source.",
        "successor_object_id": None,
        "effective_at": "2026-08-21T00:00:00Z",
    }
    try:
        await client.get_evidence_lifecycle("object-id")
        await client.transition_evidence_lifecycle("object-id", payload)
        with pytest.raises(ValueError, match="Unsupported"):
            await client.transition_evidence_lifecycle(
                "object-id", {**payload, "command": "rm -rf /"}
            )
    finally:
        await client.close()
    assert seen == [
        ("GET", "/v1/research/evidence/lifecycle/objects/object-id", None),
        ("POST", "/v1/research/evidence/lifecycle/objects/object-id/actions", payload),
    ]


@pytest.mark.asyncio
async def test_intake_is_structured_and_non_executable(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(201, json={"id": "task-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.create_intake(
            IntakeRequest(
                kind="mission",
                project="swarm-control-plane",
                title="Build the next bounded milestone",
                objective="Prepare a reviewed implementation plan and evidence.",
                risk_level=1,
                acceptance_criteria=["Plan is reviewable."],
            )
        )
    finally:
        await client.close()
    assert captured["task_type"] == "founder_request"
    assert captured["required_capabilities"] == ["founder-intake"]
    assert captured["allowed_machines"] == ["vm1-developer"]
    assert set(captured["input_contract"]) == {
        "schema_version",
        "request_kind",
        "objective",
    }
    assert "command" not in json.dumps(captured).lower()


@pytest.mark.asyncio
async def test_high_risk_intake_requires_approval(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(201, json={"id": "task-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.create_intake(
            IntakeRequest(
                kind="task",
                project="operations",
                title="Review a production proposal",
                objective="Review the proposal without executing any operation.",
                risk_level=3,
            )
        )
    finally:
        await client.close()
    assert captured["approval_required"] is True
    assert captured["approval_policy"] == {"kind": "explicit", "risk": 3}


@pytest.mark.asyncio
async def test_approval_body_is_explicit(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"status": "approved"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.decide_approval(
            "approval-id",
            "approve",
            ApprovalDecision(
                reason="Founder reviewed the exact bounded plan.",
                expires_in_seconds=600,
                expected_review_digest="a" * 64,
            ),
        )
    finally:
        await client.close()
    assert captured == {
        "actor": "founder-mission-control",
        "reason": "Founder reviewed the exact bounded plan.",
        "expires_in_seconds": 600,
        "expected_review_digest": "a" * 64,
    }


@pytest.mark.asyncio
async def test_api_error_is_bounded_and_token_free(
    settings: MissionControlSettings,
) -> None:
    token = settings.read_token()

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "database unavailable"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ControlPlaneError) as raised:
            await client.dashboard()
    finally:
        await client.close()
    assert "HTTP 500" in str(raised.value)
    assert token not in str(raised.value)


@pytest.mark.asyncio
async def test_optional_404_is_explicitly_unavailable_for_freshness(
    settings: MissionControlSettings,
) -> None:
    client = ControlPlaneClient(
        settings,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(404, json={"detail": "missing"})
        ),
    )
    try:
        result = await client._optional_object("/v1/optional", {"items": []})
    finally:
        await client.close()

    assert result["items"] == []
    assert result["unavailable"] is True
    assert result["unavailable_reason"] == "endpoint_not_available"


@pytest.mark.asyncio
async def test_proposal_materialization_is_an_explicit_founder_action(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "task-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.decide_proposal(
            "proposal-id",
            "materialize",
            ProposalDecision(reason="Founder reviewed the complete bounded proposal."),
        )
    finally:
        await client.close()
    assert captured == {
        "path": "/v1/proposals/proposal-id/materialize",
        "body": {
            "actor": "founder-mission-control",
            "reason": "Founder reviewed the complete bounded proposal.",
        },
    }


@pytest.mark.asyncio
async def test_proposal_materialization_can_bind_exact_active_mandate(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(201, json={"id": "task-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.decide_proposal(
            "proposal-id",
            "materialize",
            ProposalDecision(
                reason="Founder reviewed the proposal and active authority.",
                mandate_id="11111111-1111-4111-8111-111111111111",
                mandate_digest="a" * 64,
            ),
        )
    finally:
        await client.close()

    assert captured["body"]["mandate_id"] == "11111111-1111-4111-8111-111111111111"
    assert captured["body"]["mandate_digest"] == "a" * 64


@pytest.mark.asyncio
async def test_monthly_mandate_renewal_preserves_exact_template_binding(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(201, json={"id": "mandate-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.renew_alpha_mandate(
            MandateRenewalRequest(
                source_mandate_id="11111111-1111-4111-8111-111111111111",
                expected_source_mandate_digest="b" * 64,
                cadence="monthly",
                objective="Test predictive hypotheses within the reviewed research boundary.",
            ).model_dump(mode="json")
        )
    finally:
        await client.close()

    assert captured["path"] == "/v1/research/alpha-discovery/mandates/renew"
    assert captured["body"]["cadence"] == "monthly"
    assert captured["body"]["created_by"] == "founder-mission-control"


@pytest.mark.asyncio
async def test_note_remediation_enters_founder_intake_planning(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"task_type": "founder_request"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        result = await client.request_operational_note_proposal(
            "note-id", "Measure storage growth before proposing remediation."
        )
    finally:
        await client.close()
    assert result["task_type"] == "founder_request"
    assert captured == {
        "path": "/v1/operational-notes/note-id/proposal-request",
        "body": {
            "requested_by": "founder-mission-control",
            "objective": "Measure storage growth before proposing remediation.",
        },
    }


@pytest.mark.asyncio
async def test_projection_rebuild_uses_maintenance_timeout(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["timeout"] = request.extensions["timeout"]
        return httpx.Response(201, json={"status": "succeeded"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.rebuild_corpus_projections("systematic-research")
    finally:
        await client.close()

    assert captured["path"] == "/v1/research/derived-state/reconciliations"
    assert captured["timeout"]["read"] == 600.0


@pytest.mark.asyncio
async def test_daily_research_decision_is_digest_bound(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "cycle-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.decide_research_cycle(
            "cycle-id",
            "a" * 64,
            "approved",
            "Founder approved the evidence-grounded question.",
        )
    finally:
        await client.close()

    assert captured == {
        "path": "/v1/research-programs/cycles/cycle-id/decision",
        "body": {
            "expected_question_digest": "a" * 64,
            "decision": "approved",
            "rationale": "Founder approved the evidence-grounded question.",
            "decided_by": "founder-operator",
        },
    }


@pytest.mark.asyncio
async def test_resend_approval_rearms_the_exact_task(
    settings: MissionControlSettings,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"task": {"id": "task-id", "status": "pending_approval"}},
        )

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.resend_approval(
            "task-id",
            "Founder requested a fresh approval review link from Mission Control.",
        )
    finally:
        await client.close()

    assert captured == {
        "path": "/v1/tasks/task-id/rearm-approval",
        "body": {
            "requested_by": "founder-mission-control",
            "reason": (
                "Founder requested a fresh approval review link from Mission Control."
            ),
        },
    }


@pytest.mark.asyncio
async def test_canonical_source_content_client_uses_evidence_access_routes(
    settings: MissionControlSettings,
) -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"object_id": "object-id"})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        await client.research_evidence_object("object-id")
        await client.research_evidence_lineage("object-id")
    finally:
        await client.close()

    assert paths == [
        "/v1/research/evidence/objects/object-id",
        "/v1/research/evidence/objects/object-id/lineage",
    ]


@pytest.mark.asyncio
async def test_chat_mandates_fetch_compact_overview_and_keep_review_scope(
    settings: MissionControlSettings,
) -> None:
    pending = {"status": "awaiting_approval", "specification": {"scope": "review"}}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/research/alpha-discovery/overview"
        assert request.url.params["compact"] == "true"
        return httpx.Response(200, json={"mandates": [pending], "cycles": []})

    client = ControlPlaneClient(settings, transport=httpx.MockTransport(handler))
    try:
        assert await client.alpha_mandates() == [pending]
    finally:
        await client.close()
