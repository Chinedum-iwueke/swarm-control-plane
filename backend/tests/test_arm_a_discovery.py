"""Offline tests of routing using synthetic point-in-time data and optional signed captures."""

from datetime import datetime, timezone
from types import SimpleNamespace as NS

from app.schemas.arm_a_coverage import Decision, Watch
from app.services.arm_a_attention import advance


def window(frame, keys, slot, positions=(), wanted=None, eligible=None):
    now = frame.as_of
    terms = NS(
        listings=keys,
        start=datetime.fromtimestamp((now - 1000) / 1000, timezone.utc),
        end=datetime.fromtimestamp((now + 3600000) / 1000, timezone.utc),
        max_quote_age_ms=5000,
        max_hold_seconds=10800,
        tools=["snapshot"],
        max_calls=180,
        review_seconds=15,
        experiment=NS(
            flat_scan_seconds=180, timing=NS(horizon_seconds=900, reasoning_seconds=90)
        ),
    )
    mandate = NS(terms=terms, digest=lambda: str(slot) * 64)
    watch = Watch(
        mandate=mandate.digest(),
        eligible_listings=eligible,
        positions=positions,
        horizon_ms=900000,
        view="all",
    )
    initial = dict(
        calls=0, cursor=0, active=None, seen={}, last_scan=None, investigate=wanted
    )
    state, event = advance(mandate, frame, "a" * 64, watch, initial, now)
    if event["status"] == "review":
        _, done = advance(
            mandate, frame, "a" * 64, Decision(wake=event["wake"]), state, now + 1000
        )
        assert done["status"] == "reviewed"
    return event


def test_five_slots_bound_attention_and_position_priority():
    keys = [f"bybit:linear:T{i}USDT" for i in range(110)]
    quote = NS(exchange_time=99990, view={"bid": "1", "ask": "2"}, sequence=1)
    rows = [
        NS(
            listing_id=k,
            stream="subscribed" if i < 100 else "off",
            bars=[],
            quote=quote,
            state="fresh",
            revision="1",
            reason="fresh",
        )
        for i, k in enumerate(keys)
    ]
    frame = NS(
        as_of=100000, rows=rows, discovery=NS(stamp=99999, eligible=keys, groups={})
    )
    events = [window(frame, keys[:100], s) for s in range(1, 6)]
    assert len({e["wake"] for e in events}) == 5
    assert all(len(e["seen"]) == 20 and e["seen"] == events[0]["seen"] for e in events)
    event = window(frame, keys[:100], 3, [keys[99]], keys[98])
    assert [x["listing"] for x in event["seen"][:2]] == [keys[99], keys[98]]
    event = window(frame, keys[:100], 4, wanted=keys[109])
    assert len(event["seen"]) == 19
    assert event["discovery"]["research_only"]["order_rights"] is False
    assert keys[109] not in {x["listing"] for x in event["seen"]}
    selected = window(frame, keys[:100], 2, eligible=keys[8:18])
    assert {r["listing"] for r in selected["seen"]} == set(keys[8:18])
    assert window(frame, keys[:100], 2, eligible=keys[:9])["status"] == "idle"
    rows[99].stream = "off"
    assert window(frame, keys[:100], 5, [keys[99]])["status"] == "idle"
    frame.discovery = None
    assert window(frame, keys[:100], 2)["status"] == "idle"
    assert len(window(frame, keys[:100], 2, [keys[5]])["seen"]) == 1
