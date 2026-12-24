from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from app.main import app
from app.schemas import (
    ConversationCreate,
    ConversationTransition,
    ConversationTurnCreate,
    FounderProposalDocument,
)
from app.services.conversations import (
    _bounded_summary,
    _classify_project,
    _grounding_context,
    _specification_guide,
    append_turn,
)
from app.services.proposals import create_proposal
from fastapi import HTTPException

AUGUST_23_TRANSCRIPT = [
    "Backtest whether an equity risk-off regime predicts BTC residual returns over one month.",
    "Choose the best options and select a random one month range.",
    "January to February 2022; use a stable universe and choose the best net-EV option.",
    "Do not ask for more clarification. Run the most reasonable test.",
    "Answer all remaining questions yourself and do the test.",
]


def test_grounding_preserves_catalog_and_representation_boundaries():
    from datetime import UTC, datetime

    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    partition = {"timeframe": "1m", "content_digest": "d" * 64,
                 "venue_id": "bybit", "instrument_id": "BTCUSDT"}
    db.scalar.return_value = SimpleNamespace(
        catalog_digest="c" * 64, as_of=datetime(2026, 9, 9, tzinfo=UTC),
        catalog={"partitions": [partition], "memberships": [], "source_availability": []},
    )
    with patch("app.services.retrieval.hybrid_search", side_effect=HTTPException(503, "unavailable")):
        context = _grounding_context(db, "bulletproof_bt", "Test BTC momentum")
    assert context["founder_hypothesis_intake_policy"]["universe_slices"] == ["all_eligible"]
    assert context["market_data_catalog"]["partitions"] == [partition]
    assert context["market_data_catalog"]["memberships"] == []
    guidance = context["representation_guidance"]
    assert guidance["producer"] == "bulletproof_bt"
    assert {"5m", "1h"} <= set(guidance["reviewed_signal_timeframes"])
    assert {"7m", "10m", "12m", "2h"} <= set(guidance["reviewed_signal_timeframes"])
    assert "not an allowlist" in guidance["duration_contract"]
    assert guidance["strict"] is True
    assert "planning only" in guidance["claim_boundary"]
    assert "not an exhaustive" in context["market_data_catalog"]["scope"]


def test_conversation_contracts_are_bounded_and_channel_explicit() -> None:
    created = ConversationCreate(
        founder_key="founder:primary",
        channel="telegram",
        title="BTC residual research",
        message=AUGUST_23_TRANSCRIPT[0],
        channel_message_id="100",
    )
    turn = ConversationTurnCreate(
        founder_key=created.founder_key,
        channel="mission-control",
        message=AUGUST_23_TRANSCRIPT[1],
        channel_message_id="101",
        reply_to_channel_message_id="100",
    )
    transition = ConversationTransition(
        founder_key=created.founder_key,
        action="finish",
        reason="Founder marked the job complete.",
    )

    assert created.channel == "telegram"
    assert turn.channel == "mission-control"
    assert turn.reply_to_channel_message_id == "100"
    assert transition.action == "finish"


def test_conversation_workspace_contract_exposes_governed_work_lineage() -> None:
    document = app.openapi()
    route = document["paths"]["/v1/conversations/{conversation_id}/workspace"]
    schema = document["components"]["schemas"]["ConversationWorkspaceResponse"]

    assert set(route) == {"get"}
    assert set(schema["required"]) == {
        "conversation",
        "events",
        "proposals",
        "tasks",
        "approvals",
        "artifacts",
    }


def test_work_event_contract_is_cursor_replayable_and_source_bound() -> None:
    from app.services.conversation_work_events import conversation_work_events

    conversation_id = UUID("22222222-2222-4222-8222-222222222222")
    task_id = UUID("33333333-3333-4333-8333-333333333333")
    now = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)
    task = SimpleNamespace(
        id=task_id, created_at=now, status="running", task_number="MCUX-018-1",
        title="Durable work", task_type="founder_request", plan_digest="a" * 64,
        attempt_count=1, max_attempts=2,
    )
    task_event = SimpleNamespace(
        id=7, task_id=task_id, created_at=now + timedelta(seconds=1),
        event_type="worker_lease_acquired", message="Worker acquired bounded lease.",
        attempt_number=1, agent_id=None, payload={"lease": "bounded"},
    )
    db = MagicMock()
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: [task]),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
        SimpleNamespace(all=lambda: [task_event]),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
    ]
    first = conversation_work_events(db, conversation_id, limit=1)

    assert first.events[0].source_type == "task"
    assert first.events[0].task_id == task_id
    assert first.events[0].payload["plan_digest"] == "a" * 64
    assert first.has_more is True

    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: [task]),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
        SimpleNamespace(all=lambda: [task_event]),
        SimpleNamespace(all=list),
        SimpleNamespace(all=list),
    ]
    resumed = conversation_work_events(
        db, conversation_id, after=first.next_cursor, limit=10
    )
    assert [event.id for event in resumed.events] == ["task_event:7"]
    assert resumed.events[0].category == "worker"
    assert resumed.events[0].payload["lease"] == "bounded"


def test_work_event_route_rejects_unparseable_cursor() -> None:
    document = app.openapi()
    route = document["paths"]["/v1/conversations/{conversation_id}/work-events"]
    schema = document["components"]["schemas"]["ConversationWorkEventPage"]
    assert set(route) == {"get"}
    assert set(schema["required"]) == {
        "conversation_id", "events", "next_cursor", "has_more", "high_watermark"
    }


