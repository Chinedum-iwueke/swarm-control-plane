"""Operator activity from canonical records. Never infer launches from budget."""

from collections import Counter, defaultdict
from math import ceil

from sqlalchemy import select

from app.models.arm_a import AttentionLog, DecisionEvent


def activity(db, agent, mandate):
    # Do not load full contexts, credentials, prompts or raw frames on dashboard polls.
    r = DecisionEvent.record
    fields = (
        "event_id",
        "observation_ms",
        "observed_ms",
        "finished_ms",
        "cutoff_ms",
        "starts",
        "status",
        "reason",
        "review_status",
        "stage",
        "http_status",
        "times",
        "decision_id",
        "conditions",
    )
    query = (
        select(
            DecisionEvent.kind.label("kind"),
            *(r[k].label(k) for k in fields),
            r["answer"]["action"].label("action"),
            r["execution"]["kind"].label("execution"),
            r["execution"]["gate"].label("gate"),
            r["execution"]["halt"].label("halt"),
            r["execution"]["last_quote_ms"].label("quote"),
        )
        .where(
            DecisionEvent.agent_id == agent,
            r["mandate"].as_string() == mandate,
            DecisionEvent.kind.in_(("reserve", "finish", "attempt", "execution")),
        )
        .order_by(DecisionEvent.sequence)
    )
    scans = select(AttentionLog.event["scan"], AttentionLog.event["status"]).where(
        AttentionLog.agent_id == agent, AttentionLog.mandate == mandate
    )
    return summarize(db.execute(query).mappings(), db.execute(scans))


