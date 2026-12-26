"""Read-only conversation activity. Replay hints never become browser data."""

from __future__ import annotations

import asyncio
import re

from .control_plane import ControlPlaneError

LABELS = {
    "message": "Message recorded",
    "conversation_event": "Conversation update",
    "proposal": "Planner proposal",
    "task": "Task",
    "approval": "Approval gate",
    "approval_event": "Approval update",
    "task_event": "Task progress",
    "artifact": "Evidence registered",
    "notification": "Telegram delivery",
}


def public_page(page, thread):
    """Do not forward free text, tool output, event payloads or private reasoning."""
    if page["conversation_id"] != thread:
        raise ValueError("Wrong thread")
    result = []
    for row in page["events"]:
        kind = row["source_type"]
        if (
            row["conversation_id"] != thread
            or row["id"] != f"{kind}:{row['source_id']}"
        ):
            raise ValueError("Invalid event binding")
        event = {
            key: row[key]
            for key in (
                "id",
                "source_id",
                "source_type",
                "conversation_id",
                "task_id",
                "category",
                "state",
                "occurred_at",
            )
        }
        label = LABELS[kind]
        code = row["event_type"]
        if kind in {
            "task_event",
            "conversation_event",
            "approval_event",
        } and re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", code):
            label = code.replace("_", " ").replace(".", " ").capitalize()
        detail = row["state"].replace("_", " ")
        if row["task_id"]:
            detail += " · task " + row["task_id"][:8]
        result.append(dict(event, label=label, detail=detail))
    return {
        "conversation_id": thread,
        "events": result,
        "next_cursor": page["next_cursor"],
        "has_more": page["has_more"],
    }


async def work_pages(client, thread, cursor, revision, disconnected):
    """Drain pages immediately. Recheck mutable records and late commits from origin."""
    loop = asyncio.get_running_loop()
    reconcile_at = loop.time() + 30
    seen = {}
    while not await disconnected():
        before = revision()
        try:
            raw = await client.conversation_work_events(thread, after=cursor, limit=250)
            page = public_page(raw, thread)
            if page["has_more"] and (
                not page["next_cursor"] or page["next_cursor"] == cursor
            ):
                raise ValueError("Non-advancing cursor")
            cursor = page["next_cursor"] or cursor
            changed = []
            for item in page["events"]:
                if seen.get(item["id"]) != item:
                    changed.append(item)
                seen[item["id"]] = item
            while len(seen) > 4096:
                del seen[next(iter(seen))]
            yield dict(page, events=changed, next_cursor=cursor)
        except (ControlPlaneError, ValueError, KeyError, TypeError, AttributeError):
            yield None
            return
        if page["has_more"]:
            continue
        # The shared replay reader wakes all active threads. Each reads only its
        # own canonical rows. Periodic reads cover non-outbox sources and outages.
        for _ in range(8):
            await asyncio.sleep(0.5)
            if before != revision():
                break
        if loop.time() >= reconcile_at:
            cursor = None
            reconcile_at = loop.time() + 30
