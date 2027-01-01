from types import SimpleNamespace as NS
import pytest
from app.schemas.arm_a_coverage import Frame
from app.api.routes import arm_a_console as console
from app.services.arm_a_attention import project


def test_surveillance_replay_and_no_future_history(monkeypatch, tmp_path):
    pytest.importorskip("bt.institutional.arm_a_history")
    from bt.institutional.arm_a_history import History
    from bt.institutional.arm_a import Coverage
    from bt.institutional.arm_a_surveillance import universe

    now = 1900000000000
    k = "bybit:linear:BTCUSDT"
    c = Coverage(lambda: now)
    c.health = dict.fromkeys(c.health, "ok")
    c.last_scan = dict.fromkeys(c.health, now)
    c.rows[k] = dict(
        venue_id="bybit",
        listing_id=k,
        instrument_id=k,
        category="linear",
        symbol="BTCUSDT",
        product="linear_usdt_perpetual",
        revision="a" * 64,
        status="Trading",
        available_at=now,
        observed_at=now,
        stream="off",
        event=None,
        quote=None,
        bars=[],
    )
    c.subscribe(universe(c))
    h = History(":memory:")
    for i in range(12):
        now += 1000
        c.stream(
            dict(
                topic="tickers.BTCUSDT",
                type="snapshot",
                ts=now,
                cs=i + 1,
                data=dict(
                    symbol="BTCUSDT",
                    bid1Price="100",
                    ask1Price="101",
                    bid1Size="3",
                    ask1Size="2",
                    markPrice="100",
                    indexPrice="100",
                    lastPrice="100",
                    fundingRate="0.0001",
                ),
            )
        )
        h.record(c)
    h.close()
    data = c.snapshot()
    frame = Frame.model_validate(data)
    observation = project(frame.rows[0], "all")["surveillance"]
    assert observation["windows"]["10"]["state"] == "ok"
    assert observation["windows"]["30"]["state"] == "incomplete"
    monkeypatch.setattr(
        console.arm_a, "latest_frame", lambda db: (NS(digest="b" * 64), frame)
    )
    summary = console.surveillance(None)
    assert summary["fresh"] == summary["supported"] == summary["subscribed"] == 1
    assert not summary["order_rights"]
    from pathlib import Path
    from fastapi import HTTPException

    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[2] / "worker/scripts")
    )
    from arm_a_display import packet
    from bt.institutional.arm_a import coverage_receipt

    service = console.pilot
    key = b"a" * 64
    (tmp_path / "key").write_bytes(key)
    monkeypatch.setenv("ARM_A_SIGNING_KEY_FILE", str(tmp_path / "key"))
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "pilot"))
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", "a" * 40)
    monkeypatch.setattr(service, "millis", lambda: now)
    frame_packet = coverage_receipt(c, "a" * 40, key)
    signed = packet(frame_packet, key)
    signature = signed["headers"]["X-Arm-Signature"]
    assert not service.observation(signed["content"], signature)["order_rights"]
    assert console.surveillance(None)["display_only"]
    with pytest.raises(HTTPException):
        service.observation(signed["content"], "bad")
    now += 16000
    with pytest.raises(HTTPException):
        service.observation(signed["content"], signature)
    data["rows"][0]["research"]["windows"]["10"]["from_ms"] = now
    with pytest.raises(ValueError, match="baseline"):
        Frame.model_validate(data)


