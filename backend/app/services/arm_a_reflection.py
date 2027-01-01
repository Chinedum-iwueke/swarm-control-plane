"""Derive the queue from canonical history. No mutable cursor or trading authority."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.models.arm_a import Approval, DecisionEvent
from app.services.quantitative_receipt import _digest

VERSION = "arm-a-006/v1"


def census(approval, rows, now):
    terms = approval.contract["terms"]
    events = []
    decisions = {}
    reservations = {}
    versions = {}
    reviews = {}
    corrections = {}
    closed = {}
    failures = {}
    openings = {}
    for r in rows:
        kind = r["kind"]
        if kind == "reserve":
            reservations[r["event_id"]] = r["context"]
        elif kind == "finish":
            decisions[r["event_id"]] = r
        elif kind == "execution":
            e = r["execution"]
            k = (e["listing"], e.get("side")) if e.get("book") else None
            if k not in openings and Decimal(e["fill_quantity"]):
                openings[k] = len(events)
            events.append(e)
            if e["kind"] == "closed" and k in openings:
                opening = openings.pop(k)
                first = events[opening]
                closed[first["decision_id"]] = (opening, len(events), r["event_id"])
        elif kind == "assess_failed":
            failures[r["subject"]] = r
        elif kind == "assessment":
            versions[r["subject"]] = r
        elif kind == "assess_review":
            reviews[r["subject"]] = r
        elif kind == "assess_fix":
            corrections[r["subject"]] = r

    def make(phase, parent, start, due, items, baseline=None, **fields):
        subject = _digest([VERSION, approval.digest, phase, parent])
        job = dict(
            schema=VERSION,
            agent_id=str(approval.agent_id),
            mandate=approval.digest,
            subject=subject,
            phase=phase,
            parent=parent,
            start=start,
            due=due,
            events=items,
            baseline=baseline,
            corrections=[
                corrections[e["event_id"]]["body"]
                for e in items
                if e["event_id"] in corrections
            ],
            **fields,
        )
        token = _digest(job)
        last = versions.get(subject)
        current = last if last and last["input_digest"] == token else None
        review = reviews.get(current["event_id"]) if current else None
        failure = failures.get(subject)
        failed = failure and failure["input_digest"] == token and not current
        return {
            "job": job,
            "input_digest": token,
            "previous": last and last["event_id"],
            "current": current,
            "review": review,
            "state": "pending"
            if now < due
            else review["body"]["verdict"]
            if review
            else "quarantined"
            if current
            else "failed"
            if failed
            else "late"
            if now > due + 60000
            else "missing",
        }

    for ident, r in decisions.items():
        a = r["answer"]
        if not a:
            continue
        c = reservations[r["parent_event_id"]]
        snapshot = next(m for m in c["market"] if m["listing"] == a["listing"])
        start = r["cutoff_ms"]
        due = start + a["horizon_ms"]
        fields = {
            "decision_id": ident,
            "episode": r["episode_id"],
            "answer": a,
            "snapshot": snapshot,
            "evidence": r["evidence"],
            "age": terms["max_quote_age_ms"],
        }
        items = []
        baseline = None
        if (terms.get("experiment") or {}).get("positions"):
            fields["portfolio_leg"] = a["listing"] + "/" + a["opportunity"]
        opening = next(
            (i for i in openings.values() if events[i]["decision_id"] == ident), None
        )
        if ident in closed:
            lo, hi, parent = closed[ident]
            items = events[lo:hi]
            baseline = events[lo - 1] if lo else None
            yield make(
                "close",
                parent,
                start,
                items[-1]["observed_ms"],
                items,
                baseline,
                **fields,
            )
        elif opening is not None and events[opening]["decision_id"] == ident:
            items = [e for e in events[opening:] if e["observed_ms"] <= due]
            baseline = events[opening - 1] if opening else None
        disposition = [
            e["kind"]
            for e in events
            if e["decision_id"] == ident and e["observed_ms"] <= due
        ]
        horizon = make(
            "horizon",
            ident,
            start,
            due,
            items,
            baseline if items else None,
            disposition=disposition,
            **fields,
        )
        # Storage-only routing metadata, excluded from the job digest.
        if opening is not None:
            horizon["tracking"] = True
        yield horizon
    zone = ZoneInfo(terms["reporting_timezone"])
    day = datetime.fromisoformat(terms["start"].replace("Z", "+00:00")).astimezone(zone)
    end = datetime.fromisoformat(terms["end"].replace("Z", "+00:00")).astimezone(zone)
    while day < end and day.timestamp() * 1000 <= now:
        following = min(
            end,
            day.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1),
        )
        start, due = int(day.timestamp() * 1000), int(following.timestamp() * 1000)
        counts = Counter(
            (r["answer"] or {}).get("action", r["status"])
            for r in decisions.values()
            # Early journals recorded only the worker observation timestamp.
            if start
            <= (r["finished_ms"] if "finished_ms" in r else r["observed_ms"])
            < due
        )
        yield make(
            "daily",
            day.date().isoformat(),
            start,
            due,
            [e for e in events if e["observed_ms"] < due],
            counts=dict(counts),
        )
        day = following


def queue(db, approval, now):
    records = db.scalars(
        select(DecisionEvent.record)
        .where(
            DecisionEvent.agent_id == approval.agent_id,
            DecisionEvent.record["mandate"].as_string() == approval.digest,
        )
        .order_by(DecisionEvent.sequence)
    )
    return list(census(approval, records, now))


def summary(db, now):
    states = Counter()
    last = None
    unresolved = 0
    pending_horizons = 0
    latest = None
    for approval in db.scalars(select(Approval)):
        for item in queue(db, approval, now):
            if item["state"] == "pending" and item["job"]["phase"] == "horizon":
                pending_horizons += 1
            states[item["state"]] += 1
            r = item["current"]
            if r:
                unresolved += len(r["body"]["report"]["unresolved"])
                if not last or (r["observed_ms"], r["sequence"]) > (
                    last["observed_ms"],
                    last["sequence"],
                ):
                    last = r
                    report = r["body"]["report"]
                    latest = {
                        "phase": r["phase"],
                        "assessment": report["assessment"],
                        "observed_ms": r["observed_ms"],
                        "episode": r["episode_id"],
                        "decision": r["decision_id"],
                        "version": r["sequence"],
                        "review": item["state"],
                        "forecast": item["job"].get("answer", {}).get("forecast"),
                        "net": report["net_usdt"],
                        "claims": dict(
                            Counter(c["status"] for c in report.get("claims", []))
                        ),
                        "anomalies": report["anomalies"],
                        "follow_up": report["follow_up"],
                        "path": [x["mid"] for x in report.get("price_path", [])][-8:],
                    }
    return {
        "states": dict(states),
        "unresolved": unresolved,
        "pending_horizons": pending_horizons,
        "latest": latest,
    }


def recurring(items):
    groups = defaultdict(dict)
    for item in items:
        r = item["current"]
        if not r or item["state"] == "dispute" or not r["episode_id"]:
            continue
        report = r["body"]["report"]
        for anomaly in report["anomalies"]:
            groups[anomaly][r["episode_id"]] = {
                "episode": r["episode_id"],
                "assessment": r["event_id"],
                "decision": r["decision_id"],
                "mandate": r["mandate"],
                "net": report["net_usdt"],
                "alternative": report["alternative"],
                "failed_claims": [
                    c for c in report["claims"] if c["status"] == "contradicted"
                ],
                "follow_up": report["follow_up"],
            }
    return [
        {
            "destination": "RQ-008",
            "anomaly": k,
            "cases": list(v.values()),
            "authority": "observation",
        }
        for k, v in groups.items()
        if len(v) >= 2
    ]