def test_august_23_transcript_retains_research_identity_and_order() -> None:
    assert _classify_project(AUGUST_23_TRANSCRIPT) == "bulletproof_bt"
    summary = _bounded_summary(AUGUST_23_TRANSCRIPT)
    assert summary.index("equity risk-off") < summary.index("January to February 2022")
    assert summary.endswith("Answer all remaining questions yourself and do the test.")


def test_new_turn_is_flushed_before_planning_context_is_queried() -> None:
    conversation = SimpleNamespace(
        id=UUID("22222222-2222-4222-8222-222222222222"),
        founder_key="founder:primary",
        status="collecting",
        revision=0,
    )
    payload = ConversationTurnCreate(
        founder_key="founder:primary",
        channel="telegram",
        message="Start a new grounded research conversation.",
        channel_message_id="new-thread-1",
    )
    db = MagicMock()
    db.scalar.return_value = None
    db.scalars.return_value.all.return_value = []

    def assert_flushed(*_args: object) -> list[str]:
        db.flush.assert_called_once_with()
        raise RuntimeError("planning context reached")

    with (
        patch(
            "app.services.conversations._founder_messages",
            side_effect=assert_flushed,
        ),
        pytest.raises(RuntimeError, match="planning context reached"),
    ):
        append_turn(db, conversation, payload)


def test_research_specification_generates_ids_and_explains_required_formats() -> None:
    guide = _specification_guide("bulletproof_bt")

    assert {"program_id", "hypothesis_id"} <= set(guide["system_generated"])
    assert guide["reasonable_defaults"]["base_ref"] == "main"
    assert "train_fraction" in guide["formats"]
    assert "hypothesis meaning" in guide["never_default"]


def test_stale_planner_revision_cannot_submit_a_proposal() -> None:
    source = SimpleNamespace(
        id=UUID("11111111-1111-4111-8111-111111111111"),
        task_type="founder_request",
        conversation_id=UUID("22222222-2222-4222-8222-222222222222"),
        conversation_revision=2,
    )
    planner = SimpleNamespace(
        id=UUID("33333333-3333-4333-8333-333333333333"),
        capabilities=["founder-intake"],
    )
    db = MagicMock()
    db.scalar.return_value = SimpleNamespace(revision=3)
    document = FounderProposalDocument.model_validate(
        {
            "schema_version": 1,
            "summary": "The stale revision would create a validation task.",
            "interpretation": "The request maps to bounded repository validation.",
            "recommended_action": "decline",
            "assumptions": [],
            "clarification_questions": [],
            "target_role": None,
            "target_role_reason": None,
            "safety_constraints": [],
            "unresolved_fields": [],
            "specification_format": {},
            "resolved_defaults": [],
            "proposed_task": None,
        }
    )

    with pytest.raises(HTTPException, match="newer founder turn") as error:
        create_proposal(db, source_task=source, planner=planner, document=document)

    assert error.value.status_code == 409


def test_thread_includes_hermes_options_and_work_metadata_only():
    from app.services.conversations import _thread_context, _work_snapshot

    db = MagicMock()
    thread = UUID("22222222-2222-4222-8222-222222222222")
    db.scalars.return_value.all.return_value = [
        SimpleNamespace(role="founder", content="2"),
        SimpleNamespace(role="hermes", content="1. Wait 2. Review"),
    ]
    assert _thread_context(db, thread) == [
        {"role": "hermes", "content": "1. Wait 2. Review"},
        {"role": "founder", "content": "2"},
    ]
    task = SimpleNamespace(
        id=thread, conversation_id=thread, task_number="TEST-123", status="running",
        project="p", task_type="test", assigned_agent_id=None, updated_at=datetime.now(UTC),
        input_contract={"private": "never forward"},
    )
    db.scalars.return_value.__iter__.return_value = [task]
    snapshot = _work_snapshot(db, thread, f"Check TEST-123 {thread}")
    assert snapshot["recent_and_referenced_tasks"][str(thread)]["status"] == "running"
    assert "private" not in str(snapshot)


def test_campaign_context_refreshes_by_uuid_and_digest_without_dispatch():
    from app.services.conversations import _campaign_context

    thread = UUID("22222222-2222-4222-8222-222222222222")
    cid = UUID("33333333-3333-4333-8333-333333333333")
    db = MagicMock()
    db.scalar.return_value = {"campaign": {"id": str(cid), "campaign_digest": "a" * 64}}
    db.get.return_value = SimpleNamespace(
        campaign_key="campaign", campaign_digest="a" * 64, phase="method",
        status="running", next_action="review",
    )
    with patch("app.services.research_operations.snapshot") as snapshot:
        for mode in ("assisted", "guided", "direct", "autonomous"):
            snapshot.return_value = dict(mode=mode, revision=None, tasks=[], sources=[], reports=["private"])
            context = _campaign_context(db, thread)["campaign"]
            assert context["mode"] == mode and context["id"] == str(cid)
            assert context["execution_authority"] is False
            assert "private" not in str(context)
        db.get.return_value.campaign_digest = "b" * 64
        with pytest.raises(HTTPException) as exc:
            _campaign_context(db, thread)
        assert exc.value.status_code == 409
    db.commit.assert_not_called()