def test_watch_isolation_and_idempotent_triggers():
    from app.services.arm_a_triggers import triggers, consume, revise
    from app.schemas.arm_a_decision import Idea
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    assert (root / "backend/app/services/arm_a_triggers.py").read_bytes() == (
        root / "worker/scripts/arm_a_triggers.py"
    ).read_bytes()
    name = "bybit:linear:BTCUSDT"
    now = 2000000000000
    policy = dict(move_bp=100, cooldown_seconds=30, extra_wakes=1)
    idea = Idea(
        id="retest",
        listing=name,
        kind="invalidation",
        state="watching",
        thesis="A failing market could cause a loss",
        reassessment="Reassess the support level on a break",
        ttl_seconds=300,
        conditions=[
            dict(metric="bid", op="lte", threshold="100"),
            dict(metric="time", op="gte", threshold=str(now + 500)),
        ],
    ).model_dump()
    market = [dict(listing=name, revision="a")]
    board = {"ideas": revise({}, [idea], market, now, "one", "root")}
    rows = {
        name: dict(
            revision="a",
            stream="subscribed",
            state="fresh",
            quote=dict(view={"bid": "99"}, exchange_time=now),
        )
    }

    def evaluate(at, scope=(name,)):
        return triggers(policy, board, rows, scope, at, 5000)

    assert (
        not evaluate(now) and not evaluate(now + 500, ()) and not evaluate(now + 6000)
    )
    hits = evaluate(now + 500)
    assert hits[0]["id"] == "retest"
    consume(policy, board, hits, now + 500, True)
    assert board["ideas"]["retest"]["state"] == "triggered"
    assert not evaluate(now + 501)
    with pytest.raises(ValueError):
        revise({}, [idea, idea], market, now, "two", "root")
    revised = revise(
        board["ideas"],
        [dict(idea, state="cancelled", conditions=[])],
        market,
        now,
        "two",
        "later",
    )
    assert revised["retest"]["previous"] == "one"
    assert not revise(revised, [], market, now + 1, "three", "later")


def test_early_move_coalesces_and_never_bypasses_eligibility():
    from app.schemas.arm_a_coverage import Watch, Decision
    from app.schemas.arm_a import ObservationPolicy
    from app.services.arm_a_attention import advance
    from datetime import datetime, UTC

    now = 2000000000000
    keys = ["bybit:linear:T%dUSDT" % i for i in range(30)]

    def row(k):
        q = NS(exchange_time=now, sequence=3, view={"bid": "1"})

        def dump(mode):
            return dict(
                stream="subscribed",
                state="fresh",
                quote=dict(exchange_time=now, receive_time=now, view=q.view),
                research=dict(
                    at=now,
                    windows={
                        "60": dict(
                            state="ok", change_bp=["200" if k == keys[-1] else "0"]
                        )
                    },
                ),
            )

        return NS(
            listing_id=k,
            stream="subscribed",
            state="fresh",
            revision="r",
            quote=q,
            bars=[],
            model_dump=dump,
        )

    frame = NS(
        rows=[row(k) for k in keys],
        as_of=now,
        discovery=NS(stamp=now, groups={}, eligible=keys),
    )
    policy = ObservationPolicy(move_bp=100, cooldown_seconds=30, extra_wakes=2)
    terms = NS(
        start=datetime.fromtimestamp(now / 1000 - 400, UTC),
        end=datetime.fromtimestamp(now / 1000 + 5000, UTC),
        listings=keys,
        max_quote_age_ms=5000,
        max_calls=10,
        review_seconds=15,
        max_hold_seconds=900,
        tools=["snapshot"],
        experiment=NS(
            timing=NS(horizon_seconds=900, reasoning_seconds=60),
            observation=policy,
            flat_scan_seconds=180,
        ),
    )
    mandate = NS(terms=terms, digest=lambda: "a" * 64)
    before = dict(cursor=0, active=None, last_scan=now - 20000, calls=1, seen={})

    def step(names):
        watch = Watch(
            positions=(), mandate="a" * 64, horizon_ms=900000, eligible_listings=names
        )
        return advance(mandate, frame, "b" * 64, watch, before, now)

    assert step(keys[:-1])[1]["status"] == "idle"
    state, event = step(keys)
    assert event["status"] == "review" and event["seen"][0]["listing"] == keys[-1]
    assert state["board"]["count"] == 1 and state["last_scan"] == before["last_scan"]
    before, _ = advance(
        mandate, frame, "b" * 64, Decision(wake=event["wake"]), state, now + 1
    )
    assert step(keys)[1]["status"] == "idle"
