"""Deterministic watch evaluation shared by VM1 and VM2. No order path."""

from decimal import Decimal as D, InvalidOperation


def metric(row, field, now, age):
    q = row.get("quote")
    if (
        not q
        or row["stream"] != "subscribed"
        or row["state"] != "fresh"
        or not 0 <= now - q["exchange_time"] <= age
    ):
        return None
    data = row.get("research")
    if field == "time":
        return D(now)
    if field in q["view"]:
        return D(q["view"][field])
    if not data or not q["receive_time"] <= data["at"] <= now:
        return None
    if field == "move_60_bp":
        window = data["windows"]["60"]
        return D(window["change_bp"][0]) if window["state"] == "ok" else None
    value = data["point"].get(field)
    return D(value) if value is not None else None


def triggers(policy, board, rows, eligible, now, age):
    """Return a ranked shortlist, including a distinct reason for coalesced requests."""
    if now < board.get("next_ms", 0) or board.get("count", 0) >= policy["extra_wakes"]:
        return []
    hits = []
    for ident, item in sorted(board.get("ideas", {}).items()):
        key = item["listing"]
        if (
            item["state"] != "watching"
            or now >= item["expiry_ms"]
            or key not in eligible
        ):
            continue
        row = rows.get(key)
        if not row or row["revision"] != item["revision"]:
            continue
        try:
            conditions = item["conditions"]
            actual = [metric(row, x["metric"], now, age) for x in conditions]
            if all(
                v is not None
                and (
                    v >= D(x["threshold"])
                    if x["op"] == "gte"
                    else v <= D(x["threshold"])
                )
                for x, v in zip(conditions, actual)
            ):
                hits.append(
                    dict(
                        id=ident,
                        listing=key,
                        kind=item["kind"],
                        values=list(map(str, actual)),
                    )
                )
        except (KeyError, TypeError, InvalidOperation):
            continue
    moves = []
    for key in sorted(eligible):
        row = rows.get(key)
        if not row or now < board.get("muted", {}).get(key, 0):
            continue
        try:
            v = metric(row, "move_60_bp", now, age)
            if v is not None and abs(v) >= policy["move_bp"]:
                moves.append((-abs(v), key, str(v)))
        except (KeyError, TypeError, InvalidOperation):
            continue
    for _, key, value in sorted(moves)[:5]:
        hits.append(dict(id=None, listing=key, kind="move_60_bp", values=[value]))
    return hits[:20]


def consume(policy, board, hits, now, early):
    board["next_ms"] = now + policy["cooldown_seconds"] * 1000
    board["count"] = board.get("count", 0) + int(early)
    muted = {k: ts for k, ts in board.get("muted", {}).items() if ts > now}
    for hit in hits:
        if hit["id"]:
            board["ideas"][hit["id"]].update(state="triggered", triggered_ms=now)
        else:
            muted[hit["listing"]] = max(board["next_ms"], now + 60000)
    board["muted"] = muted
    board["last"] = dict(at=now, hits=hits, early=early)


def revise(previous, updates, market, now, decision, receipt):
    """Apply a bounded batch atomically. A thesis cannot migrate to a different contract."""
    lookup = {m["listing"]: m for m in market}
    ideas = {
        k: v
        for k, v in previous.items()
        if v["expiry_ms"] > now
        and v["state"] not in ("cancelled", "invalidated", "closed")
    }
    if len(set(i["id"] for i in updates)) != len(updates):
        raise ValueError("Duplicate thesis")
    for u in updates:
        k = u["id"]
        old = ideas.get(k)
        row = lookup.get(u["listing"])
        if (
            not row
            or (old and old["listing"] != u["listing"])
            or (not old and u["state"] != "watching")
        ):
            raise ValueError("Unbound thesis")
        if (u["state"] == "watching") != bool(u["conditions"]):
            raise ValueError("Only active watches require conditions")
        expiry = now + u["ttl_seconds"] * 1000
        for condition in u["conditions"]:
            v = D(condition["threshold"])
            if not v.is_finite() or abs(v) > D("1e18"):
                raise ValueError("Invalid alert")
            if condition["metric"] == "time" and (
                condition["op"] != "gte" or not now < v < expiry
            ):
                raise ValueError("Scheduled review outside lifetime")
        ideas[k] = dict(
            u,
            revision=row["revision"],
            expiry_ms=expiry,
            updated_ms=now,
            decision=decision,
            previous=old["decision"] if old else None,
            receipt=receipt,
        )
    if len(ideas) > 64:
        raise ValueError("Too many theses")
    return ideas
