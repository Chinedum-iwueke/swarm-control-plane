"""One read-only campaign cut across work, people, decisions and canonical evidence."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, literal_column, or_, select
from sqlalchemy.orm import load_only

from app.models.agent import Agent
from app.models.agent_context import AgentContextManifest
from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignEvent
from app.models.alpha_discovery import AlphaDiscoveryCycle
from app.models.evidence import CanonicalEvidenceEdge as Edge
from app.models.evidence import CanonicalEvidenceObject as Object
from app.models.governance import TaskApproval
from app.models.task import Task
from app.models.task_event import TaskEvent
from app.services.agent_context import digest as context_digest
from app.services.campaign_loop import PAGE, ledger_page
from app.services.campaign_observation import OUTCOMES, campaign_observation
from app.services.decision_journal import TYPES, identity, journal, revision
from app.services.lifecycle import is_active_expression
from app.services.task_observation import execution_observation

LIMIT = 100
CLASSES = ("public", "internal")


def _work(db, c):
    # A discovery task predates the campaign. Only the originating cycle can bind it.
    origins = {}
    cycles = db.execute(
        select(
            AlphaDiscoveryCycle.id,
            AlphaDiscoveryCycle.mandate_id,
            AlphaDiscoveryCycle.intelligence_task_id,
            AlphaDiscoveryCycle.hypothesis_task_id,
            AlphaDiscoveryCycle.representation_task_id,
        ).where(
            AlphaDiscoveryCycle.campaign_id == c.id,
            AlphaDiscoveryCycle.discovery_portfolio_id == c.discovery_portfolio_id,
        )
    )
    for cycle, mandate, *ids in cycles:
        for key in ids:
            if key:
                origins[key] = (str(cycle), str(mandate))
    ref = literal_column("(tasks.input_contract ->> 'campaign_id')")
    policy = literal_column("(tasks.approval_policy ->> 'campaign_digest')")
    contract = literal_column("(tasks.input_contract ->> 'campaign_digest')")
    subject = literal_column("(tasks.input_contract #>> '{subject,campaign_digest}')")
    fields = (
        Task.id,
        Task.title,
        Task.task_number,
        Task.task_type,
        Task.attempt_count,
        Task.assigned_agent_id,
        Task.status,
        Task.lease_expires_at,
        Task.last_execution_heartbeat_at,
        Task.plan_digest,
    )
    query = (
        select(
            Task,
            ref.label("ref"),
            policy.label("policy"),
            contract,
            subject,
            Task.input_contract["cycle_id"].as_string(),
            Task.input_contract["mandate_id"].as_string(),
            TaskApproval.id,
            TaskApproval.plan_digest,
        )
        .options(load_only(*fields))
        .outerjoin(
            TaskApproval,
            and_(TaskApproval.task_id == Task.id, TaskApproval.status == "pending"),
        )
        .where(
            or_(
                ref == str(c.id),
                policy == c.campaign_digest,
                contract == c.campaign_digest,
                and_(
                    Task.task_type == "alpha_strategy_review",
                    subject == c.campaign_digest,
                ),
                Task.id.in_(origins),
            )
        )
        .order_by(
            TaskApproval.id.is_not(None).desc(),
            Task.status.in_(("running", "leased")).desc(),
            Task.id.in_(origins).desc(),
            Task.updated_at.desc(),
            Task.id,
        )
        .limit(LIMIT + 1)
    )
    rows = db.execute(query).all()
    tasks = {}
    approvals = []
    for (
        t,
        cid,
        plan,
        contract_digest,
        review,
        cycle,
        mandate,
        approval,
        approved_plan,
    ) in rows[:LIMIT]:
        if (
            cid not in (None, str(c.id))
            or any(
                d not in (None, c.campaign_digest)
                for d in (
                    plan,
                    contract_digest,
                    review if t.task_type == "alpha_strategy_review" else None,
                )
            )
            or (
                t.id in origins
                and (
                    t.task_type != "alpha_discovery"
                    or origins[t.id] != (cycle, mandate)
                )
            )
        ):
            raise HTTPException(409, "Conflicting campaign task binding")
        tasks[t.id] = t
        if approval:
            approvals.append(
                {
                    "id": approval,
                    "task_id": t.id,
                    "plan_digest": approved_plan,
                    "matches_plan": approved_plan == t.plan_digest,
                }
            )
    return tasks, approvals, len(rows) > LIMIT


def _evidence(db, links, now):
    # Evidence bytes, prompts and excerpts never travel in the ambient projection.
    if not links:
        return [], []
    ids = {UUID(link["object_id"]) for link in links}
    visible = {
        str(r.id): r
        for r in db.execute(
            select(Object.id, Object.content_digest, Object.object_type).where(
                Object.id.in_(ids),
                Object.access_class.in_(CLASSES),
                is_active_expression(),
            )
        )
    }
    refs = [
        {**link, "object_type": visible[link["object_id"]].object_type}
        for link in links
        if link["object_id"] in visible
        and visible[link["object_id"]].content_digest == link["content_digest"]
    ]
    ids = {UUID(r["object_id"]) for r in refs}
    if len(ids) < 2:
        return refs, []
    allowed = select(Object.id).where(
        Object.access_class.in_(CLASSES), is_active_expression()
    )
    edges = db.scalars(
        select(Edge)
        .where(
            Edge.subject_id.in_(ids),
            Edge.object_id.in_(ids),
            Edge.access_class.in_(CLASSES),
            Edge.provenance_object_id.in_(allowed),
            or_(Edge.valid_from.is_(None), Edge.valid_from <= now),
            or_(Edge.valid_until.is_(None), Edge.valid_until > now),
        )
        .order_by(Edge.id)
        .limit(48)
    )
    return refs, [
        {
            "id": e.id,
            "source": e.subject_id,
            "target": e.object_id,
            "predicate": e.predicate,
            "digest": e.record_digest,
        }
        for e in edges
        if revision(e.record_digest)
    ]


def campaign_home(db, campaign_id, digest):
    now = datetime.now(UTC)
    c = db.scalar(
        select(AlphaCampaign)
        .where(AlphaCampaign.id == campaign_id)
        .options(
            load_only(
                AlphaCampaign.id,
                AlphaCampaign.campaign_digest,
                AlphaCampaign.campaign_key,
                AlphaCampaign.status,
                AlphaCampaign.discovery_portfolio_id,
                AlphaCampaign.phase,
                AlphaCampaign.heartbeat_at,
                AlphaCampaign.next_action,
                AlphaCampaign.hypothesis_count,
                AlphaCampaign.trial_count,
            )
        )
    )
    if not c:
        raise HTTPException(404, "Campaign unavailable")
    if c.campaign_digest != digest:
        raise HTTPException(409, "Campaign revision changed")
    tasks, approvals, partial = _work(db, c)
    log = (
        select(AlphaCampaignEvent)
        .where(AlphaCampaignEvent.campaign_id == c.id)
        .order_by(AlphaCampaignEvent.sequence.desc())
    )
    events = ledger_page(db.scalars(log.limit(PAGE + 1)).all(), c.id)
    reconciled = db.scalars(
        log.where(AlphaCampaignEvent.event_type.in_(OUTCOMES)).limit(1)
    ).all()
    engineering = next(
        (
            t
            for t in tasks.values()
            if t.task_type == "engineering_mission" and t.status == "pending_approval"
        ),
        None,
    )
    people = {t.assigned_agent_id for t in tasks.values() if t.assigned_agent_id}
    # Assignment clears on completion. Attribute historical work only to an
    # authenticated terminal event for that task's actual recorded attempt.
    terminal = {}
    if tasks:
        records = db.execute(
            select(
                TaskEvent.task_id,
                TaskEvent.id,
                TaskEvent.agent_id,
                TaskEvent.event_type,
                TaskEvent.attempt_number,
            )
            .join(Task, Task.id == TaskEvent.task_id)
            .where(
                TaskEvent.task_id.in_(tasks),
                TaskEvent.attempt_number == Task.attempt_count,
                TaskEvent.event_type.in_(("task_completed", "task_failed")),
            )
        )
        for key, event_id, worker, kind, attempt in records:
            if key in terminal:
                terminal[key] = None
                continue
            expected = {"succeeded": "task_completed", "failed": "task_failed"}.get(
                tasks[key].status
            )
            terminal[key] = (
                {"agent_id": worker, "event_id": str(event_id), "attempt": attempt}
                if worker and expected == kind
                else None
            )
        people.update(r["agent_id"] for r in terminal.values() if r)
    decisions = []
    links = []

    def link(record, task_id, attempt, source, identifier):
        oid = identity(record.get("object_id"))
        sha = revision(record.get("content_digest"))
        if oid and sha and len(links) < 128:
            links.append(
                {
                    "object_id": oid,
                    "content_digest": sha,
                    "task_id": task_id,
                    "attempt": attempt,
                    "source": source,
                    "record_id": str(identifier),
                }
            )

    candidates = [t.id for t in tasks.values() if t.task_type in TYPES]
    if candidates:
        completions = db.scalars(
            select(TaskEvent)
            .where(
                TaskEvent.task_id.in_(candidates),
                TaskEvent.event_type == "task_completed",
            )
            .order_by(TaskEvent.id.desc())
            .limit(8)
        )
        for event in completions:
            row = journal(event, tasks[event.task_id].task_type)
            if row["status"] != "recorded" or not row["entries"]:
                continue
            if event.agent_id:
                people.add(event.agent_id)
            entries = row["entries"]
            decisions.append(
                {
                    "event_id": str(event.id),
                    "agent_id": event.agent_id,
                    "task_id": event.task_id,
                    "task_type": row["task_type"],
                    "recorded_at": event.created_at,
                    "attempt": event.attempt_number,
                    "receipt": row["receipt"],
                    "count": len(entries),
                    "truncated": row.get("truncated", False),
                    "decision": entries[0]["decision"],
                    "rationale": (entries[0]["rationale"] or "")[:240],
                }
            )
            for entry in entries:
                for item in entry["evidence"]:
                    if item.get("status") == "bound":
                        link(
                            item,
                            event.task_id,
                            event.attempt_number,
                            "citation",
                            event.id,
                        )
    if tasks:
        packs = db.scalars(
            select(AgentContextManifest)
            .where(
                AgentContextManifest.task_id.in_(tasks),
                AgentContextManifest.status == "locked",
                AgentContextManifest.expires_at > now,
            )
            .order_by(AgentContextManifest.created_at.desc(), AgentContextManifest.id)
            .limit(12)
        )
        for pack in packs:
            if context_digest(pack.context_pack) != pack.context_pack_digest:
                continue
            for item in pack.context_pack["items"]:
                link(item, pack.task_id, pack.attempt_number, "context", pack.id)
    refs, edges = _evidence(db, links, now)
    agents = (
        db.execute(
            select(
                Agent.id, Agent.display_name, Agent.is_enabled, Agent.last_heartbeat_at
            )
            .where(Agent.id.in_(people))
            .order_by(Agent.id)
        ).all()
        if people
        else []
    )
    return {
        "schema_version": "campaign-home-v1",
        "campaign_id": c.id,
        "digest": digest,
        "key": c.campaign_key,
        "observed_at": now,
        "observation": campaign_observation(
            c, reconciled, now=now, execution_task=engineering
        ),
        "hypotheses": c.hypothesis_count,
        "trials": c.trial_count,
        "events": events,
        "partial": partial,
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "number": t.task_number,
                "type": t.task_type,
                "attempt": t.attempt_count,
                "agent_id": t.assigned_agent_id,
                "terminal": terminal.get(t.id),
                "status": t.status,
                "observation": execution_observation(t, now=now),
            }
            for t in tasks.values()
        ],
        "agents": [
            {
                "id": a.id,
                "name": a.display_name,
                "enabled": a.is_enabled,
                "heartbeat": a.last_heartbeat_at,
            }
            for a in agents
        ],
        "decisions": decisions,
        "references": refs,
        "edges": edges,
        "approvals": approvals,
    }
