"""Durable per-mandate heartbeat accounting. A lapse never implies authorization."""

from math import ceil


def heartbeat(con, mandate, at, health):
    old = con.execute(
        "SELECT stamp,down,gaps,outage,failures,peak FROM continuity WHERE mandate=?",
        (mandate,),
    ).fetchone()
    last, down, gaps, outage, failures, peak = old or (at, 0, 0, None, 0, 0)
    if old and at <= last:
        return
    if at - last > 4000:
        gaps += 1
        if outage is None:
            outage = last + 4000
    ok = (
        health["watchdog"]
        and health["journal"]
        and health["capacity"]
        and not health["pending"]
        and not health["halt"]
        and not health["fault"]
    )
    if ok and outage is not None:
        down += at - outage
        outage = None
    if not ok and outage is None:
        failures += 1
        outage = at
    con.execute(
        "INSERT OR REPLACE INTO continuity VALUES (?,?,?,?,?,?,?)",
        (mandate, at, down, gaps, outage, failures, max(peak, health["pending"])),
    )


def continuity(con, mandate, now):
    old = con.execute(
        "SELECT stamp,down,gaps,outage,failures,peak FROM continuity WHERE mandate=?",
        (mandate,),
    ).fetchone()
    if not old:
        return None
    last, down, gaps, outage, failures, peak = old
    offline = now > last + 4000
    if offline and outage is None:
        outage = last + 4000
    return dict(
        last=last,
        unavailable_ms=down + (max(0, now - outage) if outage else 0),
        gaps=gaps + int(offline),
        failures=failures,
        peak_pending=peak,
        recovering=outage is not None,
    )


def allowance(m, used, at, call_cost):
    terms = m.terms
    exp = terms.experiment
    start, end = (int(t.timestamp() * 1000) for t in (terms.start, terms.end))
    limit = (
        min(terms.max_calls, terms.max_cost_usd_cents // call_cost)
        if call_cost > 0
        else 0
    )
    cost = 2 + len(exp.challenge.seats or ("critic",)) if exp and exp.challenge else 1
    released = limit
    next_at = None
    if exp and exp.paced:
        # At most one initial review burst. Unused allowance accrues to later scans.
        release = min(limit, cost)
        extra = limit - release
        released = release + extra * max(0, min(end - start, at - start)) // (
            end - start
        )
        if used + cost > released and used + cost <= limit and extra:
            next_at = start + ceil((used + cost - release) * (end - start) / extra)
    return dict(
        used=used,
        limit=limit,
        released=released,
        remaining=max(0, limit - used),
        next_flat_ms=next_at,
        flat_allowed=start <= at < end and used + cost <= released,
        review_allowed=start <= at < end and used < limit,
        unit_cents=call_cost,
    )
