"""One read-only snapshot. Task retries and scientific attempts have distinct keys."""

import math
import re
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import literal_column, or_, select
from sqlalchemy.orm import load_only

from app.models import Agent, Task, TaskEvent
from app.models.alpha_campaign import (
    AlphaCampaign,
    AlphaCampaignAttempt,
    AlphaCampaignEvent,
)
from app.services import research_operations
from app.services.backtest_activity import serialize_backtest
from app.services.campaign_observation import OUTCOMES, campaign_observation
from app.services.task_observation import execution_observation

COMPLETIONS = ("task_completed", "task_completed_result_recovered")
PAGE = 25
ACTIVE = ("running", "leased")
BACKTEST = ("alpha_research_execution", "research_experiment")


def check_binding(task, campaign):
    ref = (task.input_contract or {}).get("campaign_id")
    digest = (task.approval_policy or {}).get("campaign_digest") or (
        task.input_contract or {}
    ).get("campaign_digest")
    if (
        not (ref or digest)
        or (ref and ref != str(campaign.id))
        or (digest and digest != campaign.campaign_digest)
        or (task.input_contract or {}).get("campaign_digest", campaign.campaign_digest)
        != campaign.campaign_digest
    ):
        raise HTTPException(409, "Conflicting campaign binding")


def progress_sample(payload):
    # Heartbeat time, elapsed seconds and allocated capacity are not work units.
    progress = payload.get("progress")
    if not isinstance(progress, dict):
        return {}
    values = {}
    for key in (
        "completed_trials",
        "completed_variants",
        "completed_steps",
        "completed_units",
        "model_calls",
        "repairs",
        "evidence_receipts",
    ):
        value = progress.get(key)
        if type(value) is int and 0 <= value < 2**53:
            values[key] = value
    if progress.get("phase") == "native_bulletproof_execution":
        count = progress.get("variant_outputs")
        if type(count) is int and 0 <= count <= 256:
            values["variant_outputs"] = count
    done, total = progress.get("completed_step_count"), progress.get("total_step_count")
    if type(done) is int and type(total) is int and 0 <= done <= total < 2**53:
        values.update(completed_steps=done, total_steps=total)
    review = progress.get("execution_progress")
    if isinstance(review, dict):
        tools = review.get("tool_events")
        if type(tools) is int and 0 <= tools < 2**53:
            values["tool_events"] = tools
    return values


def experiment_result(task, attempt, event, now):
    """Bind the held-out report to the exact completion, independently of native receipts."""
    if (
        task.task_type != "research_experiment"
        or task.status != "succeeded"
        or attempt != task.attempt_count
        or not event
        or event.task_id != task.id
        or event.attempt_number != attempt
        or event.event_type != "task_completed"
        or event.created_at > now
    ):
        return None
    report = (task.result or {}).get("summary")
    recorded = (event.payload or {}).get("result")
    if (
        not isinstance(report, dict)
        or not isinstance(recorded, dict)
        or recorded.get("summary") != report
    ):
        return None
    digest = report.get("evidence_sha256")
    metrics = report.get("out_of_sample")
    if (
        not isinstance(digest, str)
        or not re.fullmatch("[0-9a-f]{64}", digest)
        or report.get("verdict") not in ("accepted", "rejected")
        or not isinstance(metrics, dict)
    ):
        return None
    return {
        "event_id": str(event.id),
        "digest": digest,
        "verdict": report["verdict"],
        "audit": report.get("audit_passed")
        if type(report.get("audit_passed")) is bool
        else None,
        "out_of_sample": {
            key: value
            for key, value in metrics.items()
            if (
                key in ("annualized_sharpe", "maximum_drawdown")
                and type(value) in (float, int)
                and abs(value) < 2**53
                and math.isfinite(value)
            )
            or (
                key in ("observations", "trades")
                and type(value) is int
                and 0 <= value < 2**53
            )
        },
    }


