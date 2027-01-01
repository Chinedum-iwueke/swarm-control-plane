"""Use the real campaign writer and task log in the isolated PostgreSQL suite."""

import os
from uuid import uuid4

import pytest


@pytest.mark.skipif(
    os.getenv("MC_RENEW_TEST") != "disposable", reason="Disposable PostgreSQL only"
)
def test_loop():
    from app.db.session import SessionLocal, engine
    from app.models import Task
    from app.models.alpha_campaign import AlphaCampaign
    from app.services.alpha_campaign import _append_event
    from app.services.campaign_loop import campaign_loop
    from app.services.tasks import append_task_event
    from fastapi import HTTPException
    from sqlalchemy import text

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    with SessionLocal() as db:
        for table in ("alpha_campaigns", "alpha_campaign_events"):
            db.execute(
                text(
                    f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING DEFAULTS INCLUDING INDEXES) ON COMMIT DROP"
                )
            )
        c = AlphaCampaign(
            campaign_key="trace",
            version="1",
            project="test",
            objective="private",
            discovery_portfolio_id=uuid4(),
            campaign_digest="a" * 64,
            specification={},
            budget={},
            created_by="test",
        )
        db.add(c)
        db.flush()
        for kind in [
            "campaign_registered",
            "campaign_activated",
            "method_review_routed",
            "strategy_correction_created",
            "method_review_routed",
            "execution_task_created",
            "campaign_reconciliation_failed",
            "campaign_reconciliation_recovered",
            "execution_task_consumed",
        ]:
            _append_event(db, c, kind, "private", {"hidden": "private"})
        last = _append_event(
            db,
            c,
            "attempt_retained",
            "private",
            {
                "attempt_id": str(uuid4()),
                "attempt_digest": "b" * 64,
                "outcome": "failed",
            },
        )
        task = Task(
            task_number="trace-1",
            project="test",
            task_type="alpha_research_execution",
            title="private",
            objective="private",
            priority=1,
            risk_level=0,
            created_by="test",
            plan_digest="c" * 64,
            status="running",
            attempt_count=1,
            input_contract={"campaign_id": str(c.id), "stage": "execute"},
        )
        db.add(task)
        db.flush()
        for i in range(13):
            append_task_event(db, task, "task_requeued", "private")
        task.attempt_count = 2
        append_task_event(db, task, "task_started", "private")
        append_task_event(db, task, "task_heartbeat", "private")

        def read(**kwargs):
            return campaign_loop(db, c.id, c.campaign_digest, **kwargs)

        page = read()
        assert "private" not in str(page)
        assert page["more"] and page["more_tasks"] and len(page["tasks"]) == 12
        assert (
            page["tasks"][0]["attempt"] == 2
            and page["tasks"][0]["type"] == "task_started"
        )
        assert page["tasks"][0]["stage"] == "execute"
        assert page["events"][-1]["outcome"] == "failed"
        assert [e["category"] for e in page["events"]] == [
            "review",
            "rework",
            "review",
            "forward",
            "failure",
            "retry",
            "forward",
            "retained",
        ]
        older = read(
            before=page["events"][0]["sequence"],
            task_before=int(page["tasks"][-1]["id"]),
        )
        assert len(older["events"]) == len(older["tasks"]) == 2
        assert older["events"][-1]["digest"] == page["events"][0]["previous"]
        with pytest.raises(HTTPException) as err:
            campaign_loop(db, c.id, "d" * 64)
        assert err.value.status_code == 409
        task.approval_policy = {"campaign_digest": "d" * 64}
        db.flush()
        with pytest.raises(HTTPException, match="Conflicting task binding"):
            read()
        task.approval_policy = {}
        last.payload = {"outcome": "positive"}
        db.flush()
        with pytest.raises(HTTPException, match="ledger discontinuity"):
            read()
