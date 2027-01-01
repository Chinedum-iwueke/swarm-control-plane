"""Bounded paper attention only. No model invocation or trading permission."""

from copy import deepcopy
from time import time_ns
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models.arm_a import Approval, AttentionLog, MarketFrame, Standby
from app.schemas.arm_a import Mandate
from app.schemas.arm_a_coverage import Decision, Frame, Watch
from app.services.quantitative_receipt import _digest

BATCH = 8
QUEUE_AGE_MS = 5000


def fresh(row, terms, now):
    return bool(
        row
        and row.state == "fresh"
        and row.quote
        and 0 <= now - row.quote.exchange_time <= min(15000, terms.max_quote_age_ms)
    )


def project(row, view):
    fields = {"bid", "ask", "spread", "lastPrice"}
    if view in ("all", "depth"):
        fields.update(("bid_size", "ask_size"))
    if view in ("all", "funding"):
        fields.update(("fundingRate", "indexPrice", "markPrice"))
    quote = row.quote
    return {
        "listing": row.listing_id,
        "revision": row.revision,
        **(
            {"liquidations": row.liquidations.model_dump(mode="json")}
            if view == "all" and getattr(row, "liquidations", None)
            else {}
        ),
        "exchange_time": quote.exchange_time,
        "view": {k: v for k, v in quote.view.items() if k in fields},
        **(
            {
                "surveillance": {
                    "at_ms": row.research.at,
                    "point": row.research.point.model_dump(mode="json"),
                    "change_bp_fields": [
                        "mid",
                        "rolling_volume24h",
                        "open_interest",
                        "depth_usdt",
                    ],
                    "windows": row.research.model_dump(mode="json")["windows"],
                }
            }
            if getattr(row, "research", None) and view == "all"
            else {}
        ),
        "sampled_mid_bars": row.bars if view in ("bars", "all") else [],
    }


def route_discovery(frame, candidates, positions, state, now, age):
    board = frame.discovery
    wanted = state.get("investigate")
    pinned = list(positions)
    if not board or not 0 <= now - board.stamp <= 15000:
        return pinned, {}
    research = None
    if wanted in candidates:
        pinned.append(wanted)
    elif wanted in board.eligible:
        row = next(r for r in frame.rows if r.listing_id == wanted)
        if row.state == "fresh" and 0 <= now - row.quote.exchange_time <= 15000:
            research = project(row, "all") | {"order_rights": False}
    # Leave a slot for a requested observation outside the executable shortlist.
    limit = 19 if research else 20
    pool = [k for k in board.eligible if k in candidates and k not in pinned]
    if pool:
        pinned.append(pool[state["cursor"] % len(pool)])
    selected = list(dict.fromkeys(pinned + pool))[:limit]
    return selected, dict(
        stamp=board.stamp,
        groups=board.groups,
        eligible=[k.split(":")[-1] for k in board.eligible],
        requested=wanted,
        research_only=research,
    )