def native_result(task, attempt, completion, now):
    if task.task_type not in BACKTEST or task.input_contract.get("stage") != "execute":
        return None
    if (
        attempt != task.attempt_count
        or not completion
        or completion.task_id != task.id
        or completion.attempt_number != attempt
        or completion.event_type not in COMPLETIONS
        or completion.created_at > now
    ):
        return {"state": "no_matched_receipt"}
    item = serialize_backtest(task, now=now)
    receipt = item["terminal_receipt"]
    digest = receipt["digest"]
    event_result = completion.payload.get("result") or {}
    recovered = completion.event_type == "task_completed_result_recovered"
    event_digest = (event_result.get("summary") or {}).get("receipt_digest")
    if recovered:
        event_digest = completion.payload.get("receipt_digest")
        if (
            not re.fullmatch(
                "[a-f0-9]{64}", completion.payload.get("receipt_file_sha256") or ""
            )
            or not receipt["bundle_digest"]
            or completion.payload.get("bundle_digest") != receipt["bundle_digest"]
        ):
            return {"state": "no_matched_receipt"}
    if (
        not receipt["present"]
        or not re.fullmatch("[a-f0-9]{64}", digest or "")
        or event_digest != digest
    ):
        return {"state": "no_matched_receipt"}
    record = (task.result.get("summary") or {}).get("alpha_campaign_attempt") or {}
    return {
        "state": "native_terminal_receipt",
        "receipt": receipt,
        "attempt_key": record.get("attempt_key"),
        "outcome": item["outcome"],
        "trials": item["trial_count"],
        "gates": item["gate_states"],
        "evidence": item["evidence_digests"][:12],
        "event_id": str(completion.id),
        "recovered": recovered,
    }


def inspect_task(db, task, attempt, campaign, now):
    number = task.attempt_count if attempt is None else attempt
    if number > task.attempt_count or (number == 0 and task.attempt_count):
        raise HTTPException(404, "Unknown task attempt")
    current = number == task.attempt_count
    base = select(TaskEvent).where(
        TaskEvent.task_id == task.id, TaskEvent.attempt_number == number
    )
    events = db.scalars(
        base.options(
            load_only(TaskEvent.id, TaskEvent.event_type, TaskEvent.created_at)
        )
        .order_by(TaskEvent.id.desc())
        .limit(20)
    ).all()
    if not events and not current:
        raise HTTPException(404, "No evidence for this attempt")
    actors = set(
        db.scalars(
            select(TaskEvent.agent_id)
            .where(
                TaskEvent.task_id == task.id,
                TaskEvent.attempt_number == number,
                TaskEvent.agent_id.is_not(None),
                TaskEvent.event_type.in_(
                    (
                        "task_leased",
                        "task_started",
                        "task_heartbeat",
                        *COMPLETIONS,
                        "task_failed",
                    )
                ),
            )
            .distinct()
            .limit(2)
        )
    )
    if current and task.assigned_agent_id and task.status in ACTIVE:
        actors.add(task.assigned_agent_id)
    worker = db.get(Agent, next(iter(actors))) if len(actors) == 1 else None
    beats = db.scalars(
        base.where(TaskEvent.event_type == "task_heartbeat")
        .order_by(TaskEvent.id.desc())
        .limit(32)
    ).all()
    measurements = []
    for beat in beats:
        values = progress_sample(beat.payload or {})
        if values and beat.created_at <= now and worker and beat.agent_id == worker.id:
            step = beat.payload["progress"].get("current_step")
            measurements.append(
                {
                    "at": beat.created_at,
                    "event_id": str(beat.id),
                    "values": values,
                    "step": step
                    if step
                    in (
                        "generate-dataset",
                        "execute-hypothesis",
                        "audit-robustness",
                        "report-finding",
                    )
                    else None,
                }
            )
    completion = db.scalar(
        base.where(TaskEvent.event_type.in_(COMPLETIONS))
        .order_by(TaskEvent.id.desc())
        .limit(1)
    )
    native = native_result(task, number, completion, now)
    if campaign and native and native.get("attempt_key"):
        registered = db.scalar(
            select(AlphaCampaignAttempt).where(
                AlphaCampaignAttempt.campaign_id == campaign.id,
                AlphaCampaignAttempt.attempt_key == native["attempt_key"],
            )
        )
        if registered:
            native["registered"] = {
                "id": registered.id,
                "ordinal": registered.ordinal,
                "digest": registered.attempt_digest,
                "outcome": registered.outcome,
            }
    return {
        "id": task.id,
        "number": task.task_number,
        "type": task.task_type,
        "plan_digest": task.plan_digest,
        "attempt": number,
        "latest_attempt": task.attempt_count,
        "max_attempts": task.max_attempts,
        "observation": execution_observation(task, now=now) if current else None,
        "worker": {"id": worker.id, "slug": worker.slug, "machine": worker.machine}
        if worker
        else None,
        "worker_conflict": len(actors) > 1,
        "measurements": measurements,
        "heartbeat": beats[0].created_at if beats else None,
        "native": native,
        "experiment": experiment_result(task, number, completion, now),
        "failure_category": (task.failure or {}).get("error_category")
        if current and task.status == "failed"
        else None,
        "events": [
            {"id": str(e.id), "type": e.event_type, "at": e.created_at} for e in events
        ],
    }


