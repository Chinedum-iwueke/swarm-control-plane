"""Six-book matched experiment. Freeze assignments before the clock starts."""

from decimal import Decimal as D
from fastapi import HTTPException
from sqlalchemy import select
from app.models.arm_a import ComparisonEvent, DecisionEvent, Standby
from app.schemas.arm_a import Mandate
from app.services.arm_a_attention import current
from app.services.quantitative_receipt import _digest

DAY = 86400000
ROLES = (
    "generalist",
    "generalist",
    "architect",
    "architect",
    "self_managed",
    "hyro_one_step",
)
METRICS = (
    "net_return_bp",
    "peak_drawdown_bp",
    "fees",
    "funding",
    "abstentions",
    "cash",
    "breaches",
    "downtime_ms",
    "missing_windows",
    "shared_receipts",
    "calls",
)


def check(ok, reason):
    if not ok:
        raise HTTPException(409, reason)


def protocol(books, cash=None):
    active = set(range(1, 7)) - ({3, 4} if cash else set())
    check(set(books) == active, "Six distinct assignments required")
    common = None
    portfolios = set()
    agents = set()
    entries = {}
    for slot in sorted(active):
        m = books[slot]
        exp = m.terms.experiment
        t = m.terms
        check(
            m.registration.slot == slot
            and exp
            and exp.cohort == ROLES[slot - 1]
            and bool(exp.challenge) == (slot in (2, 4)),
            "Incorrect role or challenge assignment",
        )
        check(
            exp.paced
            and exp.campaign
            and exp.positions
            and exp.timing
            and exp.observation
            and t.reporting_timezone == "UTC",
            "Explicit matched clock, observation, portfolio and pacing required",
        )
        check(
            m.agent_id not in agents and t.paper_risk.portfolio not in portfolios,
            "Shared account",
        )
        agents.add(m.agent_id)
        portfolios.add(t.paper_risk.portfolio)
        start, end = [int(x.timestamp() * 1000) for x in (t.start, t.end)]
        check(
            end - start == 30 * DAY and t.start.microsecond == t.end.microsecond == 0,
            "Exactly 30 UTC days required",
        )
        match = dict(
            campaign=exp.campaign,
            start=start,
            end=end,
            model=t.model_version,
            commit=exp.source_commit,
            universe=list(t.bybit_linear_perpetual),
            environment=t.paper_risk.environment,
            max_calls=t.max_calls,
            max_cost_cents=t.max_cost_usd_cents,
            review=t.review_seconds,
            scan=exp.flat_scan_seconds,
            age=t.max_quote_age_ms,
            timing=exp.timing.model_dump(),
            latency=exp.latency_ms,
            impact=exp.impact_bps,
            observation=exp.observation.model_dump(),
        )
        check(
            common is None or common == match,
            "Unequal window, evidence, budget, timing or model",
        )
        common = match
        entries[str(slot)] = dict(
            agent=str(m.agent_id),
            mandate=m.digest(),
            capital_cents=m.registration.virtual_usdt_cents,
            role=exp.cohort,
            review=exp.challenge.model_dump(mode="json") if exp.challenge else None,
            allocation_bp=exp.policy.allocation_bps if exp.policy else None,
            continuation=m.continuation.model_dump() if m.continuation else None,
        )
    for left, right in [(1, 2)] + ([] if cash else [(3, 4)]):

        def controls(m):
            params = m.terms.model_dump(mode="json")
            for key in ("portfolio", "candidate", "exam"):
                params["paper_risk"].pop(key)
            exp = params["experiment"]
            exp.pop("challenge")
            exp.pop("competency_revision", None)
            if exp["policy"]:
                for k in ("architect_signature", "reviewer_signature"):
                    exp["policy"].pop(k)
            return params, m.registration.virtual_usdt_cents

        check(
            controls(books[left]) == controls(books[right]),
            "Unmatched pair constraints",
        )
    if cash:
        for slot in (3, 4):
            entries[str(slot)] = cash[str(slot)]
    return dict(
        version="arm-a-008d/v1",
        common=common,
        slots=entries,
        metrics=list(METRICS),
        pairing="exact receipt and UTC scan interval, separate missing and unavailable",
        order_rights=False,
        automatic_promotion=False,
    )


def prepare(db, cash_ref=None):
    from app.api.routes import arm_risk, arm_a

    rows = {r.slot: r for r in db.scalars(select(Standby))}
    check(set(rows) == set(range(1, 7)), "Register all six slots first")
    books = {}
    for slot, row in rows.items():
        head = current(db, row.id)
        if cash_ref and slot in (3, 4):
            check(
                not head
                or Mandate.model_validate(head.contract).terms.end <= arm_a.now_utc(),
                "Architect book already reserved",
            )
            continue
        check(head, "Missing confirmed mandate for slot " + str(slot))
        m = Mandate.model_validate(head.contract)
        check(
            m.digest() == head.digest
            and m.agent_id == row.id
            and m.registration.virtual_usdt_cents == row.virtual_usdt_cents,
            "Account lineage mismatch",
        )
        arm_a.admission(m)
        books[slot] = m
    cash = None
    if cash_ref:
        event = arm_risk.load(db, cash_ref, "proposal")
        auth, _ = arm_risk.ancestry(db, event)
        h = auth.record
        t = books[1].terms
        check(
            arm_risk.head(db, event.stream).digest == cash_ref
            and event.record["report"]["status"] == "abstain"
            and event.record["choice"]["allocation_bps"] == 0
            and set(h["agents"]) == {str(rows[k].id) for k in (3, 4)}
            and h["commit"] == t.experiment.source_commit
            and h["environment"] == t.paper_risk.environment
            and set(h["products"]) == set(t.bybit_linear_perpetual)
            and h["start_ms"] == int(t.start.timestamp() * 1000)
            and h["end_ms"] == int(t.end.timestamp() * 1000),
            "Require matching signed zero allocation",
        )
        cash = {
            str(k): dict(
                agent=str(rows[k].id),
                role="architect_cash",
                mandate=None,
                allocation_bp=0,
                evidence=cash_ref,
                capital_cents=rows[k].virtual_usdt_cents,
            )
            for k in (3, 4)
        }
    return protocol(books, cash)


