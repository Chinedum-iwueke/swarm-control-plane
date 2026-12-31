"""One immutable portfolio stream per approved review. No shared agent workspaces."""

from copy import deepcopy
from decimal import ROUND_CEILING
from decimal import Decimal as D

from sqlalchemy import select

from app.api.routes import arm_risk as registry
from app.api.routes.arm_risk import Event, check, now
from app.schemas.arm_a import Digest
from app.services.quantitative_receipt import _digest

DAY = 86400000


def stream(ref):
    return _digest(["arm-risk-pool/v1", ref])


def locked(db, ref):
    # Serialize all members on their common review, even before the first claim.
    db.scalar(select(Event).where(Event.digest == ref).with_for_update())
    review = registry.load(db, ref, "review")
    # A superseding window must never strand a late protective close.
    final = db.scalar(
        select(Event).where(
            Event.stream == review.stream, Event.sequence == review.sequence + 1
        )
    )
    check(
        final and final.kind == "approved" and final.parent == ref,
        "Missing approved pool",
    )
    record = registry.load(db, final.digest).record
    pool = record["policy"].get("pool")
    check(pool and record["contract"] == "paper", "Shared paper policy required")
    authority = registry.load(db, record["authority"], "authority").record
    prior = registry.head(db, stream(ref))
    state = (
        deepcopy(registry.load(db, prior.digest, "portfolio").record)
        if prior
        else {
            "review": ref,
            "members": {},
            "factor": 10000,
            "day": -1,
            "until": 0,
            "at": 0,
            "gross_cents": 0,
            "loss_cents": 0,
            "order_rights": False,
        }
    )
    return pool, authority, prior, state


def store(db, kind, key, prior, record):
    parent = prior.digest if prior else "root"
    ref = registry.identity(kind, parent, record)
    db.add(
        Event(
            stream=key,
            kind=kind,
            parent=parent,
            digest=ref,
            sequence=prior.sequence + 1 if prior else 1,
            observed_ms=now(),
            record=record,
            signature=registry.arm_a.signature(
                "ARM_RISK_REGISTRY_KEY_FILE", registry.VERSION + ":" + ref
            ),
        )
    )
    db.flush()
    return ref


def totals(state):
    for field in ("gross_cents", "loss_cents", "drawdown_cents"):
        state[field] = sum(x[field] for x in state["members"].values())


