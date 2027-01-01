"""Disposable VM2 execution certification only. No HTTP listener or fleet DB access."""

import base64, gzip, json, os, secrets, time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4


def receive():
    return json.loads(gzip.decompress(base64.b64decode(input())))


def send(value):
    print(json.dumps(value, default=str, separators=(",", ":")), flush=True)


def main():
    if (
        not Path("/.dockerenv").exists()
        or os.getenv("CERTIFICATION_ONLY") != "isolated"
        or set(os.listdir("/sys/class/net")) != {"lo"}
    ):
        raise RuntimeError("Requires disposable network-none container")
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from app.models.arm_a import (
        Approval,
        AttentionLog,
        DecisionEvent,
        MarketFrame,
        Standby,
        RiskEvent,
        RiskPolicyEvent,
    )
    from app.models.quantitative_receipt import QuantitativeProducerReceipt
    from app.schemas.quantitative_receipt import QuantitativeReceiptCreate
    from app.services.quantitative_receipt import register_receipt, _digest
    from app.api.routes import arm_a as api, arm_a_execution as execution
    from app.schemas.arm_a import Registration, Objective
    from app.services.arm_a_experiment import compile_experiment

    engine = create_engine(
        "postgresql+psycopg://postgres@/postgres", connect_args={"host": "/cert-pg"}
    )
    with engine.begin() as con:
        for model in (
            Standby,
            Approval,
            QuantitativeProducerReceipt,
            MarketFrame,
            AttentionLog,
            RiskEvent,
            DecisionEvent,
            RiskPolicyEvent,
        ):
            model.__table__.create(con)
    db = Session(engine, expire_on_commit=False)
    keys = {}
    for role in ("risk", "execution", "experiment", "authority", "signing", "decision"):
        key = secrets.token_hex(32)
        path = Path("/tmp") / role
        with path.open("x") as f:
            f.write(key)
        os.environ["ARM_A_" + role.upper() + "_KEY_FILE"] = str(path)
        keys["feed" if role == "signing" else role] = key
    agent = api.register(
        Registration(slot=1, identity="execution-probe", virtual_usdt_cents=100000), db
    )["agent_id"]
    send(dict(agent=agent, keys=keys))
    data = receive()
    now = api.now_utc()
    t = Objective.model_validate(
        dict(
            objective="Evaluate paper derivatives trades",
            start=now,
            end=now + timedelta(minutes=5),
            reporting_timezone="UTC",
            model="codex",
            model_version="engineering-probe-no-model-v1",
            tools=["snapshot", "own_account", "own_journal"],
            max_hold_seconds=120,
            max_quote_age_ms=5000,
            review_seconds=15,
            max_calls=1,
            max_cost_usd_cents=1,
            bybit_linear_perpetual=["ETHUSDT"],
            expiry="block_entries_monitor_until_reconciled",
            max_exposure_usdt_cents=7500,
            daily_drawdown_usdt_cents=4000,
            total_drawdown_usdt_cents=4000,
            experiment=dict(
                version="arm-a-experiment/v1",
                cohort="generalist",
                source_commit=os.environ["ARM_A_BULLETPROOF_COMMIT"],
                latency_ms=250,
                impact_bps=1,
                protection="reduce_at_touch",
                positions=dict(mode="one_way", max_legs=1),
                competency_revision=data["revision"],
                timing=dict(
                    reasoning_seconds=15,
                    horizon_seconds=60,
                    execution_ms=5000,
                    max_drift_bps=10,
                ),
            ),
            paper_risk=dict(
                version="arm-a-003/v1",
                portfolio=uuid4(),
                candidate="0" * 64,
                rule_version=data["version"],
                environment=data["environment"],
                exam=data["certificate"],
                leverage=1,
                gross_cents=7500,
                net_cents=7500,
                cluster_cents=7500,
                loss_cents=3200,
                buffer_cents=10000,
                gap_bps=500,
                slippage_bps=20,
                divergence_bps=100,
                max_orders=1,
            ),
        )
    )
    policy, terms = compile_experiment(t)
    draft = api.preview(agent, Objective.model_validate(terms), db)
    contract = draft.proposal.model_dump(mode="json")
    # Fixture identity and controlled intent in an empty certification database only.
    # Never call production founder confirmation, model onboarding or fleet launch.
    api.save(
        db,
        Approval(
            digest=draft.digest,
            agent_id=agent,
            parent="root",
            contract=contract,
            approved_at=now,
        ),
    )
    send(
        dict(
            contract=contract,
            policy=policy,
            admission=api.admission(draft.proposal),
            dossier=None,
        )
    )

    def register(frame):
        producer = (
            "arm-a-coverage"
            if frame["receipt"]["milestone"] == "ARM-A-002"
            else "arm-a-risk"
        )
        payload = QuantitativeReceiptCreate.model_validate(
            dict(frame, registered_by=producer)
        )
        ref = register_receipt(db, payload).receipt_digest
        db.commit()
        return ref

    ref = register(receive())
    entry, frame = api.latest_frame(db)
    row = next(r for r in frame.rows if r.listing_id == "bybit:linear:ETHUSDT")
    at = int(time.time() * 1000)
    if not api.fresh(row, t, at) or row.stream != "subscribed":
        raise ValueError("stale decision")
    parent, decision, episode = uuid4(), uuid4(), uuid4()
    context = dict(
        intent_deadline_ms=at + 5000,
        market=[
            dict(listing=row.listing_id, revision=row.revision, view=row.quote.view)
        ],
        account=dict(positions={}),
    )
    answer = dict(
        action="enter",
        opportunity="long",
        listing=row.listing_id,
        target_signed_cents=5000,
        expires_ms=at + 5000,
    )
    for i, (ident, kind, fields) in enumerate(
        [
            (parent, "reserve", dict(context=context)),
            (
                decision,
                "finish",
                dict(
                    parent_event_id=str(parent),
                    finished_ms=at,
                    answer=answer,
                    intent_id=str(uuid4()),
                    status="journaled",
                ),
            ),
        ],
        1,
    ):
        record = dict(
            kind=kind,
            episode_id=str(episode),
            mandate=draft.digest,
            observed_ms=at,
            event_id=str(ident),
            role="engineering_probe",
            evidence=[ref],
            **fields,
        )
        db.add(
            DecisionEvent(
                id=ident,
                agent_id=agent,
                sequence=i,
                kind=kind,
                source_id=str(ident),
                request_digest=_digest(record),
                record=record,
            )
        )
    db.commit()
    send(dict(finished=at, decision=decision))
    register(receive())
    send(api.paper_input(agent, db, decision))
    risk = register(receive())
    send(dict(risk=risk))
    while True:
        pkt = receive()
        if pkt.get("replay"):
            rows = list(
                db.scalars(
                    select(DecisionEvent)
                    .where(DecisionEvent.kind == "execution")
                    .order_by(DecisionEvent.sequence)
                )
            )
            journal = [r.record["execution"] for r in rows]
            send(dict(journal=journal, digest=_digest(journal)))
            return
        if pkt.get("frame"):
            register(pkt["frame"])
        body = execution.Packet.model_validate(pkt["packet"])
        ack = execution.execution(agent, body, db)
        if execution.execution(agent, body, db) != ack:
            raise ValueError("duplicate mismatch")
        send(ack)


if __name__ == "__main__":
    main()