def advance(
    mandate: Mandate,
    frame: Frame,
    frame_id: str,
    request: Watch | Decision,
    previous: dict,
    now: int,
):
    terms = mandate.terms
    allowed = set(terms.listings)
    rows = {row.listing_id: row for row in frame.rows if row.listing_id in allowed}
    state = (
        deepcopy(previous)
        if previous
        else {"calls": 0, "cursor": 0, "last_scan": None, "active": None, "seen": {}}
    )
    event = {
        "order_rights": False,
        "model_enabled": False,
        "at_ms": now,
        "receipt": frame_id,
    }
    if (
        not int(terms.start.timestamp() * 1000)
        <= now
        < int(terms.end.timestamp() * 1000)
        or "snapshot" not in terms.tools
    ):
        raise ValueError("No in-window snapshot permission")
    if frame.as_of > now:
        raise ValueError("Future market frame")
    active = state["active"]
    timing = terms.experiment and terms.experiment.timing
    if active and not all(
        fresh(
            rows.get(k),
            terms,
            frame.as_of if timing and isinstance(request, Decision) else now,
        )
        and rows[k].revision == v
        for k, v in active["revisions"].items()
    ):
        # Recovery cannot make an interrupted observation valid retroactively.
        active["invalidated"] = True
        event["invalidated_wake"] = active["wake"]
    if isinstance(request, Decision):
        if not active or request.wake != active["wake"]:
            raise ValueError("Unknown or completed wake")
        state["active"] = None
        valid = now < active["deadline"] and not active.get("invalidated")
        return state, event | {
            "status": "reviewed" if valid else "expired",
            "wake": request.wake,
            "latency_ms": now - active["origin"],
            "forecast_horizon_ms": active["horizon_ms"],
        }

    requested = set(request.positions + request.priorities + request.nominations)
    if request.mandate != mandate.digest() or not requested <= allowed:
        raise ValueError("Outside current mandate")
    if request.horizon_ms > terms.max_hold_seconds * 1000:
        raise ValueError("Forecast exceeds mandate")
    state["follow"] = request.model_dump(mode="json") if request.follow else None
    if active and now < active["deadline"]:
        return state, event | {
            "status": "busy",
            "skipped": dict.fromkeys(sorted(allowed), "in_flight"),
        }
    if active:
        event["expired_wake"] = active["wake"]
        state["active"] = None
    scan = (
        state["last_scan"] is None
        or now - state["last_scan"] >= terms.review_seconds * 1000
    )
    basket = terms.experiment and terms.experiment.flat_scan_seconds
    policy = getattr(terms.experiment, "observation", None)
    early = bool(
        basket
        and not request.positions
        and state["last_scan"] is not None
        and now - state["last_scan"] < basket * 1000
    )
    hits = []
    if policy:
        from .arm_a_triggers import triggers, consume

        board = state.setdefault("board", {})
        board["ideas"] = {
            k: v for k, v in board.get("ideas", {}).items() if v["expiry_ms"] > now
        }
        hits = triggers(
            policy.model_dump(),
            board,
            {k: r.model_dump(mode="json") for k, r in rows.items()},
            allowed.intersection(request.eligible_listings or ()),
            now,
            terms.max_quote_age_ms,
        )
        if hits:
            scan = True
    if (
        basket
        and not hits
        and not request.positions
        and state["last_scan"] is not None
        and now - state["last_scan"] < basket * 1000
    ):
        return state, event | {"status": "idle"}
    skipped = {}
    candidates = {}
    for key in sorted(allowed):
        if (
            basket
            and len(allowed) > 8
            and request.eligible_listings is not None
            and key not in request.eligible_listings
        ):
            skipped[key] = "unqualified"
            continue
        row = rows.get(key)
        if not fresh(row, terms, now):
            skipped[key] = (
                "absent"
                if not row
                else ("quote_expired" if row.state == "fresh" else row.reason)
            )
            continue
        if now - row.quote.exchange_time >= min(QUEUE_AGE_MS, request.horizon_ms):
            skipped[key] = "too_late"
            continue
        token = _digest([row.revision, row.quote.exchange_time, row.quote.sequence])
        if state["seen"].get(key) == token:
            skipped[key] = "duplicate"
        elif scan or key in requested or row.event:
            candidates[key] = token
        else:
            skipped[key] = "quiet"
    blocked = sorted(
        set(request.positions)
        - set(candidates)
        - {k for k, v in skipped.items() if v == "duplicate"}
    )
    if blocked:
        event["monitor_required"] = blocked
        for key in set(candidates) - set(request.positions):
            skipped[key] = "unobserved_position"
            del candidates[key]
    if state["calls"] >= terms.max_calls:
        state["follow"] = None
        skipped.update(dict.fromkeys(candidates, "call_budget"))
        candidates.clear()
    priority = list(dict.fromkeys(k for k in request.positions if k in candidates))
    shortlist = list(
        dict.fromkeys(
            k
            for k in request.priorities + request.nominations
            if k in candidates and k not in priority
        )
    )
    others = sorted(set(candidates) - set(priority) - set(shortlist))
    expanded = bool(basket and len(allowed) > 8)
    if expanded:
        candidates = {
            k: v for k, v in candidates.items() if rows[k].stream == "subscribed"
        }
        if not set(request.positions) <= set(candidates):
            return state, event | {
                "status": "idle",
                "monitor_required": list(request.positions),
            }
        pinned = list(request.positions)
        if len(pinned) > 19:
            offset = (state["cursor"] * 19) % len(pinned)
            pinned = (pinned[offset:] + pinned[:offset])[:19]
        pinned.extend(x["listing"] for x in hits if x["listing"] in candidates)
        selected, discovery = route_discovery(
            frame,
            candidates,
            list(dict.fromkeys(pinned))[:20],
            state,
            now,
            terms.max_quote_age_ms,
        )
        if not request.positions and len(selected) < min(10, len(allowed)):
            return state, event | {"status": "idle", "skipped": skipped}
        hits = [x for x in hits if x["listing"] in selected]
        if early and not hits:
            return state, event | {"status": "idle", "reason": "no_eligible_trigger"}
        if selected and hits:
            consume(policy.model_dump(), board, hits, now, early)
            event["triggers"] = hits
        if discovery:
            event["discovery"] = discovery
        state["cursor"] += 1
        if not request.positions:
            state.pop("investigate", None)
    if not expanded and scan and others:
        index = state["cursor"] % len(others)
        others = others[index:] + others[:index]
        if len(priority) < BATCH:
            priority.append(others.pop(0))
            state["cursor"] += 1
    if not expanded:
        selected = (priority + shortlist + others)[:BATCH]
    if basket and not expanded and set(selected) != allowed:
        return state, event | {"status": "idle", "skipped": skipped}
    if scan and not early:
        state["last_scan"] = now
    skipped.update(
        dict.fromkeys(sorted(set(candidates) - set(selected)), "batch_limit")
    )
    event.update(skipped=skipped, scan=scan, watch=request.model_dump(mode="json"))
    if not selected:
        return state, event | {"status": "idle"}
    origin = min(rows[k].quote.exchange_time for k in selected)
    deadline = min(
        origin + request.horizon_ms,
        origin + terms.max_quote_age_ms + 1,
        origin + 15001,
        origin + QUEUE_AGE_MS,
        int(terms.end.timestamp() * 1000),
    )
    if timing:
        if request.horizon_ms != timing.horizon_seconds * 1000:
            raise ValueError("Unapproved forecast horizon")
        deadline = min(
            now + timing.reasoning_seconds * 1000,
            origin + request.horizon_ms,
            int(terms.end.timestamp() * 1000),
        )
    if policy:
        event["investigations"] = board.pop("requested", [])
    state["calls"] += 1
    state["seen"].update({k: candidates[k] for k in selected})
    wake = _digest([request.mandate, frame_id, state["calls"], selected])
    state["active"] = {
        "wake": wake,
        "origin": origin,
        "deadline": deadline,
        "horizon_ms": request.horizon_ms,
        "revisions": {k: rows[k].revision for k in selected},
    }
    return state, event | {
        "status": "review",
        "wake": wake,
        "deadline": deadline,
        "seen": [project(rows[k], request.view) for k in selected],
    }


