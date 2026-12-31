"""Operator projection of the immutable decision, execution and review journals."""

from datetime import datetime
from decimal import Decimal as D

from app.services.arm_a_onestep import DAY, OBJECTIVE, RULES, start_ms


def daily(cents, terms=None, now=None, records=(), risks=(), reviews=()):
    report = {
        "objective": OBJECTIVE,
        "rules": RULES,
        "days": [],
        "breaches": [],
        "reviews": [],
        "progress": {},
    }
    if not terms:
        return report
    by_day = {}

    def day(at):
        return by_day.setdefault(
            at // DAY,
            {
                "date_ms": at // DAY * DAY,
                "trades": [],
                "decisions": [],
                "blocked": [],
                "net": "0",
                "credited": "0",
                "qualified": False,
            },
        )

    closed = {}
    for item in reviews:
        job = item["job"]
        if job["phase"] == "close":
            current = item["current"]
            body = current["body"]["report"] if current else {}
            closed[job["decision_id"]] = {
                "state": item["state"],
                "assessment": body.get("assessment"),
                "follow_up": body.get("follow_up"),
            }
    prior = {}
    cutoff = min(now, int(datetime.fromisoformat(terms["end"]).timestamp() * 1000))
    for n in range(start_ms(terms) // DAY, cutoff // DAY + 1):
        day(n * DAY)
    for record in records:
        if record["kind"] == "finish":
            a = record.get("answer")
            if a:
                day(record["observed_ms"])["decisions"].append(
                    dict(
                        time=record["observed_ms"],
                        id=record["event_id"],
                        **{
                            k: a[k]
                            for k in (
                                "action",
                                "listing",
                                "why_now",
                                "strongest_objection",
                                "risk_plan",
                                "allocation_case",
                                "exit_trigger",
                            )
                        },
                    )
                )
            continue
        e = record["execution"]
        at = e["observed_ms"]
        row = day(at)
        x = e["one_step"]
        for rule in sorted(set(x["breaches"]) - set(prior.get("breaches", []))):
            report["breaches"].append(
                {"time": at, "rule": rule, "event": e["event_id"]}
            )
        for flag in ("missing_midnight", "classification_review"):
            if x.get(flag) and not prior.get(flag):
                report["reviews"].append(
                    {"time": at, "rule": flag, "event": e["event_id"]}
                )
        if e.get("gate"):
            row["blocked"].append(
                {"time": at, "reason": e["gate"], "listing": e["listing"]}
            )
        if D(e["fill_quantity"]):
            trade = {
                "time": at,
                "listing": e["listing"],
                "quantity": e["fill_quantity"],
                "price": e["fill_price"],
                "fee": e["fee"],
                "kind": e["kind"],
                "decision": e["decision_id"],
                "opening": x["opening"],
                "event": e["event_id"],
            }
            if e["kind"] == "closed":
                trade.update(
                    net=x["last_net"],
                    gross=x["last_gross"],
                    qualifies=x["last_qualifies"],
                    review=closed.get(x["opening"], {"state": "missing"}),
                )
            row["trades"].append(trade)
        row.update(
            net=x["daily"],
            credited=str(min(D(x["daily"]), D(cents) / 2500)),
            qualified=x["qualified"],
        )
        prior = x
    for risk in risks:
        if risk["status"] == "veto":
            day(risk["observed_ms"])["blocked"].append(
                {
                    "time": risk["observed_ms"],
                    "listing": risk["listing_id"],
                    "reason": ", ".join(risk["reasons"]),
                }
            )
    due = prior.get("last_close", start_ms(terms)) + 30 * DAY
    if cutoff >= due and "inactivity" not in prior.get("breaches", []):
        report["breaches"].append({"time": due, "rule": "inactivity"})
    report.update(
        progress=prior,
        inactivity_ms=due,
        days=[by_day[n] for n in sorted(by_day, reverse=True)],
    )
    return report