def inspect_execution(db, campaign_id, task_id, attempt, offset):
    now = datetime.now(UTC)
    if not (campaign_id or task_id) or (attempt is not None and not task_id):
        raise HTTPException(
            422, "Select a campaign or task. Attempts require an exact task."
        )
    task = db.get(Task, task_id) if task_id else None
    if task_id and not task:
        raise HTTPException(404, "Unknown task")
    if (
        task
        and not campaign_id
        and (
            task.task_type not in BACKTEST
            or (
                task.task_type == "alpha_research_execution"
                and task.input_contract.get("stage") != "execute"
            )
        )
    ):
        raise HTTPException(422, "Select a campaign for this task")
    campaign = None
    ref = (
        str(campaign_id)
        if campaign_id
        else (task.input_contract or {}).get("campaign_id")
    )
    digest = (
        (task.approval_policy or {}).get("campaign_digest")
        or (task.input_contract or {}).get("campaign_digest")
        if task
        else None
    )
    if ref:
        try:
            campaign = db.get(AlphaCampaign, UUID(str(ref)))
        except ValueError:
            raise HTTPException(409, "Invalid campaign ID") from None
    elif digest:
        campaign = db.scalar(
            select(AlphaCampaign).where(AlphaCampaign.campaign_digest == digest)
        )
    if (ref or digest) and not campaign:
        raise HTTPException(404, "Campaign binding unavailable")
    view = None
    if campaign:
        if task:
            check_binding(task, campaign)
        candidates = (
            select(Task)
            .where(
                or_(
                    literal_column("(tasks.approval_policy ->> 'campaign_digest')")
                    == campaign.campaign_digest,
                    literal_column("(tasks.input_contract ->> 'campaign_id')")
                    == str(campaign.id),
                )
            )
            .order_by(Task.status.in_(ACTIVE).desc(), Task.created_at.desc(), Task.id)
        )
        rows = db.scalars(
            candidates.options(
                load_only(
                    Task.id,
                    Task.task_number,
                    Task.task_type,
                    Task.status,
                    Task.attempt_count,
                    Task.input_contract,
                    Task.approval_policy,
                )
            )
            .offset(offset)
            .limit(PAGE + 1)
        ).all()
        for row in rows:
            check_binding(row, campaign)
        if not task and rows:
            task = rows[0]
        events = db.scalars(
            select(AlphaCampaignEvent)
            .where(
                AlphaCampaignEvent.campaign_id == campaign.id,
                AlphaCampaignEvent.event_type.in_(OUTCOMES),
            )
            .order_by(AlphaCampaignEvent.sequence.desc())
            .limit(1)
        ).all()
        approval = None
        if campaign.next_action == "founder_strategy_engineering_approval":
            approval = db.scalar(
                candidates.where(
                    Task.task_type == "engineering_mission",
                    Task.status == "pending_approval",
                ).limit(1)
            )
            if approval:
                check_binding(approval, campaign)
        view = {
            "id": campaign.id,
            "digest": campaign.campaign_digest,
            "key": campaign.campaign_key,
            "mode": research_operations.mode_of(
                research_operations.latest(db, campaign.id)
            ),
            "observation": campaign_observation(
                campaign, events, now=now, execution_task=approval
            ),
            "trials": campaign.trial_count,
            "hypotheses": campaign.hypothesis_count,
            "tasks": [
                {
                    "id": r.id,
                    "number": r.task_number,
                    "status": r.status,
                    "attempt": r.attempt_count,
                }
                for r in rows[:PAGE]
            ],
            "offset": offset,
            "more": len(rows) > PAGE,
        }
    return {
        "observed_at": now,
        "campaign": view,
        "task": inspect_task(db, task, attempt, campaign, now) if task else None,
    }