def current(db: Session, agent_id: UUID) -> Approval | None:
    child = aliased(Approval)
    return db.scalars(
        select(Approval)
        .outerjoin(
            child,
            (child.agent_id == Approval.agent_id) & (child.parent == Approval.digest),
        )
        .where(Approval.agent_id == agent_id, child.digest.is_(None))
    ).one_or_none()


def on_frame(db: Session, frame: Frame, digest: str):
    """Follow an explicitly requested watch in the receipt transaction, without dispatch."""
    # Lock in slot order and ignore historical backfills.
    agents = db.scalars(select(Standby).order_by(Standby.slot).with_for_update()).all()
    latest = db.scalar(
        select(MarketFrame.digest).order_by(MarketFrame.as_of.desc()).limit(1)
    )
    if latest != digest:
        return
    for agent in agents:
        last = db.scalar(
            select(AttentionLog)
            .where(AttentionLog.agent_id == agent.id)
            .order_by(AttentionLog.revision.desc())
            .limit(1)
        )
        if not last or not last.state.get("follow"):
            continue
        head = current(db, agent.id)
        now = time_ns() // 1000000
        if (
            not head
            or head.digest != last.mandate
            or now < last.at_ms
            or frame.as_of > now
        ):
            continue
        mandate = Mandate.model_validate(head.contract)
        if (
            mandate.digest() != head.digest
            or mandate.agent_id != agent.id
            or now >= mandate.terms.end.timestamp() * 1000
        ):
            continue
        watch = Watch.model_validate(last.state["follow"])
        state, event = advance(mandate, frame, digest, watch, last.state, now)
        db.add(
            AttentionLog(
                agent_id=agent.id,
                revision=last.revision + 1,
                mandate=head.digest,
                frame=digest,
                at_ms=now,
                state=state,
                event=event,
            )
        )
    db.flush()