def summarize(rows, scans):
    counts = dict.fromkeys(
        (
            "scans",
            "wakes",
            "reservations",
            "finishes",
            "valid",
            "abstentions",
            "proposals",
            "entries",
            "challenges",
            "launches",
            "critics",
            "revisions",
            "unknown_usage",
            "attempts",
            "grant_requests",
            "grants",
            "grant_denials",
            "fills",
            "closes",
            "vetoes",
            "missing_traces",
            "unconfirmed_submissions",
            "unfinished",
        ),
        0,
    )
    for scan, status in scans:
        counts["scans"] += scan is True
        counts["wakes"] += status == "review"
    samples = defaultdict(list)
    rejection = Counter()
    outcomes = Counter()
    decisions, submissions, observed, attempts, filled = {}, set(), set(), set(), set()
    traces = {}
    last = None
    failures = 0

    def interval(name, start, stop):
        if start is not None and stop is not None and stop >= start:
            samples[name].append(stop - start)

    for row in rows:
        kind = row["kind"]
        at = row["observed_ms"]
        if kind == "reserve":
            counts["reservations"] += 1
            interval("observation_to_reserve", row["observation_ms"], at)
        elif kind == "finish":
            counts["finishes"] += 1
            outcomes[row["reason"] or row["status"]] += 1
            counts["challenges"] += row["review_status"] == "completed"
            starts = row["starts"]
            if starts is None:
                counts["unknown_usage"] += 1
            else:
                counts["launches"] += len(starts)
                counts["critics"] += sum(k.startswith("critic") for k in starts)
                counts["revisions"] += "revision" in starts
                interval("provider", starts.get("decision"), at)
            interval("reasoning", row["cutoff_ms"], at)
            interval("finish_sync", at, row["finished_ms"])
            if row["status"] == "journaled":
                counts["valid"] += 1
                counts["abstentions"] += row["action"] == "abstain"
                if row["action"] in ("enter", "resize", "exit"):
                    decisions[row["event_id"]] = row["finished_ms"]
                    counts["entries"] += row["action"] == "enter"
        elif kind == "attempt":
            key = row["decision_id"]
            attempts.add(key)
            traces[key] = row
            t = row["times"] | {"terminal": at}
            counts["grant_requests"] += "requested" in t
            counts["grants"] += "granted" in t
            counts["grant_denials"] += row["stage"] == "grant" and row[
                "http_status"
            ] in (403, 409, 422)
            if "submitted" in t:
                submissions.add(key)
            for name, start, stop in (
                ("revalidation", "refresh", "validated"),
                (
                    "grant_wait",
                    "requested",
                    "granted" if "granted" in t else "terminal",
                ),
                ("quote_age", "quote", "validated"),
                ("recheck", "granted", "checked"),
                ("risk", "checked", "risk"),
                ("submit", "risk", "submitted"),
                ("submission_quote_age", "quote", "submitted"),
            ):
                interval(name, t.get(start), t.get(stop))
            interval("decision_to_result", decisions.get(key), at)
            reason = row["reason"]
            if reason != "working":
                rejection[reason] += 1
            failures = (
                failures + 1
                if reason
                in (
                    "transport_error",
                    "transport_timeout",
                    "http_error",
                    "storage_error",
                    "internal_error",
                    "not_ready",
                    "quote_timeout",
                    "observer_unavailable",
                )
                else 0
            )
            last = {
                k: row[k] for k in ("stage", "reason", "http_status", "observed_ms")
            }
        elif kind == "execution":
            key = row["decision_id"]
            observed.add(key)
            event = row["execution"]
            counts["vetoes"] += event == "veto"
            if row["gate"] or event == "halt":
                rejection[row["gate"] or row["halt"]] += 1
            if event in ("partial", "filled", "closed"):
                counts["fills"] += 1
                counts["closes"] += event == "closed"
                interval("fill_quote_age", row["quote"], at)
                if key not in filled:
                    interval("decision_to_first_fill", decisions.get(key), at)
                    filled.add(key)
    counts.update(
        proposals=len(decisions),
        attempts=len(attempts),
        missing_traces=len(decisions.keys() - attempts),
        unconfirmed_submissions=len(submissions - observed),
        unfinished=counts["reservations"] - counts["finishes"],
    )
    latency = {}
    for name, values in samples.items():
        values.sort()
        latency[name] = {
            "n": len(values),
            "p50": values[ceil(0.5 * len(values)) - 1],
            "p95": values[ceil(0.95 * len(values)) - 1],
        }
    return {
        "counts": counts,
        "rejections": dict(rejection),
        "outcomes": dict(outcomes),
        "last": last,
        "consecutive_failures": failures,
        "latency_ms": latency,
        "regimes": execution_buckets(decisions, traces, filled),
    }


def execution_buckets(decisions, traces, filled):
    """One sample per actionable decision. Include diagnostic and trace gaps."""
    bins = defaultdict(list)
    for key, at in decisions.items():
        row = traces.get(key, {})
        m = row.get("conditions") or {}
        depth = m.get("depth_cents")
        vol = m.get("sigma_millibp")
        liquidity = (
            "unknown depth"
            if depth is None
            else "depth < 1k USDT"
            if depth < 100000
            else "depth ≥ 1k USDT"
        )
        volatility = (
            "unknown volatility"
            if vol is None
            else "5m σ < 10bp"
            if vol < 10000
            else "5m σ ≥ 10bp"
        )
        bins[liquidity + " · " + volatility].append(
            (
                key in filled,
                row.get("reason", "missing_trace"),
                m.get("drift_millibp"),
                row["observed_ms"] - at if row else None,
            )
        )

    def distribution(col):
        a = sorted(x for x in col if x is not None)
        return (
            dict(n=len(a), p50=a[(len(a) - 1) // 2], p95=a[ceil(0.95 * len(a)) - 1])
            if a
            else None
        )

    return [
        dict(
            regime=label,
            proposals=len(items),
            filled=sum(v[0] for v in items),
            outcomes=dict(Counter(v[1] for v in items)),
            drift_millibp=distribution(v[2] for v in items),
            result_ms=distribution(v[3] for v in items),
        )
        for label, items in sorted(bins.items())
    ]