def registered(db, ref):
    row = db.get(ComparisonEvent, ref)
    check(
        row
        and row.kind == "fleet30"
        and _digest(row.record) == ref
        and row.observed_ms < row.record["common"]["start"],
        "Unregistered campaign",
    )
    return row.record


def eligibility(db, commands, ref, at):
    p = registered(db, ref)
    check(
        p == prepare(db, p["slots"]["3"].get("evidence")), "Campaign mandates changed"
    )
    check(
        {v["mandate"] for v in p["slots"].values() if v["mandate"]} == set(commands),
        "Activate all assigned books together",
    )
    check(p["common"]["start"] <= at < p["common"]["end"], "Outside matched window")
    return p


def report(db, plan, roster, at):
    from app.services.arm_a_lineage import last_execution
    from app.models.arm_a import Approval

    rows = {r["slot"]: r for r in roster}
    common = plan["common"]
    width = common["scan"] * 1000
    elapsed = max(0, min(common["end"], at) - common["start"])
    complete = elapsed // width
    shared = None
    output = []
    for slot, spec in sorted(plan["slots"].items()):
        row = rows.get(int(slot), {})
        ref = spec["mandate"]
        if not ref:
            output.append(
                dict(slot=slot, cash=True, net_return_bp="0", calls=0, allocation_bp=0)
            )
            continue
        if row.get("mandate") != ref:
            output.append(dict(slot=slot, status="superseded"))
            shared = set()
            continue
        events = select(DecisionEvent.record).where(
            DecisionEvent.kind == "reserve",
            DecisionEvent.record["mandate"].as_string() == ref,
        )
        selected = set()
        for t, frame in db.execute(
            events.with_only_columns(
                DecisionEvent.record["context"]["cutoff_ms"].as_integer(),
                DecisionEvent.record["context"]["snapshot"].as_string(),
            )
        ):
            window = (t - common["start"]) // width
            if 0 <= window < complete:
                selected.add((window, frame))
        shared = selected if shared is None else shared & selected
        base = D(spec["capital_cents"]) / 100
        start_net = start_fees = start_funding = D(0)
        if spec["continuation"] and spec["continuation"]["sequence"]:
            anchor = db.scalar(
                select(DecisionEvent).where(
                    DecisionEvent.kind == "execution",
                    DecisionEvent.source_id == spec["continuation"]["event"],
                )
            )
            check(
                anchor and str(anchor.agent_id) == spec["agent"],
                "Missing renewal anchor",
            )
            prior = anchor.record["execution"]
            start_net, start_fees, start_funding = (
                D(prior[k]) for k in ("net", "fees", "funding")
            )
        initial = peak = base + start_net
        check(initial > 0, "Nonpositive starting balance")
        worst = D(0)
        refrow = db.get(Approval, ref)
        for equity in db.scalars(
            select(DecisionEvent.record["execution"]["book"]["equity"].as_string())
            .where(
                DecisionEvent.agent_id == refrow.agent_id,
                DecisionEvent.kind == "execution",
                DecisionEvent.record["mandate"].as_string() == ref,
            )
            .order_by(DecisionEvent.sequence)
        ):
            value = D(equity)
            peak = max(peak, value)
            worst = max(worst, (peak - value) * 10000 / peak)
        state = (
            last_execution(
                db, refrow.agent_id, refrow.contract["terms"]["paper_risk"]["portfolio"]
            )
            or {}
        )
        mark = D(
            (state.get("book") or {}).get("equity", base + D(state.get("net", "0")))
        )
        counts = row["activity"]["counts"]
        output.append(
            dict(
                slot=slot,
                cash=False,
                status=row["state"],
                calls=row["calls"],
                starting_equity=str(initial),
                net_return_bp=str((mark - initial) * 10000 / initial),
                peak_drawdown_bp=str(worst),
                fees=str(D(state.get("fees", "0")) - start_fees),
                funding=str(D(state.get("funding", "0")) - start_funding),
                abstentions=counts["abstentions"],
                fills=counts["fills"],
                breaches=len(row.get("one_step", {}).get("breaches", [])),
                downtime_ms=(row.get("continuity") or {}).get("unavailable_ms"),
                missing_windows=complete - len({i for i, _ in selected}),
            )
        )
    return dict(
        slots=output,
        elapsed_windows=complete,
        shared_receipts=len(shared or ()),
        matched_windows=len({i for i, _ in shared or ()}),
        order_rights=False,
    )