def reassess(state, pool, authority, at, shock=None):
    check(at >= state["at"], "Portfolio clock regression")
    old = state["factor"]
    trigger = "daily" if at // DAY != state["day"] else "monitor"
    totals(state)
    draw = state["drawdown_cents"]
    if at >= authority["end_ms"]:
        trigger = "expired"
        state["factor"] = 0
    elif shock or draw >= pool["suspend_cents"]:
        trigger = shock or "drawdown_stop"
        state["factor"] = 0
    elif draw >= pool["tighten_cents"] and old > pool["tightened_bps"]:
        state["factor"] = pool["tightened_bps"]
        trigger = "drawdown"
    if state["factor"] < old:
        state["until"] = at + pool["cooldown_seconds"] * 1000
    state.update(at=at, day=at // DAY, trigger=trigger, delta=state["factor"] - old)
    if state["delta"] or (
        trigger == "expired"
        and state.get("last_change", {}).get("trigger") != "expired"
    ):
        state["last_change"] = {
            k: state[k] for k in ("trigger", "delta", "at", "until")
        }
    return state["factor"]


def periodic(db, m):
    policy = m.terms.experiment.policy
    if not policy or not policy.pool:
        return {}
    pool, a, prior, state = locked(db, policy.registry)
    at = now()
    if (
        a["start_ms"] <= at
        and (state["at"] < a["end_ms"] or state["factor"])
        and (state["day"] != at // DAY or (at >= a["end_ms"] and state["factor"]))
    ):
        reassess(state, pool, a, at)
        state.update(source="timer")
        store(db, "portfolio", stream(policy.registry), prior, state)
        db.commit()
    return {"pool_factor": state["factor"]}


def update(state, pool, a, e, r, at):
    agent = e["agent_id"]
    limit = pool["sleeves"][agent]
    members = state["members"]
    x = members.setdefault(
        agent,
        dict(
            gross_cents=0,
            loss_cents=0,
            drawdown_cents=0,
            quantity="0",
            remaining="0",
            event="0" * 64,
        ),
    )
    check(e["previous"] == x["event"], "Portfolio journal gap")
    qty, remaining = D(e["quantity"]), D(e["remaining"])
    pnl = D(e["net"])
    open_legs = bool(e.get("book", {}).get("legs"))
    if e.get("book"):
        pnl += D(e["book"]["floating"])
    elif qty and e.get("valuation"):
        pnl += qty * (D(e["valuation"]["mark"]) - D(e["entry"]))
    draw = max(
        0, int(((D(e["peak"]) - pnl) * 100).to_integral_value(rounding=ROUND_CEILING))
    )
    if not qty or e.get("valuation"):
        x["drawdown_cents"] = draw
    shock = (
        e["halt"]
        if e["kind"] == "halt" and e["halt"] not in ("expiry", "holding_limit")
        else None
    )
    factor = reassess(state, pool, a, at, shock)
    if e["kind"] == "working":
        increasing = qty * remaining >= 0
        x["denied"] = False
        if increasing:
            gross = limit["gross_cents"] * factor // 10000
            loss = limit["loss_cents"] * factor // 10000
            # Commit the entire sleeve before the first fill. No credit for
            # opposing directions, unfilled legs or an anticipated close.
            reason = next(
                (
                    name
                    for name, failed in (
                        (
                            "expired",
                            not a["start_ms"] <= at < min(a["end_ms"], e["expires_ms"]),
                        ),
                        ("suspended", not factor),
                        (
                            "sleeve",
                            D(r["metrics"]["gross"]) * 100 > gross
                            or not r.get("sizing")
                            or r["sizing"]["worst_loss_cents"] > loss,
                        ),
                        (
                            "shared_gross",
                            state["gross_cents"] - x["gross_cents"] + gross
                            > pool["gross_cents"] * factor // 10000,
                        ),
                        (
                            "shared_loss",
                            state["loss_cents"]
                            - x["loss_cents"]
                            + loss
                            + state["drawdown_cents"]
                            > pool["loss_cents"] * factor // 10000,
                        ),
                    )
                    if failed
                ),
                None,
            )
            x["denied"] = bool(reason)
            x["binding"] = reason or "reserved"
            if not reason:
                x.update(gross_cents=gross, loss_cents=loss)
        else:
            check(
                x["gross_cents"] and abs(remaining) <= abs(qty),
                "Invalid portfolio reduction",
            )
            x["binding"] = "reduction"
    elif D(e["fill_quantity"]) and abs(qty) > abs(
        qty - D(e["fill_quantity"]) if e.get("book") else D(x["quantity"])
    ):
        check(
            x["gross_cents"] and not x.get("denied"),
            "Fill without portfolio reservation",
        )
    if not open_legs and not qty and not remaining:
        x.update(gross_cents=0, loss_cents=0)
    if e["kind"] == "veto" and not x.get("denied"):
        x["binding"] = "native_veto"
    if not open_legs and not qty and not remaining and e["kind"] != "veto":
        x["binding"] = "released"
    x.update(
        quantity=e["quantity"],
        remaining=e["remaining"],
        event=e["event_id"],
        mandate=e["mandate"],
        intent=e["intent_id"],
    )
    totals(state)
    state["source"] = e["event_id"]
    return x


def execution(db, m, e, r):
    exp = m.terms.experiment
    if not exp or not exp.policy or not exp.policy.pool:
        return {}
    ref = exp.policy.registry
    pool, a, prior, state = locked(db, ref)
    check(
        exp.cohort == "architect"
        and str(m.agent_id) in pool["sleeves"]
        and m.registration.slot < 5,
        "Control excluded",
    )
    x = update(state, pool, a, e, r, now())
    receipt = store(db, "portfolio", stream(ref), prior, state)
    return {
        "portfolio_receipt": receipt,
        "pool_denied": x.get("denied", False),
        "pool_factor": state["factor"],
    }


@registry.router.post("/pool/{review}/restore/{expected}")
def restore(review: Digest, expected: Digest, db: registry.DB):
    pool, a, prior, s = locked(db, review)
    at = now()
    check(
        prior
        and prior.digest == expected
        and s["factor"] < 10000
        and s["until"] <= at < a["end_ms"]
        and s["drawdown_cents"] < pool["tighten_cents"]
        and not s["gross_cents"]
        and all(
            not D(x["remaining"]) and not D(x["quantity"])
            for x in s["members"].values()
        ),
        "Unsafe, early or stale restoration",
    )
    s.update(
        trigger="founder_restore",
        source=expected,
        delta=10000 - s["factor"],
        factor=10000,
        at=at,
        until=0,
        day=at // DAY,
    )
    s["last_change"] = {k: s[k] for k in ("trigger", "delta", "at", "until")}
    ref = store(db, "portfolio", stream(review), prior, s)
    db.commit()
    return {"digest": ref, "order_rights": False}


def projection(db, ref):
    last = registry.head(db, stream(ref))
    if not last:
        return None
    return registry.load(db, last.digest, "portfolio").record | {"digest": last.digest}
