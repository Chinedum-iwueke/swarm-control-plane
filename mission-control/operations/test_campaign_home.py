"""Synthetic, rollback-only campaign isolation test on migrated PostgreSQL."""

import os
from uuid import uuid4

import pytest


@pytest.mark.skipif(
    os.getenv("MC_RENEW_TEST") != "disposable", reason="Disposable PostgreSQL only"
)
def test_home_scope():
    from app.db.session import SessionLocal, engine
    from app.models import Agent, Task
    from app.models.alpha_campaign import AlphaCampaign
    from app.models.alpha_discovery import AlphaDiscoveryCycle
    from app.models.evidence import (
        CanonicalEvidenceObject as Object,
        CanonicalEvidenceEdge as Edge,
    )
    from app.models.governance import TaskApproval
    from app.services.campaign_home import campaign_home
    from app.services.decision_journal import receipt
    from app.services.tasks import append_task_event
    from fastapi import HTTPException
    from sqlalchemy import text

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    with SessionLocal() as db:
        for table in ("alpha_campaigns", "alpha_discovery_cycles"):
            db.execute(
                text(
                    f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING DEFAULTS INCLUDING INDEXES) ON COMMIT DROP"
                )
            )
        c = AlphaCampaign(
            campaign_key="focus",
            version="1",
            project="test",
            objective="private",
            discovery_portfolio_id=uuid4(),
            campaign_digest="a" * 64,
            specification={},
            budget={},
            created_by="test",
        )
        agent = Agent(
            slug="focus",
            display_name="Researcher",
            role="analyst",
            machine="test",
            hermes_profile="test",
        )
        db.add_all([c, agent])
        db.flush()
        cycle = AlphaDiscoveryCycle(
            mandate_id=uuid4(),
            campaign_id=c.id,
            discovery_portfolio_id=c.discovery_portfolio_id,
            ordinal=1,
            next_action="test",
            context={},
            cycle_digest="a" * 64,
        )
        db.add(cycle)
        db.flush()
        records = [
            Object(
                id=uuid4(),
                schema_version="canonical-identity-v1.0.0",
                object_schema_version="canonical-evidence-v1.0.0",
                object_type="claim",
                content_version="test",
                content_digest=str(i) * 64,
                producer={},
                project="test",
                access_class=level,
                authority_class="institutional",
                payload={"text": "private"},
                created_by="test",
            )
            for i, level in enumerate(
                ["internal", "public", "restricted", "internal"], 1
            )
        ]
        db.add_all(records)
        db.flush()
        refs = [
            {"object_id": str(o.id), "content_digest": o.content_digest}
            for o in records
        ]
        refs[-1]["content_digest"] = "0" * 64
        for i in (0, 2):
            db.add(
                Edge(
                    subject_id=records[0].id,
                    object_id=records[1].id,
                    predicate="supports" if i == 0 else "contradicts",
                    provenance_object_id=records[i].id,
                    access_class="internal",
                    record_digest=str(i + 5) * 64,
                )
            )

        def make(n, kind, contract):
            t = Task(
                task_number="HOME-" + str(n),
                project="test",
                task_type=kind,
                title="Identical title",
                objective="private",
                priority=1,
                risk_level=0,
                created_by="test",
                plan_digest=str(n) * 64,
                status="succeeded",
                attempt_count=1,
                input_contract=contract,
            )
            db.add(t)
            db.flush()
            return t

        origin = make(
            1,
            "alpha_discovery",
            {
                "stage": "intelligence",
                "cycle_id": str(cycle.id),
                "mandate_id": str(cycle.mandate_id),
                "context": {"research_intelligence": {"citations": refs}},
            },
        )
        cycle.intelligence_task_id = origin.id
        result = {
            "task_attempt": 1,
            "success": True,
            "summary": {
                "alpha_discovery_output": {
                    "research_brief": {
                        "disposition": {
                            "recommendation": "explore",
                            "rationale": "Coverage",
                        },
                        "evidence_pairs": refs,
                    }
                }
            },
        }
        event = append_task_event(
            db,
            origin,
            "task_completed",
            "private",
            agent_id=agent.id,
            payload={"result": result, **receipt(origin, agent.id, result)},
        )
        review = make(
            2,
            "alpha_strategy_review",
            {"subject": {"campaign_digest": c.campaign_digest}},
        )
        review.status = "pending_approval"
        other = make(
            3, "alpha_strategy_review", {"subject": {"campaign_digest": "b" * 64}}
        )
        for t in (review, other):
            db.add(
                TaskApproval(
                    task_id=t.id,
                    status="pending",
                    plan_digest=t.plan_digest,
                    risk_level=0,
                    scope={},
                    requested_by="test",
                )
            )
        db.flush()

        def read():
            return campaign_home(db, c.id, c.campaign_digest)

        page = read()
        assert {t["id"] for t in page["tasks"]} == {origin.id, review.id}
        assert [r["task_id"] for r in page["approvals"]] == [review.id]
        assert page["decisions"][0]["event_id"] == str(event.id)
        assert page["agents"][0]["id"] == agent.id
        done = next(t for t in page["tasks"] if t["id"] == origin.id)
        assert done["agent_id"] is None and done["terminal"]["agent_id"] == agent.id
        assert done["terminal"]["event_id"] == str(event.id)
        assert {r["object_id"] for r in page["references"]} == {
            str(o.id) for o in records[:2]
        }
        assert [e["predicate"] for e in page["edges"]] == ["supports"]
        assert "private" not in str(page)
        with pytest.raises(HTTPException, match="revision changed"):
            campaign_home(db, c.id, "f" * 64)
        review.approval_policy = {"campaign_digest": "b" * 64}
        db.flush()
        with pytest.raises(HTTPException, match="Conflicting"):
            read()
