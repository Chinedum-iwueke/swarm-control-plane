"""Join explicit director transfers to a completion and a specific receiving lease."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import String, cast, select
from sqlalchemy.orm import aliased

from app.models.alpha_discovery import AlphaDiscoveryEvent as Transfer
from app.models.task import Task
from app.models.task_event import TaskEvent
from app.services.graph import digest_document

STAGES = {
    "discovery_investigation_advanced": ("intelligence", "intelligence"),
    "hypothesis_task_created": ("intelligence", "hypothesis"),
    "representation_task_created": ("hypothesis", "representation"),
}


def bind_handoffs(db, rows, events):
    leases = [
        (row, event)
        for row, event in zip(rows, events, strict=True)
        if row.event_type == "task_leased"
        and row.agent_id
        and row.task_type == "alpha_discovery"
    ]
    if not leases:
        return
    # Only join within the already authorized recipient project, cycle and mandate.
    # Resolve only the origins explicitly named by this page. A cast of every
    # task UUID to text in a many-way join defeats the task and event indexes.
    targets = {str(row.task_id) for row, _ in leases}
    transfers = db.execute(
        select(Transfer.id, Transfer.payload["previous_task"].as_string())
        .where(
            Transfer.payload["task_id"].as_string().in_(targets),
            Transfer.event_type.in_(STAGES),
            Transfer.actor == "alpha-continuous-director",
        )
        .limit(129)
    ).all()
    if len(transfers) > 128:
        return
    origins = {}
    for key, previous in transfers:
        try:
            origins[key] = UUID(str(previous))
        except ValueError:
            continue
    if not origins:
        return
    source = aliased(Task)
    query = (
        select(
            Transfer,
            Task.id,
            Task.input_contract["stage"].as_string(),
            source.id,
            source.input_contract["stage"].as_string(),
            TaskEvent.id,
            TaskEvent.agent_id,
            TaskEvent.attempt_number,
        )
        .select_from(Task)
        .join(
            Transfer, Transfer.payload["task_id"].as_string() == cast(Task.id, String)
        )
        .join(
            source,
            Transfer.payload["previous_task"].as_string() == cast(source.id, String),
        )
        .join(TaskEvent, TaskEvent.task_id == source.id)
        .where(
            Task.id.in_({row.task_id for row, _ in leases}),
            Transfer.id.in_(origins),
            source.id.in_(set(origins.values())),
            TaskEvent.task_id.in_(set(origins.values())),
            Transfer.event_type.in_(STAGES),
            Transfer.actor == "alpha-continuous-director",
            source.project == Task.project,
            source.task_type == "alpha_discovery",
            source.id != Task.id,
            TaskEvent.event_type == "task_completed",
            TaskEvent.agent_id.is_not(None),
            TaskEvent.created_at <= Transfer.created_at,
            *(
                model.input_contract[key].as_string() == cast(column, String)
                for model in (Task, source)
                for key, column in (
                    ("cycle_id", Transfer.cycle_id),
                    ("mandate_id", Transfer.mandate_id),
                )
            ),
        )
    )
    bindings = defaultdict(list)
    for (
        transfer,
        target,
        stage,
        origin,
        prior,
        completion,
        agent,
        attempt,
    ) in db.execute(query):
        if (prior, stage) != STAGES[transfer.event_type]:
            continue
        expected = transfer.payload.get("previous_attempt")
        if expected is not None and (type(expected) is not int or expected != attempt):
            continue
        document = {
            "mandate_id": str(transfer.mandate_id),
            "cycle_id": str(transfer.cycle_id),
            "sequence": transfer.sequence,
            "event_type": transfer.event_type,
            "actor": transfer.actor,
            "payload": transfer.payload,
            "previous_digest": transfer.previous_digest,
        }
        if digest_document(document) != transfer.event_digest:
            continue
        bindings[target].append(
            (
                transfer.created_at,
                {
                    "record_id": str(transfer.id),
                    "record_digest": transfer.event_digest,
                    "from_agent_id": str(agent),
                    "from_task_id": str(origin),
                    "completion_id": str(completion),
                    "from_attempt": attempt,
                    "from_stage": prior,
                    "to_stage": stage,
                },
            )
        )
    for lease, event in leases:
        candidates = bindings[lease.task_id]
        if len(candidates) == 1 and candidates[0][0] <= lease.created_at:
            binding = candidates[0][1]
            event["details"]["handoff"] = binding
            event["provenance"].extend(
                [
                    {
                        "source": "alpha_discovery_events",
                        "record_id": binding["record_id"],
                    },
                    {"source": "tasks", "record_id": binding["completion_id"]},
                ]
            )
